"""Interactive curation wizard for conversation traces (plain input, no questionary).

Reached through ``traces curate`` (see :mod:`assistant.traces.cmd`); this
module owns the step-by-step loop: render the current step, ask for an
action, apply it, move on. Every mutation goes through :class:`TraceStore`
so the previous version of a step is preserved in ``edits[]``, and the
conversation status is never changed automatically (zero auto validation —
an explicit action is required).

Plain ``input()`` prompts with single-letter keys — no questionary, no
overlapping rendering in the assistant shell.
"""

import json
import sys

from typing import Callable, List, Optional

from assistant.traces.schema import Step


def log_warn(message: str) -> None:
    """Emit a warning line (kept separate so the wizard loop stays quiet)."""
    print(message, file=sys.stderr)


# Actions: (key, label, value)
ACTIONS = [
    ("n", "suivant", "next"),
    ("p", "précédent", "prev"),
    ("e", "éditer contenu", "edit_content"),
    ("r", "éditer reasoning", "edit_reasoning"),
    ("t", "éditer tool_calls", "edit_tool_calls"),
    ("o", "éditer tool_results", "edit_tool_results"),
    ("g", "régénérer (LLM)", "regen"),
    ("d", "supprimer ce step", "delete"),
    ("x", "marquer refusé", "refuse"),
    ("q", "quitter", "quit"),
]
_ACTION_KEYS = {key: value for key, _, value in ACTIONS}
_ACTION_DEFAULT = "next"


def _render_step_md(step: Step, conv_id: str, idx: int, total: int) -> str:
    """Header line + the shared step renderer (same helper as ``traces show``)."""
    from assistant.traces.cmd import _render_step  # lazy: cmd pulls store + config

    header = (
        f"**Conv `{conv_id}` — step {idx}/{total} — status: {step.status}"
        f"{f' — model: `{step.model}`' if step.model else ''}**"
    )
    return f"{header}\n\n{_render_step(step)}"


def _ask_text(
    message: str, default: str = "", multiline: bool = False
) -> Optional[str]:
    """Single prompt; ``None`` (Ctrl-C) means "abort, keep the old value".

    Empty input returns the default.
    """
    prompt = f"{message} [{default}]: " if default else f"{message}: "
    try:
        raw = input(prompt)
    except (EOFError, KeyboardInterrupt):
        return None
    return raw if raw else default


def _truncate(value: str, n: int = 60) -> str:
    value = value.replace("\n", " ")
    return value if len(value) <= n else value[: n - 1] + "…"


def _edit_content(step: Step) -> Optional[dict]:
    """Ask for a new assistant content; ``None`` -> no change."""
    old = (step.assistant or {}).get("content") or ""
    new = _ask_text("Nouveau contenu assistant:", default=old)
    if new is None or new == old:
        return None
    return {"assistant": {**(step.assistant or {}), "content": new}}


def _edit_reasoning(step: Step) -> Optional[dict]:
    old = (step.assistant or {}).get("reasoning") or ""
    new = _ask_text("Nouveau reasoning:", default=old)
    if new is None or new == old:
        return None
    return {"assistant": {**(step.assistant or {}), "reasoning": new}}


def _edit_tool_calls(step: Step) -> Optional[dict]:
    """JSON edit of ``assistant.tool_calls`` with a validation loop (Ctrl-C aborts)."""
    old = json.dumps(
        (step.assistant or {}).get("tool_calls") or [], ensure_ascii=False, indent=2
    )
    while True:
        raw = _ask_text("Tool calls (JSON):", default=old)
        if raw is None or raw == old:
            return None
        try:
            value = json.loads(raw)
        except ValueError as exc:
            log_warn(
                f"JSON invalide: {exc} — corrige et réessaie (Ctrl-C pour abandonner)"
            )
            continue
        if not isinstance(value, list):
            log_warn(
                "Doit être une liste JSON (ex: [] ou [{...}]) — réessaie (Ctrl-C pour abandonner)"
            )
            continue
        return {"assistant": {**(step.assistant or {}), "tool_calls": value}}


def _edit_tool_results(step: Step) -> Optional[dict]:
    """Edit each tool result field by field (name / content / exit_code)."""
    old = list(step.tool_results or [])
    new = []
    for i, result in enumerate(old, start=1):
        name = _ask_text(
            f"Tool result {i} — name:", default=str(result.get("name") or "")
        )
        if name is None:
            return None
        content = _ask_text(
            f"Tool result {i} — content:", default=str(result.get("content") or "")
        )
        if content is None:
            return None
        exit_code = _ask_text(
            f"Tool result {i} — exit_code:",
            default=str(result.get("exit_code", "") or ""),
        )
        if exit_code is None:
            return None
        entry = dict(result)
        entry["name"] = name
        entry["content"] = content
        try:
            entry["exit_code"] = int(exit_code)
        except ValueError:
            entry["exit_code"] = exit_code
        new.append(entry)
    if new == old:
        return None
    return {"tool_results": new}


def _diff_summary(old: Step, new: Step) -> str:
    """Short before/after confirmation of the fields that changed."""
    changes = []
    old_a = old.assistant or {}
    new_a = new.assistant or {}
    if old_a.get("content") != new_a.get("content"):
        changes.append(
            f"- contenu: `{_truncate(str(old_a.get('content') or ''))}` → `{_truncate(str(new_a.get('content') or ''))}`"
        )
    if old_a.get("reasoning") != new_a.get("reasoning"):
        changes.append(
            f"- reasoning: `{_truncate(str(old_a.get('reasoning') or ''))}` → `{_truncate(str(new_a.get('reasoning') or ''))}`"
        )
    if old_a.get("tool_calls") != new_a.get("tool_calls"):
        changes.append(
            f"- tool_calls: {len(old_a.get('tool_calls') or [])} → {len(new_a.get('tool_calls') or [])} entrée(s)"
        )
    if old.tool_results != new.tool_results:
        changes.append(
            f"- tool_results: {len(old.tool_results or [])} → {len(new.tool_results or [])} entrée(s)"
        )
    return "\n".join(changes) or "(aucun changement)"


def _apply_edit(
    store, conv_id: str, step: Step, fields: Optional[dict], log
) -> Optional[Step]:
    """Apply validated edit fields through the store; log a before/after summary."""
    if not fields:
        return None
    updated = store.update_step(conv_id, step.step, **fields)
    if updated is not None:
        log(f"**Step modifié:**\n\n{_diff_summary(step, updated)}")
    return updated


def _ask_action(step_idx: int, total: int) -> str:
    """Ask which action to apply to the current step; return the action id.

    Prints a single-line menu with letter keys; loops until valid key.
    Ctrl-C / EOF maps to ``quit``.
    """
    menu_parts = []
    for key, label, _ in ACTIONS:
        menu_parts.append(f"[{key}] {label}")
    menu = " | ".join(menu_parts)
    prompt = f"Step {step_idx}/{total} — action ({menu}): "

    while True:
        try:
            raw = input(prompt).strip().lower()
        except (EOFError, KeyboardInterrupt):
            return "quit"
        if not raw:
            return _ACTION_DEFAULT
        if raw in _ACTION_KEYS:
            return _ACTION_KEYS[raw]
        log_warn(f"Inconnu: {raw} — {menu}")


def _regenerate(conv_id: str, step_idx: int) -> Step:
    """Regenerate a step through the shared ``traces regen`` path."""
    from assistant.traces.cmd import regenerate_step  # lazy: provider deps

    return regenerate_step(conv_id, step_idx)


def _ask_final_status(store, conv_id: str) -> None:
    """Ask for the final conversation status once the walk ends.

    ``validated`` is blocked while any live step is ``refused`` unless the
    user explicitly confirms; Ctrl-C / ``leave pending`` keep the current
    status (no auto validation — statuses are never written implicitly).
    """
    while True:
        print("\nStatut final de la conversation ? [v] validated | [x] refused | [s] leave pending:")
        try:
            raw = input(" -> ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return  # leave pending on abort

        if not raw or raw == "s":
            return  # leave pending (default)

        if raw == "v":
            if any(s.status == "refused" for s in store.list_steps(conv_id)):
                print("Des steps sont marqués « refusé » — valider quand même ? [y/N]:")
                try:
                    confirm = input(" -> ").strip().lower()
                except (EOFError, KeyboardInterrupt):
                    continue  # re-ask
                if confirm not in ("y", "yes"):
                    continue  # re-ask
            store.set_status(conv_id, "validated")
            return

        if raw == "x":
            store.set_status(conv_id, "refused")
            return

        log_warn(f"Inconnu: {raw} — [v] validated | [x] refused | [s] leave pending")


def curate_conversation(
    conv_id: str,
    steps: List[Step],
    store,
    log: Optional[Callable[[str], None]] = None,
) -> None:
    """Walk a conversation step by step, applying the chosen actions.

    ``steps`` is the initial list (typically ``store.list_steps(conv_id)``);
    the loop re-reads mutations from the store, so soft-deleted steps leave
    the working list. ``log`` receives each rendered step (default: print).
    """
    if log is None:
        log = print
    working = list(steps)
    idx = 0
    while working:
        if idx >= len(working):
            idx = len(working) - 1
        step = working[idx]
        log(_render_step_md(step, conv_id, idx + 1, len(working)))
        action = _ask_action(idx + 1, len(working))
        if action == "next":
            idx = min(idx + 1, len(working) - 1)
        elif action == "prev":
            idx = max(idx - 1, 0)
        elif action == "refuse":
            updated = store.set_step_status(conv_id, step.step, "refused")
            if updated is not None:
                working[idx] = updated
        elif action == "delete":
            if store.delete_step(conv_id, step.step):
                del working[idx]
        elif action == "regen":
            new_step = _regenerate(conv_id, step.step)
            working.insert(idx + 1, new_step)
            idx += 1
        elif action in (
            "edit_content",
            "edit_reasoning",
            "edit_tool_calls",
            "edit_tool_results",
        ):
            handler = {
                "edit_content": _edit_content,
                "edit_reasoning": _edit_reasoning,
                "edit_tool_calls": _edit_tool_calls,
                "edit_tool_results": _edit_tool_results,
            }[action]
            updated = _apply_edit(store, conv_id, step, handler(step), log)
            if updated is not None:
                working[idx] = updated
        elif action == "quit":
            break
    # Both exits (explicit quit / exhausted step list) funnel into the final
    # status question — zero auto validation: the status only changes when the
    # user picks validated/refused.
    _ask_final_status(store, conv_id)
