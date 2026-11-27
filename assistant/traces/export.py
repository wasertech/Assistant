"""Export trace steps to OneOS/SFT/Arrow formats (Phase 2).

Each ``export_*`` function turns SQLite ``Step`` rows into legacy-compatible
records without transforming the message structure: OneOS ``extract_traces.py``
ignores unknown message keys (``reasoning`` stays) and its ``_load_single_trace``
reads only the last line of a file, so one JSONL line per step (progressive
snapshots, the ``conv_*.jsonl`` convention) is the correct shape for OneOS.
``export_arrow`` writes its own file (Parquet or NDJSON); the JSONL writers
are used by the ``traces export`` command.
"""

import datetime
import json
import os
from typing import Any, Dict, List, Optional, Sequence

from assistant.traces.schema import Step


def normalize_messages(step: Step) -> List[Dict[str, Any]]:
    """Return the export-ready messages for a step.

    Minimal reconciler: a deep copy of ``step.messages`` with no
    transformation. Private context-only keys (``_full_output``/``_compressed``/
    ``_tokens``) were already stripped at storage time by
    ``_clean_message_for_storage``; OneOS skips unknown keys, so fidelity wins.
    A step without stored messages violates the record contract (mirror of
    ``regenerate_step``) and raises instead of silently exporting ``[]``.
    """
    if step.messages is None:
        raise ValueError(f"step {getattr(step, 'step', '?')} has no messages")
    return json.loads(json.dumps(step.messages))


def _fallback_temperature(response_meta: Optional[Dict[str, Any]], cfg) -> float:
    temp = (response_meta or {}).get("temperature")
    if temp is not None:
        return temp
    if cfg is not None:
        cfg_temp = getattr(cfg, "temperature", None)
        if cfg_temp is not None:
            return cfg_temp
    return 0.1


def _epoch_from_iso(iso: str) -> Optional[int]:
    """Convert a ``created_at`` ISO string to a Unix epoch int.

    Returns ``None`` on unreadable dates (the envelope's ``created`` is
    metadata only; ``None`` is honest, 0 would fake a 1970 timestamp).
    """
    try:
        return int(datetime.datetime.fromisoformat(iso).timestamp())
    except (TypeError, ValueError):
        return None


def _finish_reason(step: Step) -> str:
    rm = step.response_meta or {}
    reason = rm.get("finish_reason")
    if reason:
        return reason
    if step.status == "aborted":
        return "aborted"
    tool_calls = (step.assistant or {}).get("tool_calls") or []
    return "tool_calls" if tool_calls else "stop"


def _step_to_oneos_record(step: Step, cfg=None) -> Dict[str, Any]:
    """Build one legacy-style OneOS record for a step (current version only).

    Old steps without ``response_meta`` fall back to a derived ``id``, the
    step's own model and an epoch derived from ``created_at`` (plausible
    metadata, not read by ``extract_traces``).
    """
    rm = step.response_meta or {}
    model = rm.get("model") or step.model
    assistant = step.assistant or {}
    tokens = step.tokens
    usage = (
        tokens
        if tokens is not None
        else {"prompt_tokens": None, "completion_tokens": None, "total_tokens": None}
    )
    return {
        "request_args": {
            "model": model,
            "messages": normalize_messages(step),
            "temperature": _fallback_temperature(rm, cfg),
            "tools": step.tools,
        },
        "response": {
            "id": rm.get("id") or f"chatcmpl-{step.step}",
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": assistant.get("content") or "",
                    },
                    "finish_reason": _finish_reason(step),
                }
            ],
            "usage": usage,
            "model": model,
            "created": _epoch_from_iso(step.created_at),
        },
    }


def export_oneos(store, conv_id: str, cfg=None) -> List[Dict[str, Any]]:
    """Export every step of a conversation as progressive OneOS records.

    One record per step, each carrying the cumulative message snapshot at that
    point (the legacy ``conv_*.jsonl`` convention). ``_load_single_trace``
    reads only the last line, which is the final snapshot either way.
    """
    steps = store.list_steps(conv_id)
    if not steps:
        raise ValueError("no steps")
    return [_step_to_oneos_record(s, cfg=cfg) for s in steps]


def _complete_sft_messages(step: Step) -> List[Dict[str, Any]]:
    """Build a training-ready conversation from a step's stored snapshot.

    The stored ``messages`` is the pre-call snapshot: it ends on the last
    input (``user`` or ``tool``) and the final response lives in the
    ``response`` envelope. For SFT we need a complete conversation:

    - it always ends on an assistant message (the last step's response), so
      no dangling user/tool input is ever the final message;
    - every assistant message carries a ``reasoning`` key (the reflection
      after a user message or a tool result; empty when the model produced
      none, the key is structural for OneOS);
    - each turn is closed: a user message is followed by an assistant
      message, a tool result is followed by an assistant message, and a new
      user message only appears after the previous turn completed.
    """
    messages = normalize_messages(step)
    assistant = step.assistant or {}
    content = assistant.get("content") or ""
    reasoning = assistant.get("reasoning") or ""
    if (
        messages
        and messages[-1].get("role") == "assistant"
        and not messages[-1].get("tool_calls")
    ):
        # Synthetic edge case: the snapshot already carries the final text.
        messages[-1].setdefault("reasoning", reasoning)
    else:
        messages.append(
            {"role": "assistant", "content": content, "reasoning": reasoning}
        )
    return messages


def export_sft(store, conv_id: str) -> List[Dict[str, Any]]:
    """Export one SFT sample per conversation (last snapshot only).

    The sample is a complete conversation for fine-tuning:

    - ``messages`` always ends with an assistant message and carries the
      reasoning/reflection of each step (see ``_complete_sft_messages``);
    - ``completion`` is the dedicated field holding the final assistant
      text, the explicit training target (never reconstructed by the
      consumer from a dangling input);
    - ``model``/``created_at`` are kept as metadata.
    """
    steps = store.list_steps(conv_id)
    if not steps:
        raise ValueError("no steps")
    last = steps[-1]
    return [
        {
            "conversation_id": conv_id,
            "messages": _complete_sft_messages(last),
            "completion": (last.assistant or {}).get("content") or "",
            "model": last.model,
            "created_at": last.created_at,
        }
    ]
# TODO(finetune): sync the intent-consiliation rounds into this trace store so they feed the SFT export - each conciliation (the user+model exchange that agreed the intent and execution of an outrageous move) becomes a training sample, building a fine-tuning dataset for an Assistant-native language model that already knows the shell namespace and basic syntax


def export_arrow(store, conv_ids: Sequence[str], path: str, cfg=None) -> str:
    """Write one Arrow/JSON file of oneos records for one or more conversations.

    ``conv_ids`` is a list of conversation ids whose steps are concatenated in
    one table. ``pyarrow`` is an optional runtime dependency: a ``ValueError``
    is raised when it is missing. The output format follows the file extension:
    ``.parquet`` for Parquet, anything else for Arrow JSON.
    """
    try:
        import pyarrow as pa
    except ImportError:
        raise ValueError("pyarrow not installed")
    columns: Dict[str, List[Any]] = {
        "conversation_id": [],
        "step": [],
        "created_at": [],
        "model": [],
        "execution": [],
        "status": [],
        "request_args": [],
        "response": [],
    }
    for conv_id in conv_ids:
        for s in store.list_steps(conv_id):
            record = _step_to_oneos_record(s, cfg=cfg)
            columns["conversation_id"].append(conv_id)
            columns["step"].append(s.step)
            columns["created_at"].append(s.created_at)
            columns["model"].append(s.model)
            columns["execution"].append(s.execution)
            columns["status"].append(s.status)
            columns["request_args"].append(
                json.dumps(record["request_args"], ensure_ascii=False)
            )
            columns["response"].append(
                json.dumps(record["response"], ensure_ascii=False)
            )
    table = pa.table(columns)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if path.endswith(".parquet"):
        import pyarrow.parquet as pq

        pq.write_table(table, path)
    else:
        # NDJSON of JSON objects, the format pyarrow.json.read_json consumes.
        with open(path, "w", encoding="utf-8") as f:
            for row in table.to_pylist():
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return path
