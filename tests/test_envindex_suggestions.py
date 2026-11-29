"""Tests for Phase 6 suggestions & prediction (envindex + dynamic env blocks).

Covers:

* :meth:`EnvIndex.suggest` — type filtering (``ctx-*`` vs ``bin``/``alias``) and
  frequency-aware ranking via :func:`history_frequency` (mocked history).
* :func:`render_suggestions` — budget behaviour (first line kept, overshoot
  dropped) inherited from :func:`render_entries`.
* :meth:`EnvIndex._collect_completers` — no raise without xonsh; ``bin``
  entries emitted from ``all_commands`` (the real ``CommandsCache`` API).
  Regression: xonsh has no ``completable_*`` methods, so they must not be
  called.
* :meth:`Orchestrator._dynamic_env_blocks` — the ``--- Suggested completions
  ---`` block is present when ``suggestions_enabled`` and a query are set,
  absent when the flag is false, and respects ``suggestions_budget``.
* Completer guard — :class:`AssistantCompleter` initialisation never raises
  and never builds an agent whose model resolves to the orchestrator's model id
  (the fallback is applied to the built :class:`Agent` via ``model_override``,
  not just to ``max_token``).
* Non-regression sanity — :mod:`tests.test_envindex` stays green (covered by
  the full suite; here we only re-check that the import surface is intact).
"""

import os
import time
import types
from types import SimpleNamespace

import pytest

from assistant import envindex as envindex_mod
from assistant.envindex import (
    _SUGGESTION_BUDGET,
    EnvIndex,
    history_frequency,
    render_suggestions,
)

# ---------------------------------------------------------------------------
# Helpers shared with tests/test_envindex.py (kept local to stay self-contained).
# ---------------------------------------------------------------------------


def _make_bin(tmp_path, names):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in names:
        path = bin_dir / name
        path.write_text("#!/bin/sh\necho ok\n")
        path.chmod(0o755)
    return bin_dir


def _xsh_fake():
    def my_helper():
        """Keep the cache warm."""
        return 42

    my_helper.__module__ = "__main__"

    fake = types.SimpleNamespace()
    fake.ctx = {
        "my_helper": my_helper,
        "count_var": 3,
        "name_var": "hello",
    }
    fake.aliases = {"memory": lambda: None}
    return fake


@pytest.fixture()
def fake_xsh(monkeypatch):
    fake = _xsh_fake()
    monkeypatch.setattr(envindex_mod, "_get_xsh", staticmethod(lambda: fake))
    return fake


@pytest.fixture(autouse=True)
def _clear_freq_cache():
    """The module-level frequency cache is global; reset it between tests."""
    envindex_mod._freq_cache.clear()
    yield
    envindex_mod._freq_cache.clear()


# ---------------------------------------------------------------------------
# history_frequency
# ---------------------------------------------------------------------------


class TestHistoryFrequency:
    def test_counts_first_token(self, fake_xsh):
        fake = fake_xsh
        fake.history = types.SimpleNamespace(
            items=lambda: [
                {"inp": "git status"},
                {"inp": "git commit"},
                {"inp": "ls /tmp"},
                {"inp": "git push"},
                {"inp": "  echo hi  "},
            ]
        )
        freq = history_frequency()
        assert freq == {"git": 3, "ls": 1, "echo": 1}

    def test_empty_history_returns_empty(self, fake_xsh):
        fake_xsh.history = types.SimpleNamespace(items=lambda: [])
        assert history_frequency() == {}

    def test_no_xsh_returns_empty(self, monkeypatch):
        monkeypatch.setattr(envindex_mod, "_get_xsh", staticmethod(lambda: None))
        assert history_frequency() == {}

    def test_never_raises_on_missing_history_attr(self, fake_xsh):
        freq = history_frequency()
        assert freq == {}

    def test_ttl_cache_short_circuits(self, fake_xsh):
        calls = {"n": 0}

        def items():
            calls["n"] += 1
            return [{"inp": "git"}, {"inp": "ls"}]

        fake_xsh.history = types.SimpleNamespace(items=items)
        history_frequency()
        history_frequency()  # within _FREQ_TTL -> no rescan
        history_frequency()
        assert calls["n"] == 1

    def test_limit_keeps_top(self, fake_xsh):
        fake_xsh.history = types.SimpleNamespace(
            items=lambda: [
                {"inp": "a"},
                {"inp": "a"},
                {"inp": "b"},
                {"inp": "c"},
            ]
        )
        freq = history_frequency(limit=2)
        assert freq == {"a": 2, "b": 1}

    def test_skips_non_dict_entries(self, fake_xsh):
        fake_xsh.history = types.SimpleNamespace(
            items=lambda: [{"inp": "git"}, 42, "raw", {"inp": "ls"}]
        )
        freq = history_frequency()
        assert freq == {"git": 1, "ls": 1}


# ---------------------------------------------------------------------------
# EnvIndex.suggest
# ---------------------------------------------------------------------------


def _patched_index(monkeypatch, entries):
    """Build an EnvIndex that serves ``entries`` without any real collection."""
    idx = EnvIndex()
    idx._cache = list(entries)
    idx._cache_time = time.monotonic()
    for src in (
        "_scan_path",
        "_collect_ctx",
        "_collect_aliases",
        "_collect_completers",
    ):
        monkeypatch.setattr(idx, src, lambda: (yield from ()), raising=False)

    def _collect():
        return list(entries)

    monkeypatch.setattr(idx, "_collect", _collect)
    return idx


class TestSuggest:
    def test_empty_query_returns_empty(self, monkeypatch):
        idx = _patched_index(monkeypatch, [])
        r = idx.suggest("")
        assert r["results"] == [] and r["commands"] == [] and r["ctx"] == []

    def test_separates_commands_and_ctx(self, monkeypatch):
        entries = [
            {"name": "git", "category": "bin", "description": "vcs"},
            {"name": "gittool", "category": "bin", "description": ""},
            {"name": "git_helper", "category": "ctx-fn", "description": ""},
            {"name": "git_count", "category": "ctx-var", "description": "3"},
        ]
        idx = _patched_index(monkeypatch, entries)
        r = idx.suggest("git", limit=6)

        cats = {e["category"] for e in r["results"]}
        # A single result line never mixes commands and ctx.
        for e in r["commands"]:
            assert e["category"] in ("bin", "alias")
        for e in r["ctx"]:
            assert e["category"] in ("ctx-fn", "ctx-var")
        assert "bin" in cats and ("ctx-fn" in cats or "ctx-var" in cats)

    def test_frequency_boosts_ranking(self, monkeypatch):
        entries = [
            {"name": "git", "category": "bin", "description": "vcs"},
            {"name": "gittool", "category": "bin", "description": ""},
        ]
        idx = _patched_index(monkeypatch, entries)
        envindex_mod._freq_cache["data"] = {"gittool": 5}
        envindex_mod._freq_cache["_at"] = time.monotonic()

        r = idx.suggest("git", limit=2)
        names = [e["name"] for e in r["results"]]
        # gittool has a frequency boost so it should rank before git.
        assert names == ["gittool", "git"]

    def test_limit_is_respected(self, monkeypatch):
        entries = [
            {"name": f"git{i}", "category": "bin", "description": ""} for i in range(5)
        ]
        idx = _patched_index(monkeypatch, entries)
        r = idx.suggest("git", limit=3)
        assert len(r["results"]) == 3

    def test_no_match(self, monkeypatch):
        entries = [{"name": "git", "category": "bin", "description": ""}]
        idx = _patched_index(monkeypatch, entries)
        r = idx.suggest("nothing_here_zzz")
        assert r["results"] == []
        assert r["commands"] == [] and r["ctx"] == []

    def test_prefix_filters_by_name_startswith(self, monkeypatch):
        entries = [
            {"name": "rm", "category": "bin", "description": "remove files"},
            {"name": "rm_rf", "category": "alias", "description": ""},
            {"name": "README.md", "category": "bin", "description": ""},
            {"name": "RELEASE_NOTES_2.2.0a3.md", "category": "bin", "description": ""},
            {"name": "git", "category": "bin", "description": "vcs"},
        ]
        idx = _patched_index(monkeypatch, entries)
        r = idx.suggest("R", limit=6, prefix="R")
        names = [e["name"] for e in r["results"]]
        # Case-insensitive startswith: only the R* entries survive (git does
        # not start with "r").
        assert names == ["rm", "rm_rf", "README.md", "RELEASE_NOTES_2.2.0a3.md"]

    def test_prefix_empty_when_no_match(self, monkeypatch):
        entries = [{"name": "git", "category": "bin", "description": "vcs"}]
        idx = _patched_index(monkeypatch, entries)
        r = idx.suggest("zzz", limit=6, prefix="zzz")
        assert r["results"] == [] and r["commands"] == [] and r["ctx"] == []

    def test_suggestions_alias(self, monkeypatch):
        # ``suggestions`` is an alias for ``suggest`` (prompt injection snippet)
        entries = [{"name": "git", "category": "bin", "description": "vcs"}]
        idx = _patched_index(monkeypatch, entries)
        assert idx.suggestions("git", limit=2) == idx.suggest("git", limit=2)


# ---------------------------------------------------------------------------
# render_suggestions
# ---------------------------------------------------------------------------


class TestRenderSuggestions:
    def test_renders_entries(self):
        entries = [
            {"name": "git", "category": "bin", "description": "vcs"},
            {"name": "rg", "category": "bin", "description": ""},
        ]
        out = render_suggestions(entries, budget=500)
        assert "- git: vcs (bin)" in out
        assert "rg (bin)" in out

    def test_default_budget_applied(self):
        entries = [
            {
                "name": "x",
                "category": "bin",
                "description": "d" * (_SUGGESTION_BUDGET + 50),
            },
        ]
        out = render_suggestions(entries)
        # First line always kept even when it overshoots the budget.
        assert "x" in out

    def test_drop_subsequent_at_budget(self):
        entries = [
            {"name": "first", "category": "bin", "description": "lorem ipsum"},
            {"name": "second", "category": "bin", "description": "dolor sit"},
        ]
        out = render_suggestions(entries, budget=20)
        assert "first" in out
        assert "second" not in out


# ---------------------------------------------------------------------------
# _collect_completers
# ---------------------------------------------------------------------------


class _FakeCache:
    """Minimal stand-in for xonsh's ``CommandsCache``: ``all_commands`` is a
    property returning ``{command name: [executable paths]}`` (the real API)."""

    def __init__(self, commands=()):
        self.all_commands = {name: ["/bin/" + name] for name in commands}


class TestCollectCompleters:
    def test_no_raise_without_xsh(self, monkeypatch):
        monkeypatch.setattr(envindex_mod, "_get_xsh", staticmethod(lambda: None))
        idx = EnvIndex()
        assert list(idx._collect_completers()) == []

    def test_no_raise_when_cache_none(self, fake_xsh):
        fake_xsh.commands_cache = None
        idx = EnvIndex()
        assert list(idx._collect_completers()) == []

    def test_emits_bin_from_all_commands(self, fake_xsh):
        fake_xsh.commands_cache = _FakeCache(commands=["git", "ls", "man", "dirs"])
        idx = EnvIndex()
        out = {e["name"]: e["category"] for e in idx._collect_completers()}
        assert out["git"] == "bin"
        assert out["ls"] == "bin"
        # The commands cache has no typed man/dirs/python: everything is bin.
        assert out["man"] == "bin"
        assert out["dirs"] == "bin"

    def test_skips_private_and_dupes(self, fake_xsh):
        fake_xsh.commands_cache = _FakeCache(commands=["git", "_hidden", "git"])
        idx = EnvIndex()
        out = [e["name"] for e in idx._collect_completers()]
        assert out == ["git"]

    def test_non_string_keys_skipped(self, fake_xsh):
        fake = _FakeCache(commands=["ls"])
        fake.all_commands[42] = ["/bin/42"]
        fake_xsh.commands_cache = fake
        idx = EnvIndex()
        assert {e["name"] for e in idx._collect_completers()} == {"ls"}

    def test_completer_source_feeds_collect(self, monkeypatch, fake_xsh):
        fake_xsh.commands_cache = _FakeCache(commands=["cmark"])
        idx = EnvIndex()
        # Disable the other sources; only the completer source should run.
        monkeypatch.setattr(idx, "_scan_path", lambda: iter(()))
        monkeypatch.setattr(idx, "_collect_ctx", lambda: iter(()))
        monkeypatch.setattr(idx, "_collect_aliases", lambda: iter(()))
        names = {e["name"] for e in idx._collect()}
        assert "cmark" in names

    def test_real_commands_cache_api(self):
        """Regression: _collect_completers targets the real CommandsCache API
        (the ``all_commands`` property), not the non-existent ``completable_*``
        methods that used to make this source dead code in production.

        Assertions are made on the *class* so the test stays deterministic
        (a CommandsCache instance needs a full xonsh session to construct)."""
        xonsh_cc = pytest.importorskip("xonsh.commands_cache")
        cc_cls = xonsh_cc.CommandsCache
        # ``all_commands`` is a property (per-instance, reading $PATH); it is
        # what _collect_completers must consume.
        assert isinstance(getattr(cc_cls, "all_commands", None), property)
        # These were called by the old implementation but do not exist on the
        # real CommandsCache -> the whole source silently yielded nothing.
        assert not hasattr(cc_cls, "completable_commands")
        assert not hasattr(cc_cls, "completable_man")
        assert not hasattr(cc_cls, "completable_dirs")
        assert not hasattr(cc_cls, "completable_python")


# ---------------------------------------------------------------------------
# Orchestrator._dynamic_env_blocks (Phase 6 injection)
# ---------------------------------------------------------------------------


class TestDynamicEnvSuggestionBlock:
    def _orch(self, monkeypatch):
        from assistant.agent import Orchestrator

        orch = Orchestrator.__new__(Orchestrator)
        from assistant.config import get_config

        orch._cfg = get_config()
        return orch

    def _patch_index(self, monkeypatch, results):
        idx = EnvIndex()

        def _ensure():
            return results

        monkeypatch.setattr(idx, "_ensure", _ensure)
        monkeypatch.setattr(envindex_mod, "env_index", idx, raising=True)

        def _suggestions(query, limit=6, prefix=None):
            return {"results": results, "commands": results, "ctx": []}

        monkeypatch.setattr(idx, "suggestions", _suggestions)
        return idx

    def test_block_present_when_enabled(self, monkeypatch):
        monkeypatch.setattr(
            "assistant.config.Config.suggestions_enabled",
            property(lambda self: True),
        )
        monkeypatch.setattr(
            "assistant.config.Config.suggestions_budget",
            property(lambda self: 800),
        )
        self._patch_index(
            monkeypatch,
            [
                {"name": "git", "category": "bin", "description": "vcs"},
                {"name": "rg", "category": "bin", "description": "search"},
            ],
        )
        orch = self._orch(monkeypatch)
        blocks = orch._dynamic_env_blocks("git")
        joined = "\n".join(blocks)
        assert "--- Suggested completions ---" in joined
        assert "--- Relevant commands for this request ---" in joined

    def test_absent_when_disabled(self, monkeypatch):
        monkeypatch.setattr(
            "assistant.config.Config.suggestions_enabled",
            property(lambda self: False),
        )
        monkeypatch.setattr(
            "assistant.config.Config.suggestions_budget",
            property(lambda self: 800),
        )
        self._patch_index(
            monkeypatch,
            [{"name": "git", "category": "bin", "description": "vcs"}],
        )
        orch = self._orch(monkeypatch)
        blocks = orch._dynamic_env_blocks("git")
        assert not any("--- Suggested completions ---" in b for b in blocks)

    def test_absent_when_query_empty(self, monkeypatch):
        monkeypatch.setattr(
            "assistant.config.Config.suggestions_enabled",
            property(lambda self: True),
        )
        monkeypatch.setattr(
            "assistant.config.Config.suggestions_budget",
            property(lambda self: 800),
        )
        self._patch_index(
            monkeypatch,
            [{"name": "git", "category": "bin", "description": "vcs"}],
        )
        orch = self._orch(monkeypatch)
        blocks = orch._dynamic_env_blocks("")
        assert not any("--- Suggested completions ---" in b for b in blocks)

    def test_budget_passed_to_render(self, monkeypatch):
        seen = {}

        def fake_render(entries, budget=None):
            seen["budget"] = budget
            return "block"

        monkeypatch.setitem(
            __import__("sys").modules,
            "assistant.envindex",
            types.SimpleNamespace(
                env_index=EnvIndex(),
                render_suggestions=fake_render,
                render_entries=lambda e, budget=None: "",
            ),
        )
        monkeypatch.setattr(
            "assistant.config.Config.suggestions_enabled",
            property(lambda self: True),
        )
        monkeypatch.setattr(
            "assistant.config.Config.suggestions_budget",
            property(lambda self: 123),
        )
        from assistant.agent import Orchestrator

        orch = Orchestrator.__new__(Orchestrator)
        from assistant.config import get_config

        orch._cfg = get_config()
        # Also need env_index.suggestions present; patch on the injected mod
        __import__("sys").modules["assistant.envindex"].env_index.suggestions = (
            lambda query, limit=6, prefix=None: {
                "results": [{"name": "git", "category": "bin", "description": "vcs"}],
                "commands": [],
                "ctx": [],
            }
        )
        orch._dynamic_env_blocks("git")
        assert seen["budget"] == 123

    def test_single_token_query_passes_prefix(self, monkeypatch):
        seen = {}

        def _suggestions(query, limit=6, prefix=None):
            seen["prefix"] = prefix
            return {"results": [], "commands": [], "ctx": []}

        self._patch_index(monkeypatch, [])
        # Re-patch with the capturing fake (overrides _patch_index's fake).
        import assistant.envindex as envindex_mod

        envindex_mod.env_index.suggestions = _suggestions
        monkeypatch.setattr(
            "assistant.config.Config.suggestions_enabled",
            property(lambda self: True),
        )
        monkeypatch.setattr(
            "assistant.config.Config.suggestions_budget",
            property(lambda self: 800),
        )

        orch = self._orch(monkeypatch)
        orch._dynamic_env_blocks("R")
        assert seen["prefix"] == "R"

    def test_multi_token_query_passes_no_prefix(self, monkeypatch):
        seen = {}

        def _suggestions(query, limit=6, prefix=None):
            seen["prefix"] = prefix
            return {"results": [], "commands": [], "ctx": []}

        self._patch_index(monkeypatch, [])
        import assistant.envindex as envindex_mod

        envindex_mod.env_index.suggestions = _suggestions
        monkeypatch.setattr(
            "assistant.config.Config.suggestions_enabled",
            property(lambda self: True),
        )
        monkeypatch.setattr(
            "assistant.config.Config.suggestions_budget",
            property(lambda self: 800),
        )

        orch = self._orch(monkeypatch)
        orch._dynamic_env_blocks("rm R")
        assert seen["prefix"] is None


class TestEnvSummary:
    def test_env_summary_includes_previous_conversations(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator
        from assistant.traces.store import TraceStore

        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        conv_id = store.init_conversation(subject="earlier subject")
        monkeypatch.setattr("assistant.agent.trace_store", store)

        orch = object.__new__(Orchestrator)
        summary, _dynamic = orch._get_env_summary()

        assert "Previous conversations" in summary
        assert conv_id in summary
        assert "earlier subject" in summary

    def test_env_summary_without_conversations_is_quiet(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator
        from assistant.traces.store import TraceStore

        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        monkeypatch.setattr("assistant.agent.trace_store", store)

        orch = object.__new__(Orchestrator)
        summary, _dynamic = orch._get_env_summary()

        assert "Previous conversations" not in summary

    # --- Phase 3: env index (static + dynamic blocks) ---

    def _fake_env_index(self, monkeypatch, entries=None, long=False):
        """Monkeypatch the env index with a deterministic fake."""
        entries = entries or [
            {
                "name": "git",
                "category": "bin",
                "description": "distributed version control",
                "help": False,
            },
            {"name": "customtool", "category": "bin", "description": "", "help": True},
        ]
        if long:
            entries = [
                {
                    "name": f"tool{i:03d}",
                    "category": "bin",
                    "description": "x" * 250,
                    "help": False,
                }
                for i in range(60)
            ]

        class FakeEnvIndex:
            def __init__(self):
                self.scan_count = 0

            def all_entries(self):
                self.scan_count += 1
                return list(entries)

            def search(self, query, limit=5):
                results = [e for e in entries if e["name"] == query]
                if not results:
                    results = entries[:limit]
                return {"results": results[:limit]}

        fake = FakeEnvIndex()
        monkeypatch.setattr("assistant.envindex.env_index", fake)
        return fake

    def _fake_xsh_history(self, monkeypatch, commands=None):
        """Patch the guarded xonsh import used by _recent_commands."""
        commands = commands or ["git status", "ls -la", "", "git status"]

        class FakeHistory:
            def items(self):
                return [{"inp": c} for c in commands]

        class FakeXSH:
            history = FakeHistory()

        monkeypatch.setattr("xonsh.built_ins.XSH", FakeXSH(), raising=False)

    def test_env_summary_blocks(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator
        from assistant.traces.store import TraceStore

        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        store.init_conversation(subject="earlier subject")
        monkeypatch.setattr("assistant.agent.trace_store", store)
        self._fake_env_index(monkeypatch)
        self._fake_xsh_history(monkeypatch)

        orch = object.__new__(Orchestrator)
        summary, _dynamic = orch._get_env_summary(query="git")

        assert "Available helpers" in summary
        assert "git" in summary
        assert "Relevant commands for this request" in summary
        assert "Recent commands" in summary
        assert "Previous conversations" in summary
        # Static block leads, dynamic blocks trail (KV-cache friendly order).
        assert summary.index("Available helpers") < summary.index("Relevant commands")
        assert summary.index("Relevant commands") < summary.index("Recent commands")
        assert summary.index("Recent commands") < summary.index(
            "Previous conversations"
        )

    def test_relevant_commands_absent_without_query(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator

        self._fake_env_index(monkeypatch)
        self._fake_xsh_history(monkeypatch)

        orch = object.__new__(Orchestrator)
        summary, _dynamic = orch._get_env_summary(query="")

        assert "Available helpers" in summary
        assert "Relevant commands for this request" not in summary

    def test_cache_avoids_rescanning_static_block(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator

        fake = self._fake_env_index(monkeypatch)

        orch = object.__new__(Orchestrator)
        first, _d = orch._get_env_summary(query="git")
        second, _d2 = orch._get_env_summary(query="git")

        assert first == second
        # all_entries() is the static scan; it must run only once (5s TTL).
        assert fake.scan_count == 1

    def test_cap_total_length(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator
        from assistant.traces.store import TraceStore

        # Seed enough conversations to push the total over the 3000-char cap
        # even though every block is individually bounded.
        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        for i in range(12):
            store.init_conversation(subject=f"subject {i} with some padding text")
        monkeypatch.setattr("assistant.agent.trace_store", store)

        self._fake_env_index(monkeypatch, long=True)
        self._fake_xsh_history(
            monkeypatch,
            commands=[f"echo command number {i} " + "x" * 200 for i in range(12)],
        )

        orch = object.__new__(Orchestrator)
        summary, _dynamic = orch._get_env_summary(query="git")

        assert len(summary) <= 3000

    def test_env_index_disabled_uses_minimal_scan(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator

        self._fake_env_index(monkeypatch)
        self._fake_xsh_history(monkeypatch)

        orch = object.__new__(Orchestrator)
        orch._cfg = SimpleNamespace(env_index_enabled=False, traces_enabled=False)
        summary, _dynamic = orch._get_env_summary(query="git")

        assert "Available helpers" not in summary
        assert "Relevant commands for this request" not in summary

    def _fake_xsh_history_cwd(self, monkeypatch, entries):
        """History fake with parallel inps/cwds arrays (xonsh 0.25 shape).

        ``entries`` is a list of ``(cmd, cwd)`` tuples; ``cwd=None`` means the
        entry recorded no working directory.
        """
        inps = [c for c, _ in entries]
        cwds = [w for _, w in entries]

        class FakeHistory:
            def __init__(self):
                self.inps = list(inps)
                self.cwds = list(cwds)

            def items(self):
                return [{"inp": c} for c in inps]

        class FakeXSH:
            history = FakeHistory()

        monkeypatch.setattr("xonsh.built_ins.XSH", FakeXSH(), raising=False)

    def test_recent_commands_scoped_to_cwd(self, monkeypatch):
        from assistant.agent import Orchestrator

        self._fake_xsh_history_cwd(
            monkeypatch,
            [
                ("git status", "/other/proj"),
                ("ls -la", "/proj/a"),
                ("make test", "/other/proj"),
                ("git status", "/proj/a"),
                ("pytest -q", "/proj/a"),
            ],
        )

        orch = object.__new__(Orchestrator)
        cmds = orch._recent_commands(cwd="/proj/a", limit=10)

        # Newest-first, deduped, /other/proj entries excluded.
        assert cmds == ["pytest -q", "git status", "ls -la"]

    def test_recent_commands_includes_entries_without_cwd(self, monkeypatch):
        from assistant.agent import Orchestrator

        self._fake_xsh_history_cwd(
            monkeypatch,
            [
                ("echo legacy", None),
                ("make test", "/proj/a"),
            ],
        )

        orch = object.__new__(Orchestrator)
        cmds = orch._recent_commands(cwd="/proj/a", limit=10)

        # No recorded cwd → no way to exclude; keep (graceful degradation).
        assert cmds == ["make test", "echo legacy"]

    def test_recent_commands_no_cwd_argument_returns_all(self, monkeypatch):
        from assistant.agent import Orchestrator

        self._fake_xsh_history_cwd(
            monkeypatch,
            [
                ("git status", "/proj/a"),
                ("ls -la", "/other/proj"),
            ],
        )

        orch = object.__new__(Orchestrator)
        cmds = orch._recent_commands(limit=10)

        assert cmds == ["ls -la", "git status"]

    def test_env_summary_scopes_recent_commands_to_project(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator

        real_cwd = os.getcwd()
        self._fake_env_index(monkeypatch)
        self._fake_xsh_history_cwd(
            monkeypatch,
            [
                ("make test", real_cwd),
                ("git status", "/elsewhere"),
            ],
        )

        orch = object.__new__(Orchestrator)
        summary, _dynamic = orch._get_env_summary(query="git")

        blocks = summary.split("\n\n--- ")
        recent = [b for b in blocks if b.startswith("Recent commands")]
        assert recent, "recent commands block missing"
        body = recent[0]
        assert "make test" in body
        assert "git status" not in body


# ---------------------------------------------------------------------------
# Completer guard: never the orchestrator model
# ---------------------------------------------------------------------------


class TestCompleterGuard:
    def test_init_never_raises(self, monkeypatch):
        from assistant.shell.core.interface.user.prompt.toolkit import completer as cm

        # Path through with the default config: should just build fine.
        comp = cm.AssistantCompleter()
        assert comp._agent is None  # lazy

    def test_guard_falls_back_when_same_model(self, monkeypatch):
        from assistant.config import Config
        from assistant.shell.core.interface.user.prompt.toolkit import completer as cm

        # Force an in-memory config where completer == orchestrator model id
        # and provide an alternate model to fall back to.
        cfg = Config.__new__(Config)
        cfg.raw = {
            "model": {
                "qwen": {"id": "orch:latest", "max_token": 1, "provider": "ollama"},
                "qwen-mini": {
                    "id": "mini:latest",
                    "max_token": 1,
                    "provider": "ollama",
                },
            },
            "provider": {"ollama": {"endpoint": "http://x", "credential": "k"}},
            "agent": {
                "orchestrator": {"model": "qwen"},
                "completer": {"model": "qwen"},
            },
            "completion": {
                "enabled": True,
                "wait_timeout": 1,
                "request_timeout": (10, 300),
            },
        }
        cfg.merged = cfg.raw

        comp = cm.AssistantCompleter()
        comp._agent = None
        comp._completion_enabled = True

        # Drive _init_agent with our forced config.
        import assistant.config as cfg_mod

        monkeypatch.setattr(cfg_mod, "get_config", lambda *a, **k: cfg)
        monkeypatch.delenv("DEBUG", raising=False)
        # Stub Agent so we don't hit network/provider machinery.
        built = {}

        class _StubAgent:
            def __init__(self, agent_id, cfg, model_override=None):
                built["agent_id"] = agent_id
                built["cfg"] = cfg
                built["model_override"] = model_override

        monkeypatch.setattr("assistant.agent.Agent", _StubAgent)
        comp._init_agent()
        assert built.get("agent_id") == "completer"
        # Regression: the fallback must be applied to the model the Agent is
        # built with, not just to max_token (the old guard never changed the
        # model Agent() resolved, so prediction still used the orchestrator's).
        assert built.get("model_override") == "qwen-mini"
        # The fallback max_token should reflect the alternate model (1).
        assert comp._max_token == 1

    def test_guard_noop_when_different_model(self, monkeypatch):
        from assistant.config import Config
        from assistant.shell.core.interface.user.prompt.toolkit import completer as cm

        cfg = Config.__new__(Config)
        cfg.raw = {
            "model": {
                "qwen": {"id": "orch:latest", "max_token": 2, "provider": "ollama"},
                "qwen-mini": {
                    "id": "mini:latest",
                    "max_token": 1,
                    "provider": "ollama",
                },
            },
            "provider": {"ollama": {"endpoint": "http://x", "credential": "k"}},
            "agent": {
                "orchestrator": {"model": "qwen"},
                "completer": {"model": "qwen-mini"},
            },
            "completion": {
                "enabled": True,
                "wait_timeout": 1,
                "request_timeout": (10, 300),
            },
        }
        cfg.merged = cfg.raw

        comp = cm.AssistantCompleter()
        comp._agent = None
        comp._completion_enabled = True
        import assistant.config as cfg_mod

        monkeypatch.setattr(cfg_mod, "get_config", lambda *a, **k: cfg)

        built = {}

        class _StubAgent:
            def __init__(self, agent_id, c, model_override=None):
                built["model_override"] = model_override

        monkeypatch.setattr("assistant.agent.Agent", _StubAgent)
        comp._init_agent()
        # Different model id: no fallback, the configured model is used.
        assert built["model_override"] is None
        # max_token stays at the completer's own (1).
        assert comp._max_token == 1
