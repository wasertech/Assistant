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
"""

# conversations SELECT with the step count computed on read (kept accurate as
# steps are appended, including regen rows).
_CONV_SELECT = """
SELECT c.id, c.created_at, c.status, c.model, c.subject,
       (SELECT COUNT(*) FROM steps s WHERE s.conversation_id = c.id) AS n_steps
FROM conversations c
"""


def _new_conv_id() -> str:
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    random_suffix = "".join(
        random.choices("abcdefghijklmnopqrstuvwxyz0123456789", k=6)
    )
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


class TraceStore:
    """Lazy-opening SQLite store for conversations and steps."""

    def __init__(self, db_path: Optional[str] = None):
        self._db_path = db_path
        self._conn: Optional[sqlite3.Connection] = None
        self._lock = threading.Lock()
        self._open_lock = threading.Lock()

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

    def close(self) -> None:
        """Close the underlying connection (used by tests/cleanup)."""
        with self._open_lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except sqlite3.Error:
                    pass
                self._conn = None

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


# Module-level singleton. The default DB path is resolved lazily (see
# ``_default_db_path``) so ``monkeypatch.setattr("assistant.agent.ASSISTANT_PATH",
# ...)`` in tests redirects it.
store = TraceStore()


def get_store() -> TraceStore:
    """Return the shared TraceStore singleton."""
    return store
