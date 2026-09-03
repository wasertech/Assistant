"""Per-directory project memory: free-form ``.Assistant.toml`` (TOML).

The file is a **form of memory**: its structure is decided by the agent
(notes, decisions, conventions, …), not imposed here. The only structured part
Assistant cares about is the ``memories`` array (a list of strings, the
same shape as global memory entries) consumed by :mod:`assistant.memory`
through the ``scope="project"`` API.

Read paths never create the file: it appears only when the agent writes to it.
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any, Dict, List

PROJECT_FILE_NAME = ".Assistant.toml"

#: Top-level key holding the project memory entries (list of strings).
MEMORIES_KEY = "memories"


def project_file_path(cwd: str | None = None) -> Path:
    """Resolve the ``.Assistant.toml`` path for ``cwd`` (default: cwd)."""
    if cwd is None:
        cwd = os.getcwd()
    return Path(cwd) / PROJECT_FILE_NAME


def exists(cwd: str | None = None) -> bool:
    """True if a ``.Assistant.toml`` exists in ``cwd`` (no creation)."""
    return project_file_path(cwd).exists()


def read(cwd: str | None = None) -> Dict[str, Any]:
    """Read the project file, returning ``{}`` when absent or invalid.

    Never raises and never creates the file.
    """
    path = project_file_path(cwd)
    if not path.exists():
        return {}
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def write(cwd: str | None, data: Dict[str, Any]) -> None:
    """Write ``data`` to the project file, creating it if needed (binary mode).

    The write is atomic: ``data`` is dumped to a sibling ``.Assistant.toml.tmp``
    file, then ``os.replace`` swaps it into place on the same filesystem. A
    crash mid-write therefore leaves the previous file intact.

    Other top-level sections are preserved when called via
    :func:`set_project_memories`, which reads, updates the memories key, and
    writes back.
    """
    import tomli_w

    path = project_file_path(cwd)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(data, dict):
        data = {}
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        tomli_w.dump(data, f)
        f.flush()
        try:
            os.fsync(f.fileno())
        except OSError:
            pass
    os.replace(tmp, path)


def project_memories(cwd: str | None = None) -> List[str]:
    """Return the ``memories`` list (strings only); ``[]`` if absent/invalid."""
    data = read(cwd)
    memories = data.get(MEMORIES_KEY, [])
    if not isinstance(memories, list):
        return []
    return [m for m in memories if isinstance(m, str)]


def set_project_memories(cwd: str | None, memories: List[str]) -> None:
    """Replace the ``memories`` list, keeping every other section intact."""
    data = read(cwd)
    data[MEMORIES_KEY] = [str(m) for m in memories if m is not None]
    write(cwd, data)
