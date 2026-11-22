"""Tests for assistant.compress (rtk-like tool output compression).

Compress the longer context entries so the context fits. The tests run the
following four strategies:

1. Outputs under the limit are touched
   Outputs of a json shape reduced to one structural summary line
   Tail-heavy commands (git, grep, ...) keep a larger tail
   Generic outputs are truncated to a balanced head + tail + marker
2. Confidential ``compress_think`` "caveman" summarization for ordinary tickets
3. Collaboration ``compress_skeleton_round``: compress without pieces info
4. Summarized transactions ``summarize_oldest``: rolling summary of old messages
"""

from assistant.compress import (
    _llm_summarize,
    compress_skeleton_round,
    compress_think,
    compress_tool_output,
    summarize_oldest,
)


class TestUnderLimit:
    def test_empty_output_unchanged(self):
        assert compress_tool_output("", limit=100) == ""

    def test_short_output_unchanged(self):
        out = "hello world"
        assert compress_tool_output(out, limit=100) == out

    def test_exactly_at_limit_unchanged(self):
        out = "x" * 100
        assert compress_tool_output(out, limit=100) == out


class TestGenericTruncation:
    def test_over_limit_keeps_head_and_tail_with_marker(self):
        out = "a" * 5000
        compressed = compress_tool_output(out, limit=1000)
        assert "compressed for context" in compressed
        assert "4000" in compressed  # dropped = original - limit
        assert "5000" in compressed
        assert compressed.startswith("a" * 400)
        assert compressed.endswith("a" * 400)
        # head + tail + marker stays close to the budget
        assert len(compressed) <= 1000 + 200

    def test_generic_uses_balanced_head_tail(self):
        out = "A" * 2000 + "B" * 2000
        compressed = compress_tool_output(out, limit=1000)
        body = compressed.split("compressed for context")[0]
        # default head_ratio 0.5: head and tail each ~half of the budget
        assert len(body) > 400
        assert len(body) < 600


class TestTailHeavyCommands:
    def test_git_keeps_larger_tail(self):
        out = "G" * 3000 + "T" * 3000
        compressed = compress_tool_output(out, command="git diff", limit=1000)
        head = compressed.split("compressed for context")[0]
        tail = compressed.split("compressed for context")[-1]
        assert len(tail) > len(head)
        assert compressed.startswith("G")
        assert compressed.endswith("T")


class TestJsonCompression:
    def test_json_list_of_dicts_summary(self):
        out = '[{"a": 1}, {"a": 2}, {"a": 3}]'
        compressed = compress_tool_output(out, limit=15)
        assert "JSON list: 3 items" in compressed
        assert "First item" in compressed

    def test_json_empty_list(self):
        compressed = compress_tool_output("[]", limit=1)
        assert "(empty JSON list)" in compressed

    def test_json_object_summary(self):
        out = '{"name": "assistant", "status": "ok"}'
        compressed = compress_tool_output(out, limit=30)
        assert "JSON object" in compressed

    def test_json_under_limit_untouched(self):
        out = '{"a": 1}'
        assert compress_tool_output(out, limit=100) == out

    def test_malformed_json_falls_back_to_generic(self):
        out = "{" + "x" * 3000
        compressed = compress_tool_output(out, limit=500)
        assert "compressed for context" in compressed


class _FakeMessage:
    def __init__(self, content):
        self.content = content


class _FakeChoice:
    def __init__(self, content):
        self.message = _FakeMessage(content)


class _FakeResponse:
    def __init__(self, content):
        self.choices = [_FakeChoice(content)]


class _FakeCompletions:
    def __init__(self, return_content=None, raise_exc=None):
        self.return_content = return_content
        self.raise_exc = raise_exc
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.raise_exc is not None:
            raise self.raise_exc
        return _FakeResponse(self.return_content)


class _FakeClient:
    """Minimal OpenAI-compatible client mock used by the LLM compressor paths."""

    def __init__(self, return_content=None, raise_exc=None):
        completions = _FakeCompletions(return_content, raise_exc)
        self.chat = type("C", (), {"completions": completions})()


class TestCompressThink:
    def test_empty_returns_empty(self):
        assert compress_think("") == ""

    def test_short_text_unchanged(self):
        text = "short reasoning" * 2
        assert compress_think(text) == text

    def test_heuristic_without_llm(self):
        text = (
            "First I considered the approach. "
            + "Then I analyzed the requirements and structure. "
            + "Finally I decided on the solution."
        )
        compressed = compress_think(text)
        assert "[think compressed:" in compressed
        assert "First I considered the approach." in compressed

    def test_llm_returns_summary(self):
        text = "A" * 5000 + " conclusion reached."
        client = _FakeClient(return_content="reached conclusion")
        compressed = compress_think(text, llm_client=client, model="test-model")
        assert "reached conclusion" in compressed
        assert "[think compressed:" in compressed
        assert client.chat.completions.calls
        assert client.chat.completions.calls[0]["model"] == "test-model"

    def test_llm_raises_falls_back_to_heuristic(self):
        text = "Sentence one about requirements. " + "B" * 5000 + " Sentence two end."
        client = _FakeClient(raise_exc=RuntimeError("boom"))
        compressed = compress_think(text, llm_client=client, model="test-model")
        assert "[think compressed:" in compressed
        # Heuristic first sentence preserved.
        assert compressed.startswith("Sentence one about requirements.")

    def test_llm_none_falls_back_to_heuristic(self):
        text = "Needs analysis. " + "C" * 5000 + " Decided."
        compressed = compress_think(text, llm_client=None, model=None)
        assert "[think compressed:" in compressed


class TestCompressSkeleton:
    def _round(self):
        user = {"role": "user", "content": "How do I list files?"}
        assistant = {
            "role": "assistant",
            "content": "Use the ls command.\nIt lists files in the directory.",
            "reasoning": "I need to think about directory listing options at length. "
            * 50,
        }
        tools = [
            {"role": "tool", "content": "file1\nfile2\nfile3"},
            {"role": "tool", "content": "more output"},
        ]
        return user, assistant, tools

    def test_keeps_intent_and_drops_reasoning_and_tool_noise(self):
        user, assistant, tools = self._round()
        skel = compress_skeleton_round(user, assistant, tools)
        assert "How do I list files?" in skel["content"]
        assert "ls command" in skel["content"]
        assert "2 tool results dropped" in skel["content"]
        assert "directory listing options" not in skel["content"]
        assert "file1" not in skel["content"]

    def test_llm_none_is_deterministic(self):
        user, assistant, tools = self._round()
        skel = compress_skeleton_round(user, assistant, tools, None, None)
        assert "How do I list files?" in skel["content"]
        assert "2 tool results dropped" in skel["content"]

    def test_llm_adds_key_facts(self):
        user, assistant, tools = self._round()
        client = _FakeClient(return_content="ls shows files in cwd")
        skel = compress_skeleton_round(
            user, assistant, tools, llm_client=client, model="test-model"
        )
        assert "ls shows files in cwd" in skel["content"]
        assert "2 tool results dropped" in skel["content"]

    def test_llm_raises_falls_back_to_deterministic(self):
        user, assistant, tools = self._round()
        client = _FakeClient(raise_exc=ValueError("nope"))
        skel = compress_skeleton_round(
            user, assistant, tools, llm_client=client, model="test-model"
        )
        assert "How do I list files?" in skel["content"]
        assert "ls command" in skel["content"]

    def test_missing_fields_never_raise(self):
        skel = compress_skeleton_round(None, None, None)
        assert "content" in skel
        assert "Conclusion" in skel["content"]


class TestSummarizeOldest:
    def _rounds(self):
        return [
            [
                {"role": "user", "content": "Install postgres?"},
                {"role": "assistant", "content": "Use apt install postgresql."},
            ],
            [
                {"role": "user", "content": "Start the service?"},
                {"role": "assistant", "content": "Run systemctl start postgresql."},
            ],
        ]

    def test_without_llm_concatenates_skeletons(self):
        rounds = self._rounds()
        summary = summarize_oldest(rounds, prev_summary="", llm_client=None, budget=500)
        assert "Install postgres?" in summary
        assert "Start the service?" in summary
        assert "apt install postgresql" in summary

    def test_merges_with_previous_summary(self):
        rounds = self._rounds()
        prev = "Earlier: fixed the config file."
        summary = summarize_oldest(rounds, prev, llm_client=None, budget=5000)
        assert "Earlier" in summary
        assert "Install postgres?" in summary

    def test_budget_is_respected(self):
        rounds = self._rounds()
        summary = summarize_oldest(rounds, prev_summary="", llm_client=None, budget=80)
        assert len(summary) <= 80

    def test_llm_produces_merged_summary(self):
        rounds = self._rounds()
        client = _FakeClient(return_content="Set up postgres with apt and started it.")
        summary = summarize_oldest(
            rounds, prev_summary="", llm_client=client, model="test-model", budget=500
        )
        assert "postgres" in summary
        assert len(summary) <= 500

    def test_llm_failure_falls_back_to_deterministic(self):
        rounds = self._rounds()
        client = _FakeClient(raise_exc=TimeoutError("slow"))
        summary = summarize_oldest(
            rounds, prev_summary="", llm_client=client, model="test-model", budget=500
        )
        assert "Install postgres?" in summary

    def test_empty_rounds_returns_previous_summary(self):
        summary = summarize_oldest(
            [], prev_summary="just this", llm_client=None, budget=500
        )
        assert "just this" in summary


class TestLLMSummarizeTimeout:
    """The per-request ``timeout`` must reach ``create()`` so a slow summarization
    endpoint can't block compaction for minutes (session default is a 300s read)."""

    def _rounds(self):
        return [
            [
                {"role": "user", "content": "Install postgres?"},
                {"role": "assistant", "content": "Use apt install postgresql."},
            ],
        ]

    def test_default_timeout_passed_into_create(self):
        client = _FakeClient(return_content="Set up postgres.")
        summarize_oldest(
            self._rounds(), prev_summary="", llm_client=client, model="test-model", budget=500
        )
        assert client.chat.completions.calls[0]["timeout"] == 30

    def test_custom_timeout_passed_into_create(self):
        client = _FakeClient(return_content="ok")
        _llm_summarize(client, "test-model", "system", "user text", timeout=7)
        assert client.chat.completions.calls[0]["timeout"] == 7
