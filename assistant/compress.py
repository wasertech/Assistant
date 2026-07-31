"""Deterministic, command-aware tool output compression (rtk-like).

If a tool result exceeds the soft context bound, compress it for the model
context instead of naive truncation: keep the useful parts (tail-heavy
commands keep head + tail, JSON gets a structural summary), mark what was
dropped. Storage keeps the full output via ``_log_interaction`` (trace
fidelity); this module only shapes what the model sees.

Inspired by rtk (Rust Token Killer) but native and command-aware: we know
what command ran, so rules can be specific. No LLM call, no dependency.
"""

from __future__ import annotations

import json

# Commands whose useful content concentrates in the tail (status lines,
# summaries, last entries): keep a smaller head and a larger tail.
_TAIL_HEAVY = {
    "git",
    "ls",
    "find",
    "grep",
    "rg",
    "ag",
    "systemctl",
    "journalctl",
    "make",
    "npm",
    "yarn",
    "pip",
    "pip3",
    "poetry",
    "pytest",
    "cat",
    "tail",
    "head",
    "diff",
    "curl",
    "wget",
    "ps",
    "top",
    "free",
    "df",
}


def _looks_like_json(output: str) -> bool:
    return output.lstrip()[:1] in ("{", "[")


def _json_summary(output: str, limit: int) -> str | None:
    """Structural summary for JSON outputs: item count + first item preview."""
    try:
        data = json.loads(output)
    except (ValueError, TypeError):
        return None
    preview_len = max(200, limit - 120)
    if isinstance(data, list):
        n = len(data)
        if n == 0:
            return "[] (empty JSON list)"
        first = data[0]
        if isinstance(first, (dict, list)):
            preview = json.dumps(first, ensure_ascii=False)[:preview_len]
            return f"JSON list: {n} items. First item: {preview}."
        preview = repr(first)[:preview_len]
        return f"JSON list: {n} items. First: {preview}."
    if isinstance(data, dict):
        preview = json.dumps(data, ensure_ascii=False)[:preview_len]
        return f"JSON object: {preview}."
    return None


def compress_tool_output(
    output: str, command: str | None = None, limit: int = 10000
) -> str:
    """Compress a tool output for the model context if it exceeds ``limit``.

    Deterministic and command-aware:
    - under the limit: unchanged;
    - JSON: structural summary (item count + first item preview);
    - tail-heavy commands (git, ls, find, ...): head + tail, tail favored;
    - generic: balanced head + tail;
    - always marks how many chars were dropped.
    """
    if not output:
        return output
    if len(output) <= limit:
        return output
    original_len = len(output)

    if _looks_like_json(output):
        summary = _json_summary(output, limit)
        if summary is not None:
            return summary

    cmd = (command or "").strip().split(maxsplit=1)[0].lower() if command else ""
    head_ratio = 0.25 if cmd in _TAIL_HEAVY else 0.5

    marker = (
        f"\n...(compressed for context: {original_len - limit} chars dropped, "
        f"original {original_len})...\n"
    )
    avail = max(200, limit - len(marker))
    head_len = max(1, int(avail * head_ratio))
    tail_len = max(1, avail - head_len)
    return output[:head_len] + marker + output[-tail_len:]
