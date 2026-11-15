"""Tests for the structured search-result objects (``__conversation__`` /
``__memory__``) injected into the session.

The objects are plain Python: construct them from a result dict and assert on
the parsed attributes, the ``__str__`` summary (never row dumps), and the
best-effort ``_inject`` writing into ``XSH.ctx`` when a xonsh session exists.
"""

from unittest.mock import patch

from assistant.search_objects import (
    ConversationSearchResult,
    MemorySearchResult,
    SearchResult,
    _inject,
)


def _fake_ctx():
    """A plain dict standing in for ``XSH.ctx`` during injection tests."""
    return {}


class TestSearchResultBase:
    def test_parses_query_rows_and_offset(self):
        obj = SearchResult({"query": "q", "results": [1, 2, 3], "offset": 5})
        assert obj.query == "q"
        assert obj.rows == [1, 2, 3]
        assert obj.total == 3
        assert obj.offset == 5

    def test_len_is_total(self):
        obj = SearchResult({"query": "q", "results": [1, 2]})
        assert len(obj) == 2

    def test_empty_results_are_defaulted(self):
        obj = SearchResult({"query": "q"})
        assert obj.rows == []
        assert obj.total == 0
        assert obj.offset == 0

    def test_repr_names_type_and_count(self):
        obj = SearchResult({"query": "q", "results": [1]})
        assert "SearchResult" in repr(obj)
        assert "1" in repr(obj)

    def test_str_is_summary_not_row_dump(self):
        obj = SearchResult({"query": "q", "results": ["secret"]})
        assert "secret" not in str(obj)
        assert "offset" in str(obj)


class TestConversationSearchResult:
    def test_conversation_fetches_steps(self, monkeypatch):
        from assistant.traces.schema import Step

        class FakeStore:
            def list_steps(self, conv_id):
                return [
                    Step(
                        conversation_id=conv_id,
                        step=1,
                        created_at="2026-01-01T00:00:00",
                        model="m",
                        execution="nlp",
                        status="ok",
                        user_msg={"role": "user", "content": "hi"},
                        assistant={"content": "hello"},
                        tool_results=None,
                        tokens=0,
                        edits=None,
                        messages=None,
                        tools=None,
                        response_meta=None,
                    )
                ]

        monkeypatch.setattr(
            "assistant.traces.store.get_store", lambda: FakeStore()
        )
        obj = ConversationSearchResult(
            {
                "query": "q",
                "results": [
                    {
                        "conversation_id": "conv_1",
                        "created_at": "2026-01-01",
                        "step": 1,
                        "subject": None,
                        "user": "hi",
                        "assistant": "hello",
                    }
                ],
                "offset": 0,
            }
        )
        steps = obj.conversation("conv_1")
        assert len(steps) == 1
        assert steps[0]["step"] == 1
        assert steps[0]["assistant"]["content"] == "hello"


class TestMemorySearchResult:
    def test_read_global_fetches_row(self, monkeypatch):
        class FakeStore:
            def memory_get_by_id(self, memory_id, scope="global"):
                return {"id": memory_id, "content": "full text", "ts": "t"}

        monkeypatch.setattr(
            "assistant.traces.store.get_store", lambda: FakeStore()
        )
        obj = MemorySearchResult(
            {"query": "q", "results": [], "offset": 0, "scope": "global"}
        )
        row = obj.read(7)
        assert row["content"] == "full text"

    def test_read_project_scope_returns_none(self):
        obj = MemorySearchResult(
            {"query": "q", "results": [], "offset": 0, "scope": "project"}
        )
        assert obj.read(7) is None

    def test_scope_attribute(self):
        obj = MemorySearchResult({"query": "q", "scope": "project"})
        assert obj.scope == "project"


class TestInjection:
    def test_inject_writes_into_xsh_ctx(self):
        ctx = _fake_ctx()
        obj = SearchResult({"query": "q", "results": [1]})
        with patch("xonsh.built_ins.XSH.ctx", ctx):
            _inject("__memory__", obj)
        assert ctx["__memory__"] is obj

    def test_inject_is_best_effort_without_xonsh(self):
        # No xonsh session (headless) must not raise.
        _inject("__conversation__", SearchResult({"query": "q"}))
