"""Interactive curation wizard for conversation traces (questionary-based).

Reached through ``traces curate`` (see :mod:`assistant.traces.cmd`); this
module owns the step-by-step loop: render the current step, ask for an
action, apply it, move on. Every mutation goes through :class:`TraceStore`
so the previous version of a step is preserved in ``edits[]``, and the
conversation status is never changed automatically (zero auto validation —
an explicit action is required).
"""

from typing import Callable, List, Optional

from assistant.traces.schema import Step

ACTIONS = [
    ("suivant", "next"),
    ("précédent", "prev"),
    ("éditer contenu", "edit_content"),
    ("éditer reasoning", "edit_reasoning"),
    ("éditer tool_calls", "edit_tool_calls"),
    ("éditer tool_results", "edit_tool_results"),
    ("régénérer (LLM)", "regen"),
    ("supprimer ce step", "delete"),
    ("marquer refusé", "refuse"),
    ("quitter", "quit"),
]
_ACTION_LABELS = [label for label, _ in ACTIONS]
_ACTION_VALUES = {label: value for label, value in ACTIONS}


def _render_step_md(step: Step, conv_id: str, idx: int, total: int) -> str:
    """Header line + the shared step renderer (same helper as ``traces show``)."""
    from assistant.traces.cmd import _render_step  # lazy: cmd pulls store + config

    header = (
        f"**Conv `{conv_id}` — step {idx}/{total} — status: {step.status}"
        f"{f' — model: `{step.model}`' if step.model else ''}**"
    )
    return f"{header}\n\n{_render_step(step)}"


def _ask_action(step_idx: int, total: int) -> str:
    """Ask which action to apply to the current step; return the action id.

    ``q`` is a questionary shortcut for ``quitter``; a dismissed prompt
    (Ctrl-C / None) also maps to ``quit``.
    """
    import questionary

    choices = []
    for label, _ in ACTIONS:
        if label == "quitter":
            choices.append(questionary.Choice(title=label, shortcut_key="q"))
        else:
            choices.append(label)
    choice = questionary.select(
        f"Step {step_idx}/{total} — action:",
        choices=choices,
        use_shortcuts=True,
    ).ask()
    return _ACTION_VALUES.get(choice, "quit")


def _regenerate(conv_id: str, step_idx: int) -> Step:
    """Regenerate a step through the shared ``traces regen`` path."""
    from assistant.traces.cmd import regenerate_step  # lazy: provider deps

    return regenerate_step(conv_id, step_idx)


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
        elif action == "quit":
            break
        # edit_content / edit_reasoning / edit_tool_calls / edit_tool_results
        # are wired in Task 4; unknown ids already map to "quit" upstream.
