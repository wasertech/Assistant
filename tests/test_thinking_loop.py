"""Phase 8: thinking-loop detection tests.

The tests build a lightweight ``Orchestrator`` (``object.__new__`` with a
``SimpleNamespace`` config) and drive ``_detect_thinking_loop`` on synthetic
turns. The hook tracks consecutive thinking-only turns and, after reaching
``thinking_loop_max_turns``, injects a one-shot user-role nudge into
``context_messages`` and emits a status event.
"""

from types import SimpleNamespace

from assistant.agent import Orchestrator


def _orch(**overrides):
    """Build a minimal Orchestrator with thinking-loop config and state."""
    orch = object.__new__(Orchestrator)
    cfg_defaults = {
        "compaction_layers": {"full": 3, "compressed": 4, "skeleton": 5},
        "use_summarization": True,
        "summ_model": None,
        "max_tool_output_in_context": 50,
        "traces_enabled": False,
        "thinking_loop_enabled": True,
        "thinking_loop_max_turns": 5,
    }
    cfg_defaults.update(overrides)
    orch._cfg = SimpleNamespace(**cfg_defaults)
    orch._rolling_summary = ""
    orch._summ_client = None
    orch._summ_provider = None
    orch._active_agent = None
    orch.agents = {}
    orch._is_debug = lambda: False
    orch._emit_events = []
    orch._emit = lambda event: orch._emit_events.append(event)
    orch._get_summ_agent = lambda: (None, None, None)
    # thinking-loop state
    orch._consecutive_thinking_turns = 0
    orch._thinking_warned = False
    return orch


def test_below_threshold():
    """3 thinking turns (max=5) then an empty turn — counter resets, no nudge."""
    orch = _orch(thinking_loop_max_turns=5)
    msgs = []
    for _ in range(3):
        orch._detect_thinking_loop("reasoning...", msgs)
    assert orch._consecutive_thinking_turns == 3
    assert orch._thinking_warned is False
    assert msgs == []
    # Turn 4 with empty think_text — counter resets
    orch._detect_thinking_loop("", msgs)
    assert orch._consecutive_thinking_turns == 0
    assert orch._thinking_warned is False
    assert msgs == []


def test_exact_threshold_triggers_nudge():
    """max=3, 3rd thinking turn — nudge appended to context_messages."""
    orch = _orch(thinking_loop_max_turns=3)
    msgs = []
    for _ in range(3):
        orch._detect_thinking_loop("reasoning...", msgs)
    assert orch._consecutive_thinking_turns == 3
    assert orch._thinking_warned is True
    assert {"role": "user", "content": "Assistant: System: Reasoning: Loop:\nPlease stop reasoning and answer directly."} in msgs


def test_one_below_threshold_no_nudge():
    """max=3, only 2 thinking turns — no nudge."""
    orch = _orch(thinking_loop_max_turns=3)
    msgs = []
    for _ in range(2):
        orch._detect_thinking_loop("reasoning...", msgs)
    assert orch._consecutive_thinking_turns == 2
    assert orch._thinking_warned is False
    assert msgs == []


def test_disabled():
    """thinking_loop_enabled=False, 10 thinking turns — no nudge."""
    orch = _orch(thinking_loop_enabled=False)
    msgs = []
    for _ in range(10):
        orch._detect_thinking_loop("reasoning...", msgs)
    assert orch._thinking_warned is False
    assert msgs == []


def test_max_turns_zero_disables():
    """thinking_loop_max_turns=0, 10 thinking turns — no nudge."""
    orch = _orch(thinking_loop_max_turns=0)
    msgs = []
    for _ in range(10):
        orch._detect_thinking_loop("reasoning...", msgs)
    assert orch._thinking_warned is False
    assert msgs == []


def test_nudge_message_exact():
    """Verify the exact nudge message is injected."""
    orch = _orch(thinking_loop_max_turns=1)
    msgs = []
    orch._detect_thinking_loop("reasoning...", msgs)
    assert {"role": "user", "content": "Assistant: System: Reasoning: Loop:\nPlease stop reasoning and answer directly."} in msgs


def test_status_event():
    """Verify _emit captures a status event when the nudge fires."""
    orch = _orch(thinking_loop_max_turns=1)
    msgs = []
    orch._detect_thinking_loop("reasoning...", msgs)
    assert any(e.get("type") == "status" for e in orch._emit_events)


def test_reset_on_no_think():
    """Thinking sequence then empty think — counter=0, warned=False."""
    orch = _orch(thinking_loop_max_turns=3)
    msgs = []
    for _ in range(3):
        orch._detect_thinking_loop("reasoning...", msgs)
    assert orch._thinking_warned is True
    # Now empty think_text — counter resets
    orch._detect_thinking_loop("", msgs)
    assert orch._consecutive_thinking_turns == 0
    assert orch._thinking_warned is False


def test_visible_resets_streak():
    """A turn with visible text is useful work — counter stays 0 despite think_text."""
    orch = _orch(thinking_loop_max_turns=3)
    msgs = []
    for _ in range(10):
        # Model reasons AND answers in the same turn (normal behaviour).
        orch._detect_thinking_loop("reasoning...", msgs, visible="the answer")
    assert orch._consecutive_thinking_turns == 0
    assert orch._thinking_warned is False
    assert msgs == []


def test_tool_calls_resets_streak():
    """A turn with tool calls is useful work — counter stays 0 despite think_text."""
    orch = _orch(thinking_loop_max_turns=3)
    msgs = []
    for _ in range(10):
        # Model reasons AND calls a tool (normal behaviour).
        orch._detect_thinking_loop(
            "reasoning...", msgs, visible="", tool_calls=[{"name": "search"}]
        )
    assert orch._consecutive_thinking_turns == 0
    assert orch._thinking_warned is False
    assert msgs == []


def test_visible_breaks_thinking_streak():
    """A visible turn interrupts a prior reasoning streak, resetting the counter."""
    orch = _orch(thinking_loop_max_turns=3)
    msgs = []
    # Two pure reasoning turns advance the streak...
    for _ in range(2):
        orch._detect_thinking_loop("reasoning...", msgs)
    assert orch._consecutive_thinking_turns == 2
    assert orch._thinking_warned is False
    # ...then a turn with visible content resets it.
    orch._detect_thinking_loop("reasoning...", msgs, visible="done")
    assert orch._consecutive_thinking_turns == 0
    assert orch._thinking_warned is False
    assert msgs == []


def test_tool_calls_breaks_thinking_streak():
    """A tool-calling turn interrupts a prior reasoning streak, resetting the counter."""
    orch = _orch(thinking_loop_max_turns=3)
    msgs = []
    for _ in range(2):
        orch._detect_thinking_loop("reasoning...", msgs)
    assert orch._consecutive_thinking_turns == 2
    # A tool call resets the streak even with no visible text.
    orch._detect_thinking_loop("reasoning...", msgs, tool_calls=[{"name": "search"}])
    assert orch._consecutive_thinking_turns == 0
    assert orch._thinking_warned is False
    assert msgs == []


def test_visible_then_resumes_streak():
    """After a visible turn resets the streak, pure reasoning resumes counting."""
    orch = _orch(thinking_loop_max_turns=3)
    msgs = []
    orch._detect_thinking_loop("reasoning...", msgs)
    orch._detect_thinking_loop("reasoning...", msgs, visible="answer")  # reset
    assert orch._consecutive_thinking_turns == 0
    orch._detect_thinking_loop("reasoning...", msgs)
    orch._detect_thinking_loop("reasoning...", msgs)
    assert orch._consecutive_thinking_turns == 2
    assert orch._thinking_warned is False
    assert msgs == []
