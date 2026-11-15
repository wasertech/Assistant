"""SQLite-backed trace store (Phase 1).

One ``TraceStore`` instance owns the ``assistant.db`` connection. The default
database path is resolved lazily from ``assistant.ASSISTANT_PATH`` (tests
inject a ``db_path`` directly). Every public method serializes through a
``threading.Lock``: the connection is shared across threads and unguarded
concurrent reads/writes corrupt it (InterfaceError / JSONDecodeError). The
connection runs in WAL mode so an interrupted assistant never corrupts the
store.
"""

import datetime
import json
import os
import random
import sqlite3
import sys
import threading
from typing import Any, Dict, List, Optional

from assistant.traces.schema import Conversation, Step

_SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    model TEXT,
    subject TEXT
);

CREATE TABLE IF NOT EXISTS steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    step INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    model TEXT,
    execution TEXT,
    status TEXT,
    payload TEXT NOT NULL,
    UNIQUE(conversation_id, step)
);

CREATE INDEX IF NOT EXISTS idx_steps_conv_step ON steps(conversation_id, step);
CREATE INDEX IF NOT EXISTS idx_steps_status ON steps(status);
CREATE INDEX IF NOT EXISTS idx_steps_model ON steps(model);
CREATE INDEX IF NOT EXISTS idx_steps_created ON steps(created_at);

-- FTS5 index initialized in Phase 1 but only populated/queried in Phase 4.
CREATE VIRTUAL TABLE IF NOT EXISTS steps_fts USING fts5(
    payload,
    content='steps',
    content_rowid='id'
);
-- Keep steps_fts in sync as steps are added/updated/removed (mirrors the
-- memory_fts triggers below). Rows present before the index is first built
-- are back-filled via the FTS 'rebuild' command in ``_ensure_steps_fts``.
CREATE TRIGGER IF NOT EXISTS steps_ai AFTER INSERT ON steps BEGIN
    INSERT INTO steps_fts(rowid, payload)
    SELECT new.id, new.payload;
END;
CREATE TRIGGER IF NOT EXISTS steps_ad AFTER DELETE ON steps BEGIN
    INSERT INTO steps_fts(steps_fts, rowid, payload)
    VALUES ('delete', old.id, old.payload);
END;
CREATE TRIGGER IF NOT EXISTS steps_au AFTER UPDATE ON steps BEGIN
    INSERT INTO steps_fts(steps_fts, rowid, payload)
    VALUES ('delete', old.id, old.payload);
    INSERT INTO steps_fts(rowid, payload)
    SELECT new.id, new.payload;
END;

-- Phase 4: persistent memory table sharing the same DB/lock/WAL as the
-- traces. ``content`` is the stored text, ``scope`` separates global/project
-- memories (project still lives in .Assistant.toml, this column is reserved
-- for global-only rows here), ``source`` records who stored it, ``status``
-- supports soft-delete (active/archived/deleted), ``embedding`` is a nullable
-- BLOB staged for Phase 6 semantic search.
CREATE TABLE IF NOT EXISTS memory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope TEXT NOT NULL DEFAULT 'global',
    content TEXT NOT NULL,
    source TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    ts TEXT NOT NULL,
    embedding BLOB
);

CREATE INDEX IF NOT EXISTS idx_memory_scope_ts ON memory(scope, ts);
CREATE INDEX IF NOT EXISTS idx_memory_status ON memory(status);

-- External-content FTS5 mirror of memory.content. Soft-deleted rows
-- (status='deleted') are kept out of the index by the triggers below.
CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
    content,
    content='memory',
    content_rowid='id',
    tokenize='unicode61'
);

-- Keep memory_fts in sync with memory. Inserts index non-deleted rows;
-- updates delete then re-insert (so content edits re-rank and soft-deletes
-- drop from the index); deletes remove the entry. Using the 'delete' control
-- row keeps the FTS postings accurate for external-content tables.
CREATE TRIGGER IF NOT EXISTS memory_ai AFTER INSERT ON memory BEGIN
    INSERT INTO memory_fts(rowid, content)
    SELECT new.id, new.content WHERE new.status != 'deleted';
END;
CREATE TRIGGER IF NOT EXISTS memory_ad AFTER DELETE ON memory BEGIN
    INSERT INTO memory_fts(memory_fts, rowid, content)
    VALUES ('delete', old.id, old.content);
END;
CREATE TRIGGER IF NOT EXISTS memory_au AFTER UPDATE ON memory BEGIN
    INSERT INTO memory_fts(memory_fts, rowid, content)
    VALUES ('delete', old.id, old.content);
    INSERT INTO memory_fts(rowid, content)
    SELECT new.id, new.content WHERE new.status != 'deleted';
END;
"""


def _is_debug() -> bool:
    return os.environ.get("DEBUG", "false").lower() == "true"


def _debug(msg: str) -> None:
    if _is_debug():
        sys.stderr.write(f"[DEBUG] {msg}\n")


# conversations SELECT with the step count computed on read (kept accurate as
# steps are appended, including regen rows).
_CONV_SELECT = """
SELECT c.id, c.created_at, c.status, c.model, c.subject,
       (SELECT COUNT(*) FROM steps s WHERE s.conversation_id = c.id) AS n_steps
FROM conversations c
"""


def _new_conv_id() -> str:
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    random_suffix = "".join(random.choices("abcdefghijklmnopqrstuvwxyz0123456789", k=6))
    return f"conv_{timestamp}_{random_suffix}"


def _now_iso() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _row_to_conversation(row: sqlite3.Row) -> Conversation:
    return Conversation(
        id=row["id"],
        created_at=row["created_at"],
        status=row["status"],
        model=row["model"],
        n_steps=row["n_steps"] or 0,
        subject=row["subject"],
    )


def _snippet(text: Any, limit: int = 400) -> str:
    """Collapse whitespace and truncate a message for a search result."""
    if not text:
        return ""
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[:limit] + "…"


def _truncate(text: Any, limit: int) -> str:
    """Truncate text to ``limit`` chars, appending an ellipsis if cut.

    Unlike ``_snippet`` this preserves the original whitespace/newlines; a
    non-positive ``limit`` means "no truncation".
    """
    if not text:
        return ""
    s = str(text)
    if limit <= 0 or len(s) <= limit:
        return s
    return s[:limit] + "…"


class TraceStore:
    """Lazy-opening SQLite store for conversations and steps."""

    def __init__(self, db_path: Optional[str] = None):
        self._db_path = db_path
        self._conn: Optional[sqlite3.Connection] = None
        self._lock = threading.Lock()
        self._open_lock = threading.Lock()
        # FTS5 availability, probed at open time. Defaults to True so a store
        # whose connection is never opened still answers optimistically.
        self._fts5_ok = True
        # Whether the steps_fts conversation-search index has been built for
        # this connection. Lazy: only a search triggers the one-shot rebuild.
        self._steps_fts_built = False
        self._migrated = False

    # -- connection management ------------------------------------------------

    def _default_db_path(self) -> str:
        from assistant import ASSISTANT_PATH

        return os.path.join(ASSISTANT_PATH, "assistant.db")

    def _ensure_open(self) -> None:
        if self._conn is not None:
            return
        with self._open_lock:
            if self._conn is not None:
                return
            path = self._db_path or self._default_db_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            conn = sqlite3.connect(path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(_SCHEMA)
            self._conn = conn
            try:
                conn.execute("SELECT fts5(NULL)").fetchone()
                self._fts5_ok = True
            except sqlite3.Error:
                self._fts5_ok = False
            # Lazy one-shot import of the legacy JSON memory file into the
            # ``memory`` table. The connection is set before the migration so
            # ``_migrate_json_memory`` can use ``self._conn``.
            self._migrate_json_memory()

    def close(self) -> None:
        """Close the underlying connection (used by tests/cleanup)."""
        with self._open_lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except sqlite3.Error:
                    pass
                self._conn = None
            # Reopening (possibly at another path, e.g. tests) must re-attempt
            # the one-shot JSON migration; the COUNT guard keeps it idempotent.
            self._migrated = False

    # -- memory (Phase 4) ------------------------------------------------------
    #
    # The legacy global memory JSON (~/.assistant/memory.json) is now backed by
    # the ``memory`` table of the shared store. Methods are prefixed with
    # ``memory_`` so they cannot collide with the conversations/steps API.

    def memory_add(
        self,
        content: str,
        scope: str = "global",
        source: str = "user",
        status: str = "active",
        embedding: Optional[bytes] = None,
    ) -> int:
        """Insert one memory row and return its rowid. No hard cap here."""
        self._ensure_open()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO memory (scope, content, source, status, ts, embedding)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (scope, content, source, status, _now_iso(), embedding),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def memory_search(
        self,
        query: str,
        scope: str = "global",
        limit: int = 5,
        offset: int = 0,
        max_chars: int = 0,
        include_deleted: bool = False,
    ) -> List[Dict[str, Any]]:
        """FTS5 keyword search over ``memory``.

        Returns ``[{"id": ..., "content": ..., "ts": ...}]`` ordered by
        relevance then recency. An empty query returns the most recent rows of
        the scope (preserves the historical ``data[-limit:]`` behavior).

        Each whitespace-separated word of the query is matched independently
        (OR of FTS5 prefix terms), so a multi-word query hits any memory
        containing *any* of the words — not only the exact contiguous phrase —
        and stems/inflections match too (``"action"*`` finds ``"actions"``).
        bm25 ranks memories matching more words first. ``offset`` skips the
        first N results (pagination) and ``max_chars`` truncates each memory's
        ``content`` (0 = no truncation). If the FTS index is unavailable or the
        MATCH expression is rejected, a per-word ``LIKE`` scan over ``memory``
        is used as a degraded fallback (never raises for a bad query).
        """
        self._ensure_open()
        if not query or not query.strip():
            return self.memory_recent(scope=scope, limit=limit)
        fts_deleted = "" if include_deleted else "AND m.status != 'deleted'"
        like_deleted = "" if include_deleted else "AND status != 'deleted'"
        if self._fts5_ok:
            try:
                with self._lock:
                    rows = self._conn.execute(
                        "SELECT m.id, m.content, m.ts FROM memory_fts f"
                        " JOIN memory m ON m.id = f.rowid"
                        f" WHERE m.scope = ? {fts_deleted} AND memory_fts MATCH ?"
                        " ORDER BY rank, m.ts DESC, m.id DESC LIMIT ? OFFSET ?",
                        (scope, self._fts5_prefix_terms(query), int(limit), int(offset)),
                    ).fetchall()
                results = [dict(r) for r in rows]
                if max_chars > 0:
                    for r in results:
                        r["content"] = _truncate(r.get("content"), max_chars)
                return results
            except sqlite3.Error:
                pass  # fall through to LIKE
        words = [w for w in query.split() if w]
        like_clause = " OR ".join(["content LIKE ?"] * len(words))
        like_params = [f"%{w}%" for w in words]
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, content, ts FROM memory"
                f" WHERE scope = ? AND ({like_clause}) {like_deleted}"
                " ORDER BY ts DESC, id DESC LIMIT ? OFFSET ?",
                [scope, *like_params, int(limit), int(offset)],
            ).fetchall()
        results = [dict(r) for r in rows]
        if max_chars > 0:
            for r in results:
                r["content"] = _truncate(r.get("content"), max_chars)
        return results

    def memory_recent(
        self, scope: str = "global", limit: int = 5
    ) -> List[Dict[str, Any]]:
        """Most recent non-deleted rows of a scope (newest first)."""
        self._ensure_open()
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, content, ts FROM memory"
                " WHERE scope = ? AND status != 'deleted'"
                " ORDER BY ts DESC, id DESC LIMIT ?",
                (scope, int(limit)),
            ).fetchall()
        return [dict(r) for r in rows]

    def memory_get_all(
        self,
        scope: str = "global",
        limit: Optional[int] = None,
        include_deleted: bool = False,
    ) -> List[Dict[str, Any]]:
        """Rows of a scope, newest first, capped by ``limit``.

        By default only non-deleted rows are returned. Pass ``include_deleted=True``
        to include soft-deleted rows (status='deleted').
        """
        self._ensure_open()
        if limit is None:
            limit = 100
        deleted_filter = "" if include_deleted else "AND status != 'deleted'"
        with self._lock:
            rows = self._conn.execute(
                f"SELECT id, content, ts FROM memory"
                f" WHERE scope = ? {deleted_filter}"
                " ORDER BY ts DESC, id DESC LIMIT ?",
                (scope, int(limit)),
            ).fetchall()
        return [dict(r) for r in rows]

    def memory_get_by_id(
        self, memory_id: int, scope: str = "global"
    ) -> Optional[Dict[str, Any]]:
        """Fetch a single memory row by id (full, untruncated content).

        Returns ``None`` when no row matches ``(id, scope)``.
        """
        self._ensure_open()
        with self._lock:
            row = self._conn.execute(
                "SELECT id, content, ts FROM memory WHERE id = ? AND scope = ?",
                (int(memory_id), scope),
            ).fetchone()
        return dict(row) if row else None

    def memory_count(self, scope: str = "global") -> int:
        """Total non-deleted rows of a scope (exact, ignores any soft cap)."""
        self._ensure_open()
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS c FROM memory"
                " WHERE scope = ? AND status != 'deleted'",
                (scope,),
            ).fetchone()
        return int(row["c"])

    def memory_clear(self, scope: str = "global") -> None:
        """Soft-delete every non-deleted row of a scope (history preserved)."""
        self._ensure_open()
        with self._lock:
            self._conn.execute(
                "UPDATE memory SET status = 'deleted'"
                " WHERE scope = ? AND status != 'deleted'",
                (scope,),
            )
            self._conn.commit()

    def memory_delete(self, rowid: int) -> bool:
        """Soft-delete one memory row by id; True if a live row was removed."""
        self._ensure_open()
        with self._lock:
            cur = self._conn.execute(
                "UPDATE memory SET status = 'deleted'"
                " WHERE id = ? AND status != 'deleted'",
                (int(rowid),),
            )
            self._conn.commit()
            return cur.rowcount > 0

    @staticmethod
    def _fts5_prefix_terms(query: str) -> str:
        """Turn free text into an FTS5 OR-of-prefix-terms query (no MATCH injection).

        Each whitespace-separated word becomes a double-quoted prefix term
        (``"word"*``) joined by ``OR``, so a multi-word query matches any
        document containing *any* of the words — not only the exact contiguous
        phrase — and stems/inflections match too (``"action"*`` finds
        ``"actions"``). bm25 ranks documents matching more words first.
        Embedded double quotes are doubled; a trailing ``*`` on a word is
        stripped before the prefix is appended so the expression stays valid.
        """
        words = [w for w in str(query).split() if w]
        if not words:
            return '""'
        return " OR ".join(
            '"' + w.rstrip("*").replace('"', '""') + '"*' for w in words
        )

    @staticmethod
    def _fts5_keywords(query: str) -> str:
        """Turn free text into an FTS5 OR-of-phrases query (no MATCH injection).

        Each whitespace-separated keyword becomes a quoted phrase joined by
        ``OR``, so *any* keyword hitting a transcript counts — the looser
        semantics a conversation search wants. Unlike
        :meth:`_fts5_prefix_terms` this does not add a ``*`` prefix, keeping
        bm25 ranking stable for exact-term matches.
        """
        keywords = [k for k in str(query).split() if k]
        if not keywords:
            return '""'
        return " OR ".join('"' + k.replace('"', '""') + '"' for k in keywords)

    def _migrate_json_memory(self) -> None:
        """One-shot import of the legacy ``~/.assistant/memory.json`` file.

        Runs once per empty ``memory`` table (idempotent via the COUNT guard).
        The JSON file is kept untouched as a read-only backup afterwards.
        """
        if self._migrated:
            return
        from assistant import ASSISTANT_PATH

        self._migrated = True
        legacy = os.path.join(ASSISTANT_PATH, "memory.json")
        if not os.path.exists(legacy):
            return
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS c FROM memory WHERE scope = 'global'"
            ).fetchone()
            if row["c"] > 0:
                return
            try:
                with open(legacy, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError) as e:
                _debug(f"memory.json migration skipped (unreadable): {e}")
                return
            if not isinstance(data, list):
                return
            ts = _now_iso()
            inserted = 0
            for item in data:
                if not isinstance(item, str) or not item.strip():
                    continue
                self._conn.execute(
                    "INSERT INTO memory (scope, content, source, status, ts)"
                    " VALUES ('global', ?, 'migrated', 'active', ?)",
                    (item, ts),
                )
                inserted += 1
            self._conn.commit()
            if inserted:
                _debug(f"migrated {inserted} entries from {legacy}")

    # -- conversations ----------------------------------------------------------

    def init_conversation(self, subject: Optional[str] = None) -> str:
        """Create a conversation row and return its ``conv_<ts>_<rand6>`` id."""
        self._ensure_open()
        conv_id = _new_conv_id()
        with self._lock:
            self._conn.execute(
                "INSERT INTO conversations (id, created_at, status, model, subject)"
                " VALUES (?, ?, ?, ?, ?)",
                (conv_id, _now_iso(), "active", None, subject),
            )
            self._conn.commit()
        return conv_id

    def get_conversation(self, conv_id: str) -> Optional[Conversation]:
        self._ensure_open()
        with self._lock:
            row = self._conn.execute(
                _CONV_SELECT + " WHERE c.id = ?", (conv_id,)
            ).fetchone()
        return _row_to_conversation(row) if row else None

    def list_conversations(
        self,
        limit: int = 20,
        status: Optional[str] = None,
        model: Optional[str] = None,
    ) -> List[Conversation]:
        self._ensure_open()
        sql = _CONV_SELECT
        where: List[str] = []
        params: List[Any] = []
        if status:
            where.append("c.status = ?")
            params.append(status)
        if model:
            where.append("c.model = ?")
            params.append(model)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY c.created_at DESC LIMIT ?"
        params.append(int(limit))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [_row_to_conversation(r) for r in rows]

    def set_status(self, conv_id: str, status: str) -> None:
        self._ensure_open()
        with self._lock:
            self._conn.execute(
                "UPDATE conversations SET status = ? WHERE id = ?", (status, conv_id)
            )
            self._conn.commit()

    # -- steps ------------------------------------------------------------------

    def record_step(self, step: Step) -> int:
        """Insert a step row and return its rowid."""
        self._ensure_open()
        payload = json.dumps(step.to_dict())
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO steps"
                " (conversation_id, step, created_at, model, execution, status, payload)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    step.conversation_id,
                    step.step,
                    step.created_at,
                    step.model,
                    step.execution,
                    step.status,
                    payload,
                ),
            )
            # Remember the first model used in the conversation (for listing).
            self._conn.execute(
                "UPDATE conversations SET model = COALESCE(model, ?) WHERE id = ?",
                (step.model, step.conversation_id),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def update_step_edits(self, rowid: int, edits: List[Dict[str, Any]]) -> None:
        """Replace the edits list of an existing step row."""
        self._ensure_open()
        row = self._conn.execute(
            "SELECT payload FROM steps WHERE id = ?", (rowid,)
        ).fetchone()
        if row is None:
            return
        step = Step.from_dict(json.loads(row["payload"]))
        step.edits = edits
        with self._lock:
            self._conn.execute(
                "UPDATE steps SET payload = ? WHERE id = ?",
                (json.dumps(step.to_dict()), rowid),
            )
            self._conn.commit()

    def get_step(self, conv_id: str, step_idx: int) -> Optional[Step]:
        self._ensure_open()
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM steps WHERE conversation_id = ? AND step = ?",
                (conv_id, step_idx),
            ).fetchone()
        return Step.from_dict(json.loads(row["payload"])) if row else None

    def list_steps(self, conv_id: str) -> List[Step]:
        self._ensure_open()
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM steps WHERE conversation_id = ? ORDER BY step ASC",
                (conv_id,),
            ).fetchall()
        return [Step.from_dict(json.loads(r["payload"])) for r in rows]

    def _ensure_steps_fts(self) -> None:
        """Build the ``steps_fts`` index from the whole ``steps`` table once.

        External-content FTS tables start empty; the ``rebuild`` directive
        back-fills every pre-existing row, after which the ``steps_ai`` /
        ``steps_au`` / ``steps_ad`` triggers keep it in sync. Lazy so sessions
        that never search conversations pay no index cost.
        """
        self._ensure_open()
        if self._steps_fts_built:
            return
        try:
            with self._lock:
                self._conn.execute(
                    "INSERT INTO steps_fts(steps_fts) VALUES ('rebuild')"
                )
                self._conn.commit()
            self._steps_fts_built = True
        except sqlite3.Error:
            # FTS5 unavailable — search_conversation degrades to a LIKE scan.
            pass

    def search_conversation(
        self, query: str, limit: int = 8, offset: int = 0, max_chars: int = 0
    ) -> List[Dict[str, Any]]:
        """Full-text search over saved conversation transcripts.

        Matches the raw step payload (user messages, assistant answers, tool
        inputs/results) through the FTS5 ``steps_fts`` index. Returns
        ``[{id, conversation_id, created_at, step, subject, user, assistant}]``
        ordered by relevance, most recent first on ties. An empty query
        returns ``[]``.

        Each whitespace-separated word of the query is matched independently
        (OR of FTS5 phrases), so a multi-word query hits any transcript
        containing *any* of the words — bm25 ranks fuller matches first.
        ``offset`` skips the first N results (pagination) and ``max_chars``
        caps the length of each ``user``/``assistant`` snippet (0 = the
        default 400-char cap). If FTS5 is unavailable the query degrades to a
        per-word substring scan (``LIKE``). Never raises for a bad query.
        """
        self._ensure_steps_fts()
        if not query or not query.strip():
            return []
        snippet_limit = max_chars if max_chars > 0 else 400
        try:
            with self._lock:
                rows = self._conn.execute(
                    "SELECT s.id, s.conversation_id, s.created_at, s.step,"
                    " s.payload, c.subject"
                    " FROM steps_fts f"
                    " JOIN steps s ON s.id = f.rowid"
                    " JOIN conversations c ON c.id = s.conversation_id"
                    " WHERE steps_fts MATCH ?"
                    " ORDER BY rank, s.id DESC LIMIT ? OFFSET ?",
                    (self._fts5_keywords(query), int(limit), int(offset)),
                ).fetchall()
        except sqlite3.Error:
            words = [w for w in query.split() if w]
            like_clause = " OR ".join(["s.payload LIKE ?"] * len(words))
            like_params = [f"%{w}%" for w in words]
            with self._lock:
                rows = self._conn.execute(
                    "SELECT s.id, s.conversation_id, s.created_at, s.step,"
                    " s.payload, c.subject"
                    " FROM steps s"
                    " JOIN conversations c ON c.id = s.conversation_id"
                    f" WHERE ({like_clause})"
                    " ORDER BY s.id DESC LIMIT ? OFFSET ?",
                    [*like_params, int(limit), int(offset)],
                ).fetchall()
        results: List[Dict[str, Any]] = []
        for r in rows:
            try:
                payload = json.loads(r["payload"])
            except (ValueError, TypeError):
                continue
            user_msg = payload.get("user_msg") or {}
            assistant = payload.get("assistant") or {}
            # Tool-call-only steps carry no assistant content but still match
            # FTS5 (their args are indexed). Surface the calls so the row is
            # informative instead of blank.
            assistant_text = _snippet(assistant.get("content"), limit=snippet_limit)
            tool_calls = assistant.get("tool_calls") or []
            if not assistant_text and tool_calls:
                call_texts = []
                for tc in tool_calls:
                    fn = tc.get("function") or {}
                    name = fn.get("name", "")
                    raw_args = fn.get("arguments", "") or ""
                    try:
                        parsed = json.loads(raw_args) if raw_args.strip() else {}
                    except (ValueError, TypeError):
                        parsed = {}
                    call_texts.append(f"tool: {name}({parsed})")
                assistant_text = _snippet(
                    "; ".join(call_texts), limit=snippet_limit
                )
            results.append(
                {
                    "id": r["id"],
                    "conversation_id": r["conversation_id"],
                    "created_at": r["created_at"],
                    "step": r["step"],
                    "subject": r["subject"],
                    "user": _snippet(user_msg.get("content"), limit=snippet_limit),
                    "assistant": assistant_text,
                }
            )
        return results


# Module-level singleton. The default DB path is resolved lazily (see
# ``_default_db_path``) so ``monkeypatch.setattr("assistant.agent.ASSISTANT_PATH",
# ...)`` in tests redirects it.
store = TraceStore()


def get_store() -> TraceStore:
    """Return the shared TraceStore singleton."""
    return store
