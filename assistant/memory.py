import json
from pathlib import Path
from typing import Any, Dict, List

from assistant import projectfile


class SimpleJSONMemory:
    """A lightweight persistent memory replacing the heavy mem0ai implementation.

    Supports two scopes:

    * ``global``  - the JSON list at ``filepath`` (the historical behavior).
    * ``project`` - the ``memories`` array inside the current directory's
      ``.Assistant.toml`` (free-form TOML; only the ``memories`` key is ours).

    Reading from the project scope never creates the file; writing on the
    project scope does (only then).
    """

    def __init__(self, filepath: str = "~/.assistant/memory.json"):
        self.filepath = Path(filepath).expanduser()
        self.filepath.parent.mkdir(parents=True, exist_ok=True)
        if not self.filepath.exists():
            self.filepath.write_text("[]")

    # TODO(memory-v2): real index in SQLite (assistant.db, FTS5 keyword search) + optional local embeddings; metadata (timestamp, source, status); smart cap (plan Phase 4)
    def search(
        self,
        query: str,
        user_id: str = "anonymous",
        limit: int = 5,
        scope: str = "global",
    ) -> Dict[str, Any]:
        """Search memory. ``scope='global'`` returns the most recent entries;
        ``scope='project'`` does case-insensitive substring matching against the
        tokens of ``query`` over the project's ``memories`` array."""
        if scope == "project":
            return self._search_project(query, limit)
        try:
            content = self.filepath.read_text()
            data = json.loads(content) if content else []
            # Keep things simple for immediate startup: return the most recent memories
            memories = data[-limit:] if data else []
            return {"results": [{"content": m} for m in memories]}
        except Exception as e:
            print(f"Memory parse error: {e}")
            return {"results": []}

    def _search_project(self, query: str, limit: int) -> Dict[str, Any]:
        # Never create the file: project_memories uses projectfile.read.
        memories = projectfile.project_memories()
        if not memories:
            return {"results": []}
        tokens = [t.lower() for t in query.lower().split() if t]
        matches = []
        if not tokens:
            matches = list(memories)
        else:
            for m in memories:
                low = m.lower()
                if any(t in low for t in tokens):
                    matches.append(m)
        # Mirror global semantics: newest last, capped by limit (most recent kept).
        matches = matches[-limit:] if limit and len(matches) > limit else matches
        return {"results": [{"content": m} for m in matches]}

    def add(
        self,
        messages: List[Dict[str, Any]],
        user_id: str = "anonymous",
        scope: str = "global",
    ) -> None:
        """Add the latest user-assistant exchange to memory.

        The extraction logic (last user:/assistant: exchange) is shared by both
        scopes; only the store differs."""
        exchange = self._extract_exchange(messages)
        if not exchange:
            return
        if scope == "project":
            try:
                memories = projectfile.project_memories()
                memories.append(exchange)
                projectfile.set_project_memories(None, memories)
            except Exception as e:
                # Never swallow silently: a memory add that does not store
                # anything and says nothing is misleading (e.g. tomli_w
                # missing on the project scope).
                print(f"Project memory add error: {e}")
                raise
            return
        try:
            content = self.filepath.read_text()
            data = json.loads(content) if content else []
            if not isinstance(data, list):
                data = []
            data.append(exchange)
            # Keep only last 100 exchanges
            if len(data) > 100:
                data = data[-100:]
            self.filepath.write_text(json.dumps(data, indent=2))
        except Exception:
            pass

    @staticmethod
    def _extract_exchange(messages: List[Dict[str, Any]]) -> str:
        """Build the text appended for one exchange (shared by both scopes).

        A single message (the ``memory add X`` shell command or the
        ``memory_add`` tool) is stored verbatim: no ``role:`` prefix, so both
        paths produce the exact same text. A real user/assistant exchange
        keeps the ``role:`` prefix for readability (only the last 3 messages).
        """
        if len(messages) == 1:
            content_msg = messages[0].get("content")
            if content_msg:
                return str(content_msg)
            return ""
        exchange_parts = []
        for msg in messages[-3:]:  # At most grab the immediate context
            role = msg.get("role", "unknown")
            content_msg = msg.get("content")
            if content_msg and role in ["user", "assistant"]:
                exchange_parts.append(f"{role}: {content_msg}")
        return "\n".join(exchange_parts) if exchange_parts else ""

    def get_all(self, scope: str = "global") -> List[str]:
        """Return all stored memories."""
        if scope == "project":
            return projectfile.project_memories()
        try:
            content = self.filepath.read_text()
            data = json.loads(content) if content else []
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def count(self, scope: str = "global") -> int:
        """Return the number of stored memories."""
        return len(self.get_all(scope=scope))

    def clear(self, scope: str = "global") -> None:
        """Clear all stored memories."""
        if scope == "project":
            projectfile.set_project_memories(None, [])
            return
        self.filepath.write_text("[]")


# Create a singleton instance to replace the old mem0 memory instance
memory = SimpleJSONMemory()
