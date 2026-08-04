"""Tests for the lazy environment index (PATH scan + xonsh ctx/aliases)."""

import os

import pytest

from assistant import envindex as envindex_mod
from assistant.envindex import _COMMAND_DESCRIPTIONS, EnvIndex


def _make_bin(tmp_path, names):
    """Create an executable per name; one non-executable file."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in names:
        path = bin_dir / name
        path.write_text("#!/bin/sh\necho ok\n")
        path.chmod(0o755)
    (bin_dir / "not_executable.txt").write_text("plain text\n")
    return bin_dir


def _xsh_fake():
    """A fake XSH builtins object with ctx functions/scalars and aliases."""
    import types

    def my_helper():
        """Keep the cache warm."""
        return 42

    def other_fn():
        pass

    # envindex only surfaces functions whose __module__ marks them as defined
    # in the interactive context.
    my_helper.__module__ = "__main__"
    other_fn.__module__ = "<run_path>"

    fake = types.SimpleNamespace()
    fake.ctx = {
        "my_helper": my_helper,
        "other_fn": other_fn,
        "count_var": 3,
        "name_var": "hello",
        "_private": lambda: None,
        "UPPER": 1,
        "PWD": "/x",
        "XONSH_FOO": 1,
    }
    fake.aliases = {"memory": lambda: None, "traces": lambda: None, "_hidden": 1}
    return fake


@pytest.fixture()
def fake_xsh(monkeypatch):
    fake = _xsh_fake()
    monkeypatch.setattr(envindex_mod, "_get_xsh", staticmethod(lambda: fake))
    return fake


class TestPathScan:
    def test_finds_executables_only(self, tmp_path, monkeypatch):
        bin_dir = _make_bin(tmp_path, ["git", "rg"])
        monkeypatch.setenv("PATH", str(bin_dir))

        idx = EnvIndex()
        names = {e["name"] for e in idx.all_entries() if e["category"] == "bin"}

        assert "git" in names
        assert "rg" in names
        assert "not_executable.txt" not in names

    def test_curated_descriptions_and_help_hint(self, tmp_path, monkeypatch):
        bin_dir = _make_bin(tmp_path, ["git", "weirdcmd"])
        monkeypatch.setenv("PATH", str(bin_dir))

        idx = EnvIndex()
        entries = {e["name"]: e for e in idx.all_entries()}

        assert entries["git"]["description"] == _COMMAND_DESCRIPTIONS["git"]
        assert entries["git"]["help"] is False
        assert entries["weirdcmd"]["description"] == ""
        assert entries["weirdcmd"]["help"] is True

    def test_scan_degrades_on_missing_path_dir(self, tmp_path, monkeypatch):
        bin_dir = _make_bin(tmp_path, ["ls"])
        monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + "/nonexistent/dir")

        idx = EnvIndex()
        names = {e["name"] for e in idx.all_entries()}
        # "ls" may be surfaced as a bin or overridden by a real xonsh alias;
        # the point is the broken PATH dir never crashes the scan.
        assert "ls" in names


class TestCategories:
    def test_ctx_and_alias_categories(self, tmp_path, monkeypatch, fake_xsh):
        monkeypatch.setenv("PATH", str(tmp_path))
        idx = EnvIndex()
        entries = {e["name"]: e for e in idx.all_entries()}

        assert entries["my_helper"]["category"] == "ctx-fn"
        assert entries["other_fn"]["category"] == "ctx-fn"
        assert entries["count_var"]["category"] == "ctx-var"
        assert entries["name_var"]["category"] == "ctx-var"
        assert entries["memory"]["category"] == "alias"
        assert entries["traces"]["category"] == "alias"

    def test_system_noise_is_filtered(self, tmp_path, monkeypatch, fake_xsh):
        monkeypatch.setenv("PATH", str(tmp_path))
        idx = EnvIndex()
        names = {e["name"] for e in idx.all_entries()}
        for filtered in ("_private", "UPPER", "PWD", "XONSH_FOO"):
            assert filtered not in names, f"{filtered} should be filtered out"

    def test_alias_overrides_binary(self, tmp_path, monkeypatch, fake_xsh):
        bin_dir = _make_bin(tmp_path, ["memory"])
        monkeypatch.setenv("PATH", str(bin_dir))
        idx = EnvIndex()
        entries = {e["name"]: e for e in idx.all_entries()}
        # "memory" exists both as a binary and as an alias; the alias wins.
        assert entries["memory"]["category"] == "alias"

    def test_debug_source_descriptions(self, tmp_path, monkeypatch, fake_xsh):
        monkeypatch.setenv("PATH", str(tmp_path))
        monkeypatch.setenv("DEBUG", "true")
        idx = EnvIndex()
        entries = {e["name"]: e for e in idx.all_entries()}
        assert entries["my_helper"]["description"] == "Keep the cache warm."
        assert entries["count_var"]["description"] == "3"
        monkeypatch.delenv("DEBUG", raising=False)


class TestSearch:
    def _index(self, tmp_path, monkeypatch):
        bin_dir = _make_bin(tmp_path, ["git", "gittool", "python3", "pigz"])
        monkeypatch.setenv("PATH", str(bin_dir))
        idx = EnvIndex()
        # Isolate the PATH scan: since Phase 6, the live xonsh session feeds
        # its own real command cache through _collect_completers (system git-*
        # helpers etc.), which would swamp this fixed fixture set. The ranking
        # rules under test only depend on the scan_path entries.
        monkeypatch.setattr(idx, "_collect_completers", lambda: iter(()))
        monkeypatch.setattr(idx, "_collect_ctx", lambda: iter(()))
        monkeypatch.setattr(idx, "_collect_aliases", lambda: iter(()))
        return idx

    def test_prefix_priority_over_description(self, tmp_path, monkeypatch):
        idx = self._index(tmp_path, monkeypatch)
        results = idx.search("git", limit=5)["results"]
        assert results[0]["name"] == "git"  # exact name match wins
        assert results[0]["category"] == "bin"

    def test_prefix_over_token_inside_name(self, tmp_path, monkeypatch):
        idx = self._index(tmp_path, monkeypatch)
        results = idx.search("git", limit=5)["results"]
        names = [e["name"] for e in results]
        assert "git" in names and "gittool" in names
        assert names.index("git") < names.index("gittool")

    def test_case_insensitive(self, tmp_path, monkeypatch):
        idx = self._index(tmp_path, monkeypatch)
        upper = idx.search("GIT", limit=5)["results"]
        lower = idx.search("git", limit=5)["results"]
        assert [e["name"] for e in upper] == [e["name"] for e in lower]

    def test_empty_query_returns_no_results(self, tmp_path, monkeypatch):
        idx = self._index(tmp_path, monkeypatch)
        assert idx.search("") == {"results": []}
        assert idx.search("   ") == {"results": []}

    def test_no_match_returns_empty(self, tmp_path, monkeypatch):
        idx = self._index(tmp_path, monkeypatch)
        assert idx.search("zzz_nothing_here") == {"results": []}

    def test_limit_respected(self, tmp_path, monkeypatch):
        idx = self._index(tmp_path, monkeypatch)
        results = idx.search("git", limit=1)["results"]
        assert len(results) == 1


class TestCache:
    def test_ttl_cache_single_scan(self, tmp_path, monkeypatch):
        bin_dir = _make_bin(tmp_path, ["git"])
        monkeypatch.setenv("PATH", str(bin_dir))
        idx = EnvIndex(ttl=60)
        scans = []

        original = idx._scan_path
        monkeypatch.setattr(idx, "_scan_path", lambda: (scans.append(1), original())[1])

        idx.all_entries()
        idx.all_entries()  # second call within TTL -> no rescan

        assert len(scans) == 1

    def test_invalidate_forces_rescan(self, tmp_path, monkeypatch):
        bin_dir = _make_bin(tmp_path, ["git"])
        monkeypatch.setenv("PATH", str(bin_dir))
        idx = EnvIndex(ttl=60)
        scans = []

        original = idx._scan_path
        monkeypatch.setattr(idx, "_scan_path", lambda: (scans.append(1), original())[1])

        idx.all_entries()
        idx.invalidate()
        idx.all_entries()

        assert len(scans) == 2

    def test_is_ready_after_first_collect(self, tmp_path, monkeypatch):
        bin_dir = _make_bin(tmp_path, ["git"])
        monkeypatch.setenv("PATH", str(bin_dir))
        idx = EnvIndex()
        assert idx.is_ready() is False
        idx.all_entries()
        assert idx.is_ready() is True
        idx.invalidate()
        assert idx.is_ready() is False


class TestDegraded:
    def test_without_xsh_and_empty_path(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PATH", "")
        monkeypatch.setattr(envindex_mod, "_get_xsh", staticmethod(lambda: None))
        idx = EnvIndex()
        assert idx.all_entries() == []
        assert idx.search("anything") == {"results": []}


class TestRenderEntries:
    def test_renders_within_budget(self):
        from assistant.envindex import render_entries

        entries = [
            {"name": "git", "category": "bin", "description": "distributed vcs"},
            {"name": "rg", "category": "bin", "description": "ripgrep"},
        ]
        out = render_entries(entries, budget=500)
        assert "- git: distributed vcs (bin)" in out
        assert "- rg: ripgrep (bin)" in out

    def test_stops_at_budget(self):
        from assistant.envindex import render_entries

        entries = [
            {"name": "git", "category": "bin", "description": "distributed vcs"},
            {"name": "rg", "category": "bin", "description": "ripgrep"},
        ]
        out = render_entries(entries, budget=30)
        # First line ~32 chars is always kept (never an empty block);
        # the second line is dropped once cumulative size exceeds budget.
        assert "- git:" in out
        assert "- rg:" not in out

    def test_first_line_overshoot_kept(self):
        from assistant.envindex import render_entries

        entries = [
            {
                "name": "some-very-long-command",
                "category": "bin",
                "description": "a long description " * 10,
            },
            {"name": "rg", "category": "bin", "description": "ripgrep"},
        ]
        out = render_entries(entries, budget=10)
        # Budget smaller than the first line: first line still rendered
        # (documented behavior), everything after dropped.
        assert "some-very-long-command" in out
        assert "rg" not in out
