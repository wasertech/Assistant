"""Tests for the per-directory .Assistant.toml project file helpers."""

import tomllib

import pytest

from assistant import projectfile


def _write_toml(tmp_path, content: str):
    path = projectfile.project_file_path(str(tmp_path))
    path.write_text(content)
    return path


class TestReadWrite:
    def test_read_missing_returns_empty_without_creating(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        assert projectfile.read() == {}
        assert not projectfile.exists()
        assert not projectfile.project_file_path().exists()

    def test_write_then_read_roundtrip(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        data = {
            "notes": {"chantier": "traces/memoire"},
            "decisions": {"models": "wizard"},
            "memories": ["one", "two"],
        }
        projectfile.write(None, data)
        assert projectfile.exists()
        assert projectfile.read() == data

    def test_read_invalid_toml_returns_empty(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        _write_toml(tmp_path, "{ not valid toml !!!")
        assert projectfile.read() == {}

    def test_read_wrong_type_returns_empty(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        _write_toml(tmp_path, "[]")
        assert projectfile.read() == {}

    def test_write_creates_parent_dirs(self, tmp_path):
        nested = tmp_path / "a" / "b"
        projectfile.write(str(nested), {"x": 1})
        assert projectfile.project_file_path(str(nested)).exists()
        assert projectfile.read(str(nested)) == {"x": 1}

    def test_project_file_path_with_explicit_cwd(self, tmp_path):
        assert (
            projectfile.project_file_path(str(tmp_path)) == tmp_path / ".Assistant.toml"
        )


class TestMemories:
    def test_project_memories_missing_key(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        _write_toml(tmp_path, "[notes]\nchantier = 'x'\n")
        assert projectfile.project_memories() == []

    def test_project_memories_wrong_type(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        _write_toml(tmp_path, "memories = 'not a list'\n")
        assert projectfile.project_memories() == []

    def test_project_memories_filters_non_strings(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        _write_toml(tmp_path, "memories = ['ok', 42]\n")
        assert projectfile.project_memories() == ["ok"]

    def test_set_project_memories_preserves_other_sections(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        _write_toml(tmp_path, "memories = ['old']\n[notes]\nchantier = 'x'\n")
        projectfile.set_project_memories(None, ["new1", "new2"])

        data = projectfile.read()
        assert data["memories"] == ["new1", "new2"]
        assert data["notes"] == {"chantier": "x"}

    def test_set_project_memories_creates_file(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        assert not projectfile.exists()
        projectfile.set_project_memories(None, ["first"])
        assert projectfile.exists()
        assert projectfile.project_memories() == ["first"]

    def test_memories_is_string_array_not_array_of_tables(self, tmp_path, monkeypatch):
        """Bug 2 regression: `memories` is a list of strings, never
        [[memories]] (array of tables). The TOML round-trip must keep
        string elements, so project_memories() never returns {} silently."""
        monkeypatch.chdir(tmp_path)
        projectfile.set_project_memories(None, ["alpha", "beta"])

        raw = projectfile.project_file_path().read_text()
        assert "memories" in raw
        data = tomllib.loads(raw)
        assert data["memories"] == ["alpha", "beta"]
        assert all(isinstance(m, str) for m in data["memories"])
        # And the schema doc the model sees matches: no [[memories]] table.
        assert "[[memories]]" not in raw
        assert projectfile.project_memories() == ["alpha", "beta"]


class TestAtomicWrite:
    """Phase 4: write() must be atomic (temp + os.replace)."""

    def test_successful_write_replaces_file(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        projectfile.write(None, {"memories": ["alpha"]})
        assert projectfile.read() == {"memories": ["alpha"]}
        # No leftover temp file.
        assert not (tmp_path / ".Assistant.toml.tmp").exists()

    def test_crash_before_replace_keeps_original(self, tmp_path, monkeypatch):
        """A crash before os.replace leaves the old file intact."""
        monkeypatch.chdir(tmp_path)
        projectfile.write(None, {"memories": ["original"]})

        import os as _os

        real_replace = _os.replace

        def boom(src, dst):
            raise OSError("simulated crash before replace")

        monkeypatch.setattr(_os, "replace", boom)
        with pytest.raises(OSError):
            projectfile.write(None, {"memories": ["new"]})
        # Original content is preserved.
        assert projectfile.read() == {"memories": ["original"]}
        # A temp file may be left behind, but the main file is untouched.
        monkeypatch.setattr(_os, "replace", real_replace)

    def test_replace_completes_after_full_write(self, tmp_path, monkeypatch):
        """After a full atomic write the new content is visible."""
        monkeypatch.chdir(tmp_path)
        projectfile.write(None, {"memories": ["a"], "notes": {"x": "y"}})
        projectfile.write(None, {"memories": ["a", "b"], "notes": {"x": "z"}})
        data = projectfile.read()
        assert data["memories"] == ["a", "b"]
        assert data["notes"] == {"x": "z"}
