"""Tests for the SimpleJSONMemory persistent memory backend.

These tests always build isolated ``SimpleJSONMemory(filepath=...)`` instances
pointing into ``tmp_path``. They never touch the ``assistant.memory.memory``
singleton, which points at the real ``~/.assistant/memory.json``.
"""

import json

import pytest

from assistant.memory import SimpleJSONMemory


@pytest.fixture()
def memory_file(tmp_path):
    """A dedicated memory file inside the pytest tmp dir."""
    return str(tmp_path / "memory.json")


def _add_exchange(mem, text, user_id="anonymous"):
    """Store a single user/assistant exchange via the public add() API."""
    mem.add(
        [
            {"role": "user", "content": f"user question: {text}"},
            {"role": "assistant", "content": f"assistant answer: {text}"},
        ],
        user_id=user_id,
    )


class TestMemoryRoundtrip:
    """add() -> search() roundtrip and result shape."""

    def test_add_then_search_returns_content_key(self, memory_file):
        mem = SimpleJSONMemory(filepath=memory_file)
        _add_exchange(mem, "remember the answer to life")

        results = mem.search(query="life")
        assert "results" in results
        assert len(results["results"]) == 1
        entry = results["results"][0]
        # The result shape uses the 'content' key - never 'memory'.
        assert "content" in entry
        assert "memory" not in entry
        assert "user question: remember the answer to life" in entry["content"]
        assert "assistant answer: remember the answer to life" in entry["content"]

    def test_search_returns_most_recent_first_within_limit(self, memory_file):
        mem = SimpleJSONMemory(filepath=memory_file)
        for i in range(5):
            _add_exchange(mem, f"fact number {i}")

        results = mem.search(query="fact", limit=3)
        contents = [r["content"] for r in results["results"]]
        # The last 3 stored exchanges are returned, newest last.
        assert len(contents) == 3
        assert "fact number 4" in contents[-1]
        assert "fact number 2" in contents[0]
        # Older entries are dropped by the limit.
        assert "fact number 0" not in contents
        assert "fact number 1" not in contents

    def test_search_limit_larger_than_store_returns_all(self, memory_file):
        mem = SimpleJSONMemory(filepath=memory_file)
        _add_exchange(mem, "only one")

        results = mem.search(query="one", limit=50)
        assert len(results["results"]) == 1

    def test_search_empty_store_returns_empty_results(self, memory_file):
        mem = SimpleJSONMemory(filepath=memory_file)
        assert mem.search(query="anything") == {"results": []}


class TestMemoryPersistence:
    """Persistence between two instances sharing the same file."""

    def test_second_instance_sees_first_instance_data(self, memory_file):
        mem1 = SimpleJSONMemory(filepath=memory_file)
        _add_exchange(mem1, "persisted across instances")
        _add_exchange(mem1, "second persisted fact")

        mem2 = SimpleJSONMemory(filepath=memory_file)
        assert mem2.count() == 2
        results = mem2.search(query="persisted")
        contents = [r["content"] for r in results["results"]]
        assert len(contents) == 2
        assert "second persisted fact" in contents[-1]


class TestMemoryCap:
    """The store is capped at 100 entries."""

    def test_cap_at_100_entries(self, memory_file):
        mem = SimpleJSONMemory(filepath=memory_file)
        for i in range(105):
            _add_exchange(mem, f"overflow fact {i}")

        assert mem.count() == 100
        results = mem.search(query="overflow", limit=100)
        contents = [r["content"] for r in results["results"]]
        # The oldest entries are dropped, the newest 100 are kept.
        assert "overflow fact 0" not in contents
        assert "overflow fact 4" not in contents
        assert "overflow fact 104" in contents[-1]

    def test_cap_boundary_keeps_exactly_100(self, memory_file):
        mem = SimpleJSONMemory(filepath=memory_file)
        for i in range(100):
            _add_exchange(mem, f"fact {i}")
        assert mem.count() == 100
        for i in range(5):
            _add_exchange(mem, f"extra fact {i}")
        assert mem.count() == 100


class TestMemoryCountClear:
    """count() and clear() behaviors."""

    def test_count_and_clear(self, memory_file):
        mem = SimpleJSONMemory(filepath=memory_file)
        assert mem.count() == 0

        _add_exchange(mem, "to be cleared")
        _add_exchange(mem, "also to be cleared")
        assert mem.count() == 2

        mem.clear()
        assert mem.count() == 0
        assert mem.search(query="cleared") == {"results": []}

    def test_clear_keeps_file_writable(self, memory_file):
        mem = SimpleJSONMemory(filepath=memory_file)
        _add_exchange(mem, "before clear")
        mem.clear()
        _add_exchange(mem, "after clear")
        assert mem.count() == 1
        assert "after clear" in mem.search(query="after")["results"][0]["content"]


class TestMemoryCorruption:
    """A corrupted store must degrade gracefully, never raise."""

    def test_corrupted_file_search_returns_empty_results(self, memory_file):
        mem = SimpleJSONMemory(filepath=memory_file)
        with open(memory_file, "w") as f:
            f.write("{ not valid json !!!")

        assert mem.search(query="anything") == {"results": []}

    def test_corrupted_file_count_and_get_all_are_safe(self, memory_file):
        mem = SimpleJSONMemory(filepath=memory_file)
        with open(memory_file, "w") as f:
            f.write("{ not valid json !!!")

        assert mem.count() == 0
        assert mem.get_all() == []

    def test_non_list_json_degrades_gracefully(self, memory_file):
        mem = SimpleJSONMemory(filepath=memory_file)
        with open(memory_file, "w") as f:
            json.dump({"a": "dict, not a list"}, f)

        # search() returns no results, add() does not crash and keeps data valid.
        assert mem.search(query="anything") == {"results": []}
        _add_exchange(mem, "still works")
        assert mem.count() == 1


class TestProjectScope:
    """scope='project' reads/writes the .Assistant.toml of the current cwd."""

    @pytest.fixture()
    def proj_memory(self, tmp_path, monkeypatch):
        """A project-scope memory: global file isolated in tmp, cwd = tmp."""
        monkeypatch.chdir(tmp_path)
        return SimpleJSONMemory(filepath=str(tmp_path / "global.json"))

    def test_add_then_search_roundtrip(self, proj_memory):
        proj_memory.add(
            [
                {"role": "user", "content": "project question"},
                {"role": "assistant", "content": "project answer"},
            ],
            scope="project",
        )
        results = proj_memory.search(query="question", scope="project")
        assert len(results["results"]) == 1
        assert "project question" in results["results"][0]["content"]
        assert "project answer" in results["results"][0]["content"]

    def test_search_substring_case_insensitive(self, proj_memory):
        proj_memory.add(
            [{"role": "assistant", "content": "Remember the SQLite schema"}],
            scope="project",
        )
        assert len(proj_memory.search(query="sqlite", scope="project")["results"]) == 1
        assert len(proj_memory.search(query="SCHEMA", scope="project")["results"]) == 1
        assert proj_memory.search(query="nope", scope="project") == {"results": []}

    def test_read_never_creates_the_file(self, tmp_path, proj_memory):
        assert not (tmp_path / ".Assistant.toml").exists()
        assert proj_memory.search(query="x", scope="project") == {"results": []}
        assert proj_memory.get_all(scope="project") == []
        assert proj_memory.count(scope="project") == 0
        assert not (tmp_path / ".Assistant.toml").exists()

    def test_add_creates_file_with_memories(self, tmp_path, proj_memory):
        proj_memory.add([{"role": "assistant", "content": "fact"}], scope="project")
        assert (tmp_path / ".Assistant.toml").exists()
        from assistant.projectfile import project_memories

        # Single message: stored verbatim, no role prefix (both the shell
        # `memory add` and the memory_add tool store the exact same text).
        assert project_memories() == ["fact"]

    def test_single_message_stored_verbatim_both_paths(self, proj_memory):
        """Bug 1 invariant: shell `memory add X` and tool memory_add(X)
        produce the same stored text (no role prefix on a single message)."""
        proj_memory.add([{"role": "user", "content": "remember this"}], scope="project")
        proj_memory.add(
            [{"role": "assistant", "content": "remember this"}], scope="project"
        )
        assert proj_memory.get_all(scope="project") == [
            "remember this",
            "remember this",
        ]

    def test_multi_message_exchange_keeps_role_prefix(self, proj_memory):
        """A real user/assistant exchange keeps the role prefix."""
        proj_memory.add(
            [
                {"role": "user", "content": "question"},
                {"role": "assistant", "content": "answer"},
            ],
            scope="project",
        )
        assert proj_memory.get_all(scope="project") == [
            "user: question\nassistant: answer"
        ]

    def test_cohabitation_with_other_sections(self, tmp_path, proj_memory):
        import tomllib

        (tmp_path / ".Assistant.toml").write_text(
            "memories = ['before']\n[notes]\nchantier = 'traces'\n",
            encoding="utf-8",
        )
        proj_memory.add([{"role": "assistant", "content": "after"}], scope="project")

        data = tomllib.loads((tmp_path / ".Assistant.toml").read_text())
        assert data["notes"] == {"chantier": "traces"}
        assert data["memories"] == ["before", "after"]

    def test_get_all_count_clear(self, proj_memory):
        proj_memory.add([{"role": "assistant", "content": "a"}], scope="project")
        proj_memory.add([{"role": "assistant", "content": "b"}], scope="project")
        assert proj_memory.count(scope="project") == 2
        assert proj_memory.get_all(scope="project") == ["a", "b"]

        proj_memory.clear(scope="project")
        assert proj_memory.count(scope="project") == 0
        assert proj_memory.search(query="a", scope="project") == {"results": []}

    def test_delete_newest_by_rowid_zero(self, proj_memory):
        """rowid 0 is the newest entry (rows() returns the reversed list)."""
        proj_memory.add([{"role": "assistant", "content": "a"}], scope="project")
        proj_memory.add([{"role": "assistant", "content": "b"}], scope="project")
        assert proj_memory.delete(0, scope="project") is True
        assert proj_memory.get_all(scope="project") == ["a"]

    def test_delete_oldest_by_rowid(self, proj_memory):
        proj_memory.add([{"role": "assistant", "content": "a"}], scope="project")
        proj_memory.add([{"role": "assistant", "content": "b"}], scope="project")
        # rows(scope="project"): id 0 -> "b", id 1 -> "a".
        assert proj_memory.delete(1, scope="project") is True
        assert proj_memory.get_all(scope="project") == ["b"]

    def test_delete_out_of_range_returns_false(self, proj_memory):
        proj_memory.add([{"role": "assistant", "content": "a"}], scope="project")
        assert proj_memory.delete(5, scope="project") is False
        assert proj_memory.delete(-1, scope="project") is False
        assert proj_memory.get_all(scope="project") == ["a"]

    def test_add_raises_when_tomli_w_missing(self, tmp_path, proj_memory, monkeypatch):
        """Bug 13 regression: a project memory add that cannot write must
        surface the error (e.g. missing tomli_w), never swallow it silently."""
        import builtins

        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name == "tomli_w":
                raise ImportError("No module named 'tomli_w'")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", fake_import)
        with pytest.raises(ImportError):
            proj_memory.add([{"role": "assistant", "content": "fact"}], scope="project")

    def test_global_scope_untouched_by_project_ops(self, tmp_path, proj_memory):
        _add_exchange(proj_memory, "global fact")
        assert proj_memory.count() == 1

        proj_memory.add(
            [{"role": "assistant", "content": "project fact"}], scope="project"
        )
        proj_memory.clear(scope="project")

        assert proj_memory.count() == 1
        assert (
            "global fact"
            in proj_memory.search(query="global", limit=5)["results"][0]["content"]
        )


class TestSQLiteDatabase:
    """Phase 4: the singleton uses the SQLite backend for global scope.

    ``SimpleJSONMemory(filepath=DEFAULT_MEMORY_PATH)`` resolves to the shared
    ``TraceStore``. ``ASSISTANT_PATH`` is patched to ``tmp_path`` so the real
    ``~/.assistant/assistant.db`` is never touched; the singleton store is
    closed before each test so the fresh path takes effect.
    """

    @pytest.fixture()
    def db_memory(self, monkeypatch, tmp_path):
        from assistant import ASSISTANT_PATH

        monkeypatch.setattr("assistant.ASSISTANT_PATH", str(tmp_path))
        from assistant.traces.store import store as _store

        _store.close()
        from assistant.memory import DEFAULT_MEMORY_PATH, SimpleJSONMemory

        return SimpleJSONMemory(filepath=DEFAULT_MEMORY_PATH)

    def test_uses_sqlite_backend(self, db_memory):
        assert db_memory._use_sqlite is True

    def test_add_count_roundtrip(self, db_memory):
        _add_exchange(db_memory, "sqlite fact")
        assert db_memory.count() == 1
        results = db_memory.search(query="sqlite")
        assert len(results["results"]) == 1
        assert "sqlite fact" in results["results"][0]["content"]

    def test_get_all_returns_contents(self, db_memory):
        _add_exchange(db_memory, "entry one")
        _add_exchange(db_memory, "entry two")
        all_mem = db_memory.get_all()
        assert len(all_mem) == 2
        assert "entry two" in all_mem[0]

    def test_delete_removes_entry(self, db_memory):
        _add_exchange(db_memory, "doomed fact")
        assert db_memory.count() == 1
        store = db_memory.search(query="doomed")
        rid = None
        # The facade search returns only content; find the row via the store.
        from assistant.traces.store import get_store

        rows = get_store().memory_search("doomed")
        assert len(rows) == 1
        rid = rows[0]["id"]
        assert db_memory.delete(rid) is True
        assert db_memory.count() == 0

    def test_delete_missing_returns_false(self, db_memory):
        assert db_memory.delete(99999) is False

    def test_clear_empties(self, db_memory):
        _add_exchange(db_memory, "to clear")
        db_memory.clear()
        assert db_memory.count() == 0

    def test_migration_imports_legacy_json(self, tmp_path, monkeypatch):
        """Legacy memory.json at ASSISTANT_PATH is imported on first open."""
        from assistant import ASSISTANT_PATH

        monkeypatch.setattr("assistant.ASSISTANT_PATH", str(tmp_path))
        from assistant.traces.store import store as _store

        _store.close()

        legacy = tmp_path / "memory.json"
        legacy.write_text('["legacy one", "legacy two"]')

        from assistant.memory import DEFAULT_MEMORY_PATH, SimpleJSONMemory

        mem = SimpleJSONMemory(filepath=DEFAULT_MEMORY_PATH)
        assert mem.count() == 2
        assert any("legacy one" in m for m in mem.get_all())

    def test_degraded_search_falls_back_to_json(self, tmp_path, monkeypatch):
        """If the SQLite store raises, search reads the legacy JSON backup."""
        from assistant import ASSISTANT_PATH

        monkeypatch.setattr("assistant.ASSISTANT_PATH", str(tmp_path))
        from assistant.traces.store import store as _store

        _store.close()

        legacy = tmp_path / "memory.json"
        legacy.write_text('["backup fact"]')

        from assistant.memory import DEFAULT_MEMORY_PATH, SimpleJSONMemory
        from assistant.traces.store import TraceStore

        monkeypatch.setattr(
            TraceStore,
            "memory_search",
            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db down")),
        )
        mem = SimpleJSONMemory(filepath=DEFAULT_MEMORY_PATH)
        results = mem.search(query="backup")
        assert "backup fact" in results["results"][0]["content"]


class TestNewPromptStripping:
    """§5 "New Prompt" events must not leak their wrapper into memory.

    ``_extract_exchange`` strips the protocol wrapper so the raw user input is
    stored in SQLite/TOML, and skips kernel directives (role "user" carrying
    the "Assistant: System:" prefix) which are metadata, not conversation.
    """

    def test_extract_single_new_prompt_strips_wrapper(self):
        from assistant.natural_language.kernel.directives import (
            is_new_prompt_event,
        )

        wrapped = "User: Event: New Prompt:\n```txt\nlist files\n```"
        assert is_new_prompt_event(wrapped)
        one = SimpleJSONMemory._extract_exchange(
            [{"role": "user", "content": wrapped}]
        )
        assert one == "list files\n"

    def test_extract_multi_skips_directive_and_strips_wrapper(self):
        from assistant.natural_language.kernel.directives import DIRECTIVE_PREFIX

        wrapped = "User: Event: New Prompt:\n```txt\nlist files\n```"
        msgs = [
            {"role": "user", "content": f"{DIRECTIVE_PREFIX}compact now"},
            {"role": "assistant", "content": "ok compacting"},
            {"role": "user", "content": wrapped},
        ]
        exch = SimpleJSONMemory._extract_exchange(msgs)
        assert f"{DIRECTIVE_PREFIX}compact now" not in exch
        assert "ok compacting" in exch
        assert "list files" in exch

    def test_extract_multi_keeps_plain_user_input(self):
        msgs = [
            {"role": "user", "content": "what is git?"},
            {"role": "assistant", "content": "a version control system"},
        ]
        exch = SimpleJSONMemory._extract_exchange(msgs)
        assert "what is git?" in exch
        assert "a version control system" in exch
