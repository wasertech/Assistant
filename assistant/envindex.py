"""Lazy index of the assistant environment: PATH binaries, xonsh session helpers.

Collects, with a TTL cache, the commands and helpers reachable from the current
session:

* ``bin``      - executables resolved from ``$PATH`` (stdlib ``os.scandir`` +
                ``os.access(X_OK)``; deterministic, no xonsh required).
* ``ctx-fn``   - functions defined in the live xonsh ``XSH.ctx``.
* ``ctx-var``  - scalar variables (``int``/``float``/``str``/``bool``) in ``XSH.ctx``.
* ``alias``    - xonsh aliases (built-ins + user aliases).

The collection is **lazy** (never at import) and never executes anything to get
descriptions: a small curated table covers common commands; the rest carry a
``help`` hint ("use ``cmd --help`` / ``man cmd``") rendered by the caller.
"""

from __future__ import annotations

import os
import time
from typing import Any, Dict, Iterable, List, Optional

# Cache lifetime in seconds (the plan targets ~60s for the index itself).
_TTL = 60.0

# Approximate budget (chars) for the "Available helpers" block of the system
# prompt. Only ``all_entries()`` rendering is bounded; ``search()`` returns what
# the caller asks for.
_STATIC_BUDGET = 1200

# Default char budget for the "Suggested completions" block (item 3, plan Phase
# 6). Rendered via :func:`render_suggestions` -> :func:`render_entries` so the
# first line is always kept and later lines are dropped once it's exceeded.
_SUGGESTION_BUDGET = 800

# How much one occurrence in history weighs when boosting a suggestion's score
# (item 2, plan Phase 6). A value of 25 lets a frequent command overtake a
# less-relevant-but-better-matching one in the weighted ranking without
# swamping exact-name matches that ``search`` ranks first.
_FREQ_WEIGHT = 25

# TTL for the module-level history-frequency cache (item 2). Short on purpose:
# the user can run commands between turns and we want freshness, but we avoid
# re-reading the whole history every call within a burst.
_FREQ_TTL = 30.0

# Curated, human-readable descriptions for ~40 common commands. Anything not
# listed here gets ``description=""`` and the ``help`` flag (use --help/man).
_COMMAND_DESCRIPTIONS: Dict[str, str] = {
    "git": "distributed version control",
    "ls": "list directory contents",
    "grep": "search text with regular expressions",
    "find": "search files in a directory tree",
    "sed": "stream editor for text transformation",
    "awk": "pattern scanning and text processing",
    "python3": "Python 3 interpreter",
    "python": "Python interpreter",
    "pip": "Python package installer",
    "pip3": "Python package installer",
    "uv": "fast Python package and project manager",
    "docker": "container management",
    "curl": "transfer data to/from URLs",
    "jq": "JSON processor",
    "rg": "ripgrep recursive search",
    "fd": "simple fast file finder",
    "make": "build automation tool",
    "cargo": "Rust package manager and build tool",
    "npm": "Node.js package manager",
    "node": "JavaScript runtime",
    "yarn": "JavaScript package manager",
    "pnpm": "fast Node.js package manager",
    "ssh": "remote shell client",
    "scp": "secure file copy over SSH",
    "rsync": "fast file synchronization",
    "tar": "archive and extract files",
    "zip": "create zip archives",
    "unzip": "extract zip archives",
    "cat": "concatenate and print files",
    "head": "print the first lines of a file",
    "tail": "print the last lines of a file",
    "less": "paged file viewer",
    "wc": "count lines, words, bytes",
    "sort": "sort lines of text",
    "uniq": "filter duplicate lines",
    "cut": "select columns from lines",
    "tr": "translate or delete characters",
    "diff": "compare files line by line",
    "patch": "apply diffs to files",
    "chmod": "change file permissions",
    "chown": "change file owner",
    "cp": "copy files",
    "mv": "move or rename files",
    "rm": "remove files",
    "mkdir": "create directories",
    "rmdir": "remove empty directories",
    "touch": "create/update file timestamps",
    "ln": "create links",
    "df": "disk usage per filesystem",
    "du": "disk usage of files/dirs",
    "free": "memory usage",
    "top": "process overview (live)",
    "htop": "interactive process viewer",
    "ps": "snapshot of processes",
    "kill": "terminate processes",
    "pkill": "kill processes by name",
    "env": "print environment variables",
    "which": "locate a command in PATH",
    "type": "show how a command is resolved",
    "sudo": "run commands as superuser",
    "man": "read manual pages",
    "echo": "print arguments",
    "printf": "formatted print",
    "xargs": "build and run commands from input",
    "basename": "strip directory from path",
    "dirname": "strip filename from path",
    "tee": "write to stdout and files",
    "watch": "run a command repeatedly",
    "pwd": "print working directory",
    "cd": "change directory",
    "ping": "ICMP reachability test",
    "wget": "download files over HTTP",
    "ip": "show/manipulate network interfaces",
    "ss": "socket statistics",
    "systemctl": "systemd service manager",
    "journalctl": "systemd logs",
    "vim": "text editor",
    "nvim": "Neovim text editor",
    "nano": "simple text editor",
    "tmux": "terminal multiplexer",
    "screen": "terminal multiplexer",
    "fzf": "fuzzy finder",
    "zsh": "Z shell",
    "bash": "Bourne-Again shell",
    "sh": "POSIX shell",
    "gh": "GitHub CLI",
    "glab": "GitLab CLI",
    "go": "Go toolchain",
    "gcc": "C compiler",
    "clang": "C/C++ compiler",
    "rustc": "Rust compiler",
}

# Scalar types surfaced as ``ctx-var``.
_SCALAR_TYPES = (int, float, str, bool)

# Variables that look like user data but are environment/system noise.
_SYSTEM_VARS = {"USER", "TERM", "PWD", "LANG", "HOME"}
_XONSH_PREFIXES = ("XONSH_", "BASH_")


def _is_debug() -> bool:
    return os.environ.get("DEBUG", "false").lower() == "true"


def _get_xsh() -> Optional[Any]:
    """Return the live ``XSH`` builtins singleton, or None when unavailable.

    Imported lazily so this module is usable (and testable) without xonsh.
    """
    try:
        from xonsh.built_ins import XSH
    except Exception:
        return None
    return XSH


# Module-level cache for :func:`history_frequency`. Holds the resolved
# frequency dict and its monotonic timestamp; refreshed at most every
# ``_FREQ_TTL`` seconds so consecutive turns in a burst do not re-scan the
# whole history.
_freq_cache: Dict[str, Any] = {}


def history_frequency(xsh: Any = None, limit: int = 50) -> Dict[str, int]:
    """Count how often each leading command token appears in xonsh history.

    Reads ``XSH.history.items()`` best-effort, counts the first token of each
    ``inp`` line, and keeps the ``limit`` most frequent. **Never raises**: when
    xonsh is absent/uninitialised or history is empty it returns ``{}``.

    A short module-level TTL (``_FREQ_TTL``) avoids re-reading the whole history
    on every call within the same burst of turns (item 2, plan Phase 6).
    """
    now = time.monotonic()
    cached_at = _freq_cache.get("_at")
    if cached_at is not None and now - cached_at < _FREQ_TTL:
        cached = _freq_cache.get("data")
        return dict(cached) if cached is not None else {}

    data: Dict[str, int] = {}
    try:
        if xsh is None:
            xsh = _get_xsh()
        if xsh is None:
            return {}
        history = getattr(xsh, "history", None)
        if history is None:
            return {}
        items = history.items()
        raw = list(items) if hasattr(items, "__iter__") else []
    except Exception:
        return {}

    for entry in raw:
        try:
            if not isinstance(entry, dict):
                continue
            inp = entry.get("inp")
            if not isinstance(inp, str):
                continue
            parts = inp.strip().split()
            if not parts:
                continue
            token = parts[0]
            data[token] = data.get(token, 0) + 1
        except Exception:
            continue

    if not data:
        return {}

    data = dict(sorted(data.items(), key=lambda kv: kv[1], reverse=True)[:limit])
    _freq_cache["_at"] = now
    _freq_cache["data"] = data
    return data


class EnvIndex:
    """Lazy, TTL-cached index of the environment commands and helpers.

    The cache holds the collected entry list (no per-query state). Collection
    happens on the first call to ``all_entries()``/``search()`` and is refreshed
    at most once per ``ttl`` seconds.
    """

    def __init__(self, ttl: float = _TTL):
        self._ttl = ttl
        self._cache: Optional[List[Dict[str, Any]]] = None
        self._cache_time: float = 0.0

    # -- lifecycle -----------------------------------------------------------
    def is_ready(self) -> bool:
        return self._cache is not None

    def invalidate(self) -> None:
        self._cache = None
        self._cache_time = 0.0

    # -- public API ----------------------------------------------------------
    def all_entries(self) -> List[Dict[str, Any]]:
        entries = self._ensure()
        # Stable alpha sort by (category, name) as the plan requires.
        return sorted(entries, key=lambda e: (e["category"], e["name"]))

    def search(self, query: str, limit: int = 10) -> Dict[str, Any]:
        if not query or not query.strip():
            return {"results": []}
        tokens = [t for t in query.lower().split() if t]
        if not tokens:
            return {"results": []}
        scored: List[tuple] = []
        for e in self.all_entries():
            name = e["name"].lower()
            desc = (e.get("description") or "").lower()
            score = 0
            for tok in tokens:
                if name == tok:
                    score += 100
                elif name.startswith(tok):
                    score += 50
                elif tok in name:
                    score += 20
                if tok in desc:
                    score += 10
            if score:
                scored.append((score, e))
        # Relevance first, then (category, name) for a deterministic tie-break.
        scored.sort(key=lambda x: (-x[0], x[1]["category"], x[1]["name"]))
        return {"results": [e for _, e in scored[:limit]]}

    def suggest(
        self, query: str, limit: int = 6, prefix: Optional[str] = None
    ) -> Dict[str, Any]:
        """Suggestions for ``query``, filtered by type and scored by frequency.

        Reuses :meth:`search` for query relevance, then boosts each entry by how
        often its name appears in xonsh history (:func:`history_frequency`).
        Commands (``bin``/``alias``) and ctx helpers (``ctx-fn``/``ctx-var``)
        are kept in separate buckets so a single suggestion never mixes the two;
        the final ``results`` interleave both buckets in weighted order.

        When ``prefix`` is given, only entries whose name starts with it are
        kept — the completion case: the user already typed the stem, so a
        suggestion must extend it (``rm R`` → ``RELEASE_NOTES_*``, never
        ``README.md``). ``prefix`` is matched case-insensitively and applies
        to both buckets.

        Best-effort: never raises, never blocks on history. Returns
        ``{"results": [], "commands": [], "ctx": []}`` for empty queries.
        """
        empty: Dict[str, List[Dict[str, Any]]] = {
            "results": [],
            "commands": [],
            "ctx": [],
        }
        if not query or not query.strip():
            return empty
        results = self.search(query, limit=100)["results"]
        if prefix:
            p = prefix.lower()
            results = [e for e in results if e["name"].lower().startswith(p)]
        if not results:
            return empty

        try:
            freq = history_frequency()
        except Exception:
            freq = {}

        def score(pos: int, e: Dict[str, Any]) -> float:
            return -pos + freq.get(e["name"], 0) * _FREQ_WEIGHT

        entries = sorted(
            results,
            key=lambda x: (-score(results.index(x), x), x["category"], x["name"]),
        )
        commands = [e for e in entries if e["category"] in ("bin", "alias")]
        ctx = [e for e in entries if e["category"] in ("ctx-fn", "ctx-var")]

        merged: List[Dict[str, Any]] = []
        for bucket in (commands, ctx):
            merged.extend(bucket)
        return {
            "results": merged[:limit],
            "commands": commands[:limit],
            "ctx": ctx[:limit],
        }

    # Alias matching the name used in the prompt injection snippet of the plan
    # (``env_index.suggestions(...)``).
    suggestions = suggest

    # -- internals -----------------------------------------------------------
    def _ensure(self) -> List[Dict[str, Any]]:
        now = time.monotonic()
        if self._cache is not None and now - self._cache_time < self._ttl:
            return self._cache
        try:
            entries = self._collect()
        except Exception:
            entries = []
        self._cache = entries
        self._cache_time = time.monotonic()
        return entries

    def _collect(self) -> List[Dict[str, Any]]:
        # Keyed by name: later sources override earlier ones (aliases win over
        # PATH binaries and ctx helpers, matching xonsh lookup precedence). The
        # completer source comes first: it only enriches, and the concrete
        # sources below it override on name collisions.
        index: Dict[str, Dict[str, Any]] = {}
        sources = (
            self._collect_completers,
            self._scan_path,
            self._collect_ctx,
            self._collect_aliases,
        )
        for source in sources:
            try:
                for e in source():
                    index[e["name"]] = e
            except Exception:
                continue
        return list(index.values())

    # -- sources -------------------------------------------------------------
    def _collect_completers(self) -> Iterable[Dict[str, Any]]:
        """Command names from the live xonsh ``CommandsCache`` (best-effort).

        When xonsh is importable **and** its commands cache is initialised,
        yields the names in ``cache.all_commands`` (a property returning a dict
        of command name -> executable paths) with category ``bin``. The typed
        ``man``/``dirs``/``python`` completers xonsh offers are not enumerable
        without invoking its completer machinery, so only the command cache is
        sourced here; ``_scan_path`` later enriches matched names with
        descriptions. Never blocks the collection loop: any failure, missing
        xonsh, or an uninitialised cache yields nothing without raising.
        """
        xsh = _get_xsh()
        if xsh is None:
            return
        try:
            cache = getattr(xsh, "commands_cache", None)
            if cache is None:
                return
            all_commands = getattr(cache, "all_commands", None)
            if all_commands is None:
                return
            # 0.22.x: ``all_commands`` is a property returning a dict of
            # name -> paths. Guard against other shapes (e.g. a callable).
            if not isinstance(all_commands, dict):
                all_commands = dict(all_commands())
            seen: set = set()
            for name in all_commands:
                if not isinstance(name, str):
                    continue
                if not name.strip():
                    continue
                if name.startswith("_") or name in seen:
                    continue
                seen.add(name)
                yield {
                    "name": name,
                    "category": "bin",
                    "description": "",
                    "help": True,
                }
        except Exception:
            return

    def _scan_path(self) -> Iterable[Dict[str, Any]]:
        path = os.environ.get("PATH", "")
        seen_dirs: set = set()
        for raw_dir in path.split(os.pathsep):
            if not raw_dir or raw_dir in seen_dirs:
                continue
            seen_dirs.add(raw_dir)
            try:
                with os.scandir(raw_dir) as it:
                    for e in it:
                        try:
                            if not e.is_file():
                                continue
                            if not os.access(e.path, os.X_OK):
                                continue
                        except OSError:
                            continue
                        name = e.name
                        desc = _COMMAND_DESCRIPTIONS.get(name, "")
                        yield {
                            "name": name,
                            "category": "bin",
                            "description": desc,
                            "help": not bool(desc),
                        }
            except OSError:
                continue

    def _collect_ctx(self) -> Iterable[Dict[str, Any]]:
        xsh = _get_xsh()
        if xsh is None:
            return
        ctx = getattr(xsh, "ctx", None)
        if not isinstance(ctx, dict):
            return
        debug = _is_debug()
        try:
            keys = list(ctx.keys())
        except Exception:
            return
        for k in keys:
            try:
                if not isinstance(k, str):
                    continue
                if k.startswith("_") or k.isupper():
                    continue
                if k in _SYSTEM_VARS:
                    continue
                if any(k.startswith(p) for p in _XONSH_PREFIXES):
                    continue
                v = ctx[k]
            except Exception:
                continue
            if isinstance(v, _SCALAR_TYPES):
                if k in ("XSH", "builtins", "ctx"):
                    continue
                desc = ""
                if debug:
                    desc = repr(v)[:120]
                yield {
                    "name": k,
                    "category": "ctx-var",
                    "description": desc,
                    "help": not bool(desc),
                }
                continue
            if callable(v) and hasattr(v, "__module__"):
                mod = getattr(v, "__module__", "")
                if mod in ("__main__", "<run_path>"):
                    desc = ""
                    if debug:
                        try:
                            doc = (v.__doc__ or "").strip().splitlines()
                            desc = doc[0] if doc else ""
                        except Exception:
                            desc = ""
                    yield {
                        "name": k,
                        "category": "ctx-fn",
                        "description": desc,
                        "help": True,
                    }

    def _collect_aliases(self) -> Iterable[Dict[str, Any]]:
        xsh = _get_xsh()
        if xsh is None:
            return
        aliases = getattr(xsh, "aliases", None)
        if aliases is None or not hasattr(aliases, "items"):
            return
        try:
            items = list(aliases.items())
        except Exception:
            return
        for k, _v in items:
            if not isinstance(k, str):
                continue
            if k.startswith("_"):
                continue
            yield {
                "name": k,
                "category": "alias",
                "description": "",
                "help": True,
            }


# Module-level index shared across callers (lazy first use).
env_index = EnvIndex()


def render_entries(entries: List[Dict[str, Any]], budget: Optional[int] = None) -> str:
    """Render a compact markdown list of env index entries.

    Each line is ``- name - description (category)`` when a description exists,
    else ``- name (category) - use `name --help` / `man name```. When ``budget``
    is given the rendering stops once the cumulative size would exceed it.
    The first line is always rendered even when it alone exceeds the budget
    (never return an empty block); subsequent lines are dropped at the budget.
    """
    lines: List[str] = []
    total = 0
    for e in entries:
        line = _format_entry(e)
        if budget is not None and total + len(line) > budget and lines:
            break
        lines.append(line)
        total += len(line)
    return "\n".join(lines)


def render_suggestions(
    entries: List[Dict[str, Any]], budget: Optional[int] = None
) -> str:
    """Render suggested completions compactly, bounded by ``budget`` chars.

    Thin wrapper over :func:`render_entries`: one entry per line (so a command
    and a ctx helper never share a line), first line always kept even when it
    alone exceeds the budget, subsequent lines dropped at the budget. Defaults
    to :data:`_SUGGESTION_BUDGET` when ``budget`` is None.
    """
    return render_entries(
        entries, budget=budget if budget is not None else _SUGGESTION_BUDGET
    )


def _format_entry(entry: Dict[str, Any]) -> str:
    name = entry.get("name", "")
    cat = entry.get("category", "bin")
    desc = (entry.get("description") or "").strip()
    if desc:
        return f"- {name}: {desc} ({cat})"
    return f"- {name} ({cat}): use `{name} --help` / `man {name}`"
