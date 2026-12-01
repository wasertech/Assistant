"""Structured questioning shared by the `ask` builtin and `prompt_user` tool.

A single :func:`prompt_user` core drives both surfaces so the model (via the
`prompt_user` agent tool) and the user (via the `ask` builtin) see identical
behaviour: a question with optional markdown context, single/multi choice, and
a free-text fallback (the last option lets the user type their own reply).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import questionary

FREE_TEXT_VALUE = "__free_text__"
FREE_TEXT_LABEL = "⌨ Type your own answer"


def _with_context(question: str, context: Optional[str]) -> str:
    """Attach markdown context under the question for display."""
    if not context:
        return question
    return f"{question}\n\n{context}"


def prompt_user(
    question: str,
    context: Optional[str] = None,
    choices: Optional[List[str]] = None,
    multi: bool = False,
    allow_free_text: bool = True,
    default: str = "",
) -> Dict[str, Any]:
    """Present a question and collect the user's answer.

    Args:
        question: The question to ask.
        context: Optional markdown context shown alongside the question.
        choices: Optional list of answer choices.
        multi: When True, allow several choices (checkbox) instead of one.
        allow_free_text: When True and choices are given, add a final option
            letting the user type their own answer.
        default: Default value offered in the free-text field.

    Returns:
        A dict with keys:
            ``question`` (str), ``answer`` (str: the chosen choice, the typed
            text, or "" if cancelled), ``cancelled`` (bool).
    """
    prompt = _with_context(question, context)

    # Free question with no choices.
    if not choices:
        answer = questionary.text(prompt, default=default).ask()
        return {"question": question, "answer": answer or "", "cancelled": answer is None}

    # Build the choice list, appending the free-text fallback when requested.
    raw_choices = [questionary.Choice(value, value=value) for value in choices]
    if allow_free_text:
        raw_choices.append(questionary.Choice(FREE_TEXT_LABEL, value=FREE_TEXT_VALUE))

    if multi:
        selected = questionary.checkbox(prompt, choices=raw_choices).ask()
    else:
        selected = questionary.select(prompt, choices=raw_choices).ask()

    if selected is None:
        return {"question": question, "answer": "", "cancelled": True}
    if selected == FREE_TEXT_VALUE:
        answer = questionary.text(prompt, default=default).ask()
        return {"question": question, "answer": answer or "", "cancelled": answer is None}
    return {"question": question, "answer": selected, "cancelled": False}
