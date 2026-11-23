"""Regression tests for the 3-way shell / LLM distinction (history-junk fix).

When a shell command fails and is routed to the LLM, the shell carries three
distinct values that must stay separate end-to-end:

  #1 what the user typed (as-is)      -> the LLM *user message*, kept clean
  #2 what the shell interpreted       -> labeled *system* context only
  #3 the trigger (the shell error)    -> labeled *system* context only

Before this fix the shell baked ``#2 + #3`` into the user message as
``"<command>\\n\\nXonsh: Error: <traceback>"``, so the LLM saw a synthetic
compound instead of the real command, and that compound was mirrored back into
xonsh history. These tests pin the corrected behavior at the chat() boundary:

- a triggered routing keeps the user message as exactly what was typed (no
  ``Xonsh: Error:``) and surfaces #2/#3 only as labeled system context;
- a prose routing (no trigger) carries no shell-execution context at all.

The companion guard (triggered routings skip the xonsh-history mirror) is
covered in ``tests/test_traces_agent.py::TestRecordStep``.
"""

import threading
from types import SimpleNamespace

from assistant.agent import Orchestrator


# ---------------------------------------------------------------------------
# Harness (mirrors tests/test_reasoning_effort.py: bare Orchestrator + a
# recording provider so chat() can be driven one turn without network).
# ---------------------------------------------------------------------------


class _RecordingProvider:
    """Records the kwargs passed to build_chat_kwargs; returns them unchanged."""

    def __init__(self):
        self.calls = []

    def build_chat_kwargs(self, **kwargs):
        self.calls.append(kwargs)
        return dict(kwargs)


class _FakeAgent:
    name = "orchestrator"
    instructions = "sys"
    model_name = "m"
    max_tokens = 4096
    tools = None
    think = False
    reasoning_effort = None

    def __init__(self):
        self.provider = _RecordingProvider()


def _orch():
    """Bare Orchestrator whose chat() runs one turn and records build_chat_kwargs."""
    orch = object.__new__(Orchestrator)
    orch._cfg = SimpleNamespace(memory_enabled=False, max_turns=1, temperature=0.1)
    orch._is_debug = lambda: False
    orch.on_event = None
    orch._emit = lambda event: None
    orch._abort_event = threading.Event()
    orch.agents = {"orchestrator": _FakeAgent()}
    orch._active_agent = None
    orch._last_user_time = None
    orch._is_intro = False
    orch._ensure_config = lambda: None
    orch._get_env_summary = lambda user_input: ("", "")
    orch._manage_context = lambda *a, **k: None
    orch._record_step = lambda *a, **k: None
    orch._detect_thinking_loop = lambda *a, **k: None
    orch._stream_response = lambda agent, kwargs, run_messages: ("visible", "", None, False, {})
    return orch


def _role_text(call, role):
    for m in call["messages"]:
        if m.get("role") == role:
            return m["content"]
    return ""


class TestShellContextInjection:
    def test_triggered_routing_keeps_user_message_clean_and_labels_context(self):
        orch = _orch()
        orch.chat(
            "make tests",
            trigger="Command returned non-zero exit code 2",
            interpreted="make tests",
        )
        call = orch.agents["orchestrator"].provider.calls[0]

        # #1: the user message is exactly what was typed — no error baked in.
        assert _role_text(call, "user") == "make tests"
        assert "Xonsh: Error:" not in _role_text(call, "user")

        # #3: the trigger surfaces as labeled system context, not the user msg.
        sys_text = _role_text(call, "system")
        assert "Shell execution context" in sys_text
        assert "Command returned non-zero exit code 2" in sys_text
        assert "Diagnose the failure" in sys_text

    def test_interpreted_differs_from_typed_and_is_labeled(self):
        orch = _orch()
        orch.chat(
            "$CMD --flag",
            trigger="Command not found",
            interpreted="realcmd --flag",
        )
        call = orch.agents["orchestrator"].provider.calls[0]
        sys_text = _role_text(call, "system")
        assert "You typed: $CMD --flag" in sys_text
        assert "Shell interpreted as: realcmd --flag" in sys_text

    def test_prose_routing_has_no_shell_context(self):
        orch = _orch()
        orch.chat("what is a pipe?")
        call = orch.agents["orchestrator"].provider.calls[0]
        assert "Shell execution context" not in _role_text(call, "system")
