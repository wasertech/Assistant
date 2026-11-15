"""Programmatic search-result objects injected into the session.

``execute_search_conversation`` / ``execute_memory_search`` currently dump
their matches as a flat text block into the transcript. This module provides
structured ``__conversation__`` / ``__memory__`` objects the user (and the
agent) can refine, paginate, display and fetch full text from — without
re-polling the tools or dumping raw JSON into the context.

The objects are plain Python; all heavy imports (rich, store, tools) happen
lazily inside methods so importing this module stays cheap and free of the
circular-import traps that a top-level import of ``assistant.tools`` would
cause (``tools.py`` imports this module at module scope).
"""

from typing import Any, Dict, List, Optional


def _inject(name: str, obj: "SearchResult") -> None:
    """Write ``obj`` into the live xonsh session context (best-effort)."""
    try:
        from xonsh.built_ins import XSH

        XSH.ctx[name] = obj
    except Exception:
        pass  # no xonsh session (e.g. headless tests) — injection is best-effort


class SearchResult:
    """Base class for structured search results.

    Attributes
    ----------
    query : str
        The search query that produced these results.
    rows : list
        The structured result rows (dicts).
    total : int
        Number of rows in this result page.
    offset : int
        Pagination offset the page was fetched at.

    Subclasses add tool-specific accessors (``conversation``, ``read``) and
    a richer ``display`` render.
    """

    _VAR = "__result__"

    def __init__(self, result_dict: dict):
        self._results = result_dict
        self.query = result_dict.get("query", "")
        self.rows = result_dict.get("results", []) or []
        self.total = len(self.rows)
        self.offset = result_dict.get("offset", 0)

    def __len__(self) -> int:
        return self.total

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.total} result(s) for {self.query!r}>"

    def __str__(self) -> str:
        # Short summary only — never dump row content into the transcript.
        return (
            f"{type(self).__name__} for {self.query!r}: {self.total} result(s) "
            f"(offset {self.offset}). Use .display() to render, .refine() to "
            f"re-search."
        )

    def display(self, console=None) -> Any:
        """Render a summary panel of the rows.

        Prints via ``console`` (a fresh ``rich.console.Console`` when omitted)
        and returns the Rich Panel so callers can also embed it.
        """
        from rich.console import Console
        from rich.panel import Panel
        from rich.text import Text

        parts = [Text(str(r), style="dim") for r in self.rows[:20]]
        if len(self.rows) > 20:
            parts.append(Text(f"... {len(self.rows) - 20} more", style="dim italic"))
        panel = Panel(
            Text("\n".join(str(p) for p in parts) or "(no results)"),
            title=Text(f"{type(self).__name__}: {self.query!r}"),
            border_style="cyan",
        )
        (console or Console()).print(panel)
        return panel


class ConversationSearchResult(SearchResult):
    """Results of ``search_conversation``, injected as ``__conversation__``."""

    _VAR = "__conversation__"

    def conversation(self, conversation_id: str) -> List[Dict[str, Any]]:
        """Fetch every recorded step of a conversation, as dicts.

        Wraps ``TraceStore.list_steps`` (ORDER BY step ASC) so callers can
        walk the full transcript of a matched conversation programmatically.
        """
        from assistant.traces.store import get_store

        return [s.to_dict() for s in get_store().list_steps(conversation_id)]

    def refine(self, query: str, **kwargs) -> "ConversationSearchResult":
        """Re-run the conversation search with a new query (or params).

        Re-injects the freshly built object as ``__conversation__`` and
        returns it, so chained refinements stay in sync with the session.
        """
        from assistant.tools import execute_search_conversation

        args = {"query": query}
        args.update(kwargs)
        res = execute_search_conversation(args)
        obj = ConversationSearchResult(
            {
                "query": query,
                "results": res.get("results", []),
                "offset": args.get("offset", 0),
            }
        )
        _inject(self._VAR, obj)
        return obj

    def display(self, console=None) -> Any:
        """Render the matched exchanges (question once, steps distinct)."""
        from rich.console import Console, Group
        from rich.panel import Panel
        from rich.text import Text

        from assistant.display import get_display_config

        parts: List[Text] = []
        for r in self.rows[:20]:
            when = r.get("created_at") or ""
            conv = r.get("conversation_id") or ""
            step = r.get("step")
            head = " · ".join(x for x in (f"step {step}", conv, when) if x)
            parts.append(Text(head, style="bold"))
            if r.get("assistant"):
                parts.append(Text(f"  {r['assistant']}", style="dim"))
            parts.append(Text(""))
        if len(self.rows) > 20:
            parts.append(Text(f"... {len(self.rows) - 20} more", style="dim italic"))
        panel = Panel(
            Group(*parts) if parts else Text("(no results)"),
            title=Text(
                "Conversation Search", style=f"bold {get_display_config().web_color}"
            ),
            border_style=get_display_config().web_color,
            padding=(0, 1),
        )
        (console or Console()).print(panel)
        return panel


class MemorySearchResult(SearchResult):
    """Results of ``memory_search``, injected as ``__memory__``."""

    _VAR = "__memory__"

    def __init__(self, result_dict: dict):
        super().__init__(result_dict)
        self.scope = result_dict.get("scope", "global")

    def read(self, memory_id: int) -> Optional[Dict[str, Any]]:
        """Fetch a single memory row's full (untruncated) content.

        Only meaningful for the global scope: project-scope memories have no
        stable rowid (index-only), so this returns ``None`` there.
        """
        if self.scope != "global":
            return None
        from assistant.traces.store import get_store

        return get_store().memory_get_by_id(memory_id, scope="global")

    def refine(self, query: str, **kwargs) -> "MemorySearchResult":
        """Re-run the memory search with a new query (or params).

        Re-injects the freshly built object as ``__memory__`` and returns it.
        """
        from assistant.tools import execute_memory_search

        args = {"query": query, "scope": self.scope}
        args.update(kwargs)
        res = execute_memory_search(args)
        obj = MemorySearchResult(
            {
                "query": query,
                "results": res.get("results", []),
                "offset": args.get("offset", 0),
                "scope": args.get("scope", "global"),
            }
        )
        _inject(self._VAR, obj)
        return obj

    def display(self, console=None) -> Any:
        """Render the memories as a clean list."""
        from rich.console import Console, Group
        from rich.panel import Panel
        from rich.text import Text

        from assistant.display import get_display_config

        parts: List[Text] = []
        for e in self.rows[:20]:
            content = e.get("content", "")
            meta = " · ".join(
                x for x in (str(e.get("id", "")), e.get("ts", "")) if x
            )
            parts.append(Text(content, style="dim"))
            if meta:
                parts.append(Text(f"  [{meta}]", style="bold dim"))
            parts.append(Text(""))
        if len(self.rows) > 20:
            parts.append(Text(f"... {len(self.rows) - 20} more", style="dim italic"))
        panel = Panel(
            Group(*parts) if parts else Text("(no results)"),
            title=Text(
                "Memory Search", style=f"bold {get_display_config().memory_color}"
            ),
            border_style=get_display_config().memory_color,
            padding=(0, 1),
        )
        (console or Console()).print(panel)
        return panel
