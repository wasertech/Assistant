"""Regression tests for Ctrl+C abort during a running tool command.

Verifies:
  1. ``Orchestrator._process_tool_calls`` emits a synthetic ``tool_output``
     error event ("Aborted by <user>") when the tool raises KeyboardInterrupt
     AFTER the ``tool_command`` event — so the shell can close the pending box
     as a red error box — then re-raises for the parent loop's cleanup.
  2. No synthetic event is emitted if the KI happens BEFORE the
     ``tool_command`` event (no pending box to close yet).
  3. ``_abort_actor()`` resolves the aborting user with a sane fallback
     chain (getpass → USER/LOGNAME env → "the user").
  4. ``PendingToolBox`` renders the tool title, command, and a live elapsed
     footer that ticks between Live refreshes.

No network I/O — pure unit tests on the production code paths.
"""

import threading
import time
import types

import pytest
from rich.console import Console

# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def _make_orchestrator(events):
    """An Orchestrator instance (skipping __init__) wired to record emitted events."""
    import assistant.agent as agent_mod

    orch = agent_mod.Orchestrator.__new__(agent_mod.Orchestrator)
    orch.on_event = events.append
    orch._get_tool_display_name = lambda n, a: "fake command"
    orch.agents = {}
    orch._abort_event = threading.Event()
    return orch


def _tool_call(name="fake_tool", arguments='{}'):
    return types.SimpleNamespace(function=types.SimpleNamespace(name=name, arguments=arguments))


class TestAbortEventOnKeyboardInterrupt:
    """KI inside a registered tool must emit the abort event, then re-raise."""

    def test_ki_after_tool_command_emits_abort_event(self, monkeypatch):
        import assistant.agent as agent_mod

        events = []
        orch = _make_orchestrator(events)

        def raiser(args, **kwargs):
            raise KeyboardInterrupt

        monkeypatch.setattr(agent_mod, "TOOL_REGISTRY", {"fake_tool": {"fn": raiser, "spec": {}}})

        with pytest.raises(KeyboardInterrupt):
            orch._process_tool_calls([_tool_call()], [])

        # The tool_command event must have been emitted before the abort event.
        types_seen = [e.get("type") for e in events]
        assert "tool_command" in types_seen

        last = events[-1]
        assert last["type"] == "tool_output"
        assert last["is_error"] is True
        assert last["output"] == f"Aborted by {agent_mod._abort_actor()}"
        assert isinstance(last["wall"], float) and last["wall"] >= 0

    def test_ki_before_tool_command_emits_nothing(self, monkeypatch):
        """If the KI fires before the pending box opened (arg parsing), no
        synthetic error event may be emitted — there is no box to close."""
        import assistant.agent as agent_mod

        events = []
        orch = _make_orchestrator(events)

        def raiser(args, **kwargs):
            raise KeyboardInterrupt

        monkeypatch.setattr(agent_mod, "TOOL_REGISTRY", {"fake_tool": {"fn": raiser, "spec": {}}})

        # Make argument parsing itself raise KI (before the tool_command emit).
        def exploding_loads(s):
            raise KeyboardInterrupt

        monkeypatch.setattr(agent_mod.json, "loads", exploding_loads)

        with pytest.raises(KeyboardInterrupt):
            orch._process_tool_calls([_tool_call()], [])

        assert events == [], f"no event may be emitted before the pending box opened: {events}"


class TestAbortActor:
    """_abort_actor() must always return a non-empty, human-readable name."""

    def test_prefers_getpass(self, monkeypatch):
        import assistant.agent as agent_mod

        monkeypatch.setattr(agent_mod.getpass, "getuser", lambda: "alice")
        monkeypatch.setenv("USER", "bob")
        assert agent_mod._abort_actor() == "alice"

    def test_falls_back_to_user_env(self, monkeypatch):
        import assistant.agent as agent_mod

        def boom():
            raise OSError("no user")

        monkeypatch.setattr(agent_mod.getpass, "getuser", boom)
        monkeypatch.setenv("USER", "waser")
        assert agent_mod._abort_actor() == "waser"

    def test_falls_back_to_logname_env(self, monkeypatch):
        import assistant.agent as agent_mod

        def boom():
            raise OSError("no user")

        monkeypatch.setattr(agent_mod.getpass, "getuser", boom)
        monkeypatch.delenv("USER", raising=False)
        monkeypatch.setenv("LOGNAME", "carol")
        assert agent_mod._abort_actor() == "carol"

    def test_neutral_fallback(self, monkeypatch):
        import assistant.agent as agent_mod

        def boom():
            raise OSError("no user")

        monkeypatch.setattr(agent_mod.getpass, "getuser", boom)
        monkeypatch.delenv("USER", raising=False)
        monkeypatch.delenv("LOGNAME", raising=False)
        assert agent_mod._abort_actor() == "the user"


class TestPendingToolBox:
    """The pending (running) box must show title, command, and live elapsed."""

    def test_renders_title_command_and_elapsed(self):
        from assistant.shell.core.interface.user.prompt.toolkit.toolbox import PendingToolBox

        console = Console(record=True, width=80)
        box = PendingToolBox("Shell", "yellow", "sleep 30")
        time.sleep(1.1)
        console.print(box)
        text = console.export_text()
        assert "Shell" in text
        assert "sleep 30" in text
        assert "1s" in text, f"elapsed footer missing: {text!r}"

    def test_renders_without_command(self):
        from assistant.shell.core.interface.user.prompt.toolkit.toolbox import PendingToolBox

        console = Console(record=True, width=80)
        console.print(PendingToolBox("Search", "cyan", ""))
        text = console.export_text()
        assert "Search" in text
        assert "(no command)" in text

    def test_elapsed_ticks_between_refreshes(self):
        """The clock is recomputed on each render, so successive Live
        refreshes show a strictly increasing elapsed time."""
        from assistant.shell.core.interface.user.prompt.toolkit.toolbox import PendingToolBox

        console = Console(record=True, width=80)
        box = PendingToolBox("Shell", "yellow", "sleep 5")
        console.print(box)
        first = console.export_text()
        time.sleep(1.2)
        console.print(box)
        second = console.export_text()
        assert "0s" in first, f"expected 0s on first render: {first!r}"
        assert "1s" in second and "1s" not in first, f"elapsed did not tick: {second!r}"

    @pytest.mark.parametrize(
        ("secs", "expected"),
        [
            (0, "0s elapsed"),
            (45, "45s elapsed"),
            (59, "59s elapsed"),
            (60, "1m 0s elapsed"),
            (125, "2m 5s elapsed"),
            (3661, "1h 1m 1s elapsed"),
        ],
    )
    def test_format_elapsed(self, secs, expected):
        from assistant.shell.core.interface.user.prompt.toolkit.toolbox import PendingToolBox

        assert PendingToolBox._format_elapsed(secs) == expected


class TestExecuteXonshSubprocessInterrupt:
    """Ctrl+C during a running subprocess must abort the turn (KI), not return an error dict.

    Regression: xonsh's Popen installs its own SIGINT handler for the duration of
    a child command — it forwards the signal to the child, then swallows it — so
    no KeyboardInterrupt ever reached execute_xonsh while a command ran; the tool
    returned an error/empty result and the agent turn continued. execute_xonsh now
    detects the interrupt from the child's exit status (returncode == -SIGINT) and
    re-raises KI in its finally block, for both XONSH_SUBPROC_CMD_RAISE_ERROR modes.
    """

    @staticmethod
    def _ensure_xsh():
        from xonsh.built_ins import XSH

        if XSH.env is None:
            XSH.load()
        if XSH.execer is None:
            from xonsh.execer import Execer

            XSH.execer = Execer()
            XSH.ctx = XSH.env

    @staticmethod
    def _interrupting_run():
        """Run ``execute_xonsh({"code": "sleep 30"})``; SIGINT from a timer thread at t=1.5s.

        Installs the main.py-style write-only SIGINT handler (the shell's own
        handler never raises — agent.py relies on the tool raising) and passes
        the pipe fds exactly like Orchestrator._process_tool_calls does.
        """
        import os
        import signal
        import threading
        import time

        from assistant.tools import execute_xonsh

        pr, pw = os.pipe()

        def _force_sigint(signum, frame):
            try:
                os.write(pw, b"\x01")
            except OSError:
                pass

        old_handler = signal.signal(signal.SIGINT, _force_sigint)
        threading.Thread(
            target=lambda: (time.sleep(1.5), os.kill(os.getpid(), signal.SIGINT)),
            daemon=True,
        ).start()
        try:
            return execute_xonsh({"code": "sleep 30"}, sigint_pipe_r=pr, sigint_pipe_w=pw)
        finally:
            signal.signal(signal.SIGINT, old_handler)
            os.close(pr)
            os.close(pw)

    def test_interrupt_raises_ki_raise_error_true(self, monkeypatch):
        """RAISE_ERROR=True (pytest default): the .out access raises
        CalledProcessError; execute_xonsh must still convert the interrupt into a
        KeyboardInterrupt instead of returning an error dict."""
        from xonsh.built_ins import XSH

        self._ensure_xsh()
        monkeypatch.setitem(XSH.env, "XONSH_SUBPROC_CMD_RAISE_ERROR", True)
        with pytest.raises(KeyboardInterrupt):
            self._interrupting_run()

    def test_interrupt_raises_ki_raise_error_false(self, monkeypatch):
        """RAISE_ERROR=False (the real app's setting, main.py:287): no exception at
        all — the interrupt is only visible in the child's exit status; execute_xonsh
        must still stop running further statements and abort with KI."""
        from xonsh.built_ins import XSH

        self._ensure_xsh()
        monkeypatch.setitem(XSH.env, "XONSH_SUBPROC_CMD_RAISE_ERROR", False)
        with pytest.raises(KeyboardInterrupt):
            self._interrupting_run()
