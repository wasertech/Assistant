"""Tests for the non-EOS background recall (shell-side).

When a turn's final response ends without an end-of-sentence token, the shell
recalls the model in a daemon thread (joinable with ``fg``) and drops the user
back to a prompt. Any new input aborts a running recall; a completed one is
surfaced exactly once.

These tests exercise the shell state machine in isolation (``object.__new__``),
mocking only ``kernel_interface.agent_client.abort()`` and
``kernel_interface.follow_up_non_eos(on_event)`` — the two real dependencies.
"""

import pytest
import threading
import time

from assistant.ptk_shell.shell import AssistantShell


class _FakeAgentClient:
    def __init__(self, delay=0.0, chunks=("hello",)):
        self.delay = delay
        self.chunks = chunks
        self.aborted = False
        self.follow_up_calls = 0

    def abort(self):
        self.aborted = True


class _FakeKernelInterface:
    def __init__(self, agent_client):
        self.agent_client = agent_client

    def follow_up_non_eos(self, on_event=None):
        ac = self.agent_client
        ac.follow_up_calls += 1
        if ac.delay > 0:
            # Stream over time, checking for abort between steps (mirrors the real
            # per-chunk ``_check_abort`` in agent.py).
            steps = max(2, int(ac.delay * 20))
            for _ in range(steps):
                if ac.aborted:
                    raise KeyboardInterrupt("Aborted by user")
                time.sleep(0.05)
        for chunk in ac.chunks:
            if on_event:
                on_event({"type": "response_stream", "chunk": chunk})
        return "".join(ac.chunks)


def _shell(agent_client):
    shell = object.__new__(AssistantShell)
    shell._bg_recall = None
    shell._kernel_interface = _FakeKernelInterface(agent_client)
    return shell


class TestStartRecall:
    def test_spawns_thread_and_captures_result(self):
        ac = _FakeAgentClient(chunks=("part1 ", "part2"))
        shell = _shell(ac)
        shell._start_background_recall("length")

        state = shell._bg_recall
        assert state is not None
        assert state["finish_reason"] == "length"
        assert isinstance(state["thread"], threading.Thread)
        state["thread"].join(timeout=5)
        assert state["done"].is_set()
        assert state["result"] == "part1 part2"
        assert not state["aborted"]
        assert ac.follow_up_calls == 1

    def test_no_state_before_start(self):
        shell = _shell(_FakeAgentClient())
        assert shell._bg_recall is None


class TestReconcileRecall:
    def test_aborts_running_recall(self):
        # A long-running recall is still alive when reconcile runs → it must be aborted.
        ac = _FakeAgentClient(delay=1.0)
        shell = _shell(ac)
        shell._start_background_recall("length")
        state = shell._bg_recall

        shell._reconcile_background_recall()

        assert ac.aborted is True
        assert state["aborted"] is True
        assert shell._bg_recall is None

    def test_shows_completed_recall_once(self, capsys):
        ac = _FakeAgentClient(chunks=("done ", "answer"))
        shell = _shell(ac)
        shell._start_background_recall("length")
        state = shell._bg_recall
        state["thread"].join(timeout=5)  # let it complete
        assert not state["aborted"]

        shell._reconcile_background_recall()

        out = capsys.readouterr().out
        assert "background recall complete" in out
        assert "done answer" in out
        assert shell._bg_recall is None

    def test_no_state_is_noop(self):
        shell = _shell(_FakeAgentClient())
        # Must not raise.
        shell._reconcile_background_recall()
        assert shell._bg_recall is None


class TestFg:
    def test_fg_no_state(self, capsys):
        shell = _shell(_FakeAgentClient())
        ret = shell._fg()
        assert ret == 0
        assert "No background inference to join." in capsys.readouterr().out

    def test_fg_joins_and_shows(self, capsys):
        ac = _FakeAgentClient(chunks=("hello",))
        shell = _shell(ac)
        shell._start_background_recall("length")

        ret = shell._fg()

        assert ret == 0
        out = capsys.readouterr().out
        assert "background recall complete" in out
        assert "hello" in out
        assert shell._bg_recall is None


class _RecordingAgentClient:
    def __init__(self):
        self.chat_calls = []

    def chat(self, prompt, user=None, on_event=None, **kwargs):
        self.chat_calls.append({"prompt": prompt, "user": user, "on_event": on_event})
        return "I am done now."


class TestFollowUpNonEos:
    def test_sends_non_eos_directive(self):
        from assistant.natural_language.interface import AssistantInterface
        from assistant.natural_language.kernel.directives import NON_EOS_EXIT

        ac = _RecordingAgentClient()
        iface = object.__new__(AssistantInterface)
        iface.agent_client = ac

        answer = iface.follow_up_non_eos()

        assert answer == "I am done now."
        assert len(ac.chat_calls) == 1
        call = ac.chat_calls[0]
        assert call["prompt"] == NON_EOS_EXIT.render()
        assert "Exit: Reason:" in call["prompt"]


def _stdin_is_tty():
    """True if ``sys.stdin`` is a real TTY (False under pytest capture / pipes)."""
    import sys

    try:
        return bool(sys.stdin.isatty())
    except (AttributeError, ValueError):
        return False


class TestMaybeBackgroundOnDetach:
    def test_not_requested_returns_false_no_recall(self):
        shell = _shell(_FakeAgentClient())
        shell._detach_requested = False
        assert shell._maybe_background_on_detach() is False
        assert shell._bg_recall is None

    def test_requested_backgrounds_and_consumes_flag(self):
        ac = _FakeAgentClient()
        shell = _shell(ac)
        shell._detach_requested = True
        assert shell._maybe_background_on_detach() is True
        assert shell._bg_recall is not None
        assert shell._detach_requested is False
        # Let the background thread finish so it doesn't outlive the test.
        shell._bg_recall["thread"].join(timeout=5)


class TestTypeDetectMode:
    def test_set_returns_none_on_non_tty(self):
        if _stdin_is_tty():
            pytest.skip("stdin is a TTY in this environment")
        shell = _shell(_FakeAgentClient())
        assert shell._set_type_detect_mode() is None

    def test_restore_noop_when_unsaved(self):
        shell = _shell(_FakeAgentClient())
        shell._detach_termios_saved = None
        shell._restore_type_detect_mode()  # must not raise

    def test_set_restore_roundtrip(self):
        if not _stdin_is_tty():
            pytest.skip("requires a TTY stdin")
        shell = _shell(_FakeAgentClient())
        saved = shell._set_type_detect_mode()
        assert saved is not None
        shell._restore_type_detect_mode()
        assert shell._detach_termios_saved is None
