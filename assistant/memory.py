import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from assistant import projectfile
from assistant.natural_language.kernel.directives import (
    DIRECTIVE_PREFIX,
    extract_new_prompt_input,
    is_new_prompt_event,
)

#: The default path for the legacy JSON memory file. The singleton checks
#: whether its filepath equals this constant to decide between the SQLite
#: backend and the JSON backend. Tests that construct their own instances
#: with a ``tmp_path``-based filepath stay on the JSON backend.
DEFAULT_MEMORY_PATH = "~/.assistant/memory.json"


def _is_debug() -> bool:
    return os.environ.get("DEBUG", "false").lower() == "true"


def _get_mem_store():
    """Return the shared ``TraceStore`` singleton for memory operations."""
    from assistant.traces.store import get_store

    return get_store()


def _get_config():
    """Lazily load config for ``max_entries`` / ``embed_model``."""
    from assistant.config import get_config

    return get_config()


class SimpleJSONMemory:
    """A lightweight persistent memory replacing the heavy mem0ai implementation.

    Supports two scopes:

    * ``global``  - backed by **SQLite** (``assistant.db`` memory table) when
      ``filepath`` is the default singleton path; otherwise by the JSON file
      at ``filepath`` (test compatibility).
    * ``project`` - the ``memories`` array inside the current directory's
      ``.Assistant.toml`` (free-form TOML; only the ``memories`` key is ours).

    Reading from the project scope never creates the file; writing on the
    project scope does (only then).
    """

    _USE_SQLITE = False

    def __init__(self, filepath: str = DEFAULT_MEMORY_PATH):
        resolved = Path(filepath).expanduser()
        self.filepath = resolved
        # The singleton uses SQLite; every other filepath (tests) uses JSON.
        self._use_sqlite = bool(resolved == Path(DEFAULT_MEMORY_PATH).expanduser())
        if not self._use_sqlite:
            self.filepath.parent.mkdir(parents=True, exist_ok=True)
            if not self.filepath.exists():
                self.filepath.write_text("[]")

    def search(
        self,
        query: str,
        user_id: str = "anonymous",
        limit: int = 5,
        scope: str = "global",
        offset: int = 0,
        max_chars: int = 0,
    ) -> Dict[str, Any]:
        if scope == "project":
            return self._search_project(query, limit, max_chars)
        if self._use_sqlite:
            try:
                store = _get_mem_store()
                results = store.memory_search(
                    query, scope="global", limit=limit,
                    offset=offset, max_chars=max_chars,
                )
                return {
                    "results": [
                        {
                            "id": r["id"],
                            "content": r["content"],
                            "ts": r["ts"],
                        }
                        for r in results
                    ]
                }
            except Exception as e:
                if _is_debug():
                    sys.stderr.write(f"[DEBUG] memory search (sqlite) failed: {e}\n")
                return self._search_json_backup(query, limit)
        try:
            content = self.filepath.read_text()
            data = json.loads(content) if content else []
            memories = data[-limit:] if data else []
            return {"results": [{"content": m} for m in memories]}
        except Exception as e:
            if _is_debug():
                sys.stderr.write(f"[DEBUG] memory search (json) failed: {e}\n")
            return {"results": []}

    def rows(self, scope: str = "global", limit: Optional[int] = None):
        """Newest-first rows exposing the SQLite rowid (for ``memory`` screens).

        Global scope returns ``[{\"id\", \"content\", \"ts\"}]`` so both the human
        ``memory list`` and the LLM can resolve the ``rowid`` accepted by
        ``memory delete``. Project scope returns ``{\"id\": index, \"content\"}``
        (no persistent rowid, index only).
        """
        if scope == "project":
            proj = projectfile.project_memories()
            return [{"id": i, "content": m} for i, m in enumerate(reversed(proj))]
        if self._use_sqlite:
            try:
                cfg = _get_config()
                max_entries = getattr(cfg, "memory_max_entries", None) or 100
                if max_entries <= 0:
                    max_entries = limit if limit else None
                store = _get_mem_store()
                return store.memory_get_all(
                    scope="global", limit=max_entries if max_entries else None
                )
            except Exception as e:
                if _is_debug():
                    sys.stderr.write(f"[DEBUG] memory rows (sqlite) failed: {e}\n")
                return []
        content = self.filepath.read_text()
        data = json.loads(content) if content else []
        if not isinstance(data, list):
            return []
        newest = list(reversed(data))
        if limit:
            newest = newest[: int(limit)]
        return [{"id": i, "content": m} for i, m in enumerate(newest)]

    def _search_json_backup(self, query: str, limit: int) -> Dict[str, Any]:
        """Degraded read-only fallback when SQLite is unavailable.

        Reads the legacy JSON file (preserved as a backup after migration).
        On any error (unreadable file, bad JSON) it returns ``{"results": []}``
        rather than raising, so the callers above never surface a crash in the
        degraded path.
        """
        try:
            path = self._legacy_json_path()
            if not path or not path.exists():
                return {"results": []}
            content = path.read_text()
            data = json.loads(content) if content else []
            memories = data[-limit:] if data else []
            return {"results": [{"content": m} for m in memories]}
        except Exception as e:
            if _is_debug():
                sys.stderr.write(
                    f"[DEBUG] memory search (json backup fallback) failed: {e}\n"
                )
            return {"results": []}

    @staticmethod
    def _legacy_json_path() -> Optional[Path]:
        """The legacy ``~/.assistant/memory.json`` path for the global scope.

        Resolved from the current ``ASSISTANT_PATH`` (patched in tests) so it
        matches where the SQLite migration reads from.
        """
        from assistant import ASSISTANT_PATH

        if not ASSISTANT_PATH:
            return None
        return Path(ASSISTANT_PATH) / "memory.json"

    def _search_project(
        self, query: str, limit: int, max_chars: int = 0
    ) -> Dict[str, Any]:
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
        matches = matches[-limit:] if limit and len(matches) > limit else matches
        if max_chars and max_chars > 0:
            matches = [m[:max_chars] for m in matches]
        return {"results": [{"content": m} for m in matches]}

    def add(
        self,
        messages: List[Dict[str, Any]],
        user_id: str = "anonymous",
        scope: str = "global",
    ) -> None:
        exchange = self._extract_exchange(messages)
        if not exchange:
            return
        if scope == "project":
            try:
                memories = projectfile.project_memories()
                memories.append(exchange)
                projectfile.set_project_memories(None, memories)
            except Exception as e:
                sys.stderr.write(f"Project memory add error: {e}\n")
                raise
            return
        if self._use_sqlite:
            try:
                store = _get_mem_store()
                store.memory_add(
                    content=exchange,
                    scope="global",
                    source=self._classify_source(messages),
                )
            except Exception as e:
                sys.stderr.write(f"Global memory add error (SQLite): {e}\n")
                raise
            return
        try:
            content = self.filepath.read_text()
            data = json.loads(content) if content else []
            if not isinstance(data, list):
                data = []
            data.append(exchange)
            if len(data) > 100:
                data = data[-100:]
            self.filepath.write_text(json.dumps(data, indent=2))
        except Exception:
            pass

    def end_of_conversation_reflection(
        self,
        conversation: List[Dict[str, Any]],
        agent_client=None,
    ) -> None:
        """Trigger memory management + self-reflection at end of conversation.

        Called after a period of inactivity (3 min idle) to consolidate
        what was learned. Uses the memory agent to generate a meaningful
        reflection and store it via memory_add.

        Args:
            conversation: The conversation history (list of message dicts).
            agent_client: Optional AgentClient for invoking the memory agent.
                If None, falls back to a simple heuristic summary.
        """
        if not conversation or len(conversation) < 2:
            return

        # Build a summary of the conversation for the reflection prompt.
        summary_parts = []
        for msg in conversation[-10:]:  # Last 10 messages for context
            role = msg.get("role", "unknown")
            content = msg.get("content", "")
            if content:
                summary_parts.append(f"{role}: {content[:200]}")
        conversation_summary = "\n".join(summary_parts)

        if not conversation_summary:
            return

        # If we have an agent client, use the memory agent to generate
        # and store a meaningful reflection.
        if agent_client is not None:
            try:
                orch = agent_client.orchestrator
                if orch and "memory" in orch.agents:
                    memory_agent = orch.agents["memory"]
                    prompt = (
                        "Reflect on this conversation and store any important "
                        "information, decisions, or learnings using memory_add.\n\n"
                        f"Conversation summary:\n{conversation_summary}\n\n"
                        "What should be remembered from this conversation?"
                    )
                    memory_agent.chat(prompt, user_id="anonymous")
                    return
            except Exception as e:
                if _is_debug():
                    sys.stderr.write(f"Memory agent reflection failed: {e}\n")
                # Fall through to heuristic

        # Fallback: simple heuristic summary (no LLM call).
        reflection = (
            f"Conversation reflection: {len(conversation)} messages exchanged. "
            f"Topics: {conversation_summary[:500]}"
        )

        try:
            self.add(
                messages=[{"role": "system", "content": reflection}],
                scope="global",
            )
        except Exception as e:
            if _is_debug():
                sys.stderr.write(f"End-of-conversation reflection error: {e}\n")

    @staticmethod
    def _classify_source(messages: List[Dict[str, Any]]) -> str:
        """Classify the source role for a memory entry."""
        if not messages:
            return "user"
        last = messages[-1]
        return last.get("role", "user") if isinstance(last, dict) else "user"

    @staticmethod
    def _extract_exchange(messages: List[Dict[str, Any]]) -> str:
        if len(messages) == 1:
            content_msg = messages[0].get("content")
            if not content_msg:
                return ""
            # §5 "New Prompt" framing wraps raw input in protocol text;
            # store the raw input, never the wrapper.
            if is_new_prompt_event(content_msg):
                return extract_new_prompt_input(content_msg)
            return str(content_msg)
        exchange_parts = []
        for msg in messages[-3:]:
            role = msg.get("role", "unknown")
            content_msg = msg.get("content")
            if not content_msg:
                continue
            # Skip protocol directives (role "user" carrying the system
            # directive prefix); they are metadata, not conversation.
            if role == "user" and str(content_msg).startswith(DIRECTIVE_PREFIX):
                continue
            if role in ["user", "assistant"]:
                # §5 "New Prompt" framing wraps raw input; store the raw input.
                if role == "user" and is_new_prompt_event(content_msg):
                    content_msg = extract_new_prompt_input(content_msg)
                exchange_parts.append(f"{role}: {content_msg}")
        return "\n".join(exchange_parts) if exchange_parts else ""

    def get_all(self, scope: str = "global") -> List[str]:
        if scope == "project":
            return projectfile.project_memories()
        if self._use_sqlite:
            try:
                cfg = _get_config()
                max_entries = getattr(cfg, "memory_max_entries", None) or 100
                store = _get_mem_store()
                rows = store.memory_get_all(scope="global", limit=int(max_entries))
                return [r["content"] for r in rows]
            except Exception as e:
                if _is_debug():
                    sys.stderr.write(f"[DEBUG] memory get_all (sqlite) failed: {e}\n")
                return []
        try:
            content = self.filepath.read_text()
            data = json.loads(content) if content else []
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def count(self, scope: str = "global") -> int:
        if scope == "project":
            return len(projectfile.project_memories())
        if self._use_sqlite:
            try:
                store = _get_mem_store()
                return store.memory_count(scope="global")
            except Exception as e:
                if _is_debug():
                    sys.stderr.write(f"[DEBUG] memory count (sqlite) failed: {e}\n")
                return 0
        return len(self.get_all(scope=scope))

    def clear(self, scope: str = "global") -> None:
        if scope == "project":
            projectfile.set_project_memories(None, [])
            return
        if self._use_sqlite:
            try:
                store = _get_mem_store()
                store.memory_clear(scope="global")
            except Exception as e:
                sys.stderr.write(f"Global memory clear error (SQLite): {e}\n")
                raise
            return
        self.filepath.write_text("[]")

    def delete(self, rowid: int, scope: str = "global") -> bool:
        """Delete a specific memory entry by rowid.

        For the SQLite backend this is a soft-delete (status='deleted').
        For the JSON backend (tests only) this is a best-effort removal by
        list index (no-op if out of range).
        """
        if scope == "project":
            memories = projectfile.project_memories()
            # rows(scope="project") maps id = index over the REVERSED list, so
            # rowid 0 is the newest entry (the last element).
            if rowid < 0 or rowid >= len(memories):
                return False
            memories.pop(len(memories) - 1 - rowid)
            projectfile.set_project_memories(None, memories)
            return True
        if scope != "global":
            raise ValueError("delete() only supports scope='global'")
        if self._use_sqlite:
            try:
                store = _get_mem_store()
                return store.memory_delete(rowid)
            except Exception as e:
                sys.stderr.write(f"Global memory delete error (SQLite): {e}\n")
                raise
        try:
            content = self.filepath.read_text()
            data = json.loads(content) if content else []
            if not isinstance(data, list) or rowid < 0 or rowid >= len(data):
                return False
            data.pop(rowid)
            self.filepath.write_text(json.dumps(data, indent=2))
            return True
        except Exception:
            return False


memory = SimpleJSONMemory()
