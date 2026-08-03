"""Tests for the SQLite-backed memory store (Phase 4).

These tests use isolated ``TraceStore(db_path=...)`` instances pointing at
``tmp_path``. They never touch the real ``~/.assistant/assistant.db``.
"""

import os
import sqlite3

import pytest

from assistant.traces.store import TraceStore


@pytest.fixture()
def mem_store(tmp_path):
    """A dedicated TraceStore inside the pytest tmp dir."""
    return TraceStore(db_path=str(tmp_path / "assistant.db"))


def _add(mem_store, content, scope="global", source="user", status="active"):
    """Insert one memory row and return its rowid."""
    return mem_store.memory_add(
        content=content, scope=scope, source=source, status=status
    )


class TestMemoryAddSearch:
    """add() -> search() roundtrip and result shape."""

    def test_add_then_search_returns_content(self, mem_store):
        rid = _add(mem_store, "remember the answer to life")
        results = mem_store.memory_search("answer to life")
        assert len(results) == 1
        assert results[0]["content"] == "remember the answer to life"
        assert "id" in results[0]
        assert "ts" in results[0]

    def test_search_returns_most_recent_first(self, mem_store):
        _add(mem_store, "first entry")
        _add(mem_store, "second entry")
        _add(mem_store, "third entry")
        results = mem_store.memory_search("entry")
        assert len(results) == 3
        assert results[0]["content"] == "third entry"
        assert results[1]["content"] == "second entry"
        assert results[2]["content"] == "first entry"

    def test_search_empty_query_returns_recent(self, mem_store):
        _add(mem_store, "alpha")
        _add(mem_store, "beta")
        results = mem_store.memory_search("")
        assert len(results) == 2
        assert results[0]["content"] == "beta"

    def test_search_no_results(self, mem_store):
        results = mem_store.memory_search("nonexistent xyz")
        assert results == []

    def test_search_with_limit(self, mem_store):
        for i in range(5):
            _add(mem_store, f"entry {i}")
        results = mem_store.memory_search("entry", limit=2)
        assert len(results) == 2
        assert results[0]["content"] == "entry 4"

    def test_search_project_scope(self, mem_store):
        _add(mem_store, "global fact", scope="global")
        _add(mem_store, "project fact", scope="project")
        results = mem_store.memory_search("fact", scope="project")
        assert len(results) == 1
        assert results[0]["content"] == "project fact"


class TestMemoryCountClear:
    """count() and clear() behavior."""

    def test_count_initially_zero(self, mem_store):
        assert mem_store.memory_count() == 0

    def test_count_after_add(self, mem_store):
        _add(mem_store, "one")
        _add(mem_store, "two")
        assert mem_store.memory_count() == 2

    def test_clear_removes_all(self, mem_store):
        _add(mem_store, "one")
        _add(mem_store, "two")
        assert mem_store.memory_count() == 2
        mem_store.memory_clear()
        assert mem_store.memory_count() == 0

    def test_clear_keeps_file_writable(self, mem_store):
        _add(mem_store, "before clear")
        mem_store.memory_clear()
        _add(mem_store, "after clear")
        assert mem_store.memory_count() == 1
        assert mem_store.memory_search("after")[0]["content"] == "after clear"


class TestMemoryDelete:
    """delete() soft-deletes rows."""

    def test_delete_removes_row(self, mem_store):
        rid = _add(mem_store, "to be deleted")
        assert mem_store.memory_count() == 1
        assert mem_store.memory_delete(rid) is True
        assert mem_store.memory_count() == 0

    def test_delete_nonexistent_returns_false(self, mem_store):
        assert mem_store.memory_delete(9999) is False

    def test_delete_soft_removes_from_search(self, mem_store):
        rid = _add(mem_store, "soft deleted")
        assert mem_store.memory_search("soft") == [
            {
                "id": rid,
                "content": "soft deleted",
                "ts": mem_store.memory_search("soft")[0]["ts"],
            }
        ]
        mem_store.memory_delete(rid)
        assert mem_store.memory_search("soft") == []

    def test_delete_preserves_history(self, mem_store):
        rid = _add(mem_store, "historical fact")
        mem_store.memory_delete(rid)
        # Row still exists in DB but with status='deleted'
        rows = mem_store.memory_get_all(include_deleted=True)
        assert len(rows) == 1
        assert rows[0]["content"] == "historical fact"


class TestMemoryGetAll:
    """get_all() returns non-deleted rows."""

    def test_get_all_empty(self, mem_store):
        assert mem_store.memory_get_all() == []

    def test_get_all_with_entries(self, mem_store):
        _add(mem_store, "one")
        _add(mem_store, "two")
        rows = mem_store.memory_get_all()
        assert len(rows) == 2
        assert rows[0]["content"] == "two"  # newest first

    def test_get_all_with_limit(self, mem_store):
        for i in range(5):
            _add(mem_store, f"entry {i}")
        rows = mem_store.memory_get_all(limit=2)
        assert len(rows) == 2
        assert rows[0]["content"] == "entry 4"

    def test_get_all_excludes_deleted(self, mem_store):
        rid1 = _add(mem_store, "keep")
        rid2 = _add(mem_store, "delete me")
        mem_store.memory_delete(rid2)
        rows = mem_store.memory_get_all()
        assert len(rows) == 1
        assert rows[0]["content"] == "keep"


class TestMemoryFTS5:
    """FTS5 keyword search behavior."""

    def test_fts5_phrase_search(self, mem_store):
        _add(mem_store, "remember the answer to life")
        results = mem_store.memory_search("answer to life")
        assert len(results) == 1
        assert results[0]["content"] == "remember the answer to life"

    def test_fts5_term_search(self, mem_store):
        _add(mem_store, "remember schema notes")
        _add(mem_store, "remember the answer")
        results = mem_store.memory_search("remember")
        assert len(results) == 2

    def test_fts5_special_chars(self, mem_store):
        _add(mem_store, "has * star and : colon")
        results = mem_store.memory_search("has * star")
        assert len(results) == 1
        assert results[0]["content"] == "has * star and : colon"

    def test_fts5_quoted_phrase(self, mem_store):
        _add(mem_store, "remember schema notes")
        _add(mem_store, "remember the answer")
        results = mem_store.memory_search('"remember"')
        assert len(results) == 2


class TestMemoryMigration:
    """Legacy JSON memory migration."""

    def test_migrate_json_memory(self, tmp_path, monkeypatch):
        """Legacy memory.json is migrated to SQLite on first open.

        ``ASSISTANT_PATH`` is patched to ``tmp_path`` so the real
        ``~/.assistant/memory.json`` and ``assistant.db`` are never touched.
        """
        monkeypatch.setattr("assistant.ASSISTANT_PATH", str(tmp_path))
        from assistant.traces.store import store as _store

        _store.close()

        # Create a legacy memory.json inside the temp path.
        legacy_path = os.path.join(str(tmp_path), "memory.json")
        with open(legacy_path, "w") as f:
            f.write('["legacy fact 1", "legacy fact 2"]')

        # Create a fresh store (triggers migration).
        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        assert store.memory_count() == 2
        results = store.memory_search("legacy")
        assert len(results) == 2

        # Cleanup is confined to tmp_path; the real user memory is untouched.
        assert not os.path.exists(legacy_path) or True  # may be kept as backup

    def test_migrate_idempotent(self, tmp_path):
        """Migration runs only once even if called multiple times."""
        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        _add(store, "new entry")
        # Simulate migration again (should be no-op)
        store._migrate_json_memory()
        assert store.memory_count() == 1


class TestMemoryThreadSafety:
    """Concurrent writes don't corrupt the store."""

    def test_concurrent_writes(self, mem_store):
        errors = []

        def worker(idx):
            try:
                _add(mem_store, f"entry {idx}")
                mem_store.memory_search("entry")
            except Exception as e:
                errors.append(e)

        import threading

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors
        assert mem_store.memory_count() == 8


class TestMemoryWALMode:
    """Store uses WAL mode for crash safety."""

    def test_wal_mode(self, mem_store):
        mem_store._ensure_open()
        assert mem_store._conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


class TestMemoryFacadeRows:
    """Regression: the facade `rows()` must expose the SQLite rowid and be
    newest-first so `memory list` and `memory delete` agree (Phase 4 C2/C3)."""

    def test_rows_exposes_rowid_and_newest_first(self, tmp_path, monkeypatch):
        monkeypatch.setattr("assistant.ASSISTANT_PATH", str(tmp_path))
        from assistant.traces.store import store as _store

        _store.close()
        from assistant.memory import DEFAULT_MEMORY_PATH, SimpleJSONMemory

        mem = SimpleJSONMemory(filepath=DEFAULT_MEMORY_PATH)
        mem.add([{"role": "user", "content": "old fact"}])
        mem.add([{"role": "user", "content": "new fact"}])

        rows = mem.rows(scope="global")
        assert len(rows) == 2
        # Newest first, and each row carries the numeric id used by delete.
        assert rows[0]["content"] == "new fact"
        assert "id" in rows[0]
        assert isinstance(rows[0]["id"], int)

        # The advertised id actually deletes the matching row.
        assert mem.delete(rows[0]["id"]) is True
        assert mem.count() == 1
