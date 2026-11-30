"""Tests for the System Directives prompt framing and interruption protocol.

Verifies that:

- a triggered (error-routed) turn frames the user input as a labelled
  ``New Prompt`` block and appends a Markdown ``Interpretation`` message
  showing what the shell understood;
- an interpreted command different from the typed one is labelled as such;
- a prose turn carries no shell-context framing at all;
- after an interruption (KI / abort) the next turn injects a user-role
  notification so the model continues instead of stalling, exactly once.
"""

import sys
import threading
from types import SimpleNamespace

sys.path.insert(0, ".")

from assistant.agent import Orchestrator


class _FakeProvider:
    def __init__(self):
        self.calls = []

    def build_chat_kwargs(self, **kwargs):
        self.calls.append(kwargs)
        return dict(kwargs)


class _FakeAgent:
    name = "orchestrator"
    role = "test"
    model_name = "fake-model"
    context_length = 64000
    max_tokens = 4096
    instructions = ""
    tools = None
    think = False
    reasoning_effort = None

    def __init__(self, provider):
        self.provider = provider


def _orch():
    provider = _FakeProvider()
    agent = _FakeAgent(provider)
    orch = object.__new__(Orchestrator)
    orch._cfg = SimpleNamespace(memory_enabled=False, max_turns=1, temperature=0.1)
    orch._is_debug = lambda: False
    orch.on_event = None
    orch._emit = lambda event: None
    orch._abort_event = threading.Event()
    orch.agents = {"orchestrator": agent}
    orch._active_agent = None
    orch._last_user_time = None
    orch._is_intro = False
    orch._ensure_config = lambda: None
    orch._get_env_summary = lambda user_input: ("", "")
    orch._manage_context = lambda *a, **k: None
    orch._record_step = lambda *a, **k: None
    orch._detect_thinking_loop = lambda *a, **k: None
    orch._stream_response = (
        lambda agent, kwargs, run_messages: ("visible", "", None, False, {})
    )
    return orch, provider


def _user_texts(call):
    return [m["content"] for m in call["messages"] if m.get("role") == "user"]


class TestTriggeredRoutingFraming:
    def test_triggered_routing_frames_prompt_and_labels_context(self):
        orch, provider = _orch()
        orch.chat(
            "make tests",
            trigger="Command returned non-zero exit code 2",
            interpreted="make tests",
        )

        user_texts = _user_texts(provider.calls[0])
        # The raw input is framed as a New Prompt event block. It and the
        # Interpretation directive are both user-role, so the merge step may fold
        # them into one message — assert on substrings, not exact equality.
        assert any("User: Event: New Prompt:\n```txt\nmake tests\n```" in t for t in user_texts)
        # Exactly one labelled Interpretation message, in Markdown.
        interp = [t for t in user_texts if "Assistant: System: Shell: Interpretation:" in t]
        assert len(interp) == 1
        body = interp[0]
        assert "**User typed:**\nmake tests" in body
        assert "**Trigger (shell error):**\nCommand returned non-zero exit code 2" in body
        assert "Diagnose the failure and help the user fix it or ignore it and reply to their query directly." in body
        # interpreted == typed: no redundant interpretation line.
        assert "Shell interpreted as:" not in body
        # No legacy free-text shell context anywhere.
        system_texts = [m["content"] for m in provider.calls[0]["messages"] if m.get("role") == "system"]
        assert not any("Shell execution context" in t for t in system_texts)

    def test_interpreted_differs_from_typed_and_is_labeled(self):
        orch, provider = _orch()
        orch.chat(
            "$CMD --flag",
            trigger="Command not found",
            interpreted="realcmd --flag",
        )

        body = [t for t in _user_texts(provider.calls[0]) if "Assistant: System: Shell: Interpretation:" in t][0]
        assert "**User typed:**\n$CMD --flag" in body
        assert "**Shell interpreted as:**\nrealcmd --flag" in body

    def test_prose_routing_has_no_shell_context(self):
        orch, provider = _orch()
        orch.chat("what is a pipe?")

        user_texts = _user_texts(provider.calls[0])
        assert user_texts == ["User: Event: New Prompt:\n```txt\nwhat is a pipe?\n```"]
        assert not any(t.startswith("Assistant: System:") for t in user_texts)


class TestInterruptionNotification:
    def test_notification_injected_before_new_prompt(self):
        orch, provider = _orch()
        ctx = [
            {"role": "user", "content": "earlier prompt"},
            {"role": "assistant", "content": "partial answer…"},
        ]
        orch._interrupted = True
        orch.chat("continue please", context_messages=ctx)

        user_texts = _user_texts(provider.calls[0])
        # The abort notification and the new prompt are both user-role, so the merge
        # step may fold them into one message — assert on substrings, not exact match.
        assert "earlier prompt" in user_texts
        assert any("Assistant: System: Shell: Abort:\nUser aborted the task." in t for t in user_texts)
        assert any("User: Event: New Prompt:\n```txt\ncontinue please\n```" in t for t in user_texts)
        # The flag is consumed by this turn.
        assert orch._interrupted is False

    def test_notification_mentions_compaction_when_it_happened(self):
        orch, provider = _orch()
        ctx = [
            {"role": "user", "content": "earlier prompt"},
            {"role": "assistant", "content": "partial answer…"},
        ]
        orch._interrupted = True
        orch._compacted_since_interrupt = True
        orch.chat("continue please", context_messages=ctx)

        user_texts = _user_texts(provider.calls[0])
        # The abort notification (with compaction) and the new prompt are both
        # user-role, so they may be merged into one message — assert on substrings.
        assert any("Assistant: System: Shell: Abort:\nUser aborted the task." in t for t in user_texts)
        assert any("Context has been compacted" in t for t in user_texts)
        assert orch._compacted_since_interrupt is False

    def test_notification_not_duplicated(self):
        orch, provider = _orch()
        ctx = [
            {"role": "user", "content": "earlier prompt"},
            {"role": "assistant", "content": "partial answer…"},
            {
                "role": "user",
                "content": "Assistant: System: Shell: Abort:\nUser aborted the task.",
            },
        ]
        orch._interrupted = True
        orch.chat("continue please", context_messages=ctx)

        user_texts = _user_texts(provider.calls[0])
        notifs = [t for t in user_texts if "Assistant: System: Shell: Abort:" in t]
        assert len(notifs) == 1
