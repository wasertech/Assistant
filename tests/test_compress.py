"""Tests for assistant.compress (rtk-like tool output compression).

Covers the soft context bound: outputs under the limit are untouched, JSON
gets a structural summary, tail-heavy commands favor the tail, and the
generic fallback marks how many chars were dropped.
"""

from assistant.compress import compress_tool_output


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
