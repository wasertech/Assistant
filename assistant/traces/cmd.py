"""The ``traces`` built-in command (Phase 1: list/show/regen/help).

Registered in ``assistant.builtin_cmds.BUILTIN_COMMANDS`` and dispatched by
``_try_builtin`` (``shell.py``) as ``traces_fn(rest.split())``. Rendering
follows the builtin convention: ``shell = XSH.shell.shell`` then
``_log_md(shell, content)`` for Rich Markdown output.
"""

import datetime
from typing import Any, Dict, List, Optional

from assistant.traces.schema import Execution, Step
from assistant.traces.store import store

TRACES_HELP = """Usage: traces <subcommand> [options]

Subcommands:
  list [--status X] [--model Y] [--limit N]  List past conversations (default 20)
  show <id> [--step N]                       Show conversation steps (one turn per section)
  regen <id> <step> [--model <id>]           Regenerate a step with the LLM
  help                                       Show this help"""

_VALUE_FLAGS = ("--status", "--model", "--limit", "--step")


def _log_md(shell, content):
    """Helper to lazily load and log Markdown content."""
    from rich.markdown import Markdown

    shell.log_response(Markdown(content))


def _parse_opts(args: List[str]) -> Dict[str, Any]:
    """Minimal option parser for the traces subcommands.

    ``--flag value`` pairs land under the flag name (without dashes); positional
    arguments land under ``_positional``; ``-h``/``--help`` sets ``help``.
    """
    opts: Dict[str, Any] = {"_positional": []}
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-h", "--help"):
            opts["help"] = True
            i += 1
        elif a in _VALUE_FLAGS:
            if i + 1 < len(args):
                opts[a[2:]] = args[i + 1]
                i += 2
            else:
                i += 1
        elif a.startswith("--") and "=" in a:
            key, value = a[2:].split("=", 1)
            opts[key] = value
            i += 1
        else:
            opts["_positional"].append(a)
            i += 1
    return opts


def _render_step(step: Step) -> str:
    """Render one Step payload as a Markdown section."""
    parts = [
        f"## Step {step.step} — {step.execution} ({step.status})",
        f"- model: `{step.model or '-'}`",
        f"- date: {step.created_at}",
    ]
    if step.tokens:
        parts.append(f"- tokens: {step.tokens}")
    if step.edits:
        parts.append(
            f"- regenerated from step {step.edits[-1].get('step', '?')} "
            f"({len(step.edits)} edit(s))"
        )
    if step.user_msg and step.user_msg.get("content"):
        parts.append(f"\n**User:**\n\n{step.user_msg['content']}")
    assistant = step.assistant or {}
    content = assistant.get("content") or ""
    if content:
        parts.append(f"\n**Assistant:**\n\n{content}")
    reasoning = assistant.get("reasoning") or ""
    if reasoning:
        parts.append(f"\n<details><summary>Reasoning</summary>\n\n{reasoning}\n\n</details>")
    tool_calls = assistant.get("tool_calls") or []
    if tool_calls:
        parts.append("\n**Tool calls:**")
        for t in tool_calls:
            fn = t.get("function", {})
            parts.append(f"- `{fn.get('name', '?')}` {fn.get('arguments', '')}")
    for tr in step.tool_results:
        name = tr.get("name", "?")
        content_tr = (tr.get("content") or "")[:500]
        parts.append(f"\n**Tool result ({name}):**\n\n```\n{content_tr}\n```")
    return "\n".join(parts)


def _traces_list(shell, args: List[str]) -> int:
    opts = _parse_opts(args)
    if opts.get("help"):
        _log_md(shell, TRACES_HELP)
        return 0
    try:
        limit = int(opts.get("limit", 20))
    except (TypeError, ValueError):
        limit = 20
    conversations = store.list_conversations(
        limit=limit,
        status=opts.get("status"),
        model=opts.get("model"),
    )
    if not conversations:
        _log_md(shell, "No conversations recorded yet.")
        return 0
    lines = [
        "| id | date | model | status | steps | subject |",
        "|---|---|---|---|---|---|",
    ]
    for c in conversations:
        subject = (c.subject or "")[:40] or "-"
        lines.append(
            f"| {c.id} | {c.created_at} | {c.model or '-'} | {c.status} | "
            f"{c.n_steps} | {subject} |"
        )
    _log_md(shell, "\n".join(lines))
    return 0


def _traces_show(shell, args: List[str]) -> int:
    opts = _parse_opts(args)
    if opts.get("help"):
        _log_md(shell, TRACES_HELP)
        return 0
    positional = opts.get("_positional", [])
    if not positional:
        _log_md(shell, "Usage: traces show <id> [--step N]")
        return 1
    conv_id = positional[0]
    conversation = store.get_conversation(conv_id)
    if conversation is None:
        _log_md(shell, f"Conversation {conv_id} not found.")
        return 1
    steps = store.list_steps(conv_id)
    if not steps:
        _log_md(shell, f"Conversation {conv_id} has no recorded steps.")
        return 0
    step_filter = opts.get("step")
    if step_filter is not None:
        steps = [s for s in steps if str(s.step) == str(step_filter)]
        if not steps:
            _log_md(shell, f"No step {step_filter} in conversation {conv_id}.")
            return 1
    header = [
        f"# Conversation {conv_id}",
        f"- created: {conversation.created_at}",
        f"- model: {conversation.model or '-'}",
        f"- status: {conversation.status}",
        f"- steps: {conversation.n_steps}",
    ]
    sections = ["\n".join(header)] + [_render_step(s) for s in steps]
    _log_md(shell, "\n\n".join(sections))
    return 0


def _traces_regen(shell, args: List[str]) -> int:
    opts = _parse_opts(args)
    if opts.get("help"):
        _log_md(shell, TRACES_HELP)
        return 0
    positional = opts.get("_positional", [])
    if len(positional) < 2:
        _log_md(shell, "Usage: traces regen <id> <step> [--model <id>]")
        return 1
    conv_id = positional[0]
    try:
        step_idx = int(positional[1])
    except (TypeError, ValueError):
        _log_md(shell, f"Invalid step number: {positional[1]}")
        return 1
    old_step = store.get_step(conv_id, step_idx)
    if old_step is None:
        _log_md(shell, f"Step {step_idx} not found in conversation {conv_id}.")
        return 1
    try:
        new_step = regenerate_step(conv_id, step_idx, model_id=opts.get("model"))
    except ValueError as e:
        _log_md(shell, f"traces regen error: {e}")
        return 1
    lines = [
        "# Regenerated step",
        f"- conversation: `{conv_id}`",
        f"- old step: {step_idx} -> new step: {new_step.step}",
        "",
        "## Previous",
        "",
        _render_step(old_step),
        "",
        "## New",
        "",
        _render_step(new_step),
    ]
    _log_md(shell, "\n\n".join(lines))
    return 0


def traces_fn(args: Optional[List[str]], stdin=None) -> int:
    """Inspect and regenerate conversation traces (list/show/regen)."""
    from xonsh.built_ins import XSH

    shell = XSH.shell.shell
    if args is None:
        args = []
    if not args or args[0] in ("-h", "--help", "help"):
        _log_md(shell, TRACES_HELP)
        return 0
    subcmd = args[0]
    try:
        if subcmd == "list":
            return _traces_list(shell, args[1:])
        if subcmd == "show":
            return _traces_show(shell, args[1:])
        if subcmd == "regen":
            return _traces_regen(shell, args[1:])
        _log_md(shell, f"Unknown subcommand: {subcmd}\n\n{TRACES_HELP}")
        return 1
    except Exception as e:
        _log_md(shell, f"traces {subcmd} error: {e}")
        return 1


def regenerate_step(
    conv_id: str,
    step_idx: int,
    *,
    model_id: Optional[str] = None,
    cfg: Any = None,
) -> Step:
    """Regenerate a stored step with a fresh non-streaming LLM call.

    Replays the step's stored ``messages`` (run_messages) through the resolved
    provider/client. The previous version is kept in the new step's ``edits``
    (regen never mutates existing rows or the live conversation context).
    """
    from assistant.config import get_config
    from assistant.nlp.providers import get_provider

    if cfg is None:
        cfg = get_config()
    old_step = store.get_step(conv_id, step_idx)
    if old_step is None:
        raise ValueError(f"Step {step_idx} not found in conversation {conv_id}")
    messages = old_step.messages or []
    if not messages:
        raise ValueError(f"Step {step_idx} has no stored messages to regenerate from")

    # Resolve the model: explicit model_id wins, otherwise the step's original.
    if model_id:
        model_cfg = cfg.get_model_config(model_id)
        if "id" not in model_cfg:
            raise ValueError(
                f"Unknown model: {model_id}. Use a model id from DEFAULT_MODELS_BY_PROVIDER "
                "or the config model.<id> section."
            )
    else:
        model_cfg = cfg.get_model_config(old_step.model)
    model_cfg = dict(model_cfg)
    model_cfg.setdefault("id", old_step.model)
    model_cfg.setdefault("provider", "ollama")

    provider = get_provider(model_cfg["provider"])
    provider_cfg = cfg.get_provider_config(model_cfg["provider"])
    client = provider.create_client(
        provider_cfg.get("endpoint", "http://localhost:11434/v1"),
        provider_cfg.get("credential", "ollama"),
    )
    kwargs = provider.build_chat_kwargs(
        model=model_cfg["id"],
        messages=messages,
        temperature=getattr(cfg, "temperature", 0.1),
        think=bool(model_cfg.get("think", False)),
        tools=old_step.tools,
    )
    kwargs["stream"] = False
    response = client.chat.completions.create(**kwargs)

    content = ""
    reasoning = ""
    if response.choices:
        choice = response.choices[0]
        msg = getattr(choice, "message", None)
        if msg is not None:
            content = msg.content or ""
        try:
            reasoning = provider.extract_thinking(response) or ""
        except Exception:
            reasoning = ""
    usage = getattr(response, "usage", None)
    tokens = None
    if usage is not None:
        tokens = {
            "prompt_tokens": getattr(usage, "prompt_tokens", None),
            "completion_tokens": getattr(usage, "completion_tokens", None),
            "total_tokens": getattr(usage, "total_tokens", None),
        }

    steps = store.list_steps(conv_id)
    next_step = max((s.step for s in steps), default=0) + 1
    new_step = Step(
        conversation_id=conv_id,
        step=next_step,
        created_at=datetime.datetime.now().isoformat(timespec="seconds"),
        model=model_cfg["id"],
        execution=Execution.TOOL.value,
        status="ok",
        user_msg=old_step.user_msg,
        assistant={"content": content, "reasoning": reasoning, "tool_calls": []},
        tool_results=[],
        tokens=tokens,
        edits=[old_step.to_dict()],
        messages=messages,
        tools=old_step.tools,
    )
    store.record_step(new_step)
    return new_step
