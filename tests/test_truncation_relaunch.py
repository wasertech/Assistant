"""Tests for truncated-response relaunch (finish_reason == "length").

When the model runs out of tokens mid-answer (or a metadata-omitting local
server like llama.cpp returns empty content with partial reasoning), the
orchestrator must keep the partial turn, inject a System Directives continuation directive
(``Response: Truncated:``) and relaunch — bounded by MAX_TRUNCATION_RETRIES so
a genuinely long answer can't burn all remaining turns.
"""

import threading
from types import SimpleNamespace

from assistant.agent import MAX_TRUNCATION_RETRIES, Orchestrator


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


def _orch(stream_responses, max_turns=10):
    """Build a minimal Orchestrator whose _stream_response yields the given
    (visible, think_text, tool_calls, is_streamed, response_meta) tuples in order."""
    provider = _FakeProvider()
    agent = _FakeAgent(provider)
    orch = object.__new__(Orchestrator)
    orch._cfg = SimpleNamespace(memory_enabled=False, max_turns=max_turns, temperature=0.1)
    orch._is_debug = lambda: False
    orch.on_event = None
    orch._emit_events = []
    orch._emit = lambda event: orch._emit_events.append(event)
    orch._abort_event = threading.Event()
    orch.agents = {"orchestrator": agent}
    orch._active_agent = None
    orch._last_user_time = None
    orch._is_intro = False
    orch._ensure_config = lambda: None
    orch._get_env_summary = lambda user_input: ("", "")
    orch._manage_context = lambda *a, **k: None
    recorded_steps = []
    orch._record_step = lambda *a, **k: recorded_steps.append((a, k))
    orch._detect_thinking_loop = lambda *a, **k: None
    responses = list(stream_responses)
    orch._stream_response = lambda agent, kwargs, run_messages: responses.pop(0)
    orch.recorded_steps = recorded_steps
    return orch, provider


# The failing trace signature: empty content, partial reasoning, finish_reason length.
TRUNCATED = ("", "I need to check the memory usage first...", None, True, {"finish_reason": "length"})
COMPLETE = ("Here is the full answer.", "", None, True, {"finish_reason": "stop"})


class TestIsTruncatedResponse:
    def _orch(self):
        orch, _ = _orch([COMPLETE])
        return orch

    def test_finish_reason_length(self):
        assert self._orch()._is_truncated_response({"finish_reason": "length"}, "", "") is True

    def test_length_wins_over_visible_content(self):
        # Cut off mid-answer: partial content + length must still relaunch.
        assert self._orch()._is_truncated_response({"finish_reason": "length"}, "partial...", "") is True

    def test_llamacpp_fallback_empty_content_partial_reasoning(self):
        # llama.cpp omits finish metadata entirely; signature = no content, reasoning streamed.
        assert self._orch()._is_truncated_response({"finish_reason": None}, "", "partial reasoning") is True

    def test_llamacpp_fallback_empty_finish_reason(self):
        assert self._orch()._is_truncated_response({"finish_reason": ""}, "", "partial reasoning") is True

    def test_normal_answer_missing_metadata_not_truncated(self):
        # A normal short answer with metadata omitted must NOT relaunch.
        assert self._orch()._is_truncated_response({"finish_reason": None}, "the answer", "") is False

    def test_stop_finish_reason(self):
        assert self._orch()._is_truncated_response({"finish_reason": "stop"}, "the answer", "") is False

    def test_none_meta_with_reasoning_only(self):
        assert self._orch()._is_truncated_response(None, "", "partial reasoning") is True

    def test_none_meta_clean(self):
        assert self._orch()._is_truncated_response(None, "the answer", "") is False


class TestChatRelaunch:
    def test_truncation_relaunches_then_completes(self):
        orch, provider = _orch([TRUNCATED, COMPLETE])
        context = orch.chat("what is the memory usage?")

        # Two model calls: the truncated one, then the continuation.
        assert len(provider.calls) == 2

        # The second call sees the partial turn plus the System Directives directive.
        msgs = provider.calls[1]["messages"]
        assert any(m.get("role") == "assistant" and m.get("content") == "" for m in msgs)
        directives = [m["content"] for m in msgs if m.get("role") == "user" and m["content"].startswith("Assistant: System: Response: Truncated:")]
        assert len(directives) == 1
        assert "Continue directly from where you stopped" in directives[0]

        # The completed answer is the final assistant message.
        assert context[-1]["role"] == "assistant"
        assert context[-1]["content"] == "Here is the full answer."

    def test_status_event_emitted_on_relaunch(self):
        orch, _ = _orch([TRUNCATED, COMPLETE])
        orch.chat("hello")
        statuses = [e for e in orch._emit_events if e.get("type") == "status" and "truncated" in e.get("text", "")]
        assert len(statuses) == 1

    def test_relaunch_bounded_by_max_truncation_retries(self):
        # Always truncated: initial attempt + MAX_TRUNCATION_RETRIES relaunches,
        # then the loop falls through to the normal "agent finished" path.
        orch, provider = _orch([TRUNCATED] * (MAX_TRUNCATION_RETRIES + 2))
        context = orch.chat("hello")

        assert len(provider.calls) == MAX_TRUNCATION_RETRIES + 1
        # Exactly MAX_TRUNCATION_RETRIES directives were injected.
        nudge_count = sum(1 for m in context if m.get("role") == "user" and str(m.get("content", "")).startswith("Assistant: System: Response: Truncated:"))
        assert nudge_count == MAX_TRUNCATION_RETRIES
        # The last (unrelaunched) truncated turn is still delivered as the answer.
        assert context[-1]["role"] == "assistant"

    def test_truncated_turn_recorded_as_step(self):
        orch, _ = _orch([TRUNCATED, COMPLETE])
        orch.chat("hello")
        # One step for the truncated turn + one for the completed turn.
        assert len(orch.recorded_steps) == 2

    def test_llamacpp_fallback_relaunches(self):
        # No finish_reason at all (llama.cpp), empty content, partial reasoning.
        truncated = ("", "partial reasoning...", None, True, {"finish_reason": None})
        orch, provider = _orch([truncated, COMPLETE])
        orch.chat("hello")
        assert len(provider.calls) == 2

    def test_clean_answer_no_relaunch(self):
        orch, provider = _orch([COMPLETE])
        context = orch.chat("hello")
        assert len(provider.calls) == 1
        assert not any(str(m.get("content", "")).startswith("Assistant: System: Response: Truncated:") for m in context)

    def test_truncated_final_event_emitted_when_retries_exhausted(self):
        # Always truncated: after MAX_TRUNCATION_RETRIES relaunches the final
        # (still-truncated) response must emit a `truncated_final` event so the shell
        # can recall the model in the background and drop the user to a prompt.
        orch, provider = _orch([TRUNCATED] * (MAX_TRUNCATION_RETRIES + 2))
        orch.chat("hello")

        truncated_finals = [e for e in orch._emit_events if e.get("type") == "truncated_final"]
        assert len(truncated_finals) == 1
        assert truncated_finals[0].get("finish_reason") == "length"

    def test_no_truncated_final_when_relaunch_completes(self):
        # A relaunch that completes cleanly must NOT emit `truncated_final`.
        orch, _ = _orch([TRUNCATED, COMPLETE])
        orch.chat("hello")
        truncated_finals = [e for e in orch._emit_events if e.get("type") == "truncated_final"]
        assert truncated_finals == []

    def test_no_truncated_final_on_single_clean_answer(self):
        orch, _ = _orch([COMPLETE])
        orch.chat("hello")
        truncated_finals = [e for e in orch._emit_events if e.get("type") == "truncated_final"]
        assert truncated_finals == []
