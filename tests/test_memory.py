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
        # The result shape uses the 'content' key — never 'memory'.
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
