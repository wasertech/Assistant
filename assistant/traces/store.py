"""SQLite-backed trace store (Phase 1).

One ``TraceStore`` instance owns the ``assistant.db`` connection. The default
database path is resolved lazily from ``assistant.ASSISTANT_PATH`` (tests
inject a ``db_path`` directly). Every public method serializes through a
``threading.Lock``: the connection is shared across threads and unguarded
concurrent reads/writes corrupt it (InterfaceError / JSONDecodeError). The
connection runs in WAL mode so an interrupted assistant never corrupts the
store.
"""

import copy
import datetime
import json
import os
import random
import sqlite3
import sys
import threading
from typing import Any, Dict, List, Optional, Tuple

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
# steps are appended, including regen rows) and the first user message as a
# subject fallback (json_extract on the step payload — SQLite JSON1).
_CONV_SELECT = """
SELECT * FROM (
    SELECT c.id, c.created_at, c.status, c.model, c.subject,
           (SELECT COUNT(*) FROM steps s WHERE s.conversation_id = c.id
            AND COALESCE(s.status, '') != 'deleted') AS n_steps,
           (SELECT json_extract(s.payload, '$.user_msg.content')
              FROM steps s
             WHERE s.conversation_id = c.id
               AND COALESCE(s.status, '') != 'deleted'
             ORDER BY s.step ASC LIMIT 1) AS first_user
    FROM conversations c
) AS c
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
        first_user=row["first_user"],
    )


def _conv_where(
    status: Optional[str] = None,
    model: Optional[str] = None,
    search: Optional[str] = None,
    min_steps: int = 0,
    exclude_status: Optional[str] = None,
) -> Tuple[List[str], List[Any]]:
    """Shared WHERE builder for conversation listing/counting.

    ``search`` is a case-insensitive substring match over id, subject and the
    first user message (``first_user``); ``min_steps`` keeps only conversations
    with at least that many live steps.
    """
    where: List[str] = []
    params: List[Any] = []
    if status:
        where.append("c.status = ?")
        params.append(status)
    if exclude_status:
        where.append("c.status != ?")
        params.append(exclude_status)
    if model:
        where.append("c.model = ?")
        params.append(model)
    if search:
        like = f"%{search.lower()}%"
        where.append(
            "(LOWER(c.id) LIKE ? OR LOWER(c.subject) LIKE ? OR LOWER(c.first_user) LIKE ?)"
        )
        params.extend([like, like, like])
    if min_steps:
        where.append("c.n_steps >= ?")
        params.append(int(min_steps))
    return where, params


def _snippet(text: Any, limit: int = 400) -> str:
    """Collapse whitespace and truncate a message for a search result."""
    if not text:
        return ""
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[:limit] + "…"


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
        include_deleted: bool = False,
    ) -> List[Dict[str, Any]]:
        """FTS5 keyword search over ``memory``.

        Returns ``[{"id": ..., "content": ..., "ts": ...}]`` ordered by
        relevance then recency. An empty query returns the most recent rows of
        the scope (preserves the historical ``data[-limit:]`` behavior). The
        query is escaped as an FTS5 phrase; if the FTS index is unavailable or
        the MATCH expression is rejected, a ``LIKE`` scan over ``memory`` is
        used as a degraded fallback (never raises for a bad query).

        Note (M5): the FTS5 path matches whole words/tokens only (``unicode61``
        default, no prefix matching: ``"answ"`` will not match ``"answer"``),
        while the LIKE fallback and the project scope match substrings. This is
        a documented behavioral difference; it is permissive on purpose for the
        degraded paths.
        """
        self._ensure_open()
        if not query or not query.strip():
            return self.memory_recent(scope=scope, limit=limit)
        deleted_filter = "" if include_deleted else "AND m.status != 'deleted'"
        if self._fts5_ok:
            try:
                with self._lock:
                    rows = self._conn.execute(
                        "SELECT m.id, m.content, m.ts FROM memory_fts f"
                        " JOIN memory m ON m.id = f.rowid"
                        f" WHERE m.scope = ? {deleted_filter} AND memory_fts MATCH ?"
                        " ORDER BY rank, m.ts DESC, m.id DESC LIMIT ?",
                        (scope, self._fts5_escape(query), int(limit)),
                    ).fetchall()
                return [dict(r) for r in rows]
            except sqlite3.Error:
                pass  # fall through to LIKE
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, content, ts FROM memory"
                f" WHERE scope = ? AND content LIKE ? {deleted_filter}"
                " ORDER BY ts DESC, id DESC LIMIT ?",
                (scope, f"%{query}%", int(limit)),
            ).fetchall()
        return [dict(r) for r in rows]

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
    def _fts5_keywords(query: str) -> str:
        """Turn free text into an FTS5 OR-of-phrases query (no MATCH injection).

        Each whitespace-separated keyword becomes a quoted phrase joined by
        ``OR``, so *any* keyword hitting a transcript counts — the looser
        semantics a conversation search wants, matching how ``LIKE`` substrings
        behave on the degraded fallback (and unlike the strict whole-string
        phrase used by ``memory_search``).
        """
        keywords = [k for k in str(query).split() if k]
        if not keywords:
            return '""'
        return " OR ".join('"' + k.replace('"', '""') + '"' for k in keywords)

    @staticmethod
    def _fts5_escape(query: str) -> str:
        """Escape a user query into an FTS5 quoted phrase (no MATCH injection).

        The whole string becomes a phrase, embedded double quotes doubled.
        """
        return '"' + query.replace('"', '""') + '"'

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
        search: Optional[str] = None,
        min_steps: int = 0,
        offset: int = 0,
        exclude_status: Optional[str] = None,
    ) -> List[Conversation]:
        """List conversations, newest first, with optional filters.

        ``status``/``model`` are exact matches; ``exclude_status`` removes a
        status (e.g. validated); ``search`` matches id/subject/first user
        message; ``min_steps`` drops conversations with too few live steps;
        ``offset``/``limit`` paginate.
        """
        self._ensure_open()
        where, params = _conv_where(
            status=status,
            model=model,
            search=search,
            min_steps=min_steps,
            exclude_status=exclude_status,
        )
        sql = _CONV_SELECT
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY c.created_at DESC, c.id DESC LIMIT ? OFFSET ?"
        params += [int(limit), int(offset)]
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [_row_to_conversation(r) for r in rows]

    def count_conversations(
        self,
        status: Optional[str] = None,
        model: Optional[str] = None,
        search: Optional[str] = None,
        min_steps: int = 0,
        exclude_status: Optional[str] = None,
    ) -> int:
        """Count conversations matching the same filters as :meth:`list_conversations`."""
        self._ensure_open()
        where, params = _conv_where(
            status=status,
            model=model,
            search=search,
            min_steps=min_steps,
            exclude_status=exclude_status,
        )
        sql = f"SELECT COUNT(*) AS n FROM ({_CONV_SELECT}) AS c"
        if where:
            sql += " WHERE " + " AND ".join(where)
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
        return int(row["n"])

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

    def update_step(self, conv_id: str, step_idx: int, **fields) -> Optional[Step]:
        """Replace arbitrary Step fields, keeping the previous version in edits[].

        ``conversation_id`` and ``step`` are structural and rejected; unknown
        field names raise ValueError (typo protection). The denormalized columns
        (created_at/model/execution/status) are re-synced from the updated
        dataclass so the payload and the columns never diverge. FTS stays in
        sync via the existing ``steps_au`` trigger.
        """
        from dataclasses import fields as dc_fields

        allowed = {f.name for f in dc_fields(Step)} - {"conversation_id", "step"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"update_step: invalid Step fields: {sorted(unknown)}")
        self._ensure_open()
        with self._lock:
            row = self._conn.execute(
                "SELECT id, payload FROM steps WHERE conversation_id = ? AND step = ?",
                (conv_id, step_idx),
            ).fetchone()
            if row is None:
                return None
            step = Step.from_dict(json.loads(row["payload"]))
            # Snapshot the previous version as a deep copy: to_dict() embeds
            # the edits list by reference, so appending it directly would make
            # the payload JSON a circular structure.
            step.edits.append(copy.deepcopy(step.to_dict()))
            for k, v in fields.items():
                setattr(step, k, v)
            self._conn.execute(
                "UPDATE steps SET payload = ?, created_at = ?, model = ?,"
                " execution = ?, status = ? WHERE id = ?",
                (
                    json.dumps(step.to_dict()),
                    step.created_at,
                    step.model,
                    step.execution,
                    step.status,
                    row["id"],
                ),
            )
            self._conn.commit()
            return step

    def get_step(self, conv_id: str, step_idx: int) -> Optional[Step]:
        self._ensure_open()
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM steps WHERE conversation_id = ? AND step = ?"
                " AND COALESCE(status, '') != 'deleted'",
                (conv_id, step_idx),
            ).fetchone()
        return Step.from_dict(json.loads(row["payload"])) if row else None

    def set_step_status(
        self, conv_id: str, step_idx: int, status: str
    ) -> Optional[Step]:
        """Update a step's curation status (validated/refused/deleted/...).

        Delegate to :meth:`update_step`; the previous version is preserved in
        ``edits`` and the denormalized ``status`` column is kept in sync so
        the soft-delete filters can read it without parsing the payload.
        """
        return self.update_step(conv_id, step_idx, status=status)

    def delete_step(self, conv_id: str, step_idx: int) -> bool:
        """Soft-delete a step: mark it ``deleted`` and hide it from reads.

        Returns ``True`` when a live step was deleted, ``False`` if the step
        does not exist (or is already deleted).
        """
        if not self._step_exists_live(conv_id, step_idx):
            return False
        self.set_step_status(conv_id, step_idx, "deleted")
        return True

    def _step_exists_live(self, conv_id: str, step_idx: int) -> bool:
        self._ensure_open()
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM steps WHERE conversation_id = ? AND step = ?"
                " AND COALESCE(status, '') != 'deleted'",
                (conv_id, step_idx),
            ).fetchone()
        return row is not None

    def max_step(self, conv_id: str) -> int:
        """Return the highest step index recorded for a conversation (0 if none).

        Deleted rows count, so a regenerated step never collides with a
        soft-deleted sibling (``regenerate_step`` uses this to compute the
        next index).
        """
        self._ensure_open()
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(step), 0) AS m FROM steps"
                " WHERE conversation_id = ?",
                (conv_id,),
            ).fetchone()
        return int(row["m"])

    def list_steps(self, conv_id: str) -> List[Step]:
        self._ensure_open()
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM steps WHERE conversation_id = ?"
                " AND COALESCE(status, '') != 'deleted' ORDER BY step ASC",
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

    def search_conversation(self, query: str, limit: int = 8) -> List[Dict[str, Any]]:
        """Full-text search over saved conversation transcripts.

        Matches the raw step payload (user messages, assistant answers, tool
        inputs/results) through the FTS5 ``steps_fts`` index. Returns
        ``[{id, conversation_id, created_at, step, subject, user, assistant}]``
        ordered by relevance, most recent first on ties. An empty query
        returns ``[]``; if FTS5 is unavailable the query degrades to a
        substring scan (``LIKE``). Never raises for a bad query.
        """
        self._ensure_steps_fts()
        if not query or not query.strip():
            return []
        try:
            with self._lock:
                rows = self._conn.execute(
                    "SELECT s.id, s.conversation_id, s.created_at, s.step,"
                    " s.payload, c.subject"
                    " FROM steps_fts f"
                    " JOIN steps s ON s.id = f.rowid"
                    " JOIN conversations c ON c.id = s.conversation_id"
                    " WHERE steps_fts MATCH ?"
                    " AND COALESCE(s.status, '') != 'deleted'"
                    " ORDER BY rank, s.id DESC LIMIT ?",
                    (self._fts5_keywords(query), int(limit)),
                ).fetchall()
        except sqlite3.Error:
            with self._lock:
                rows = self._conn.execute(
                    "SELECT s.id, s.conversation_id, s.created_at, s.step,"
                    " s.payload, c.subject"
                    " FROM steps s"
                    " WHERE s.payload LIKE ?"
                    " AND COALESCE(s.status, '') != 'deleted'"
                    " ORDER BY s.id DESC LIMIT ?",
                    (f"%{query}%", int(limit)),
                ).fetchall()
        results: List[Dict[str, Any]] = []
        for r in rows:
            try:
                payload = json.loads(r["payload"])
            except (ValueError, TypeError):
                continue
            user_msg = payload.get("user_msg") or {}
            assistant = payload.get("assistant") or {}
            results.append(
                {
                    "id": r["id"],
                    "conversation_id": r["conversation_id"],
                    "created_at": r["created_at"],
                    "step": r["step"],
                    "subject": r["subject"],
                    "user": _snippet(user_msg.get("content")),
                    "assistant": _snippet(assistant.get("content")),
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
