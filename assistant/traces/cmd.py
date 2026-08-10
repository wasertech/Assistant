"""The ``traces`` built-in command (Phase 1: list/show/regen/help).

Registered in ``assistant.builtin_cmds.BUILTIN_COMMANDS`` and dispatched by
``_try_builtin`` (``shell.py``) as ``traces_fn(rest.split())``. Rendering
follows the builtin convention: ``shell = XSH.shell.shell`` then
``_log_md(shell, content)`` for Rich Markdown output.
"""

import datetime
import json
import os
from typing import Any, Dict, List, Optional

from assistant.traces.export import export_arrow, export_oneos, export_sft
from assistant.traces.schema import Execution, Step
from assistant.traces.store import store

TRACES_HELP = """Usage: traces <subcommand> [options]

Subcommands:
  list [--status X] [--model Y] [--limit N]  List past conversations (default 20)
  show <id> [--step N]                       Show conversation steps (one turn per section)
  regen <id> <step> [--model <id>]           Regenerate a step with the LLM
  curate [id] [--search Q] [--status S] [--model M] [--all] [--limit N]
                                             Curation wizard; without id: searchable picker
  export <id|--all> [--format oneos|sft|arrow] [--output PATH|--output-dir DIR]
                                             Export steps as OneOS/SFT/Arrow files
  help                                       Show this help"""

_VALUE_FLAGS = (
    "--status",
    "--model",
    "--limit",
    "--step",
    "--format",
    "--output",
    "--output-dir",
    "--search",
)

_BOOL_FLAGS = ("--all",)


def _log_md(shell, content):
    """Helper to lazily load and log Markdown content."""
    from rich.markdown import Markdown

    shell.log_response(Markdown(content))


def _log_md_plain(shell, content):
    """Lazily log Markdown without the Assistant response frame (curate paths)."""
    from rich.markdown import Markdown

    shell.log_markdown(Markdown(content))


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
        elif a in _BOOL_FLAGS:
            opts[a[2:]] = True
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
        f"## Step {step.step} - {step.execution} ({step.status})",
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
        parts.append(
            f"\n<details><summary>Reasoning</summary>\n\n{reasoning}\n\n</details>"
        )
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


def _default_export_dir() -> str:
    """Legacy OneOS directory: ``<ASSISTANT_PATH>/data/conversations``."""
    from assistant import ASSISTANT_PATH

    return os.path.join(ASSISTANT_PATH, "data", "conversations")


def _write_jsonl(path: str, records: List[Dict[str, Any]]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


def _export_one_conversation(
    store, conv_id: str, fmt: str, output_dir: str, output: Optional[str], cfg=None
) -> str:
    """Export a single conversation and return the written path."""
    if fmt == "oneos":
        path = output or os.path.join(output_dir, f"{conv_id}.jsonl")
        _write_jsonl(path, export_oneos(store, conv_id, cfg=cfg))
        return path
    if fmt == "sft":
        path = output or os.path.join(output_dir, f"{conv_id}_sft.jsonl")
        _write_jsonl(path, export_sft(store, conv_id))
        return path
    path = output or os.path.join(output_dir, f"{conv_id}.parquet")
    return export_arrow(store, [conv_id], path, cfg=cfg)


def _traces_export(shell, args: List[str]) -> int:
    from assistant.config import get_config

    opts = _parse_opts(args)
    if opts.get("help"):
        _log_md(shell, TRACES_HELP)
        return 0
    positional = opts.get("_positional", [])
    fmt = (opts.get("format") or "oneos").lower()
    if fmt not in ("oneos", "sft", "arrow"):
        _log_md(shell, f"traces export error: unknown format {fmt!r} (oneos|sft|arrow)")
        return 1
    output_dir = opts.get("output-dir") or _default_export_dir()

    if "--all" in positional or opts.get("all"):
        if opts.get("output"):
            _log_md(
                shell,
                "traces export error: --output cannot be used with --all "
                "(use --output-dir)",
            )
            return 1
        # Conversations without steps (empty sessions) have nothing to export.
        conversations = [
            c for c in store.list_conversations(limit=1000) if c.n_steps > 0
        ]
        if not conversations:
            _log_md(shell, "traces export error: no conversations with steps to export")
            return 1
        try:
            if fmt == "arrow":
                path = opts.get("output") or os.path.join(
                    output_dir, "traces_export.parquet"
                )
                export_arrow(
                    store, [c.id for c in conversations], path, cfg=get_config()
                )
                _log_md(
                    shell, f"Exported {len(conversations)} conversation(s) to `{path}`"
                )
                return 0
            paths = [
                _export_one_conversation(
                    store, c.id, fmt, output_dir, None, cfg=get_config()
                )
                for c in conversations
            ]
        except ValueError as e:
            _log_md(shell, f"traces export error: {e}")
            return 1
        _log_md(shell, "Exported:\n" + "\n".join(f"- {p}" for p in paths))
        return 0

    if not positional:
        _log_md(
            shell,
            "Usage: traces export <id|--all> "
            "[--format oneos|sft|arrow] [--output PATH|--output-dir DIR]",
        )
        return 1
    conv_id = positional[0]
    if store.get_conversation(conv_id) is None:
        _log_md(shell, f"traces export error: conversation {conv_id} not found")
        return 1
    try:
        path = _export_one_conversation(
            store, conv_id, fmt, output_dir, opts.get("output"), cfg=get_config()
        )
    except ValueError as e:
        _log_md(shell, f"traces export error: {e}")
        return 1
    _log_md(shell, f"Exported to `{path}`")
    return 0


_PICKER_PAGE_SIZE = 15


def _curate_subject(conv) -> str:
    """Subject line for the picker: conversation subject, else first user message."""
    subject = (conv.subject or conv.first_user or "").strip()
    if not subject:
        return "-"
    flat = " ".join(subject.split())
    return flat if len(flat) <= 48 else flat[:47] + "…"


def _curate_picker(shell, opts) -> int:
    """Interactive picker over curatable conversations (plain input()).

    Default: conversations with at least one step and not validated
    (``--all`` lifts the step filter). A number picks; ``n``/``p`` paginate
    (only when several pages); any other non-empty input becomes a search
    that re-filters the list by id/subject/first user message.

    Requires a real terminal on stdin; refuses with a message when piped.
    """
    import sys

    from assistant.traces.curate import curate_conversation

    if not sys.stdin.isatty():
        _log_md_plain(
            shell,
            "traces curate (picker) requires a terminal. "
            "Use 'traces curate <id>' or run interactively.",
        )
        return 1

    search = opts.get("search") or None
    status = opts.get("status") or None
    model = opts.get("model") or None
    try:
        page_size = int(opts.get("limit", _PICKER_PAGE_SIZE))
    except (TypeError, ValueError):
        page_size = _PICKER_PAGE_SIZE
    if page_size < 1:
        page_size = _PICKER_PAGE_SIZE
    min_steps = 0 if opts.get("all") else 1
    exclude_status = None if status else "validated"

    page = 1
    while True:
        total = store.count_conversations(
            status=status,
            model=model,
            search=search,
            min_steps=min_steps,
            exclude_status=exclude_status,
        )
        if total == 0:
            if search:
                _log_md_plain(shell, f'No conversation matches "{search}".')
            else:
                _log_md_plain(shell, "No non-validated conversation to curate.")
            return 0
        pages = max(1, (total + page_size - 1) // page_size)
        page = max(1, min(page, pages))
        offset = (page - 1) * page_size
        conversations = store.list_conversations(
            limit=page_size,
            status=status,
            model=model,
            search=search,
            min_steps=min_steps,
            offset=offset,
            exclude_status=exclude_status,
        )
        header = f"\n Conversations à curer ({total})"
        if search:
            header += f" — recherche « {search} »"
        print(header + " :")
        for i, conv in enumerate(conversations, start=offset + 1):
            when = (conv.created_at or "")[11:16]
            print(
                f" [{i:>3}] {when}  {conv.id}  {conv.status}  "
                f"{conv.n_steps} step(s)  « {_curate_subject(conv)} »"
            )
        footer = f"(page {page}/{pages} — {total} convs)"
        if pages > 1:
            footer += " — [n] suivante [p] précédente"
        footer += " — [q] quitter — autre saisie : recherche"
        print(footer)
        try:
            raw = input(" -> ").strip()
        except (EOFError, KeyboardInterrupt):
            return 0
        if not raw or raw == "q":
            return 0
        if pages > 1 and raw == "n":
            page += 1
            continue
        if pages > 1 and raw == "p":
            page = max(1, page - 1)
            continue
        try:
            pick = int(raw)
        except ValueError:
            search = raw  # any non-numeric input becomes a search
            page = 1
            continue
        local = pick - offset
        if 1 <= local <= len(conversations):
            conv_id = conversations[local - 1].id
            steps = store.list_steps(conv_id)
            if not steps:
                _log_md_plain(shell, f"Conversation {conv_id} has no recorded steps.")
                return 0
            curate_conversation(
                conv_id, steps, store, log=lambda md: _log_md_plain(shell, md)
            )
            return 0
        print(f"Choix invalide: {pick} (1..{total})")


def _traces_curate(shell, args: List[str]) -> int:
    """Run the interactive curation wizard on one conversation.

    ``traces curate`` shows a searchable, paginated picker over curatable
    conversations (at least one step, not validated); ``traces curate <id>``
    jumps straight into the wizard. All mutations go through the store, so
    nothing is written unless the user acts.
    """
    opts = _parse_opts(args)
    if opts.get("help"):
        _log_md(shell, TRACES_HELP)
        return 0
    positional = opts.get("_positional", [])
    if positional and positional[0] == "help":
        _log_md(shell, TRACES_HELP)
        return 0

    import sys

    if not sys.stdin.isatty():
        _log_md_plain(
            shell,
            "traces curate requires a terminal. "
            "Use 'traces curate <id>' or run interactively.",
        )
        return 1

    if not positional:
        return _curate_picker(shell, opts)
    conv_id = positional[0]
    if store.get_conversation(conv_id) is None:
        _log_md_plain(shell, f"Conversation {conv_id} not found.")
        return 1
    steps = store.list_steps(conv_id)
    if not steps:
        _log_md_plain(shell, f"Conversation {conv_id} has no recorded steps.")
        return 0
    from assistant.traces.curate import curate_conversation

    # Render step summaries through the shell's markdown path (log_response),
    # not raw print — otherwise the wizard dumps unrendered markdown.
    curate_conversation(conv_id, steps, store, log=lambda md: _log_md_plain(shell, md))
    return 0


def traces_fn(args: Optional[List[str]], stdin=None) -> int:
    """Inspect, regenerate, curate and export conversation traces (list/show/regen/curate/export)."""
    from xonsh.built_ins import XSH

    shell = XSH.shell.shell
    if args is None:
        args = []
    if not args:
        return _traces_curate(shell, [])
    if args[0] in ("-h", "--help", "help"):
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
        if subcmd == "curate":
            return _traces_curate(shell, args[1:])
        if subcmd == "export":
            return _traces_export(shell, args[1:])
        _log_md(shell, f"Unknown subcommand: {subcmd}\n\n{TRACES_HELP}")
        return 1
    except Exception as e:
        _log_md(shell, f"traces {subcmd} error: {e}")
        return 1


def _resolve_regen_model(model_id: Optional[str], cfg: Any, step_model: str) -> dict:
    """Resolve the model for a regen call (Phase 7).

    Cascade: an explicit ``model_id`` wins, otherwise the configured traces
    role model (``traces.model``), otherwise the step's original model. An
    explicit or configured-but-unknown model id raises ``ValueError`` instead
    of silently falling back.
    """
    if model_id:
        model_cfg = cfg.get_model_config(model_id)
        if "id" not in model_cfg:
            raise ValueError(
                f"Unknown model: {model_id}. Use a model id from DEFAULT_MODELS_BY_PROVIDER "
                "or the config model.<id> section."
            )
    elif cfg.traces_model is not None:
        traces_model = cfg.traces_model
        model_cfg = cfg.get_model_config(traces_model)
        if "id" not in model_cfg:
            raise ValueError(
                f"Unknown model: {traces_model}. Use a model id from DEFAULT_MODELS_BY_PROVIDER "
                "or the config model.<id> section."
            )
    else:
        model_cfg = cfg.get_model_config(step_model)
    model_cfg = dict(model_cfg)
    model_cfg.setdefault("id", step_model)
    model_cfg.setdefault("provider", "ollama")
    return model_cfg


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

    Model resolution cascade (Phase 7): an explicit ``model_id`` wins,
    otherwise the configured ``traces.model`` role model, otherwise the
    step's original model.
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

    model_cfg = _resolve_regen_model(model_id, cfg, old_step.model)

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

    # Include soft-deleted rows so a regenerated step never collides with a
    # hidden sibling (list_steps filters them out).
    next_step = store.max_step(conv_id) + 1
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
        response_meta={
            "model": model_cfg["id"],
            "temperature": getattr(cfg, "temperature", 0.1),
        },
    )
    store.record_step(new_step)
    return new_step
