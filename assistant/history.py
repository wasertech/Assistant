"""XSH.history bridge: xonsh JSON history is the canonical history struct.

Every traced step is mirrored into the xonsh history (one command entry per
step) so shell history and assistant memory live in the same store. This
replaces the v1 dead code (journalize / conversation pickle) with a thin,
guarded wrapper around ``XSH.history``.

Entry shape (``JsonHistory.append`` contract): ``inp``, ``rtn``, ``ts``;
extended with ``out`` (assistant text) and ``meta`` (conversation/step ids,
model) so a step can be reconstructed from history alone. Everything is
best-effort: history must never break the chat loop.
"""

from __future__ import annotations

import datetime
import glob
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

try:  # xonsh may be absent (tests, non-interactive contexts)
    from xonsh.built_ins import XSH
except Exception:  # pragma: no cover
    XSH = None

_META_KEY = "meta"


def _epoch_from_iso(iso: str) -> float:
    try:
        return datetime.datetime.fromisoformat(iso).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _user_text(step) -> str:
    """Compact user input for a history entry (best effort)."""
    user_msg = getattr(step, "user_msg", None) or {}
    text = (user_msg.get("content") or "").strip()
    if text:
        return text[:200]
    return f"[step {getattr(step, 'step', '?')}]"


def xonsh_history_dir() -> Optional[Path]:
    """Return the xonsh history JSON directory, or None when unavailable."""
    if XSH is None:
        return None
    try:
        data_dir = XSH.env.get("XONSH_DATA_DIR")
    except Exception:
        return None
    if not data_dir:
        return None
    path = Path(str(data_dir)) / "history_json"
    return path if path.exists() else None


def append_step(step, history: Any = None) -> bool:
    """Append one trace step as a xonsh history command entry.

    ``history`` defaults to ``XSH.history``. Returns False when no history
    object is available, the entry is ignored, or the append raises (the
    caller must never depend on history for correctness).
    """
    if history is None:
        if XSH is None:
            return False
        history = getattr(XSH, "history", None)
    if history is None:
        return False
    try:
        created = _epoch_from_iso(getattr(step, "created_at", "") or "")
        assistant = getattr(step, "assistant", None) or {}
        history.append(
            {
                "inp": _user_text(step),
                "out": assistant.get("content") or "",
                "rtn": 0 if getattr(step, "status", "ok") == "ok" else 1,
                "ts": [created, created],
                _META_KEY: {
                    "conversation_id": getattr(step, "conversation_id", None),
                    "step": getattr(step, "step", None),
                    "model": getattr(step, "model", None),
                    "execution": getattr(step, "execution", None),
                    "status": getattr(step, "status", None),
                },
            }
        )
        return True
    except Exception:
        return False


def _history_files(sessionid: Optional[str] = None) -> List[Path]:
    """Resolve xonsh history JSON files (a session id or the whole dir)."""
    directory = xonsh_history_dir()
    if directory is None:
        return []
    if sessionid is not None:
        path = directory / f"xonsh-{sessionid}.json"
        return [path] if path.exists() else []
    return [Path(p) for p in sorted(glob.glob(str(directory / "xonsh-*.json")))]


def steps_from_history(
    sessionid: Optional[str] = None, limit: int = 1000
) -> List[Dict[str, Any]]:
    """Reconstruct step-like records from xonsh history JSON files.

    Reads the current session (or ``sessionid``) history file and yields one
    record per entry carrying the ``meta`` marker (entries written by
    ``append_step``). Fields xonsh history does not know are defaulted; this
    is the reconstruction primitive behind the plan's "trace depuis la
    mémoire xonsh" item.
    """
    records: List[Dict[str, Any]] = []
    for path in _history_files(sessionid):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        cmds = (data.get("data") or {}).get("cmds") or []
        for entry in cmds:
            meta = entry.get(_META_KEY)
            if not isinstance(meta, dict):
                continue
            records.append(
                {
                    "conversation_id": meta.get("conversation_id"),
                    "step": meta.get("step"),
                    "model": meta.get("model"),
                    "execution": meta.get("execution"),
                    "status": meta.get("status"),
                    "user_msg": {"role": "user", "content": entry.get("inp", "")},
                    "assistant": {
                        "content": entry.get("out", ""),
                        "reasoning": "",
                        "tool_calls": [],
                    },
                    "tool_results": [],
                    "created_at": _iso_from_ts(entry.get("ts")),
                }
            )
            if len(records) >= limit:
                return records
    return records


def _iso_from_ts(ts: Any) -> Optional[str]:
    """Best-effort ISO string from a xonsh ``ts`` pair (or None)."""
    try:
        start = ts[0]
        return datetime.datetime.fromtimestamp(float(start)).isoformat(
            timespec="seconds"
        )
    except (TypeError, ValueError, IndexError):
        return None
