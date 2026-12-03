# import warnings
# warnings.filterwarnings("ignore", category="DeprecationWarning", module="prompt_toolkit.eventloop.utils", lineno=118)

import asyncio
import os
import queue
import select
import subprocess
import sys
import threading
import time

# from symtable import Symbol
import traceback
from types import MethodType

# Pipe FDs for SIGINT signal delivery workaround.
# Set by main.py to allow Ctrl+C to interrupt time.sleep() in Python 3.14.
_sigint_pipe_r = -1
_sigint_pipe_w = -1

# from prompt_toolkit.filters import Condition
import ast
import re
from types import MethodType

from prompt_toolkit.application.current import get_app
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory, Suggestion
from prompt_toolkit.clipboard import InMemoryClipboard
from prompt_toolkit.completion import merge_completers
from prompt_toolkit.document import Document
from prompt_toolkit.enums import EditingMode
from prompt_toolkit.history import ThreadedHistory
from prompt_toolkit.key_binding.bindings.emacs import (
    load_emacs_shift_selection_bindings,
)
from prompt_toolkit.key_binding.key_bindings import merge_key_bindings
from prompt_toolkit.keys import Keys
from prompt_toolkit.shortcuts.prompt import PromptSession

# from xonsh.base_shell import Tee  # removed in newer xonsh
from xonsh.built_ins import XSH
from xonsh.codecache import run_compiled_code
from xonsh.events import events
from xonsh.lib.lazyimps import pyghooks, pygments, winutils
from xonsh.platform import HAS_PYGMENTS, ON_POSIX, ON_WINDOWS
from xonsh.shell import transform_command
from xonsh.shells.base_shell import Tee

# from xonsh.jobs import jobs  # removed in newer xonsh
from xonsh.shells.ptk_shell import (
    EditingMode,
    PromptToolkitShell,
    disable_copy_on_deletion,
)
from xonsh.shells.ptk_shell.completer import PromptToolkitCompleter
from xonsh.shells.ptk_shell.formatter import PTKPromptFormatter
from xonsh.shells.ptk_shell.history import PromptToolkitHistory, _cust_history_matches
from xonsh.tools import (
    XonshError,
    print_exception,
)

# Rich imports are lazy to keep startup < 1s.
# They are imported inside functions where used (log_response, log_tool_output, etc.)


# from prompt_toolkit.key_binding import KeyBindings
# from prompt_toolkit.keys import Keys

try:
    from prompt_toolkit.clipboard import DummyClipboard
    from prompt_toolkit.clipboard.pyperclip import PyperclipClipboard

    HAVE_SYS_CLIPBOARD = True
except ImportError:
    HAVE_SYS_CLIPBOARD = False


# from assistant.natural_language.chains.callback_handlers import InputOutputAsyncCallbackHandler  # nlp removed
# from assistant.execer import AssistantExecer
from assistant import ASSISTANT_PATH, I18N, codecache
from assistant.shell.core.builtin.util import BUILTIN_COMMANDS, expand_envvars
from assistant.natural_language.clear import clear_please

# from assistant.procs.specs import AssistantSubprocSpec
# from assistant.procs.pipelines import AssistantCommandPipeline
from assistant.natural_language.exit import exit_please
from assistant.shell.core.interface.user.prompt.toolkit.bindings import (
    load_assistant_bindings,
    load_assistant_emacs_bindings,
)
from assistant.shell.core.interface.user.prompt.toolkit.completer import AssistantCompleter

# AssistantInterface is imported lazily inside kernel_interface property to keep startup < 1s.

def _is_simple_subprocess(line):
    """Return True if ``line`` is a single plain subprocess command with no
    shell operators.

    A "plain" command is exactly one ``<cmd> <arg> ...`` invocation: no
    pipes (``|``), redirections (``>``/``<``/``>>``/``2>&1``), chaining
    (``&&``/``||``), sequences (``;``), backgrounds (``&``) or command
    substitutions (``$(...)``/``...``). Detected via xonsh's own AST so
    quoting is handled correctly (e.g. ``echo "a | b"`` stays literal).

    Used by ``_try_builtin``: a line that is *not* simple must fall through to
    xonsh's parser so the real pipeline executes, instead of the builtin
    swallowing the rest of the line verbatim.

    Returns True for anything the parser rejects, keeping the builtin's
    previous (lenient) behavior for inputs xonsh cannot parse.
    """
    try:
        tree = XSH.execer.parse(line, XSH.ctx)
    except Exception:
        return True

    body = getattr(tree, "body", None)
    if not isinstance(body, list) or len(body) != 1:
        return False  # sequence: `echo a; echo b`
    stmt = body[0]
    if not isinstance(stmt, ast.Expr):
        return False
    call = stmt.value
    # outer wrapper: __xonsh__.subproc_check_boolop(<inner>)
    if not isinstance(call, ast.Call) or len(call.args) != 1:
        return False  # boolop: `echo a && echo b`
    inner = call.args[0]
    if not isinstance(inner, ast.Call):
        return False
    # inner: __xonsh__.subproc_captured_hiddenobject(<cmd-list>)
    if len(inner.args) != 1:
        return False  # pipe / background: `echo a | cat`, `echo a &`
    cmd_list = inner.args[0]
    if not isinstance(cmd_list, ast.List):
        return False
    for elt in cmd_list.elts:
        # every token must be a plain literal (__xonsh__.expand_path("..."))
        # or an env access (__xonsh__.env.<getter>("...", ...)); anything else
        # is a redirect tuple, e.g. `echo a > f`, or a command substitution,
        # e.g. `echo $(date)`.
        if not isinstance(elt, ast.Call):
            return False
        func = elt.func
        if not isinstance(func, ast.Attribute):
            return False
        if func.attr == "expand_path":
            continue  # plain arg / glob / $VAR path expansion
        # Env access receiver: __xonsh__.env. The getter name has drifted
        # across xonsh versions (get → get_stringified in 0.25.0); match the
        # receiver, not the method name.
        value = func.value
        if (
            isinstance(value, ast.Attribute)
            and value.attr == "env"
            and isinstance(value.value, ast.Name)
            and value.value.id == "__xonsh__"
        ):
            continue  # ${VAR} env expansion
        return False
    return True


def _get_primary_tool_key(name):
    """Return the 'primary' argument to highlight for a tool call being
    streamed: the first required parameter in its schema.

    Reads the annotation from ``assistant.tools.TOOL_REGISTRY`` so any newly
    added tool with a ``required`` list is handled automatically — no
    per-tool hardcoding. Returns "" if the tool is unknown or has no required
    params (callers then fall back to showing the raw/whatever).
    """
    try:
        from assistant.tools import TOOL_REGISTRY

        spec = TOOL_REGISTRY[name]["spec"]
        params = spec["function"]["parameters"]
        required = params.get("required") or []
    except (KeyError, TypeError, ImportError):
        return ""
    return str(required[0]) if required else ""


def _extract_primary_value(name, arguments):
    """Best-effort human display of the primary argument of a tool call.

    Works both while the arguments are still streaming (partial JSON) and
    once they form complete JSON: it isolates just the value of the tool's
    primary key (xonsh ``code``, web_search/memory ``query``, read_file
    ``path``, edit_file ``path``, write_file ``path``/``content``, ...).

    - Complete JSON  -> decoded value of the key.
    - Partial JSON   -> the value as it has streamed so far (extracted by
      regex so mid-string completions keep appending, matching the JSON
      value at which the tool will eventually run).
    - Nothing usable -> empty string (panel then just shows the tool name).
    """
    args_text = (arguments or "").strip()
    if not args_text:
        return ""

    key = _get_primary_tool_key(name)

    # Fast path: full JSON parses -> read the key straight from the dict.
    try:
        import json

        parsed = json.loads(args_text)
        if isinstance(parsed, dict) and key and key in parsed:
            return str(parsed[key])
        if isinstance(parsed, dict) and key and not parsed.get(key):
            # Required key present but empty stream so far.
            return ""
        # Unknown/empty dict — keep whatever raw text we have so far.
        return args_text if args_text else ""
    except (ValueError, TypeError):
        pass

    # Partial JSON still streaming: pull the growing value of ``key``.
    if key:
        import re as _re

        m = _re.search(
            r'"%s"\s*:\s*("[^"\\]*(?:\\.[^"\\]*)*"?|[^,\s}\]]+)' % _re.escape(key),
            args_text,
        )
        if m:
            val = m.group(1)
            if val.startswith('"'):
                val = val[1:-1] if val.endswith('"') else val[1:]
            return _decode_json_escapes(val)
        # Key not seen yet (may still be `{"`), or value is a non-string that
        # hasn't closed. Fall through to raw text so feedback stays live.

    return _decode_json_escapes(args_text)


def _decode_json_escapes(val):
    """Decode JSON escape sequences in a (possibly partial) JSON string value.

    The streamed panel shows the raw JSON text of the tool arguments, where a
    real newline is encoded as the two characters ``\\n``. The completed-JSON
    path decodes via json.loads; this helper gives the streaming path the same
    decoded value so the panel never shows a literal ``\\n`` and the
    transition to the finished panel is seamless. Tolerates unterminated
    strings (still streaming): incomplete ``\\uXXXX`` escapes and a dangling
    trailing backslash are left untouched so the value keeps growing cleanly.
    """
    if "\\" not in val:
        return val
    out = []
    i = 0
    n = len(val)
    while i < n:
        c = val[i]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        if i + 1 >= n:
            # Dangling backslash (stream not finished) — keep as-is.
            out.append("\\")
            break
        e = val[i + 1]
        if e == "n":
            out.append("\n")
        elif e == "r":
            out.append("\r")
        elif e == "t":
            out.append("\t")
        elif e == "b":
            out.append("\b")
        elif e == "f":
            out.append("\f")
        elif e == "/":
            out.append("/")
        elif e == '"':
            out.append('"')
        elif e == "\\":
            out.append("\\")
        elif e == "u":
            hexpart = val[i + 2 : i + 6]
            if len(hexpart) == 4:
                try:
                    out.append(chr(int(hexpart, 16)))
                    i += 6
                    continue
                except ValueError:
                    out.append("\\")
                    i += 1
                    continue
            out.append("\\")
            i += 1
            continue
        else:
            # Unknown escape — keep verbatim.
            out.append("\\" + e)
        i += 2
    return "".join(out)


def _get_rich_markdown():
    """Lazy import of rich.markdown.Markdown to keep startup fast."""
    from rich.markdown import Markdown as RichMarkdown

    return RichMarkdown

class UnifiedRenderState:
    """Mutable state backing a single :class:`UnifiedRenderable`.

    Tracks the two areas of the one Rich Live:

    - ``top``: accumulated output (user message, thinking, tool calls, response)
    - ``footer``: the PTK prompt (+ optional spinner / status line)

    The prompt is re-rendered here because PromptToolkitShell hides its native
    prompt while a Rich Live is active; keeping it in the footer makes it visible
    throughout an entire turn instead of only between turns.
    """

    # State-machine states.
    IDLE = "idle"          # waiting for input: prompt + cursor in footer
    ENTERING = "entering"  # user pressed enter: show their message at top
    WORKING = "working"    # agent active: prompt with '!' + spinner in footer
    INTRO = "intro"        # intro message shown at top, prompt in footer

    def __init__(self, console):
        self.console = console
        self.state = self.IDLE
        self.top = []          # list of Rich renderables (accumulated output)
        self.prompt_tokens = []  # (style, str) tuples for the footer prompt
        self.prompt_end = "?"  # trailing symbol: '?' idle, '!' working
        self.spinner_active = False  # render the spinner in the footer
        self.spinner_status = ""       # spinner status text (agent name + event)
        self.user_message = ""         # user's typed message (rendered at top)


class UnifiedRenderable:
    """Single Rich renderable for the interactive assistant session.

    Renders two areas wrapped by ONE Rich Live:

    - top: accumulated output (user message, thinking, tool calls, response)
    - footer: the PTK prompt + spinner/cursor

    PromptToolkitShell hides its native prompt while a Live is active, so the
    prompt is re-rendered here in the footer to stay visible throughout a turn.
    """

    def __init__(self, state: UnifiedRenderState):
        self.state = state

    def __rich_console__(self, console, options):
        from rich.console import Group
        from rich.text import Text

        # --- top area: accumulated output ---
        top_children = list(self.state.top)

        # --- footer area: spinner (if active) + prompt, one line ---
        footer_children = []
        if self.state.spinner_active:
            footer_children.append(_StatusTicker(self.state.spinner_status))
        if self.state.prompt_tokens:
            # Render the PTK prompt tokens. prompt_toolkit ``FormattedText`` has no
            # ``__rich_console__``, so rebuild a plain ``Text`` from the token text;
            # per-token color preservation from the xonsh style is a follow-up.
            plain = "".join(text for _, text in self.state.prompt_tokens)
            footer_children.append(Text(plain + self.state.prompt_end))
        else:
            footer_children.append(Text(f"{self._default_prompt()}{self.state.prompt_end} "))

        footer = Group(*footer_children)
        yield Group(*top_children, footer)

    def _default_prompt(self):
        """Fallback prompt used when no PTK prompt tokens are available."""
        return "❯ "

def _lm_error_message(error):
    """Build a clean, human-readable message from an LM provider error.

    Prefers the server's own reply: walks the exception chain for a requests
    response (``HTTPChatClient._raise_for_status`` re-raises a new HTTPError
    whose ``__cause__`` carries the original one with ``.response``), extracts
    the JSON ``error`` field or the raw body, and formats it as
    ``HTTP {status} — {detail}``. Falls back to the exception text (connection
    refused is trimmed to host:port).
    """
    if isinstance(error, str):
        return error
    response = None
    for exc in (error, getattr(error, "__cause__", None)):
        response = getattr(exc, "response", None)
        if response is not None:
            break
    if response is not None:
        status = getattr(response, "status_code", "")
        detail = ""
        try:
            body = (response.text or "").strip()
        except Exception:
            body = ""
        if body:
            import json

            try:
                parsed = json.loads(body)
            except Exception:
                parsed = None
            if isinstance(parsed, dict):
                err = parsed.get("error")
                if isinstance(err, str) and err.strip():
                    detail = err.strip()
                elif isinstance(err, dict) and err.get("message"):
                    detail = str(err["message"]).strip()
            if not detail:
                detail = body
        if len(detail) > 300:
            detail = detail[:300] + "…"
        if detail:
            return f"HTTP {status} — {detail}"
        if status:
            return f"HTTP {status}"
    text = str(error).strip()
    m = re.search(r"host='([^']*)', port=(\d+)", text)
    if m and ("refused" in text or "Max retries exceeded" in text):
        return f"Cannot reach {m.group(1)}:{m.group(2)}"
    return text


class ThinkingText:
    """Renderable for agent thinking: italic dim gray Markdown, out of any box.

    Contrasts with the spoken response (cyan/default) per ISSUE 2.2. Identified
    by type so the streaming loop can replace (not accumulate) the thinking
    renderable in the Live Group.
    """

    def __init__(self, text):
        self.text = text

    def __rich_console__(self, console, options):
        from rich.markdown import Markdown
        from rich.styled import Styled

        from assistant.display import get_display_config

        yield Styled(Markdown(self.text), get_display_config().thinking_style)


class _StatusTicker:
    """Renderable that animates a status line over time.

    A plain ``Spinner`` shows static text, so a long single call (e.g. a
    compaction summarization that can take many seconds) looks frozen. This
    renderable recomputes its label at every Live refresh — the elapsed clock
    counts up ("… · 12s") — while the dot frame keeps advancing on one persistent
    Spinner, so a slow operation visibly lives instead of appearing hung.
    """

    def __init__(self, text: str):
        self.text = text
        self._start = time.time()
        from rich.spinner import Spinner as _Spinner

        self._spinner = _Spinner("dots", text, speed=0.8)

    def __rich_console__(self, console, options):
        elapsed = int(time.time() - self._start)
        label = f"{self.text} · {elapsed}s" if elapsed >= 1 else self.text
        # Reuse the same Spinner instance so its start_time persists and the dot
        # frame keeps advancing across Live refreshes (a fresh Spinner each render
        # would always show frame 0 and never animate).
        self._spinner.update(text=label)
        yield self._spinner


def _dispose_stale_lives(console):
    """Stop any resident Rich Live on `console` so a new Live always starts with
    an empty _live_stack (Rich 3.14: a Live.start() while the stack is non-empty
    becomes a nested live with no refresh thread — the non-animating zombie)."""
    stack = getattr(console, "_live_stack", None)
    if not isinstance(stack, list) or not stack:
        return
    for live in list(stack):
        try:
            _join_live(live)
        except Exception:
            pass


def _join_live(live):
    """Force-stop a Rich Live's refresh thread regardless of nesting.

    ``Live.stop()`` only runs the full teardown (stopping ``_refresh_thread``,
    unloading the render hook) when the live owns the console's live stack.
    A nested live returns early, leaving the owner's refresh thread running —
    the zombie spinner. This helper stops the thread first, then delegates to
    ``stop()``.

    ``console.clear_live()`` pops the top of ``_live_stack`` (LIFO), not the
    live by identity, so if a stale live sits above this one it is popped
    instead and this live is left in the stack. The next ``Live.start()``
    would then see a non-empty stack and become nested (zombie again). We
    therefore also remove this live from the stack explicitly.
    """
    thread = getattr(live, "_refresh_thread", None)
    if thread is not None:
        try:
            thread.stop()
        except Exception:
            pass
        try:
            live._refresh_thread = None
        except Exception:
            pass
    try:
        live.stop()
    except Exception:
        pass
    console = getattr(live, "console", None)
    stack = getattr(console, "_live_stack", None)
    if stack is not None:
        try:
            for i, entry in enumerate(stack):
                if entry is live:
                    del stack[i]
                    break
        except Exception:
            pass


def _strip_markdown(text: str) -> str:
    """Strip markdown formatting from text for TTS playback."""
    # Remove code blocks (``` ... ```)
    text = re.sub(r"```[\s\S]*?```", "", text)
    # Remove inline code (` ... `)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    # Remove image links ![alt](url) → just alt text
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    # Remove links [text](url) → just text
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    # Remove HTML tags
    text = re.sub(r"<[^>]+>", "", text)
    # Remove header markers
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    # Remove bold/italic markers
    text = re.sub(r"\*\*\*(.+?)\*\*\*", r"\1", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"\*(.+?)\*", r"\1", text)
    text = re.sub(r"___(.+?)___", r"\1", text)
    text = re.sub(r"__(.+?)__", r"\1", text)
    text = re.sub(r"_(.+?)_", r"\1", text)
    # Remove strikethrough
    text = re.sub(r"~~(.+?)~~", r"\1", text)
    # Remove blockquote markers
    text = re.sub(r"^>\s+", "", text, flags=re.MULTILINE)
    # Remove list markers
    text = re.sub(r"^[-*+]\s+", "", text, flags=re.MULTILINE)
    # Remove horizontal rules
    text = re.sub(r"^[-*_]{3,}\s*$", "", text, flags=re.MULTILINE)
    # Remove emojis (covers all emoji ranges including symbols, supplemental, and variation selectors)
    text = re.sub(
        r"[\u2600-\u26FF\u2700-\u27BF\u2300-\u23FF\u2B50\u2763\u2764\u200D\U0001F000-\U0001F9FF\U0001FA00-\U0001FAFF\U0001FB00-\U0001FBFF]",
        "",
        text,
    )
    # Remove line breaks (replace multiple newlines with single space)
    text = re.sub(r"\n{2,}", " ", text)
    # Clean up whitespace
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _missing_command_name(exc_info):
    """Return the missing executable name when a failure is command-not-found.

    Prose routed through xonsh subprocess mode (``no I mean …`` compiles as the
    command ``no``) surfaces as ``FileNotFoundError`` from ``subprocess.Popen``
    deep inside xonsh's procs machinery. Returning the name lets the shell print
    a one-liner instead of a full Popen traceback and hand the line to NLP —
    otherwise conversational input looks like it was executed as an action.
    Returns ``None`` for anything else so the caller keeps the full traceback.
    """
    exc = exc_info[1] if exc_info else None
    if isinstance(exc, FileNotFoundError):
        name = getattr(exc, "filename", None)
        if name:
            return name
        if len(exc.args) > 1 and exc.args[1]:
            return exc.args[1]
    return None


class AssistantShell(PromptToolkitShell):
    _console = None
    _error_console = None

    @property
    def console(self):
        if self._console is None:
            from rich.console import Console

            # Pin the file at creation time. Rich resolves `file` dynamically
            # (sys.stdout / sys.stderr) on every access, and execute_xonsh
            # redirects both globally while capturing tool output — an unpinned
            # console would render Live frames into the capture buffer: the
            # pending box becomes invisible AND spinner frames leak into the
            # captured tool output.
            self._console = Console(file=sys.stdout)
        return self._console

    @property
    def error_console(self):
        if self._error_console is None:
            from rich.console import Console

            self._error_console = Console(stderr=True, file=sys.stderr, style="bold red")
        return self._error_console

    def _register_shell_predictor(self):
        """Teach the outer REPL that the assistant is an interactive shell.

        When this assistant runs nested inside another assistant session, the
        outer REPL decides whether to pty-capture the inner `assistant -n`
        based on xonsh's threadable predictor.  Without an entry, the launcher
        (a text script with no binary markers) is predicted threadable, so the
        outer captures its stdout into a pipe and the inner loses the real
        terminal (TUI children like nvtop can no longer quit on F10).

        Registering ``predict_shell`` — the exact mechanism xonsh already uses
        for python/bash/xonsh/zsh — makes an interactive run (no ``-c`` or
        filename) non-threadable, so the outer passes the real terminal through.
        Register all invocation forms: basename, typed argv[0], and resolved
        absolute path (``cached_name`` keys on the raw path when the basename
        is not on the outer's PATH).
        """
        try:
            from xonsh.commands_cache import predict_shell

            cache = XSH.commands_cache
            predictors = getattr(cache, "threadable_predictors", None)
            if predictors is None:
                return
            launcher = os.path.realpath(sys.argv[0])
            for name in {
                os.path.basename(launcher),
                sys.argv[0],
                os.path.abspath(sys.argv[0]),
                launcher,
            }:
                predictors[name] = predict_shell
        except Exception:
            # Idempotent; never break REPL startup over predictor registration.
            pass

    def __init__(self, **kwargs):
        if not XSH.env.get("XONSH_DEBUG", False):
            __import__("warnings").filterwarnings(
                "ignore",
                "There is no current event loop",
                DeprecationWarning,
                module="prompt_toolkit.application.application",
            )

        ptk_args = kwargs.pop("ptk_args", {})
        super().__init__(**kwargs)
        self._register_shell_predictor()
        if ON_WINDOWS:
            winutils.enable_virtual_terminal_processing()
        self._first_prompt = True
        self.history = ThreadedHistory(PromptToolkitHistory())
        self.push = self._push

        ptk_args.setdefault("history", self.history)
        if not XSH.env.get("XONSH_COPY_ON_DELETE", False):
            disable_copy_on_deletion()
        if HAVE_SYS_CLIPBOARD and (XSH.env.get("XONSH_USE_SYSTEM_CLIPBOARD", True)):
            default_clipboard = PyperclipClipboard()
        else:
            default_clipboard = InMemoryClipboard()
        ptk_args.setdefault("clipboard", default_clipboard)
        self.prompter: PromptSession = PromptSession(**ptk_args)

        self.prompt_formatter = PTKPromptFormatter(self)

        # Wrap in a deduplicating completer that strips trailing whitespace
        # before comparing, so 'README.md' and 'README.md ' are deduplicated.

        class _DedupCompleter:
            def __init__(self, inner):
                self.inner = inner

            def get_completions(self, document, complete_event):
                seen = set()
                for comp in self.inner.get_completions(document, complete_event):
                    key = (
                        document.text[: document.cursor_position + comp.start_position]
                        + comp.text.rstrip()
                        + document.text[document.cursor_position :]
                    )
                    if key in seen:
                        continue
                    seen.add(key)
                    yield comp

        self.pt_completer = _DedupCompleter(
            merge_completers(
                [
                    AssistantCompleter(),
                    PromptToolkitCompleter(self.completer, self.ctx, self),
                ]
            )
        )

        # Use the xonsh bindings from parent init (which includes multiline_carriage_return)
        # instead of the default PTK bindings.
        xonsh_bindings = self.key_bindings
        self.key_bindings = load_assistant_bindings(xonsh_bindings)
        self._overrides_deprecation_warning_shown = False

        # Store original `_history_matches` in case we need to restore it
        self._history_matches_orig = self.prompter.default_buffer._history_matches
        # This assumes that PromptToolkitShell is a singleton
        events.on_ptk_create.fire(
            prompter=self.prompter,
            history=self.history,
            completer=self.pt_completer,
            bindings=self.key_bindings,
        )
        # Goes at the end, since _MergedKeyBindings objects do not have
        # an add() function, which is necessary for on_ptk_create events
        self._key_bindings_merge = merge_key_bindings(
            [self.key_bindings, load_assistant_emacs_bindings()]
        )

        self._register_builtins()
        self._ensure_kernel_interface_listening_setup()

        callbacks = []
        self.is_listening = False
        self.is_speaking = False
        self._tts_stop_event = threading.Event()
        self._listen_stop_event = (
            threading.Event()
        )  # Dedicated stop event for listen — NOT cleared by singleline()
        self.asr_stop_event = threading.Event()
        self._tts_thread = None
        self._tts_queue = queue.Queue()
        self._tts_worker_started = False
        # Warmup intro: runs in a background thread so the prompt is shown
        # immediately; the intro text is generated and spoken concurrently.
        self._warmup_thread = None
        self._warmup_anim_thread = None
        self._warmup_stop = threading.Event()
        self._warmup_active = False
        self._warmup_hidden = False
        self._warmup_frame = 0
        self._warmup_msg_idx = 0
        self._warmup_last_active = time.time()
        self._warmup_base_tokens = None
        self._warmup_prompt_backup = None
        self._warmup_status = ""

        # Lazy init: defer AssistantInterface creation to avoid ~4s warmup on startup
        object.__setattr__(self, "_kernel_interface", None)

        self.is_debug = bool(
            XSH.env.get(
                "DEBUG",
                True if os.environ.get("DEBUG", "False").lower() == "true" else False,
            )
        )

        # 3.1: End-of-conversation idle timer (3 min)
        self._idle_timer = None
        self._idle_timeout = 180  # 3 minutes
        self._last_conversation = []
        # Queued input during execution (THREAD B).
        self._input_reader_stop = threading.Event()
        self._input_reader_active = threading.Event()
        self._input_reader_thread = None
        self._pending_input_queue = queue.Queue()

    @property
    def kernel_interface(self):
        """Lazy-loaded property for AssistantInterface to avoid warmup on startup."""
        if not hasattr(self, "_kernel_interface") or self._kernel_interface is None:
            from assistant.natural_language.interface import AssistantInterface

            callbacks = []
            self._kernel_interface = AssistantInterface(
                verbose=self.is_debug, callbacks=callbacks
            )
            self._kernel_interface._shell = self  # Allow operators to access shell ctx

        return self._kernel_interface

    def _start_idle_timer(self, conversation: list):
        """Start the idle timer for end-of-conversation reflection (3.1)."""
        self._cancel_idle_timer()
        self._last_conversation = conversation

        def _on_timeout():
            # P4 (experimental): break the idle silence with a changing phrase.
            try:
                self._display_boredom()
            except Exception as e:
                if self.is_debug:
                    print(f"[DEBUG] Boredom display error: {e}", file=sys.stderr)
            try:
                from assistant.memory import memory

                if self._last_conversation:
                    agent_client = getattr(self.kernel_interface, "agent_client", None)
                    memory.end_of_conversation_reflection(
                        self._last_conversation, agent_client=agent_client
                    )
                    if self.is_debug:
                        print(
                            "[DEBUG] End-of-conversation reflection triggered",
                            file=sys.stderr,
                        )
            except Exception as e:
                if self.is_debug:
                    print(f"[DEBUG] Idle timer reflection error: {e}", file=sys.stderr)

        self._idle_timer = threading.Timer(self._idle_timeout, _on_timeout)
        self._idle_timer.daemon = True
        self._idle_timer.start()

    def _cancel_idle_timer(self):
        """Cancel the idle timer if running."""
        timer = getattr(self, "_idle_timer", None)
        if timer is not None:
            timer.cancel()
            self._idle_timer = None

    def _display_boredom(self):
        """Display a boredom/prep phrase after a period of inactivity (P4, experimental).

        The phrase changes on each idle period to stay interesting. Pure display —
        the phrase list lives in ``assistant/natural_language/boredom.py``.
        """
        from rich.text import Text

        from assistant.natural_language.boredom import get_random_boredom

        self.console.print(Text(get_random_boredom(), style="dim italic"))

    @property
    def is_asr(self):
        """Lazy check if ASR is available."""
        ki = self.kernel_interface
        return hasattr(ki) and ki is not None and ki.is_asr

    def _ensure_kernel_interface_listening_setup(self):
        """Setup kernel interface related handlers when first accessed."""
        from xonsh.events import events

        # Handler for command suggestions in prompt (only add once)
        if not hasattr(self, "_suggestion_handler_added"):

            @events.on_prompt_rendered
            def handler_before_render(app, **kwargs):
                if not app.current_buffer.text and (
                    suggestion := XSH.env.get("XONSH_PROMPT_NEXT_CMD_SUGGESTION")
                ):
                    app.current_buffer.suggestion = Suggestion(suggestion)
                    XSH.env["XONSH_PROMPT_NEXT_CMD_SUGGESTION"] = ""

            self.prompter.app.before_render.add_handler(handler_before_render)
            object.__setattr__(self, "_suggestion_handler_added", True)

        # Register command not found handler for LLM routing
        @events.on_command_not_found
        def _on_command_not_found(cmd, **kwargs):
            """Called when xonsh can't find a command. Routes to LLM if available."""
            if not cmd or not cmd[0]:
                return None  # Let error be raised

            # Only try LLM if kernel interface is available
            if not hasattr(self, "kernel_interface") or self.kernel_interface is None:
                return None

            try:
                self._route_to_nlp(" ".join(cmd), XSH.history)
                return [sys.executable, "-c", ""]
            except Exception as e:
                self.log_error(e)

            return None  # Let original error be raised

    def _register_builtins(self):
        """Register built-in commands as xonsh aliases for LLM visibility."""
        for name, cmd_info in BUILTIN_COMMANDS.items():
            fn = cmd_info.get("fn")
            if fn is not None:
                XSH.aliases[name] = fn

    # Memory v2 (Phase 4): global memory is SQLite-backed (smart read cap, rowid delete).

    def default(self, line, raw_line=None):
        """Implements code execution."""
        line = line if line.endswith("\n") else line + "\n"
        if not self.need_more_lines:  # this is the first line
            if not raw_line:
                self.src_starts_with_space = False
            else:
                self.src_starts_with_space = raw_line[0].isspace()

        src, code = self.push(line)
        if code is None:
            return

        events.on_precommand.fire(cmd=src)

        env = XSH.env
        hist = XSH.history  # pylint: disable=no-member
        ts1 = None
        enc = env.get("XONSH_ENCODING")
        err = env.get("XONSH_ENCODING_ERRORS")
        co = env.get("XONSH_CAPTURE_ALWAYS")
        env["XONSH_CAPTURE_ALWAYS"] = True if not co else co
        tee = Tee(encoding=enc, errors=err)
        ts0 = time.time()
        exc_info = (None, None, None)
        error_msg = None
        try:
            exc_info = run_compiled_code(code, self.ctx, None, "single")
            if exc_info != (None, None, None):
                raise exc_info[1]
            ts1 = time.time()
            if hist is not None and hist.last_cmd_rtn is None:
                hist.last_cmd_rtn = 0  # returncode for success
        except XonshError as e:
            error_msg = e.args[0] if e.args else str(e)
            print(error_msg, file=sys.stderr)
            if hist is not None and hist.last_cmd_rtn is None:
                hist.last_cmd_rtn = 1  # return code for failure
        except (SystemExit, KeyboardInterrupt) as err:
            raise err
        except BaseException:
            # A subprocess that doesn't exist — e.g. conversational prose like
            # "no I mean …" parsed as the command ``no`` — raises
            # FileNotFoundError inside xonsh's procs machinery. Dumping the
            # whole Popen traceback for a merely-unknown command is noise and,
            # for prose, looks like the user's words were executed as an
            # action. Print a one-liner and let the NLP routing below take over.
            missing = _missing_command_name(exc_info)
            if missing:
                error_msg = f"Command not found: '{missing}'"
            else:
                error_msg = "".join(traceback.format_exception(*exc_info)).strip()
            print(error_msg, file=sys.stderr)
            if hist is not None and hist.last_cmd_rtn is None:
                hist.last_cmd_rtn = 1  # return code for failure
        finally:
            ts1 = ts1 or time.time()
            tee_out = tee.getvalue()
            info = self._append_history(
                inp=src,
                ts=[ts0, ts1],
                spc=self.src_starts_with_space,
                tee_out=tee_out,
                cwd=self.precwd,
            )
            cmd_rtn = info.get("rtn") if info else None
            if not isinstance(exc_info[1], SystemExit):
                events.on_postcommand.fire(
                    cmd=info["inp"],
                    rtn=info["rtn"],
                    out=info.get("out", None),
                    ts=info["ts"],
                )
            if (
                tee_out
                and env.get("XONSH_APPEND_NEWLINE")
                and not tee_out.endswith(os.linesep)
            ):
                print(os.linesep, end="")
            tee.close()
            self._fix_cwd()

        env["XONSH_CAPTURE_ALWAYS"] = co

        cmd_failed = False
        if cmd_rtn is not None and cmd_rtn != 0:
            cmd_failed = True

        if self.is_debug:
            print(
                f"[DEBUG default] cmd_failed={cmd_failed}, error_msg={repr(error_msg)[:80]}, cmd_rtn={cmd_rtn}",
                file=sys.stderr,
            )

        # 1.5: xonsh help/super-help resolving to None — route to the model so it
        # can help with context (the user may have mistyped or be asking about
        # something xonsh doesn't know).
        # xonsh outputs "Resolved <name>: None" when the object doesn't exist.
        if (
            not cmd_failed
            and not error_msg
            and hasattr(self, "kernel_interface")
            and self.kernel_interface is not None
        ):
            stripped = (raw_line or line).strip().rstrip("\n")
            # Syntax: obj? or obj?? (not ? obj)
            is_help_cmd = stripped.endswith("?") or stripped.endswith("??")
            # xonsh failure pattern: "Resolved <name>: None"
            help_resolved_none = bool(
                re.search(r"Resolved\s+\S+:\s*None", tee_out or "")
            )
            if is_help_cmd and help_resolved_none:
                original_cmd = stripped
                nlp_error = f"Help resolved to None: {stripped}"
                try:
                    self._route_to_nlp(original_cmd, hist, error=nlp_error)
                    return True
                except Exception as e:
                    if self.is_debug:
                        print(
                            f"[DEBUG default] _route_to_nlp (help None) failed: {e}",
                            file=sys.stderr,
                        )
                    pass

        if (
            (cmd_failed or error_msg)
            and hasattr(self, "kernel_interface")
            and self.kernel_interface is not None
        ):
            original_cmd = (raw_line or line).strip().rstrip("\n")
            nlp_error = (
                error_msg
                if error_msg
                else f"Command returned non-zero exit code {cmd_rtn}"
            )
            try:
                self._route_to_nlp(original_cmd, hist, error=nlp_error, interpreted=src)
                return True
            except Exception as e:
                if self.is_debug:
                    print(f"[DEBUG default] _route_to_nlp failed: {e}", file=sys.stderr)
                pass

        if XSH.exit is not None:  # pylint: disable=no-member
            return True

    def is_line_which_builtin(self, line) -> bool:
        llss = line.lower().strip().split()
        builtin_names = list(BUILTIN_COMMANDS.keys()) + ["which", "pwd"]
        return (
            True
            if llss[0] == "which" and len(llss) > 1 and llss[1] in builtin_names
            else False
        )

    def _handle_nlp_event(
        self, event, think_ctx, resp_ctx, live_ctx, spinner_ctx, is_intro=False
    ):
        """Handle a single NLP event from the Orchestrator.

        Unified event handler reused by _route_to_nlp and other flows.
        Uses a persistent Live with Group to avoid gaps between phases.
        """
        etype = event.get("type", "")

        # Initialize persistent Live + Group on first call (lazy import to keep startup fast)
        if "live" not in think_ctx:
            from rich.console import Group as RichGroup
            from rich.live import Live as RichLive
            from rich.markdown import Markdown as RichMarkdown
            from rich.panel import Panel as RichPanel
            from rich.text import Text as RichText

            # Store references so helpers don't reimport every time.
            think_ctx["live"] = None
            think_ctx["group"] = RichGroup()  # holds all visible elements
            think_ctx["chunks"] = []
            think_ctx["current_phase"] = None
            think_ctx["_RichLive"] = RichLive
            think_ctx["_RichGroup"] = RichGroup
            think_ctx["_RichMarkdown"] = RichMarkdown
            think_ctx["_RichPanel"] = RichPanel
            think_ctx["_RichText"] = RichText

        if "full_response" not in resp_ctx:
            resp_ctx["chunks"] = []
            resp_ctx["full_response"] = ""
            resp_ctx["response_logged"] = False

        def _ensure_live():
            """Ensure we have a persistent Live instance for streaming.

            If Rich/Live is not available (e.g., tests), no-op silently.
            """
            if think_ctx.get("live") is None:
                # Ensure helper classes are cached in think_ctx.
                if "_RichLive" not in think_ctx:
                    try:
                        from rich.console import Group as RichGroup
                        from rich.live import Live as RichLive
                        from rich.markdown import Markdown as RichMarkdown
                        from rich.panel import Panel as RichPanel
                        from rich.text import Text as RichText

                        think_ctx["_RichLive"] = RichLive
                        think_ctx["_RichGroup"] = RichGroup
                        think_ctx["_RichMarkdown"] = RichMarkdown
                        think_ctx["_RichPanel"] = RichPanel
                        think_ctx["_RichText"] = RichText
                    except ImportError:
                        # Rich not available (e.g., some test envs) — no-op.
                        return

                RichLive = think_ctx["_RichLive"]
                RichGroup = think_ctx["_RichGroup"]
                think_ctx["group"] = RichGroup()
                think_ctx["live"] = RichLive(
                    think_ctx["group"],
                    console=self.console,
                    refresh_per_second=4,
                    transient=False,  # never auto-erase; we control finalization
                )
                _dispose_stale_lives(self.console)
                think_ctx["live"].start()

        def _stream_row_limit(self_console=None):
            """Max source rows rendered inside the streaming Live frame.

            Rich Live re-renders the whole frame each refresh; when the streamed
            content grows taller than the terminal the off-screen tokens render
            below the bottom edge, leaving the window apparently frozen and
            flickering (Rich appends a "..." at the top-clipped edge). Capping
            the rendered window to a rolling tail keeps the visible lines inside
            the screen so freshly-accumulated tokens stay visible while
            streaming, without re-rendering a huge frame every tick.
            """
            console = self_console or self.console
            height = getattr(console, "height", None)
            if isinstance(height, int) and height > 0:
                # Leave room for the prompt, upload/text markers and borders.
                return max(8, height - 12)
            return 40  # fallback (no console height, e.g. tests)

        def _tail_lines(text, row_limit=None):
            """Keep only the last *row_limit* lines of *text* (a rolling window)
            so a long stream never renders taller than the terminal. Returns the
            original text unchanged when it already fits."""
            if not text or not text.strip():
                return text
            limit = _stream_row_limit() if row_limit is None else row_limit
            output_so_far = text.splitlines()
            if len(output_so_far) <= limit:
                return text
            tail = output_so_far[-limit:]
            return "» (earlier output hidden)\n" + "\n".join(tail)

        def _add_thinking_panel(text):
            """Add/update the thinking text in the Group (italic, out of any box).

            Per ISSUE 2.2 the agent's thoughts are rendered as italic dim gray
            text (contrasting with the spoken response), not inside a box. The
            Live Group is replaced with a single latest thinking renderable and
            pushed to the Live explicitly (swapping think_ctx["group"] alone
            never reaches the Live it was constructed with — the original
            invisibility regression).
            """
            if not text:
                return
            # A streamed chunk can carry unpaired surrogates (a partial
            # multi-byte UTF-8 char split by a tool, decoded via
            # surrogateescape). Rich's refresh thread fails to write those to a
            # strict UTF-8 stream and dies silently, freezing the frame — the
            # same crash class log_tool_output defends against. Sanitize before
            # render; no-op for well-formed text.
            text = text.encode("utf-8", "replace").decode("utf-8")
            RichGroup = think_ctx["_RichGroup"]
            # Replace any existing thinking renderable (keep only the latest).
            new_children = [
                c
                for c in think_ctx["group"].renderables
                if not isinstance(c, ThinkingText)
            ]
            new_children.append(ThinkingText(_tail_lines(text)))
            think_ctx["group"] = RichGroup(*new_children)
            # The Live was constructed with the original Group object; swapping
            # think_ctx["group"] alone never reaches it, so the thinking stayed
            # invisible. Push the new Group explicitly.
            if think_ctx.get("live") is not None:
                think_ctx["live"].update(think_ctx["group"])

        def _add_response_markdown(text):
            """Add/update response markdown in the Group.

            If RichMarkdown is not available (e.g., tests), no-op silently.
            """
            if not text:
                return
            if "_RichMarkdown" not in think_ctx or "_RichGroup" not in think_ctx:
                # Not fully initialized (tests) — safe no-op.
                return

            # A streamed chunk can carry unpaired surrogates (a partial
            # multi-byte UTF-8 char split by a tool, decoded via
            # surrogateescape). Rich's refresh thread fails to write those to a
            # strict UTF-8 stream and dies silently, freezing the frame — the
            # same crash class log_tool_output defends against. Sanitize before
            # render; no-op for well-formed text.
            text = text.encode("utf-8", "replace").decode("utf-8")
            RichMarkdown = think_ctx["_RichMarkdown"]
            RichGroup = think_ctx["_RichGroup"]

            # Remove existing Markdown elements (keep only latest)
            new_children = [
                c
                for c in think_ctx["group"].renderables
                if not isinstance(c, RichMarkdown)
            ]
            new_children.append(RichMarkdown(_tail_lines(text)))
            think_ctx["group"] = RichGroup(*new_children)
            if think_ctx.get("live") is not None:
                think_ctx["live"].update(think_ctx["group"])

        def _drop_response_markdown():
            """Remove the streamed response markdown from the Group, keeping
            thinking panels: the Live frame persists after stop
            (transient=False), so keeping the markdown there would duplicate
            the final log_response() print."""
            if "_RichMarkdown" not in think_ctx or "_RichGroup" not in think_ctx:
                return
            RichMarkdown = think_ctx["_RichMarkdown"]
            RichGroup = think_ctx["_RichGroup"]
            new_children = [
                c
                for c in think_ctx["group"].renderables
                if not isinstance(c, RichMarkdown)
            ]
            if len(new_children) != len(think_ctx["group"].renderables):
                think_ctx["group"] = RichGroup(*new_children)
                if think_ctx.get("live") is not None:
                    think_ctx["live"].update(think_ctx["group"])

        def _format_tool_call_args(name, arguments):
            """Display the primary argument of the tool call being generated
            (first required schema param). Works during streaming (partial
            JSON) and once the call completes — same value either way, so the
            panel content does not jump when the JSON closes."""
            return _extract_primary_value(name, arguments)

        def _build_tool_call_panel(name, arguments, label_index):
            """Build a single tool-call panel (body = primary arg when
            extractable, else the raw name/arguments). Reused per cached tool
            index so parallel calls each keep their own accumulating panel."""
            RichPanel = think_ctx["_RichPanel"]
            RichText = think_ctx["_RichText"]
            display = _format_tool_call_args(name, arguments)
            if display and display != (arguments or "").strip():
                # Primary argument extracted (streaming or complete) — show
                # only that value, so the panel never flashes raw JSON and
                # the transition to the final static panel is seamless.
                body = RichText(display, style="bold")
            elif display:
                # Still streaming but no extractable value yet — raw text.
                body = RichText(name or "…", style="bold")
                if arguments:
                    body.append("\n" + arguments, style="dim")
            else:
                # Nothing yet — just the tool name.
                body = RichText(name or "…", style="bold")
            return RichPanel(
                body,
                title=RichText(name or "Tool call", style="bold dim"),
                border_style="dim",
                padding=(0, 1),
            )

        def _add_tool_call_panel(name, arguments, index=0):
            """Add/update the live tool-call generation panels in the Group.

            Tracks one entry per tool-call *index* so a turn with several
            parallel calls streams them on distinct, accumulating panels
            instead of overwriting a single slot. Shows the agent assembling
            each call token by token (name + accumulated arguments) so the
            user sees the calls being generated instead of only a spinner.
            """
            # Update the per-index cache FIRST, before the Rich-availability
            # guard, so the accumulation contract stays observable in tests
            # even when the mocked console has no Rich.
            think_ctx.setdefault("tool_calls", {})[index] = {
                "name": name,
                "arguments": arguments,
            }

            if (
                "_RichPanel" not in think_ctx
                or "_RichGroup" not in think_ctx
                or "group" not in think_ctx
            ):
                return
            RichPanel = think_ctx["_RichPanel"]
            RichGroup = think_ctx["_RichGroup"]
            # Drop any existing tool-call panels (matched by title — the tool
            # name, or the "Tool call" fallback — so the body-accumulator can
            # never re-append a stale duplicate), then re-create one panel
            # per cached index — sorted by true index and labelled by display
            # position (raw indexes may be sparse).
            tool_titles = {
                str(entry["name"] or "Tool call")
                for entry in think_ctx["tool_calls"].values()
            }
            new_children = [
                c
                for c in think_ctx["group"].renderables
                if not isinstance(c, RichPanel)
                or str(getattr(c, "title", "")) not in tool_titles
            ]
            for pos, idx in enumerate(sorted(think_ctx["tool_calls"])):
                entry = think_ctx["tool_calls"][idx]
                new_children.append(
                    _build_tool_call_panel(entry["name"], entry["arguments"], pos)
                )
            think_ctx["group"] = RichGroup(*new_children)
            if think_ctx.get("live") is not None:
                think_ctx["live"].update(think_ctx["group"])

        def _drop_tool_call_panel():
            """Remove the live tool-call panels from the Group (the static
            Shell/Command panel printed by tool_command replaces them)."""
            tool_titles = {
                str(entry["name"] or "Tool call")
                for entry in think_ctx.get("tool_calls", {}).values()
            }
            think_ctx.pop("tool_calls", None)
            if (
                "_RichPanel" not in think_ctx
                or "_RichGroup" not in think_ctx
                or "group" not in think_ctx
            ):
                return
            RichPanel = think_ctx["_RichPanel"]
            RichGroup = think_ctx["_RichGroup"]
            new_children = [
                c
                for c in think_ctx["group"].renderables
                if not isinstance(c, RichPanel)
                or str(getattr(c, "title", "")) not in tool_titles
            ]
            if len(new_children) != len(think_ctx["group"].renderables):
                think_ctx["group"] = RichGroup(*new_children)
                if think_ctx.get("live") is not None:
                    think_ctx["live"].update(think_ctx["group"])

        def _finalize_thinking():
            """Finalize thinking: add static panel to Group."""
            text = "".join(think_ctx.get("chunks", [])).strip()
            if not text:
                return
            _add_thinking_panel(text)
            think_ctx["chunks"] = []

        def _finalize_thinking_done():
            """response_done variant: drop the streamed markdown so the
            persisted Live frame keeps only thinking panels, then stop."""
            _drop_response_markdown()
            live = think_ctx.get("live")
            if live is not None:
                _join_live(live)
                think_ctx["live"] = None

        def _finalize_response():
            """Finalize response: add static markdown to Group."""
            text = resp_ctx.get("full_response", "").strip()
            post_tool_start = resp_ctx.get("post_tool_start", 0)
            if post_tool_start:
                text = text[post_tool_start:].strip()
            if not text or resp_ctx.get("response_logged"):
                return
            _add_response_markdown(text)

        def _stop_spinner():
            """Stop spinner live context."""
            if spinner_ctx.get("live") is not None:
                _join_live(spinner_ctx["live"])
                spinner_ctx["live"] = None

        def _stop_thinking():
            """Finalize thinking panel so it stays visible, then clear state."""
            if think_ctx.get("current_phase") == "thinking":
                _finalize_thinking()
            think_ctx["current_phase"] = None

        def _stop_response():
            """Finalize response markdown so it stays visible, then clear state."""
            if think_ctx.get("current_phase") == "response":
                _finalize_response()
            think_ctx["current_phase"] = None

        def _stop_tool_output():
            """Stop tool output live context."""
            if live_ctx.get("live") is not None:
                _join_live(live_ctx["live"])
                live_ctx["live"] = None

        def _try_streaming_tts():
            """Speak each complete sentence as it arrives during streaming.

            Enqueues sentences to a worker thread for sequential playback.
            Tracks spoken_text (cleaned) to avoid duplicate playback.
            """
            if getattr(self, "is_debug", False):
                sys.stderr.write(
                    f"[TTS _try_streaming_tts] ENTERED, is_tts={self.kernel_interface.is_tts}\n"
                )
                sys.stderr.flush()
            if not self.kernel_interface.is_tts:
                if getattr(self, "is_debug", False):
                    sys.stderr.write(f"[TTS _try_streaming_tts] SKIP: is_tts=False\n")
                    sys.stderr.flush()
                return
            # Check if TTS was aborted — don't enqueue more sentences
            if self._tts_stop_event.is_set():
                return
            if not self._tts_worker_started:
                self._tts_worker_started = True
                self._tts_thread = threading.Thread(
                    target=self._tts_worker, daemon=True
                )
                self._tts_thread.start()
                if getattr(self, "is_debug", False):
                    sys.stderr.write(
                        "[DEBUG _try_streaming_tts] New worker thread started, alive="
                        + str(self._tts_thread.is_alive())
                        + "\n"
                    )
                    sys.stderr.flush()
            elif self._tts_thread and not self._tts_thread.is_alive():
                # Dead thread — restart it
                if getattr(self, "is_debug", False):
                    sys.stderr.write(
                        "[DEBUG _try_streaming_tts] Old worker thread dead, restarting\n"
                    )
                    sys.stderr.flush()
                self._tts_thread = threading.Thread(
                    target=self._tts_worker, daemon=True
                )
                self._tts_thread.start()

            accumulated = resp_ctx["full_response"]
            # Track spoken_text as cleaned text so it matches what we queue
            spoken_clean = resp_ctx.get("spoken_clean", "")
            accumulated_clean = _strip_markdown(accumulated)
            unsaid_clean = (
                accumulated_clean[len(spoken_clean) :]
                if spoken_clean
                else accumulated_clean
            )

            if not unsaid_clean:
                return
            # Find complete sentences in the unsaid portion
            # Only use punctuation as boundaries — newlines split mid-sentence
            stripped = unsaid_clean.lstrip()
            strip_len = len(unsaid_clean) - len(stripped)
            if not stripped:
                return
            # Find the FIRST sentence boundary in the unsaid portion
            # so each sentence is queued as soon as it's complete
            sentence_end = -1
            for i, ch in enumerate(stripped):
                if ch in ".!?":
                    sentence_end = i
                    break  # Stop at first boundary, not last
            if sentence_end >= 0:
                # sentence_end is relative to stripped; convert to absolute position
                abs_end = strip_len + sentence_end
                clean_sentence = stripped[: abs_end + 1].strip()
                if clean_sentence and len(clean_sentence) >= 3:
                    # spoken_clean advances past the sentence
                    new_spoken = spoken_clean + unsaid_clean[: abs_end + 1]
                    resp_ctx["spoken_clean"] = new_spoken
                    if getattr(self, "is_debug", False):
                        sys.stderr.write(
                            f"[TTS QUEUED] clean={repr(clean_sentence[:50])}, new_spoken_len={len(new_spoken)}, queue_size={self._tts_queue.qsize()}\n"
                        )
                        sys.stderr.flush()
                    self._tts_stop_event.clear()
                    try:
                        self._tts_queue.put(clean_sentence)
                        if getattr(self, "is_debug", False):
                            sys.stderr.write(
                                f"[TTS QUEUED] put OK, queue_size={self._tts_queue.qsize()}\n"
                            )
                            sys.stderr.flush()
                    except Exception as e:
                        if getattr(self, "is_debug", False):
                            sys.stderr.write(f"[TTS QUEUED] put FAILED: {e}\n")
                            sys.stderr.flush()
                        pass
            elif len(unsaid_clean.strip()) >= 20:
                # No sentence end yet but enough text — wait for a sentence
                # boundary (.!?). Do NOT queue partial text here because it
                # would be queued again on every iteration as the stream grows,
                # causing duplicate/garbled playback. The QUEUED branch handles
                # actual sentences, and response_done handles remaining text.
                pass

        # Handle status events with Rich Spinner + Live
        if etype == "status":
            _stop_spinner()
            _stop_tool_output()

            # If the persistent Live is already rendering (mid-thinking or
            # mid-response), starting a second Live on the same console
            # corrupts Rich's live bookkeeping: the two Lives fight over the
            # console's single live slot, their erase/redraw sequences
            # interleave, and the terminal accumulates stale frames of
            # previously streamed content (duplicates + flicker). The panel
            # is already visible, so the status text is redundant — skip the
            # spinner entirely and let the streaming continue in place.
            if think_ctx.get("live") is not None:
                return

            _stop_thinking()
            _stop_response()

            from rich.live import Live as RichLive

            # Animate the wait: a persistent Spinner whose label counts up the
            # elapsed seconds so a slow compaction call visibly lives instead of
            # looking frozen (see _StatusTicker).
            spinner = _StatusTicker(event["text"])
            spinner_ctx["live"] = RichLive(
                spinner, refresh_per_second=2, transient=True, console=self.console
            )
            _dispose_stale_lives(self.console)
            spinner_ctx["live"].start()

        elif etype == "thinking_stream":
            _stop_spinner()
            _stop_tool_output()
            # A stale tool-call panel (aborted generation) must not survive
            # into the next reasoning phase.
            _drop_tool_call_panel()

            chunk = event.get("text", "")
            if not chunk:
                return

            # Ensure persistent Live+Group exists
            _ensure_live()
            think_ctx["current_phase"] = "thinking"

            # Accumulate thinking chunks and update panel in Group
            think_ctx["chunks"].append(chunk)
            output_so_far = "".join(think_ctx["chunks"]).strip()
            _add_thinking_panel(output_so_far)

        elif etype == "tool_call_stream":
            _stop_spinner()
            _stop_tool_output()

            # Keep the reasoning visible when the model moves on to
            # generating a tool call.
            if think_ctx.get("current_phase") == "thinking":
                _finalize_thinking()

            name = event.get("name", "")
            arguments = event.get("arguments", "")
            if not name and not arguments:
                return
            _ensure_live()
            # Default index 0 keeps providers that predate the `index` field
            # (absent from the event) behaving correctly.
            _add_tool_call_panel(name, arguments, event.get("index", 0))

        elif etype == "response_stream":
            _stop_spinner()
            _stop_tool_output()

            # A stale tool-call panel (aborted generation) must not survive
            # into the response phase.
            _drop_tool_call_panel()

            # If we were in thinking mode, finalize that first (keeps it visible).
            if think_ctx.get("current_phase") == "thinking":
                _finalize_thinking()

            chunk = event.get("text", "")
            if not chunk:
                return

            # Ensure persistent Live+Group exists
            _ensure_live()
            think_ctx["current_phase"] = "response"

            resp_ctx["chunks"].append(chunk)
            resp_ctx["full_response"] += chunk

            # After a tool call, the pre-tool text was already logged as a
            # static panel; only stream the post-tool part here so the panel
            # does not re-display previously streamed content.
            post_tool_start = resp_ctx.get("post_tool_start", 0)
            display_text = (
                resp_ctx["full_response"][post_tool_start:]
                if post_tool_start
                else resp_ctx["full_response"]
            )

            # Debounce updates to reduce flicker.
            if "last_update_len" not in resp_ctx:
                resp_ctx["last_update_len"] = 0

            current_len = len(display_text)
            should_refresh = False

            delta = current_len - resp_ctx["last_update_len"]
            should_refresh = (
                delta > 60  # significant chunk
                or current_len < 300  # early phase: more responsive
            )

            if should_refresh:
                _add_response_markdown(display_text)
                resp_ctx["last_update_len"] = current_len

            # Try to start/flush streaming TTS (unchanged).
            _try_streaming_tts()

        elif etype == "response_done":
            _stop_spinner()
            _stop_tool_output()
            # A response_done can arrive while a tool-call panel is still in
            # the live Group (the agent emits response_done at the end of the
            # tool-call stream, BEFORE the tool_command that executes it).
            # Drop the panel and push the updated Group into the live NOW,
            # while the live is still active, so the persisted frame
            # (transient=False) does not keep the tool-call panel once the
            # static Shell panel is printed below it.
            _drop_tool_call_panel()
            joined = resp_ctx.get("full_response", "")

            # Finalize: drop the streamed markdown (keeps thinking panels in
            # the persisted frame), then stop the persistent Live cleanly so
            # log_response() below prints the answer exactly once. The
            # tool-call drop above ran first (while the Live is still active)
            # so its persisted transient=False frame keeps no tool panel.
            _finalize_thinking_done()

            # If tool_command already logged pre-tool text, log only the post-tool final answer.
            if resp_ctx.get("pre_tool_logged"):
                post_tool_start = resp_ctx.get("post_tool_start", 0)
                post_tool_text = (
                    joined[post_tool_start:] if post_tool_start > 0 else joined
                )
                if post_tool_text and post_tool_text.strip():
                    self.log_response(_get_rich_markdown()(post_tool_text.strip()))
                    resp_ctx["response_logged"] = True
                    resp_ctx["final_answer_text"] = post_tool_text.strip()
                    # Queue post-tool text for TTS playback.
                    if not self._tts_stop_event.is_set():
                        post_tool_clean = _strip_markdown(post_tool_text.strip())
                        spoken_clean = resp_ctx.get("spoken_clean", "")
                        pre_tool_spoken = (
                            spoken_clean[:post_tool_start]
                            if post_tool_start and len(spoken_clean) >= post_tool_start
                            else spoken_clean
                        )
                        post_tool_spoken = (
                            spoken_clean[post_tool_start:]
                            if post_tool_start and len(spoken_clean) > post_tool_start
                            else ""
                        )
                        post_tool_clean_full = _strip_markdown(joined)
                        unsaid_in_post = (
                            post_tool_clean_full[len(spoken_clean) :]
                            if spoken_clean
                            else post_tool_clean_full
                        )
                        if unsaid_in_post and len(unsaid_in_post) >= 2:
                            self._tts_stop_event.clear()
                            try:
                                self._tts_queue.put(unsaid_in_post)
                            except Exception:
                                pass
            elif not resp_ctx.get("response_logged") and joined and joined.strip():
                # No tool calls happened in this session — log the full response.
                self.log_response(_get_rich_markdown()(joined.strip()))
                resp_ctx["response_logged"] = True
                resp_ctx["final_answer_text"] = joined.strip()

            # Speak any remaining unsaid text (pre-tool response that wasn't spoken during streaming).
            if not resp_ctx.get("pre_tool_logged"):
                spoken_clean = resp_ctx.get("spoken_clean", "")
                joined_clean = _strip_markdown(joined)
                unsaid_clean = (
                    joined_clean[len(spoken_clean) :] if spoken_clean else joined_clean
                )
                if (
                    unsaid_clean
                    and unsaid_clean.strip()
                    and not self._tts_stop_event.is_set()
                ):
                    if len(unsaid_clean) >= 2:
                        self._tts_stop_event.clear()
                        try:
                            self._tts_queue.put(unsaid_clean)
                        except Exception:
                            pass

            think_ctx["current_phase"] = None
            resp_ctx["handled"] = True
        elif etype == "compaction_done":
            # Manual compaction ends without a response; stop the spinner the
            # final "Context compacted" status event started. Deliberately no
            # re-log/re-speak side effects: this is not a model turn.
            _stop_spinner()

        elif etype == "tool_command":
            _stop_spinner()
            _stop_thinking()
            _stop_tool_output()

            # Finalize any in-progress phase so previous text stays visible.
            current = think_ctx.get("current_phase")
            if current == "thinking":
                _finalize_thinking()
            elif current == "response":
                _finalize_response()
            think_ctx["current_phase"] = None

            # Drop the live tool-call panel and the streamed pre-tool markdown
            # from the Group, THEN stop the persistent Live — the persisted
            # frame (transient=False) keeps only the finalized panels. The
            # stop must happen BEFORE any static print: while the Live is
            # still active, console.print() renders at the wrong position and
            # the live panels stay on screen next to the static ones
            # (duplicates).
            _drop_response_markdown()
            _drop_tool_call_panel()
            pre_tool_live = think_ctx.get("live")
            if pre_tool_live is not None:
                _join_live(pre_tool_live)
                think_ctx["live"] = None

            # If there was a pre-tool response, mark it logged.
            if resp_ctx.get("full_response"):
                if not resp_ctx.get("response_logged"):
                    self.log_response(
                        _get_rich_markdown()(resp_ctx["full_response"].strip())
                    )
                    resp_ctx["response_logged"] = True
                resp_ctx["pre_tool_logged"] = True
                resp_ctx["post_tool_start"] = len(resp_ctx["full_response"])

            # Drain any pending pre-tool sentences from the queue.
            while not self._tts_queue.empty():
                try:
                    self._tts_queue.get_nowait()
                    self._tts_queue.task_done()
                except Exception:
                    break

            tool_name = event.get("tool", "unknown") or "unknown"

            # Defer the command box to ``tool_output`` time so the command and
            # its result render in ONE merged panel (2.1). The header is kept in
            # the live context; the pending box below shows the running state.
            live_ctx["pending_tool"] = {
                "tool_name": tool_name,
                "command": event["command"],
                "args": event.get("args"),
            }

            # Show the pending tool box (command + live elapsed footer) while
            # waiting for output, so a long command visibly ticks. An empty
            # command renders nothing — ticket #7 forbids empty Shell panels
            # and there is no command to display anyway.
            if (event.get("command") or "").strip():
                from rich.live import Live as RichLive

                from assistant.display import get_display_config
                from assistant.shell.core.interface.user.prompt.toolkit.toolbox import PendingToolBox

                dc = get_display_config()
                pending_box = PendingToolBox(
                    dc.get_tool_title(tool_name),
                    dc.get_tool_color(tool_name),
                    event["command"],
                )
                spinner_ctx["live"] = RichLive(
                    pending_box, refresh_per_second=2, transient=True, console=self.console
                )
                _dispose_stale_lives(self.console)
                spinner_ctx["live"].start()

        elif etype == "tool_output_stream":
            _stop_spinner()
            _stop_thinking()

            # Finalize any previous phase so it stays visible.
            current = think_ctx.get("current_phase")
            if current == "thinking":
                _finalize_thinking()
            elif current == "response":
                _finalize_response()
            think_ctx["current_phase"] = None

            # The output Live must not run while the persistent Live is still
            # active (two Lives on one console corrupt each other's
            # erase/redraw). Stop it first; its last frame persists.
            if think_ctx.get("live") is not None:
                _join_live(think_ctx["live"])
                think_ctx["live"] = None

            from rich.live import Live as RichLive
            from rich.panel import Panel as RichPanel
            from rich.text import Text as RichText

            chunk = event.get("chunk", "")
            if chunk:
                live_ctx["chunks"].append(chunk)
                output_so_far = "".join(live_ctx["chunks"]).strip()
                if live_ctx["live"] is None:
                    live_ctx["live"] = RichLive(
                        RichPanel(
                            RichText(output_so_far, style="dim"),
                            title=RichText("Output", style="bold dim"),
                            border_style="dim",
                            padding=(0, 1),
                        ),
                        console=self.console,
                        refresh_per_second=2,
                    )
                    _dispose_stale_lives(self.console)
                    live_ctx["live"].start()
                else:
                    live_ctx["live"].update(
                        RichPanel(
                            RichText(output_so_far, style="dim"),
                            title=RichText("Output", style="bold dim"),
                            border_style="dim",
                            padding=(0, 1),
                        )
                    )

        elif etype == "tool_output":
            _stop_thinking()
            _stop_tool_output()
            # Stop live display if active
            if live_ctx.get("live") is not None:
                _join_live(live_ctx["live"])
                live_ctx["live"] = None
            # Structured results (e.g. search_conversation) get a dedicated,
            # cleaner rendering; everything else falls through to the generic
            # output box below.
            results = event.get("results")
            if results:
                # Stop the pending box normally — its running frame is replaced
                # by the static panel that follows.
                _stop_spinner()
                kind = event.get("result_kind")
                if kind == "memory":
                    self.log_memory_results(results)
                elif kind == "cmd":
                    self.log_cmd_results(results)
                else:
                    self.log_search_conversation(results)
            else:
                pending_live = spinner_ctx.get("live")
                renderable = self._build_tool_box_renderable(
                    event["output"],
                    event.get("is_error", False),
                    header=live_ctx.get("pending_tool"),
                    wall=event.get("wall"),
                    artifact=event.get("artifact"),
                )
                if pending_live is not None and renderable is not None:
                    pending_live.update(renderable)
                    pending_live.transient = False
                    _join_live(pending_live)
                    spinner_ctx["live"] = None
                else:
                    _stop_spinner()
                    if renderable is not None:
                        self.console.print(renderable)
                    else:
                        self.console.print()
            live_ctx["pending_tool"] = None

    def _stop_all_lives(self):
        """Force-stop every active render context: all Rich Lives on the
        console live stack and the shared ModernHalo spinner (``ki.spinner``).

        The ctrl+p binding (``bring_back_prompt``) calls this to fully tear down
        the render layer before re-rendering the prompt. Without it the spinner
        (and any mid-execution Live) keeps running, so it stays painted on the
        screen behind the prompt. Mirrors the local ``_stop_all`` in
        ``_route_to_nlp`` but is shell-scoped so ctrl+p can stop *any* live,
        including the intro Live and the top-level spinner.
        """
        _dispose_stale_lives(self.console)
        ki = getattr(self, "kernel_interface", None)
        if ki is not None and hasattr(ki, "spinner"):
            try:
                ki.spinner.stop()
            except Exception:
                pass

    def _route_to_nlp(self, raw_line, hist=None, error=None, interpreted=None):
        """Route input to the NLP agent. Used when xonsh can't parse the input.

        P3 job control: the response runs in a daemon worker thread; events are
        pushed to a queue and rendered on the MAIN thread by ``_nl_consume``.
        Ctrl+Z suspends (prompt returns, worker keeps generating), ``bg``
        backgrounds, ``fg`` resumes — all via the shared ``self._nl_response``
        handle.
        """
        # 3.1: Cancel any pending idle timer — new interaction resets the clock
        self._cancel_idle_timer()
        if self.is_debug:
            print(
                f"[DEBUG _route_to_nlp] Called with raw_line={repr(raw_line)[:50]}, error={repr(error)[:50]}",
                file=sys.stderr,
            )
        if not raw_line or not raw_line.strip():
            return ""
        # Accumulators for streaming output (owned by this generation; shared with
        # _nl_consume/_nl_finalize via the handle below).
        live_ctx = {"live": None, "chunks": []}
        think_ctx = {
            "live": None,
            "chunks": [],
            "current_phase": None,  # 'thinking' | 'response' | 'tool_output' | None
        }
        resp_ctx = {"chunks": [], "full_response": "", "response_logged": False}
        spinner_ctx = {"live": None}

        import queue as _queue

        q = _queue.Queue()
        handle = {
            "queue": q,
            "mode": "running",  # running | suspended | bg
            "thread": None,
            "done": False,  # True once the worker finished (sentinel consumed)
            "response": "",
            "buffer": [],
            "ctxs": (think_ctx, resp_ctx, live_ctx, spinner_ctx),
            "raw_line": raw_line,
            "hist": hist,
            "error": error,
            "interpreted": interpreted,
        }
        self._nl_response = handle

        def _worker():
            try:
                # The query is EXACTLY what the user typed (#1). The shell error
                # (#3 trigger) and the interpreted form (#2) are passed separately.
                response = self.kernel_interface.assistant(
                    raw_line.strip(),
                    on_event=lambda e: q.put(e),
                    trigger=error,
                    interpreted=interpreted,
                )
                handle["response"] = response or ""
            except KeyboardInterrupt as e:
                handle["exception"] = e  # Ctrl+C abort: propagate to the main thread
            except Exception as e:  # noqa: BLE001 — worker must not crash silently
                q.put({"type": "exception", "text": str(e)})
            finally:
                q.put(None)  # sentinel: worker done

        thread = threading.Thread(target=_worker, daemon=True)
        handle["thread"] = thread
        thread.start()

        self._nl_start_spinner(spinner_ctx, "Recalling memories...")

        # Main-thread consume loop: render events until done or suspended.
        try:
            return self._nl_consume(handle) or ""
        except KeyboardInterrupt:
            # Ctrl+C (SIGINT) raises KeyboardInterrupt in the MAIN thread only — it
            # never reaches the daemon worker, so the worker's own
            # ``except KeyboardInterrupt`` never fires and the LLM keeps generating.
            # Abort it here, tear down render/TTS, then re-raise for cmdloop.
            self._nl_abort_on_interrupt(handle)
            raise

    def _nl_abort_on_interrupt(self, handle):
        """Tear down an in-flight NLP request on Ctrl+C (main thread).

        SIGINT only raises KeyboardInterrupt in the main thread, so the daemon
        worker's ``except KeyboardInterrupt`` never fires; the LLM must be aborted
        explicitly here. Stops render lives, aborts the agent, and stops TTS.
        """
        try:
            self._stop_all_lives()
        except Exception:  # noqa: BLE001 — best-effort teardown
            pass
        try:
            self.kernel_interface.agent_client.abort()
        except Exception:  # noqa: BLE001 — best-effort abort
            pass
        stop = getattr(self, "_tts_stop_event", None)
        if stop is not None:
            stop.set()
        tq = getattr(self, "_tts_queue", None)
        if tq is not None:
            while True:
                try:
                    tq.get_nowait()
                except Exception:  # noqa: BLE001 — drain until empty
                    break

    def _nl_start_spinner(self, spinner_ctx, text="Recalling memories..."):
        """Start the 'Recalling memories...' spinner (main thread)."""
        from rich.live import Live as RichLive

        if spinner_ctx.get("live") is not None:
            _join_live(spinner_ctx["live"])
            spinner_ctx["live"] = None
        spinner = _StatusTicker(text)
        spinner_ctx["live"] = RichLive(
            spinner, refresh_per_second=2, transient=True, console=self.console
        )
        _dispose_stale_lives(self.console)
        spinner_ctx["live"].start()

    def _nl_consume(self, handle):
        """Main-thread consume loop: render queued NLP events until done or suspended.

        Re-enterable by ``fg`` (resumes from the same queue). In ``bg`` mode,
        events are buffered instead of rendered. Returns the final response when
        the worker is done.
        """
        import queue as _queue

        while True:
            if handle["mode"] == "suspended":
                return handle.get("response", "")
            try:
                event = handle["queue"].get(timeout=0.1)
            except _queue.Empty:
                continue
            if event is None:  # worker done → finalize on the main thread (safe for Rich Lives)
                handle["done"] = True
                self._nl_finalize(handle)
                self._nl_propagate_interrupt(handle)  # re-raises KeyboardInterrupt (Ctrl+C)
                return handle.get("response", "")
            if handle["mode"] == "bg":
                self._nl_buffer_event(handle, event)
                continue
            # foreground: render via the existing per-event handler
            etype = event.get("type")
            if etype == "response_done":
                handle["ctxs"][1]["handled"] = True
            self._handle_nlp_event(event, *handle["ctxs"])
            if self.is_debug:
                print(
                    f"[DEBUG _nl_consume] type={etype}, text={repr(event.get('text', event.get('chunk', '')))[:80]}",
                    file=sys.stderr,
                )

    def _nl_propagate_interrupt(self, handle):
        """Re-raise a KeyboardInterrupt that aborted the worker thread (Ctrl+C).

        Restores the synchronous abort contract: stop TTS, drain its queue,
        abort the agent, then let the KeyboardInterrupt propagate to cmdloop.
        """
        exc = handle.get("exception")
        if not isinstance(exc, KeyboardInterrupt):
            return
        try:
            self.kernel_interface.agent_client.abort()
        except Exception:  # noqa: BLE001 — abort is best-effort on Ctrl+C
            pass
        stop = getattr(self, "_tts_stop_event", None)
        if stop is not None:
            stop.set()
        tq = getattr(self, "_tts_queue", None)
        if tq is not None:
            while True:
                try:
                    tq.get_nowait()
                except Exception:  # noqa: BLE001 — drain until empty
                    break
        raise exc

    def _nl_buffer_event(self, handle, event):
        """Buffer a backgrounded event (text only) for later ``fg`` display."""
        etype = event.get("type")
        text = event.get("text", "") or event.get("chunk", "")
        if etype in ("response_stream", "thinking_stream", "tool_output", "status") and text:
            handle["buffer"].append(text)

    def _nl_finalize(self, handle):
        """Finalize an NL response on the main thread: stop lives, TTS unsaid, history, idle timer."""
        think_ctx, resp_ctx, live_ctx, spinner_ctx = handle["ctxs"]
        # Stop all live contexts (main thread — safe for Rich Lives).
        for ctx in (spinner_ctx, think_ctx, live_ctx):
            if ctx.get("live") is not None:
                _join_live(ctx["live"])
                ctx["live"] = None
        response = handle.get("response", "")
        raw_line = handle.get("raw_line")
        hist = handle.get("hist")
        # After the API call returns, queue any unsaid text not spoken during streaming.
        if (
            not self._tts_stop_event.is_set()
            and response
            and not resp_ctx.get("handled")
        ):
            spoken_clean = resp_ctx.get("spoken_clean", "")
            response_clean = _strip_markdown(response)
            unsaid_clean = (
                response_clean[len(spoken_clean):] if spoken_clean else response_clean
            )
            if unsaid_clean and unsaid_clean.strip() and len(unsaid_clean.strip()) >= 2:
                self._tts_stop_event.clear()
                try:
                    self._tts_queue.put(unsaid_clean.strip())
                except Exception:
                    pass
        # History update.
        if hist is not None:
            hist.last_cmd_rtn = 0
        # 3.1: Start idle timer for end-of-conversation reflection.
        if hist is not None:
            conversation = [
                {"role": "user", "content": raw_line},
                {"role": "assistant", "content": response or ""},
            ]
            self._start_idle_timer(conversation)

    def _handle_sigtstp(self, signum, frame):
        """Ctrl+Z: suspend an in-progress NL response so the prompt returns.

        The response keeps generating in its worker thread; ``fg`` resumes live
        rendering and ``bg`` keeps it quiet. Only acts when a response is active.
        """
        handle = getattr(self, "_nl_response", None)
        if (
            handle
            and handle.get("thread")
            and handle["thread"].is_alive()
            and not handle.get("done")
        ):
            handle["mode"] = "suspended"

    def _try_builtin(self, line):
        """Try to dispatch a built-in command. Returns True if handled."""
        stripped = line.strip()
        if not stripped:
            return False
        m = re.match(r"^(\S+)\s*(.*)", stripped, re.DOTALL)
        if not m:
            return False
        cmd_name = m.group(1).lower()
        if cmd_name in BUILTIN_COMMANDS:
            cmd_info = BUILTIN_COMMANDS[cmd_name]
            fn = cmd_info.get("fn")
            if fn is not None:
                # Shell operators (pipes, redirects, chains, sequences,
                # backgrounds, substitutions) must be executed by xonsh's
                # parser, not dispatched raw to the builtin — otherwise
                # `echo Hello | cat` prints "Hello | cat" verbatim. Only a
                # plain simple subprocess call is fast-pathed here.
                if not _is_simple_subprocess(stripped):
                    return False
                # Reset terminal to a clean state before running the builtin.
                # prompt_toolkit's Application leaves the cursor at the prompt
                # position and may have the terminal in raw mode or with
                # modifyOtherKeys enabled. A nested prompt_toolkit app (e.g.
                # questionary in the wizard) will mis-render if the terminal
                # state is not reset first.
                try:
                    import sys
                    import termios

                    fd = sys.stdin.fileno()
                    # Disable modifyOtherKeys (mode 4) if enabled.
                    sys.stdout.write("\x1b[>4;0m")
                    sys.stdout.flush()
                    # Reset terminal attributes to a known state (cooked mode,
                    # echo on, etc.) so the nested app starts clean. The stdlib
                    # has no "setcooked" helper (only setraw/setcbreak, which do
                    # the opposite), so lflag is restored explicitly.
                    try:
                        attrs = termios.tcgetattr(fd)
                        attrs[3] |= termios.ICANON | termios.ECHO | termios.ISIG
                        termios.tcsetattr(fd, termios.TCSADRAIN, attrs)
                    except Exception:
                        pass
                except Exception:
                    pass

                rest = m.group(2).strip()
                if cmd_info.get("raw"):
                    fn(rest, cmd_name=cmd_name)
                else:
                    rest = expand_envvars(rest)
                    if rest:
                        fn(rest.split())
                    else:
                        fn([])
                return True
        return False

    def singleline(
        self, auto_suggest=None, enable_history_search=True, multiline=True, **kwargs
    ):
        """Reads a single line of input from the shell. The store_in_history
        kwarg flags whether the input should be stored in PTK's in-memory
        history.
        """
        events.on_pre_prompt_format.fire()
        env = XSH.env

        next_command: str | Document = ""
        if next_cmd_raw := env.get("XONSH_PROMPT_NEXT_CMD", ""):
            env["XONSH_PROMPT_NEXT_CMD"] = ""
            cursor_marker = "<cursor>"
            if cursor_marker in next_cmd_raw:
                cursor_pos = next_cmd_raw.index(cursor_marker)
                text = next_cmd_raw.replace(cursor_marker, "")
                next_command = Document(text, cursor_pos)
            else:
                next_command = next_cmd_raw

        mouse_support = env.get("MOUSE_SUPPORT")
        auto_suggest = auto_suggest if env.get("XONSH_PROMPT_AUTO_SUGGEST") else None
        refresh_interval = env.get("PROMPT_REFRESH_INTERVAL")
        refresh_interval = refresh_interval if refresh_interval > 0 else None
        complete_in_thread = env.get("COMPLETION_IN_THREAD")
        completions_display = env.get("COMPLETIONS_DISPLAY")
        complete_style = self.completion_displays_to_styles[completions_display]

        complete_while_typing = env.get("UPDATE_COMPLETIONS_ON_KEYPRESS")
        if complete_while_typing:
            # PTK requires history search to be none when completing while typing
            enable_history_search = False
        if HAS_PYGMENTS:
            self.styler.style_name = env.get("XONSH_COLOR_STYLE")
        completer = None if completions_display == "none" else self.pt_completer

        events.on_timingprobe.fire(name="on_pre_prompt_tokenize")

        # clear prompt level cache
        env["PROMPT_FIELDS"].reset()

        get_bottom_toolbar_tokens = self.bottom_toolbar_tokens
        if env.get("UPDATE_PROMPT_ON_KEYPRESS"):
            get_prompt_tokens = self.prompt_tokens
            get_rprompt_tokens = self.rprompt_tokens
        else:
            get_prompt_tokens = self.prompt_tokens()
            get_rprompt_tokens = self.rprompt_tokens()
            if get_bottom_toolbar_tokens:
                get_bottom_toolbar_tokens = get_bottom_toolbar_tokens()
        events.on_timingprobe.fire(name="on_post_prompt_tokenize")

        if env.get("VI_MODE"):
            editing_mode = EditingMode.VI
        else:
            editing_mode = EditingMode.EMACS

        if env.get("XONSH_HISTORY_MATCH_ANYWHERE"):
            self.prompter.default_buffer._history_matches = MethodType(
                _cust_history_matches, self.prompter.default_buffer
            )
        elif (
            self.prompter.default_buffer._history_matches
            is not self._history_matches_orig
        ):
            self.prompter.default_buffer._history_matches = self._history_matches_orig

        menu_rows = env.get("COMPLETIONS_MENU_ROWS", None)
        if menu_rows:
            # https://github.com/xonsh/xonsh/pull/4477#pullrequestreview-767982976
            menu_rows += 1

        prompt_args = {
            "default": next_command,
            "mouse_support": mouse_support,
            "auto_suggest": auto_suggest,
            "message": get_prompt_tokens,
            "rprompt": get_rprompt_tokens,
            "bottom_toolbar": get_bottom_toolbar_tokens,
            "completer": completer,
            "multiline": multiline,
            "editing_mode": editing_mode,
            "prompt_continuation": self.continuation_tokens,
            "enable_history_search": enable_history_search,
            "reserve_space_for_menu": menu_rows,
            "key_bindings": self._key_bindings_merge,
            "complete_style": complete_style,
            "complete_while_typing": complete_while_typing,
            "include_default_pygments_style": False,
            "refresh_interval": refresh_interval,
            "complete_in_thread": complete_in_thread,
        }
        if env["ENABLE_ASYNC_PROMPT"]:
            # once the prompt is done, update it in background as each future is completed
            prompt_args["pre_run"] = self.prompt_formatter.start_update
        else:
            for attr, val in self.get_lazy_ptk_kwargs():
                prompt_args[attr] = val

        cursor_shape = env.get("XONSH_PROMPT_CURSOR_SHAPE")
        if cursor_shape:
            prompt_args["cursor"] = cursor_shape

        events.on_pre_prompt.fire()

        # Enable xterm modifyOtherKeys mode so the terminal sends
        # distinct escape sequences for Shift+Enter, Ctrl+Enter, etc.
        # Mode 2 = all keys except those with well-known behavior.
        output = self.prompter.app.output
        output.write_raw("\x1b[>4;1m")
        output.flush()
        try:
            while True:
                try:
                    line = self.prompter.prompt(**prompt_args)
                    break
                except KeyboardInterrupt:
                    # Always clean up TTS state on Ctrl+C — the stop event
                    # may have been set by a previous response's interrupt and
                    # never cleared (if Ctrl+C arrived after is_speaking=False).
                    if self._tts_stop_event.is_set():
                        # TTS playback stops immediately when _tts_stop_event is set.
                        # The TTS worker thread is daemon — it exits on its own when
                        # the queue drains or the interpreter shuts down. No need to
                        # join; joining blocks the prompt cycle and causes futex
                        # deadlocks from rapid Ctrl+C spam.
                        # Drain remaining queue so the worker thread has nothing left
                        # to process and can exit quickly.
                        while not self._tts_queue.empty():
                            try:
                                self._tts_queue.get_nowait()
                                self._tts_queue.task_done()
                            except Exception:
                                break

                        # Reset playback engine in a background thread so it doesn't
                        # block the prompt cycle. The stop() + restart() can involve
                        # pyaudio operations that take time.
                        def _reset_playback_bg():
                            try:
                                if (
                                    hasattr(self, "kernel_interface")
                                    and self.kernel_interface
                                    and hasattr(self.kernel_interface, "say_interface")
                                    and hasattr(
                                        self.kernel_interface.say_interface, "engine"
                                    )
                                    and hasattr(
                                        self.kernel_interface.say_interface.engine,
                                        "playback_engine",
                                    )
                                ):
                                    self.kernel_interface.say_interface.engine.playback_engine.stop()
                                    self.kernel_interface.say_interface.engine.playback_engine.restart()
                            except Exception:
                                pass

                        threading.Thread(target=_reset_playback_bg, daemon=True).start()
                        self._tts_stop_event.clear()
                        self._tts_worker_started = False
                        self.is_speaking = False
                        if getattr(self, "is_debug", False):
                            sys.stderr.write(
                                "[DEBUG Ctrl+C] TTS reset: stop_event=cleared, worker_started=False\n"
                            )
                            sys.stderr.flush()
                        self.console.print()
                        continue
                    else:
                        raise
                except Exception as e:
                    # Retry on EINTR (errno 4) — tcsetattr in prompt_toolkit's
                    # raw_mode() is not automatically retried by Python (PEP 475
                    # doesn't cover termios).  This happens when a signal (e.g.
                    # SIGCHLD from a process launcher like `uv run`) arrives
                    # during terminal setup.
                    if getattr(e, "args", (None,))[0] == 4:
                        continue
                    raise
        finally:
            # Disable modifyOtherKeys to avoid affecting child processes.
            output.write_raw("\x1b[>4;0m")
            output.flush()
        if line:
            self.log_user_input(self._banner_for(line))
        return line

    def _banner_for(self, line):
        """Banner text to display for a submitted line.

        A bare session-start command (``assistant`` / ``assist`` with no args)
        shows the intro prompt (``Assistant?``) rather than the raw command —
        that is what is actually sent to generate the intro. Any other input
        is shown verbatim.
        """
        try:
            from assistant.natural_language.interface import INTRO_PROMPT
        except Exception:
            return line if isinstance(line, str) else str(line)
        if not isinstance(line, str):
            return str(line)
        if line.strip() in ("assistant", "assist"):
            return INTRO_PROMPT
        return line

    def _push(self, line):
        """Pushes a line onto the buffer and compiles the code in a way that
        enables multiline input.
        """
        code = None
        self.buffer.append(line)
        if self.need_more_lines:
            return None, code
        src = "".join(self.buffer)
        src = transform_command(src)
        try:
            code = self.execer.compile(
                src, mode="single", glbs=self.ctx, locs=None, compile_empty_tree=False
            )
            self.reset_buffer()
        except SyntaxError as e:
            # Don't print SyntaxError - route to LLM instead
            self.reset_buffer()
            if hasattr(self, "kernel_interface") and self.kernel_interface is not None:
                self._route_to_nlp(line.strip())
                return src, None
            print_exception()
            return src, None
        except Exception as e:  # pylint: disable=broad-except
            self.reset_buffer()
            if self.is_debug:
                import sys

                print(f"[DEBUG _push] Exception: {e}, routing to NLP", file=sys.stderr)
            if hasattr(self, "kernel_interface") and self.kernel_interface is not None:
                self._route_to_nlp(
                    f">>> {line.strip()}\n{str(type(e))}: {str(e)}\n{str(e.__traceback__)}\n"
                )
                return src, None
            print_exception()
            return src, None
        return src, code

    # TODO(intro): fix intro not showing sometimes + display reasoning_content
    def cmdloop(self):
        """Enters a loop that reads and execute input from user."""
        auto_suggest = AutoSuggestFromHistory()
        # Background reader collects input typed while the shell is busy so it
        # runs immediately after the current command/NL finishes.
        self._start_input_reader()
        # Ctrl+Z (SIGTSTP) suspends an in-progress NL response so the prompt
        # returns; ``fg``/``bg`` manage it. Install on the main thread only.
        import signal as _signal

        try:
            _signal.signal(_signal.SIGTSTP, self._handle_sigtstp)
        except (ValueError, OSError):  # not on the main thread / unsupported platform
            pass
        try:
            while XSH.exit is None:
                try:
                    # Process any input queued during the previous execution
                    # before showing the prompt, so queued items run in order.
                    if not self._pending_input_queue.empty():
                        self._drain_input_queue(auto_suggest)
                        continue
                    # The reader must not touch stdin while the prompt is shown
                    # (raw mode): gate it off with the active flag.
                    self._input_reader_active.clear()
                    line = self.singleline(auto_suggest=auto_suggest)
                    if not line:
                        self.emptyline()
                    else:
                        raw_line = line
                        line = self.precmd(line)
                        if self._try_builtin(raw_line):
                            if XSH.history is not None and XSH.history.last_cmd_rtn is None:
                                XSH.history.last_cmd_rtn = 0
                            continue
                        # Execution phase: allow queued input to be read.
                        self._input_reader_active.set()
                        self.default(line, raw_line)
                        self._drain_input_queue(auto_suggest)
                except (KeyboardInterrupt, SystemExit) as e:
                    self._input_reader_active.clear()
                    self.reset_buffer()
                    if isinstance(e, KeyboardInterrupt):
                        if XSH.env.get("XONSH_HISTORY_SIGINT_FLUSH", True):
                            """
                            Development tools like PyCharm send SIGINT before SIGKILL.
                            This is the last chance to save history in this case.
                            """
                            if XSH.env.get("XONSH_DEBUG", False):
                                print("Flushing history after SIGINT.", file=sys.stderr)
                            XSH.history.flush()
                    if isinstance(e, SystemExit):
                        get_app().reset()  # Reset TTY mouse and keys handlers.
                        self.restore_tty_sanity()  # Reset TTY SIGINT handlers.
                        raise
                except EOFError:
                    if XSH.env.get("IGNOREEOF"):
                        print('Use "exit" to leave the shell.', file=sys.stderr)
                    else:
                        break
        finally:
            self._stop_input_reader()

    # ------------------------------------------------------------------
    # Queued input during execution (THREAD B)
    #
    # While the shell is busy executing a command or an LLM turn, input typed
    # at the terminal is collected by a small daemon reader thread and queued.
    # The reader never touches stdin while the prompt is shown (prompt_toolkit
    # raw mode), so an "active" flag gates it. After each command/NL finishes,
    # the queued input is drained and executed in order.
    # ------------------------------------------------------------------
    def _start_input_reader(self):
        """Start the daemon thread that reads queued input during execution."""
        self._input_reader_stop = threading.Event()
        self._input_reader_active = threading.Event()
        # Bytes of an unterminated line left over from a previous read so a
        # partial line typed during execution is completed on the next Enter
        # instead of being lost or blocking the reader.
        self._input_reader_buffer = b""
        self._input_reader_thread = threading.Thread(
            target=self._input_reader_loop,
            name="assistant-input-reader",
            daemon=True,
        )
        self._input_reader_thread.start()

    def _stop_input_reader(self):
        """Stop the daemon reader thread (non-blocking; daemon, never joined)."""
        self._input_reader_stop.set()

    def _input_reader_loop(self):
        """Read stdin while inactive, queue non-empty lines until told to stop."""
        while not self._input_reader_stop.is_set():
            if not self._input_reader_active.is_set():
                # Prompt is shown: do not read stdin (prompt_toolkit raw mode).
                self._input_reader_active.wait(timeout=0.2)
                continue
            rlist, _, _ = select.select([sys.stdin], [], [], 0.2)
            if rlist:
                try:
                    # os.read returns immediately with whatever is buffered, so a
                    # partial line (no newline) typed during execution never blocks
                    # the reader; sys.stdin.readline() above could hang on it.
                    chunk = os.read(0, 4096)
                except (EOFError, ValueError, OSError):
                    self._input_reader_stop.set()
                    break
                else:
                    # Reassemble with any buffered partial line, then split on
                    # newlines so only complete lines are queued.
                    chunk = self._input_reader_buffer + chunk
                    self._input_reader_buffer = b""
                    lines = chunk.split(b"\n")
                    # Last segment has no trailing newline → keep it buffered.
                    self._input_reader_buffer = lines.pop()
                    for line in lines:
                        if not line.strip():
                            continue
                        try:
                            self._pending_input_queue.put_nowait(
                                line.decode("utf-8", "replace")
                            )
                        except (queue.Full, UnicodeDecodeError):
                            pass

    def _drain_input_queue(self, auto_suggest):
        """Execute every queued line in order, mirroring cmdloop dispatch."""
        while True:
            try:
                raw_line = self._pending_input_queue.get_nowait()
            except queue.Empty:
                break
            line = raw_line.strip()
            if not line:
                self.emptyline()
                continue
            line = self.precmd(line)
            if self._try_builtin(raw_line):
                continue
            print(raw_line)
            self._input_reader_active.set()
            try:
                self.default(line, raw_line)
            except Exception:  # pylint: disable=broad-except
                print_exception()
            finally:
                self._input_reader_active.clear()

    def _get_term_width(self):
        """Get terminal width, with a sensible fallback."""
        try:
            return os.get_terminal_size().columns
        except OSError:
            return 80

    def _is_terminal_noise(self, text: str) -> bool:
        """Check if output is just terminal control codes (noise), not real output."""
        if not text:
            return True
        import re

        cleaned = re.sub(r"\x1b\]0;[^\x07]*\x07", "", text)  # Window title
        cleaned = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", cleaned)  # ANSI codes
        cleaned = re.sub(r"\x1b\?.*h|\x1b\[.*l", "", cleaned)  # Terminal modes
        cleaned = cleaned.strip()
        if re.search(
            r"(commande .* introuvable|command not found|not found$)",
            cleaned,
            re.IGNORECASE,
        ):
            return True
        return len(cleaned) == 0

    def _print_separator(self, label, color):
        """Print a labeled separator line: 'Label ────────────────'"""
        width = self._get_term_width()
        max_label = width - 12  # Keep at least some rule chars
        if len(label) > max_label:
            label = label[: max_label - 1] + "…"
        rule_len = max(width - len(label) - 2, 4)
        line = f"{label} {'─' * rule_len}"
        from rich.text import Text

        self.console.print(Text(line, style=f"bold {color}"))

    def _print_rule(self, color):
        """Print a closing separator line."""
        width = self._get_term_width()
        from rich.text import Text

        self.console.print(Text("─" * width, style=f"dim {color}"))

    def log_query(self, query, query_title=None):
        from assistant.display import get_display_config

        dc = get_display_config()
        if not query_title:
            query_title = os.environ.get("USERNAME", "user").capitalize()
        self._print_separator(query_title, "green")
        from rich.text import Text

        self.console.print(Text(query, style=dc.query_style))
        self._print_rule("green")

    def _erase_prompt_and_buffer(self):
        """Best-effort: erase the live prompt line before a final render block.

        ``log_response`` prints while ``singleline``'s prompt may still be active
        (the user can type during a stream). Erasing the current line first lets
        the block draw cleanly; the next singleline cycle redraws the prompt and
        buffer. Non-fatal: any failure still lets the response render.
        """
        try:
            out = self.prompter.app.output
            out.write_raw("\x1b[2K")  # erase current (live prompt) line; keep scrollback
            out.flush()
        except Exception:
            pass

    def log_response(self, response, color="green"):
        """Render a model response block (top separator + text + closing rule)."""
        self._erase_prompt_and_buffer()
        self._print_separator("Assistant", color)
        if response:
            if isinstance(response, str):
                response = _get_rich_markdown()(response)
            self.console.print(response)
        else:
            self.console.print("")
        self._print_rule(color)

    def log_user_input(self, text, username=None):
        """Display the user's typed/uttered input rendered as Markdown (never a
        raw ``>`` prefix), labelled with the user's name and coloured with
        ``ASSISTANT_USER_COLOR`` so it reads as distinct from an assistant
        response (:meth:`log_response`, ``ASSISTANT_ASSISTANT_COLOR``).
        """
        if not text:
            return
        if not username:
            username = os.environ.get("USERNAME", "user").capitalize()
        from assistant.display import get_display_config

        color = get_display_config().user_color
        self._print_separator(username, color)
        from rich.styled import Styled

        self.console.print(Styled(_get_rich_markdown()(text), style=color))
        self._print_rule(color)

    def log_command_output(self, content):
        """Emit builtin command output for the current context.

        Inside an interactive Assistant session on a real terminal the markdown is
        rendered with Rich (no "Assistant" banner — this is a command result, not a
        model response). From the agent's tool capture or an external shell/pipe
        (assistant.main CLI) it falls back to plain text so redirect_stdout can
        catch it and the output stays machine-consumable.
        """
        if content and self._is_interactive_tty():
            self.console.print(_get_rich_markdown()(content))
            return
        print(content)

    def _is_interactive_tty(self):
        """True when an interactive Assistant session is attached to a real terminal."""
        env = getattr(XSH, "env", None)
        if env is None or not env.get("XONSH_INTERACTIVE", False):
            return False
        try:
            return sys.stdout.isatty()
        except Exception:
            return False

    def log_thinking(self, text):
        """Display agent's inner thoughts: italic dim gray Markdown, out of any box."""
        from rich.markdown import Markdown
        from rich.styled import Styled

        from assistant.display import get_display_config

        self.console.print(Styled(Markdown(text), get_display_config().thinking_style))

    def log_say_missing(self, utterances, inject_directive=True):
        """Thought-style warning when the ``say`` module is missing (D).
        The user ran the ``say`` builtin but the external ``say`` (tts-say)
        module is unavailable: render their utterances in thought style with
        an install hint, then inject a ``Say: Missing`` system directive so
        the model can help with installation on the next turn.

        The thought style is reserved for the "you asked me to say something
        without giving me the tools" part (the utterance). The install hint is
        rendered in normal style so it is always visible, even when TTS cannot
        be spoken.

        ``inject_directive`` defaults to ``True`` (the ``say`` builtin path,
        where the model should be asked to help with installation). When
        ``False`` (the ``say()`` fallback, e.g. during the intro or idle
        reflection), the hint is still shown but no system directive is
        injected, to avoid noise on background/intro flows.
        """
        import shutil

        pip = shutil.which("pip") or "pip"
        # Thought style: the user's utterance — reserved for the "you asked me
        # to say something without giving me the tools" part.
        self.log_thinking(f"> {utterances}")
        # Normal style: the install hint is always visible, even when TTS is
        # unavailable, so the user knows how to repair.
        self._print_separator("TTS", "yellow")
        self.console.print(
            f"The module `say` is not installed in our environment. "
            f"To install it, type `{pip} install -U tts-say`."
        )
        self._print_rule("yellow")
        if inject_directive:
            try:
                self.kernel_interface.agent_client.inject_say_missing()
            except Exception:
                pass

    def _build_tool_box_renderable(
        self, output, is_error=False, header=None, wall=None, artifact=None
    ):
        """Build the merged command+output box renderable for a tool result.

        Returns the ``build_tool_box`` renderable, or ``None`` when there is
        nothing to show (empty command + empty output + no error) — the caller
        renders a blank line in that case. Split out from ``log_tool_output`` so
        the same box can be pushed into an already-running Live (the pending
        tool box) instead of being printed as a separate static frame, which is
        what left a stray top border on interrupt.
        """
        from assistant import DEFAULT_CONFIG
        from assistant.config import get_config
        from assistant.shell.core.interface.user.prompt.toolkit.toolbox import build_tool_box

        header = header or {}
        tool_name = header.get("tool_name")
        cmd_display = (header.get("command") or "").strip()
        output = (output or "").strip()

        # BUG1 guard: nothing to show and no error → the caller prints a blank line.
        if not cmd_display and not output and not is_error:
            return None

        # Tool-specific title + color (from ASSISTANT_* env vars).
        from assistant.display import get_display_config

        dc = get_display_config()
        title_text = dc.get_tool_title(tool_name)
        style = dc.get_tool_color(tool_name)

        # Output — surrogate sanitization only. Truncation is done once in
        # agent.py so the model and user always see the same output (issue #10).
        if output:
            # A tool may return text with unpaired surrogates (e.g. ``cat`` of a
            # binary SQLite file decoded via surrogateescape). Rich would fail to
            # write those to a strict UTF-8 stream (UnicodeEncodeError) and crash
            # the whole REPL — sanitize such bytes before building the box.
            try:
                output = output.encode("utf-8", "replace").decode("utf-8")
            except Exception:
                pass

        # Footer — only the meta fields that are present.
        meta = []
        if wall is not None:
            meta.append(f"Wall: {wall}s")
        try:
            timeout = get_config().get_tool_timeout(tool_name or "execute")
            default_timeout = DEFAULT_CONFIG["execution"]["tool_timeouts"].get(
                tool_name or "execute", DEFAULT_CONFIG["execution"]["command_timeout"]
            )
        except Exception:
            timeout, default_timeout = None, None
        # Show the timeout only when it differs from this tool's default —
        # the stock value is noise in the footer.
        if timeout is not None and timeout != default_timeout:
            meta.append(f"Timeout: {timeout}s")
        if artifact is not None:
            meta.append(f"Artifact: {artifact}")
        footer = " · ".join(meta)

        return build_tool_box(title_text, style, cmd_display, output, footer, is_error)

    def log_tool_output(
        self, output, is_error=False, header=None, wall=None, artifact=None
    ):
        """Display a tool's command and its result as two boxes sharing one edge.

        The deferred ``header`` (tool name + command) is the top box; the output
        is the bottom box. The title (tool name) sits on the top border, left;
        the meta footer (wall time, timeout, artifact) sits on the bottom border,
        left. The two boxes share a single divider line (the input box's flat
        bottom = the output box's flat top). An empty command + empty output + no
        error renders a blank line only, so degenerate calls stay invisible.
        """
        renderable = self._build_tool_box_renderable(
            output, is_error=is_error, header=header, wall=wall, artifact=artifact
        )
        if renderable is None:
            self.console.print()
            return
        self.console.print(renderable)

    def log_search_conversation(self, results):
        """Render ``search_conversation`` results cleanly.

        The raw payload repeats the user's question on every step row; show it
        once, then list each matched step as a distinct item with its assistant
        reply.
        """
        from rich.console import Group
        from rich.panel import Panel
        from rich.text import Text

        if not results:
            self.console.print()
            return

        question = next((r.get("user") for r in results if r.get("user")), None)
        subject = next((r.get("subject") for r in results if r.get("subject")), None)

        parts = []
        if subject:
            parts.append(Text(f"subject: {subject}", style="bold"))
        if question:
            parts.append(Text(f"question: {question}", style="bold cyan"))

        max_rows = 10
        for r in results[:max_rows]:
            when = r.get("created_at") or ""
            conv = r.get("conversation_id") or ""
            step = r.get("step")
            head = " · ".join(x for x in (f"step {step}", conv, when) if x)
            parts.append(Text(head, style="bold dim"))
            if r.get("assistant"):
                parts.append(Text(f"  {r['assistant']}", style="dim"))
        if len(results) > max_rows:
            parts.append(
                Text(
                    f"... ({len(results) - max_rows} more results)", style="dim italic"
                )
            )
        parts.append(Text(""))
        parts.append(
            Text(
                "Results available via `__conversation__` "
                "(try `__conversation__?` in xonsh)",
                style="dim italic",
            )
        )

        from assistant.display import get_display_config

        panel = Panel(
            Group(*parts),
            title=Text(
                "Conversation Search", style=f"bold {get_display_config().web_color}"
            ),
            border_style=get_display_config().web_color,
            title_align="left",
            padding=(0, 1),
        )
        self.console.print(panel)

    def log_memory_results(self, results):
        """Render ``memory_search`` results as a clean list of memories."""
        from rich.console import Group
        from rich.panel import Panel
        from rich.text import Text

        if not results:
            self.console.print()
            return

        RichMarkdown = _get_rich_markdown()
        parts = []
        for e in results:
            content = e.get("content", "")
            ts = e.get("ts") or ""
            mid = e.get("id") or ""
            meta = " · ".join(x for x in (str(mid), ts) if x)
            if content:
                parts.append(RichMarkdown(content))
            if meta:
                parts.append(Text(f"  [{meta}]", style="bold dim"))
            parts.append(Text(""))
        parts.append(Text(""))
        parts.append(
            Text(
                "Results available via `__memory__` " "(try `__memory__?` in xonsh)",
                style="dim italic",
            )
        )

        from assistant.display import get_display_config

        panel = Panel(
            Group(*parts),
            title=Text(
                "Memory Search", style=f"bold {get_display_config().memory_color}"
            ),
            border_style=get_display_config().memory_color,
            title_align="left",
            padding=(0, 1),
        )
        self.console.print(panel)

    def log_cmd_results(self, results):
        """Render ``cmd_search`` results as a clean list of commands."""
        from rich.console import Group
        from rich.panel import Panel
        from rich.text import Text

        if not results:
            self.console.print()
            return

        parts = []
        for e in results:
            name = e.get("name", "")
            cat = e.get("category", "bin")
            desc = (e.get("description") or "").strip()
            if desc:
                parts.append(Text(f"{name}: {desc}", style="dim"))
            else:
                parts.append(
                    Text(f"{name}: use `{name} --help` / `man {name}`", style="dim")
                )
            parts.append(Text(f"  [{cat}]", style="bold dim"))
            parts.append(Text(""))

        from assistant.display import get_display_config

        panel = Panel(
            Group(*parts),
            title=Text(
                "Command Search", style=f"bold {get_display_config().handoff_color}"
            ),
            border_style=get_display_config().handoff_color,
            title_align="left",
            padding=(0, 1),
        )
        self.console.print(panel)

    def _start_streaming_tts_with_live(self, live, text):
        """Start streaming TTS playback for the given text using an existing Live context.

        Used by the intro flow where a Live is already created.
        Stops the existing Live, creates a karaoke display, plays audio,
        then restores the Markdown display.
        """
        if not self.kernel_interface.is_tts:
            return

        tts_engine = None
        try:
            tts_engine = self.kernel_interface.say_interface.engine
        except Exception:
            return

        chunks = []
        bg_done = threading.Event()

        def _debug_log(msg):
            if self.is_debug:
                try:
                    with open("/tmp/assistant_tts_debug.log", "a") as f:
                        f.write(f"{msg}\n")
                except Exception:
                    pass

        def _generate_chunks():
            try:
                nonlocal chunks
                _debug_log("_generate_chunks: starting")
                chunks = tts_engine._get_chunks(text)
                _debug_log(f"_generate_chunks: done, chunks={len(chunks)}")
            except Exception as e:
                _debug_log(f"_generate_chunks: exception: {e}")
                pass
            finally:
                bg_done.set()

        bg_thread = threading.Thread(target=_generate_chunks, daemon=True)
        bg_thread.start()
        _debug_log("_generate_chunks: thread started, waiting...")
        # Wait for chunk generation with interruptible polling so Ctrl+C can
        # abort immediately. In Python 3.14, join() and time.sleep() do NOT
        # respond to SIGINT.
        _bg_aborted = threading.Event()
        while not bg_done.is_set():
            try:
                if _sigint_pipe_r >= 0:
                    r, _, _ = select.select([_sigint_pipe_r], [], [], 0.05)
                    if r:
                        try:
                            os.read(_sigint_pipe_r, 1)
                        except OSError:
                            pass
                        _bg_aborted.set()
                        break
                else:
                    time.sleep(0.05)
            except KeyboardInterrupt:
                _bg_aborted.set()
                break
        bg_thread.join(timeout=1)

        _debug_log(f"_generate_chunks: join returned, chunks={len(chunks)}")

        if not chunks:
            return

        _aborted = threading.Event()

        def _build_display(current_index):
            display_text = Text()
            for j, c in enumerate(chunks):
                chunk_text = c["text"]
                if j < current_index:
                    display_text.append(chunk_text, style="white")
                elif j == current_index:
                    display_text.append(chunk_text, style="bold white")
                else:
                    display_text.append(chunk_text, style="dim")
            return display_text

        def _play_chunks_with_karaoke():
            try:
                _debug_log(f"_play_chunks_with_karaoke: starting, chunks={len(chunks)}")
                for i in range(len(chunks)):
                    if _aborted.is_set():
                        _debug_log(f"_play_chunks_with_karaoke: aborted at i={i}")
                        return
                    _debug_log(f"_play_chunks_with_karaoke: updating display for i={i}")
                    karaoke_live.update(_build_display(i))
                    _debug_log(
                        f"_play_chunks_with_karaoke: i={i}, done_event={chunks[i].get('done_event') is not None}"
                    )

                    if i < len(chunks) - 1:
                        chunk = chunks[i]
                        if chunk.get("done_event") is not None:
                            _debug_log(
                                f"_play_chunks_with_karaoke: waiting for done_event at i={i}"
                            )
                            # Wait for this chunk to finish playing before
                            # advancing to the next one. Use a short timeout
                            # so Ctrl+C can interrupt.
                            while not chunk["done_event"].is_set():
                                if _aborted.is_set():
                                    _debug_log(
                                        f"_play_chunks_with_karaoke: aborted while waiting at i={i}"
                                    )
                                    return
                                # In Python 3.14, Event.wait() does NOT deliver SIGINT.
                                # Use time.sleep with periodic _aborted checks instead.
                                time.sleep(0.05)
                            _debug_log(
                                f"_play_chunks_with_karaoke: done_event set at i={i}"
                            )
                _debug_log("_play_chunks_with_karaoke: completed all chunks")
            except Exception as e:
                _debug_log(f"_play_chunks_with_karaoke: exception: {e}")
                import traceback

                _debug_log(
                    f"_play_chunks_with_karaoke: traceback: {traceback.format_exc()}"
                )
                pass

        from rich.live import Live as RichLive

        karaoke_live = None
        try:
            if live is not None:
                _join_live(live)
                live = None

            karaoke_live = RichLive(
                _build_display(0),
                refresh_per_second=4,
                transient=True,
                console=self.console,
            )
            karaoke_live.start()

            karaoke_thread = threading.Thread(
                target=_play_chunks_with_karaoke, daemon=True
            )
            karaoke_thread.start()
            # In Python 3.14, SIGINT from terminal Ctrl+C does NOT interrupt
            # time.sleep() or Event.wait(). We use select.select() on a pipe
            # that the SIGINT handler writes to, so Ctrl+C wakes us up.
            while karaoke_thread.is_alive():
                _debug_log("main thread: checking if thread is alive")
                try:
                    if _sigint_pipe_r >= 0:
                        # Use select on the SIGINT pipe — when signal handler
                        # writes to the pipe, select returns and we can check
                        # _aborted and raise KeyboardInterrupt.
                        _debug_log("main thread: calling select.select on pipe")
                        r, _, _ = select.select([_sigint_pipe_r], [], [], 0.01)
                        if r:
                            try:
                                os.read(_sigint_pipe_r, 1)
                            except OSError:
                                pass
                            _debug_log("main thread: SIGINT pipe data received")
                            _aborted.set()
                            raise KeyboardInterrupt()
                        _debug_log("main thread: select.select returned, no data")
                    else:
                        # Fallback: use time.sleep if pipe not available (xontrib mode)
                        # Check _tts_stop_event periodically since time.sleep()
                        # doesn't respond to SIGINT in Python 3.14.
                        _debug_log("main thread: calling time.sleep(0.1) (no pipe)")
                        time.sleep(0.1)
                        if self._tts_stop_event.is_set():
                            _debug_log("main thread: _tts_stop_event is set, aborting")
                            _aborted.set()
                            break
                        _debug_log("main thread: time.sleep(0.1) returned normally")
                except KeyboardInterrupt:
                    _debug_log("main thread: KeyboardInterrupt raised")
                    _aborted.set()
                    if os.environ.get("DEBUG", "").lower() in ("1", "true", "yes"):
                        import traceback

                        with open("/tmp/assistant_tts_debug.log", "a") as f:
                            f.write(
                                f"_start_streaming_tts_with_live: KeyboardInterrupt from time.sleep:\n{traceback.format_stack()}\n"
                            )
                    raise
                except Exception as e:
                    _debug_log(f"main thread: exception in loop: {e}")
                    if _aborted.is_set():
                        _debug_log("main thread: _aborted is set in loop, breaking")
                        break
                if _aborted.is_set():
                    _debug_log("main thread: _aborted is set in loop, breaking")
                    break

            if _aborted.is_set():
                _debug_log("main thread: _aborted is set, returning")
                return

            _debug_log("main thread: updating final display")
            karaoke_live.update(_build_display(len(chunks) - 1))
            _debug_log("main thread: final display updated")
        except (KeyboardInterrupt, SystemExit):
            _debug_log("main thread: KeyboardInterrupt/SystemExit caught")
            if os.environ.get("DEBUG", "").lower() in ("1", "true", "yes"):
                import traceback

                with open("/tmp/assistant_tts_debug.log", "a") as f:
                    f.write(
                        f"_start_streaming_tts_with_live: KeyboardInterrupt/SystemExit:\n{traceback.format_stack()}\n"
                    )
            _aborted.set()

            # Reset playback engine in a background thread so it doesn't block.
            def _reset_playback_bg():
                try:
                    tts_engine.playback_engine.stop()
                    tts_engine.playback_engine.restart()
                except Exception:
                    pass

            threading.Thread(target=_reset_playback_bg, daemon=True).start()
            raise
        except Exception:
            pass
        finally:
            if karaoke_live is not None:
                _join_live(karaoke_live)

    def log_error(self, error):
        self.kernel_interface.spinner.stop()
        self._print_separator("Error", "red")

        if not isinstance(error, str):
            error = str(error)
        error_md = _get_rich_markdown()(error)
        self.console.print(error_md)
        self._print_rule("red")

    def _format_local_traceback(self, error):
        """Return a clean traceback string from an exception's attached stack.

        Extracts ``error.__traceback__`` (safe: callers pass real exceptions;
        a plain str message has none and yields ``None``). Returns the
        ``Type: message`` header plus the formatted frames, or ``None`` when no
        traceback is attached or formatting fails.
        """
        tb = getattr(error, "__traceback__", None)
        if tb is None:
            return None
        try:
            frames = traceback.format_tb(tb)
        except Exception:
            return None
        if not frames:
            return None
        return f"{type(error).__name__}: {error}\n" + "".join(frames)

    def log_lm_error(self, error, intro=False):
        """Display a model-unavailable panel plus a random apology sentence.

        Unified across the intro, mid-conversation and xontrib paths: stops
        the spinner, shows the server's error message (``_lm_error_message``)
        plus a short hint, then a random apology from
        ``assistant.natural_language.apology``. The apology is delivered AS
        Assistant — bars + title + markdown render — as a plain heading plus an
        italic sentence (Rich's Markdown renderer does not support GitHub
        ``[!ERROR]`` callouts). ``intro=True`` picks
        the intro-specific list — used when a failed intro is the whole problem
        and the model never spoke at all.
        """
        from rich.console import Group
        from rich.panel import Panel
        from rich.text import Text

        from assistant.display import get_display_config
        from assistant.natural_language.apology import get_random_apology, get_random_intro_apology

        self.kernel_interface.spinner.stop()
        color = get_display_config().error_color
        parts = [
            Text(_lm_error_message(error), style="bold"),
            Text("Check that the model server is running and reachable, then try again.", style="dim"),
        ]
        panel = Panel(
            Group(*parts),
            title=Text("Model unavailable", style=f"bold {color}"),
            border_style=color,
            title_align="left",
            padding=(0, 1),
        )
        self.console.print(panel)
        traceback_text = self._format_local_traceback(error)
        if traceback_text:
            self._print_separator(f"Traceback ({type(error).__name__})", color)
            self.console.print(Text(traceback_text, style="dim"))
            self._print_rule(color)
        sentence = get_random_intro_apology() if intro else get_random_apology()
        # Deliver the apology AS Assistant (bars + title + md render). Rich's
        # Markdown renderer does not support GitHub [!ERROR] callouts and needs a
        # blank line between blocks, so use a plain heading plus an italic sentence.
        apology_md = f"### **Model unavailable**\n\n*{sentence}*"
        self.log_response(apology_md)

    def handle_xonsh_error(self, error, raw_line):
        self.kernel_interface.spinner.stop()
        self.log_error(f"# Xonsh\nYou said '{raw_line}' but {error}")

    def handle_name_error(self, error, raw_line):
        self.kernel_interface.spinner.stop()
        self.log_error(f"# NameError\nYou said '{raw_line}' but {error}")

    def handle_syntax_error(self, error, raw_line):
        self.kernel_interface.spinner.stop()
        self.log_error(f"# SyntaxError\nYou said '{raw_line}' but {error}")

    def handle_other_exceptions(self, error, raw_line):
        self.kernel_interface.spinner.stop()
        self.log_error(
            f"# Exception\nYou said '{raw_line}' but assistant raised the following error:\n```{{error}}```\n\nPlease excuse this inconvenience. You can try to running Assistant using DEBUG=True for more information about this error."
        )

    def _listen_loop(self):
        """Background thread loop for continuous listening."""
        while not self.asr_stop_event.is_set():
            if self.kernel_interface.listen_interface.is_asr_server_up():
                self.kernel_interface.spinner.info("Listening...")
                query = self.kernel_interface.listen_interface.listen()
                self.kernel_interface.spinner.info("Stopped listening.")
                if self.asr_stop_event.is_set():
                    break
                if query:
                    self.log_user_input(query)
                    try:
                        self._route_to_nlp(query, XSH.history)
                    except Exception as e:
                        self.log_error(e)
                else:
                    self.log_error("Nothing heard.")
            else:
                self.log_error("ASR Server is not up. Stopping.")
                break
        self.is_listening = False
        self.kernel_interface.spinner.info("Stopped listening.")

    def start_listening(self):
        if not self.kernel_interface.is_asr:
            self.log_error("# Connection Error\nCould not reach the ASR Server.")
            return False
        if self.is_listening:
            self.log_error("Already listening.")
            return False
        # Clear stop event and start background thread
        self.asr_stop_event.clear()
        self.bg_listen_thread = threading.Thread(target=self._listen_loop, daemon=True)
        self.is_listening = True
        self.bg_listen_thread.start()
        self.kernel_interface.spinner.info("Started listening in background.")
        return True

    def stop_listening(self):
        self.asr_stop_event.set()
        # Stop the listen interface (which stops the microphone)
        try:
            self.kernel_interface.listen_interface.stop()
        except Exception:
            pass
        # Wait for background thread to finish
        try:
            if self.bg_listen_thread and self.bg_listen_thread.is_alive():
                self.bg_listen_thread.join(timeout=2)
        except Exception:
            pass
        self.is_listening = False
        self.kernel_interface.spinner.info("Stopped listening.")
        return self.is_listening

    def set_last_seen(self):
        last_seen_file = os.path.join(ASSISTANT_PATH, "history", ".last_seen")
        try:
            os.makedirs(os.path.join(ASSISTANT_PATH, "history"), exist_ok=True)
            with open(last_seen_file, "w") as f:
                f.write(str(time.time()))
        except Exception:
            pass

    def _say_bg(self, text):
        """Background TTS speech — called from non-daemon thread."""
        if self.is_debug:
            print(f"[DEBUG] _say_bg('{text}')")
        self.is_speaking = True
        try:
            self.say(text)
        except BaseException:
            pass
        finally:
            self.is_speaking = False

    def _tts_worker(self):
        """Sequential TTS worker thread — processes sentences from queue in order.

        Each sentence is spoken synchronously before moving to the next,
        ensuring correct ordering and no overlap.
        """
        if getattr(self, "is_debug", False):
            sys.stderr.write(
                "[TTS WORKER] Thread started, stop_event="
                + str(self._tts_stop_event.is_set())
                + "\n"
            )
            sys.stderr.flush()
        iteration = 0
        while not self._tts_stop_event.is_set():
            iteration += 1
            qsize_before = self._tts_queue.qsize()
            try:
                text = self._tts_queue.get(timeout=0.2)
            except KeyboardInterrupt:
                self._tts_stop_event.set()
                break
            except Exception:
                if getattr(self, "is_debug", False) and iteration % 20 == 0:
                    sys.stderr.write(
                        "[TTS WORKER] Empty queue #"
                        + str(iteration)
                        + ", qsize="
                        + str(qsize_before)
                        + ", stop="
                        + str(self._tts_stop_event.is_set())
                        + "\n"
                    )
                    sys.stderr.flush()
                continue
            if self._tts_stop_event.is_set():
                self._tts_queue.task_done()
                break
            if getattr(self, "is_debug", False):
                sys.stderr.write(f"[TTS WORKER] Got text: {repr(text[:50])}\n")
                sys.stderr.flush()
            if getattr(self, "is_debug", False):
                sys.stderr.write(f"[TTS WORKER] Got text: {repr(text[:50])}\n")
                sys.stderr.flush()
            self.is_speaking = True
            try:
                self._say_sync(text)
            except KeyboardInterrupt:
                self._tts_stop_event.set()
                break
            except BaseException:
                pass
            finally:
                self.is_speaking = False
            self._tts_queue.task_done()

    def _synthesize_and_queue(self, text):
        """Synthesize a sentence and queue it to the playback engine.

        Does NOT block waiting for playback — the playback engine handles
        sequencing asynchronously.
        """
        if not self.kernel_interface.is_tts:
            return
        self._tts_stop_event.clear()
        tts_engine = self.kernel_interface.say_interface.engine
        clean_text = _strip_markdown(text)
        for t in clean_text.split("\n"):
            _t = tts_engine.split_sentences(t)
            for _text in _t:
                if self._tts_stop_event.is_set():
                    return

                # Fire synthesis in its own thread — don't block the worker
                def _do_tts(text=_text):
                    if getattr(self, "is_debug", False):
                        sys.stderr.write(
                            f"[TTS _do_tts] Starting for: {repr(text[:50])}\n"
                        )
                        sys.stderr.flush()
                    try:
                        done_event = asyncio.run(
                            asyncio.wait_for(
                                tts_engine.tts(
                                    text,
                                    language=(
                                        "EN" if I18N.lower() == "en" else I18N.upper()
                                    ),
                                    speaker=(
                                        "af_heart"
                                        if I18N.lower() == "en"
                                        else "ff_siwis"
                                    ),
                                    style_wav=f"{tts_engine.config['tts']['speaker_wav']}",
                                    save_output=False,
                                ),
                                timeout=30,
                            )
                        )
                        if getattr(self, "is_debug", False):
                            sys.stderr.write(
                                f"[TTS _do_tts] Done, done_event={done_event is not None}\n"
                            )
                            sys.stderr.flush()
                    except asyncio.TimeoutError:
                        if getattr(self, "is_debug", False):
                            sys.stderr.write(
                                f"[TTS _do_tts] Timeout for: {repr(text[:50])}\n"
                            )
                            sys.stderr.flush()
                        pass
                    except Exception as e:
                        if getattr(self, "is_debug", False):
                            sys.stderr.write(
                                f"[TTS _do_tts] Error for {repr(text[:50])}: {e}\n"
                            )
                            sys.stderr.flush()
                        pass

                threading.Thread(target=_do_tts, daemon=True).start()

    def _say_sync(self, text):
        """Synchronously speak text, chunk by chunk, checking _tts_stop_event
        between chunks so Ctrl+C can interrupt playback."""
        if not self.kernel_interface.is_tts:
            return
        self._tts_stop_event.clear()
        tts_engine = self.kernel_interface.say_interface.engine
        clean_text = _strip_markdown(text)
        # Split on newlines for multi-line text, but do NOT re-split sentences
        # — the text from the queue is already a complete sentence.
        for t in clean_text.split("\n"):
            t = t.strip()
            if not t:
                continue
            if self._tts_stop_event.is_set():
                return
            if getattr(self, "is_debug", False):
                sys.stderr.write(f"[TTS _say_sync] Starting for: {repr(t[:50])}\n")
                sys.stderr.flush()
            # Run TTS synthesis in a separate thread so Ctrl+C can interrupt
            # via the SIGINT pipe. In Python 3.14, asyncio.run() does NOT
            # respond to SIGINT, so we need a thread + pipe mechanism.
            synthesis_done = threading.Event()
            synthesis_result = [None]

            def _do_synthesis(sentence=t):
                try:
                    if getattr(self, "is_debug", False):
                        sys.stderr.write(
                            f"[TTS _do_synthesis] Starting for: {repr(sentence[:50])}\n"
                        )
                        sys.stderr.flush()
                    synthesis_result[0] = asyncio.run(
                        asyncio.wait_for(
                            tts_engine.tts(
                                sentence,
                                language=(
                                    "EN" if I18N.lower() == "en" else I18N.upper()
                                ),
                                speaker=(
                                    "af_heart" if I18N.lower() == "en" else "ff_siwis"
                                ),
                                style_wav=f"{tts_engine.config['tts']['speaker_wav']}",
                                save_output=False,
                            ),
                            timeout=30,
                        )
                    )
                    if getattr(self, "is_debug", False):
                        sys.stderr.write(
                            f"[TTS _do_synthesis] Done, done_event={synthesis_result[0] is not None}\n"
                        )
                        sys.stderr.flush()
                except asyncio.TimeoutError:
                    if getattr(self, "is_debug", False):
                        sys.stderr.write(
                            f"[TTS _do_synthesis] Timeout for: {repr(sentence[:50])}\n"
                        )
                        sys.stderr.flush()
                except Exception as e:
                    if getattr(self, "is_debug", False):
                        sys.stderr.write(
                            f"[TTS _do_synthesis] Error for {repr(sentence[:50])}: {e}\n"
                        )
                        sys.stderr.flush()
                finally:
                    synthesis_done.set()

            syn_thread = threading.Thread(target=_do_synthesis, daemon=True)
            syn_thread.start()

            # Wait for synthesis to complete, but allow Ctrl+C interruption
            # via the SIGINT pipe or _tts_stop_event
            while not synthesis_done.is_set():
                if self._tts_stop_event.is_set():
                    try:
                        if (
                            hasattr(self, "kernel_interface")
                            and self.kernel_interface
                            and hasattr(self.kernel_interface, "say_interface")
                            and hasattr(self.kernel_interface.say_interface, "engine")
                            and hasattr(
                                self.kernel_interface.say_interface.engine,
                                "playback_engine",
                            )
                        ):
                            self.kernel_interface.say_interface.engine.playback_engine.stop()
                    except Exception:
                        pass
                    return
                if _sigint_pipe_r >= 0:
                    try:
                        r, _, _ = select.select([_sigint_pipe_r], [], [], 0.01)
                        if r:
                            try:
                                os.read(_sigint_pipe_r, 1)
                            except OSError:
                                pass
                            try:
                                if (
                                    hasattr(self, "kernel_interface")
                                    and self.kernel_interface
                                    and hasattr(self.kernel_interface, "say_interface")
                                    and hasattr(
                                        self.kernel_interface.say_interface, "engine"
                                    )
                                    and hasattr(
                                        self.kernel_interface.say_interface.engine,
                                        "playback_engine",
                                    )
                                ):
                                    self.kernel_interface.say_interface.engine.playback_engine.stop()
                                    self.kernel_interface.say_interface.engine.playback_engine.restart()
                            except Exception:
                                pass
                            return
                    except Exception:
                        pass
                else:
                    time.sleep(0.05)

            done_event = synthesis_result[0]
            if getattr(self, "is_debug", False):
                sys.stderr.write(
                    f"[TTS _say_sync] Done, done_event={done_event is not None}\n"
                )
                sys.stderr.flush()
            # Wait for playback to complete, but check _tts_stop_event
            # periodically so Ctrl+C can interrupt. In Python 3.14,
            # Event.wait() does NOT deliver SIGINT, so we use
            # time.sleep with periodic checks instead.
            if done_event is not None:
                while not done_event.is_set():
                    if self._tts_stop_event.is_set():
                        try:
                            if (
                                hasattr(self, "kernel_interface")
                                and self.kernel_interface
                                and hasattr(self.kernel_interface, "say_interface")
                                and hasattr(
                                    self.kernel_interface.say_interface, "engine"
                                )
                                and hasattr(
                                    self.kernel_interface.say_interface.engine,
                                    "playback_engine",
                                )
                            ):
                                self.kernel_interface.say_interface.engine.playback_engine.stop()
                                # Restart playback engine so next response can play audio
                                self.kernel_interface.say_interface.engine.playback_engine.restart()
                        except Exception:
                            pass
                        return
                    if _sigint_pipe_r >= 0:
                        try:
                            r, _, _ = select.select([_sigint_pipe_r], [], [], 0.01)
                            if r:
                                try:
                                    os.read(_sigint_pipe_r, 1)
                                except OSError:
                                    pass
                                try:
                                    if (
                                        hasattr(self, "kernel_interface")
                                        and self.kernel_interface
                                        and hasattr(
                                            self.kernel_interface, "say_interface"
                                        )
                                        and hasattr(
                                            self.kernel_interface.say_interface,
                                            "engine",
                                        )
                                        and hasattr(
                                            self.kernel_interface.say_interface.engine,
                                            "playback_engine",
                                        )
                                    ):
                                        self.kernel_interface.say_interface.engine.playback_engine.stop()
                                        self.kernel_interface.say_interface.engine.playback_engine.restart()
                                except Exception:
                                    pass
                                return
                        except Exception:
                            pass
                    else:
                        time.sleep(0.05)

                        if self._tts_stop_event.is_set():
                            try:
                                if (
                                    hasattr(self, "kernel_interface")
                                    and self.kernel_interface
                                    and hasattr(self.kernel_interface, "say_interface")
                                    and hasattr(
                                        self.kernel_interface.say_interface, "engine"
                                    )
                                    and hasattr(
                                        self.kernel_interface.say_interface.engine,
                                        "playback_engine",
                                    )
                                ):
                                    self.kernel_interface.say_interface.engine.playback_engine.stop()
                                    self.kernel_interface.say_interface.engine.playback_engine.restart()
                            except Exception:
                                pass
                    return

    # FIXED: shell.say() now delegates to the Say project builtin (say.TTS.as_client._say)
    # via self.kernel_interface.say_interface, so shell.say(), the say builtin and the
    # standalone say CLI all share one code path. Surfaces a fallback when is_tts=False.
    def say(self, text, live=None):
        """Speak text with optional Live display for karaoke (D).
        When TTS is unavailable (``is_tts`` False), surface a thought-style
        warning with an install hint instead of silently no-oping.
        """
        if not self.kernel_interface.is_tts:
            self.log_say_missing(text, inject_directive=False)
            return
        # Clear any prior stop request so the new speech plays fresh; the
        # shell's queue-based TTS worker keys off this event.
        self._tts_stop_event.clear()
        if live is not None:
            self._start_streaming_tts_with_live(live, text)
        else:
            self.kernel_interface.say_interface.say(text)

    # -- Non-blocking warmup intro (prompt-line spinner) -------------------
    # The warm-up renders a status spinner ON THE PROMPT LINE (never a bottom
    # toolbar/footer). It is buffer-aware: while the input buffer is empty the
    # prompt shows "{prompt}!  <spinner> <status>"; the moment the user types,
    # the spinner stops and the plain prompt + their input is shown so they can
    # keep typing while the warmup keeps running in the background. An idle
    # empty prompt auto-hides after ASSISTANT_INTRO_IDLE_HIDE seconds and
    # re-appears on any keypress or Ctrl+P (reveal_prompt).

    _WARMUP_SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

    def prompt_tokens(self):
        """Prompt tokens with a buffer-aware warmup spinner on the prompt line.

        Falls through to the standard xonsh prompt when no warmup is active.
        During a warmup: empty buffer -> spinner + status; non-empty buffer ->
        plain prompt (the user's input stays visible); idle-hidden -> bare
        cursor so the empty prompt disappears seamlessly.
        """
        if not getattr(self, "_warmup_active", False):
            return super().prompt_tokens()
        base = getattr(self, "_warmup_base_tokens", None)
        if base is None:
            base = list(super().prompt_tokens())
            while base and not base[-1][1].strip():
                base.pop()
            if base:
                style, text = base[-1]
                base[-1] = (style, text.rstrip())
            self._warmup_base_tokens = base
        if self._warmup_buffer_empty():
            if getattr(self, "_warmup_hidden", False):
                return []  # idle-hidden: bare cursor, seamless
            ch = self._WARMUP_SPINNER[self._warmup_frame % len(self._WARMUP_SPINNER)]
            return base + [("class:assistant-warmup", " %s %s" % (ch, self._warmup_status_msg()))]
        return base

    def _warmup_buffer_empty(self):
        """True when the PTK input buffer holds no user text."""
        try:
            buf = getattr(self.prompter, "default_buffer", None)
            if buf is not None:
                return not (buf.text or "").strip()
        except Exception:
            pass
        return True

    def _warmup_status_msg(self):
        """Rotating readiness status shown beside the warmup spinner."""
        try:
            from assistant.natural_language.readiness import intro_readiness as msgs
            msgs = [m for m in (msgs or []) if m]
        except Exception:
            msgs = []
        if not msgs:
            return "Warming up..."
        return msgs[self._warmup_msg_idx % len(msgs)]

    def _warmup_anim_loop(self):
        """Drive the spinner animation + idle auto-hide while a warmup runs."""
        try:
            idle_hide = float(os.environ.get("ASSISTANT_INTRO_IDLE_HIDE", "10") or 10)
        except (TypeError, ValueError):
            idle_hide = 10.0
        while not self._warmup_stop.is_set():
            try:
                now = time.time()
                if self._warmup_buffer_empty():
                    if not self._warmup_hidden and (now - self._warmup_last_active) > idle_hide:
                        self._warmup_hidden = True
                else:
                    self._warmup_hidden = False
                    self._warmup_last_active = now
                self._warmup_frame += 1
                if self._warmup_frame % 20 == 0:
                    self._warmup_msg_idx += 1
                app = getattr(self.prompter, "app", None)
                loop = getattr(app, "loop", None) if app is not None else None
                if loop is not None:
                    loop.call_soon_threadsafe(app.invalidate)
            except Exception:
                pass
            time.sleep(0.1)

    def start_warmup_bg(self):
        """Start the non-blocking warmup intro (prompt-line spinner, buffer-aware).

        Spawns a SIGINT watcher thread that sets ``_warmup_abort`` on Ctrl+C and a
        worker thread running :meth:`generate_intro`. The prompt is shown
        immediately; the intro streams in the background.
        """
        t = getattr(self, "_warmup_thread", None)
        if t is not None and t.is_alive():
            return
        self._warmup_active = True
        self._warmup_abort = threading.Event()
        self._warmup_done = threading.Event()
        self._warmup_hidden = False
        self._warmup_frame = 0
        self._warmup_msg_idx = 0
        self._warmup_last_active = time.time()
        self._warmup_base_tokens = None
        self._warmup_stop.clear()
        backup = {
            "UPDATE_PROMPT_ON_KEYPRESS": XSH.env.get("UPDATE_PROMPT_ON_KEYPRESS"),
            "PROMPT_REFRESH_INTERVAL": XSH.env.get("PROMPT_REFRESH_INTERVAL"),
            "prompt_end": XSH.env.get("PROMPT_FIELDS", {}).get("prompt_end"),
        }
        self._warmup_prompt_backup = backup
        XSH.env["UPDATE_PROMPT_ON_KEYPRESS"] = True
        XSH.env["PROMPT_REFRESH_INTERVAL"] = 0.1
        try:
            XSH.env.setdefault("PROMPT_FIELDS", {})["prompt_end"] = "!"
        except Exception:
            pass
        anim = threading.Thread(target=self._warmup_anim_loop, name="assistant-warmup-anim", daemon=True)
        self._warmup_anim_thread = anim
        anim.start()
        watcher = threading.Thread(target=self._warmup_sigint_watcher, name="assistant-warmup-sigint", daemon=True)
        self._warmup_watcher = watcher
        watcher.start()
        self._warmup_thread = threading.Thread(
            target=self._warmup_worker,
            name="assistant-warmup",
            daemon=True,
        )
        self._warmup_thread.start()

    def _warmup_sigint_watcher(self):
        """Poll the SIGINT pipe and set ``_warmup_abort`` on Ctrl+C.

        Runs only during the generation phase (stopped by ``_warmup_done`` before
        TTS) so it never races TTS's own Ctrl+C handling on the shared pipe.
        """
        while not self._warmup_done.is_set():
            if _sigint_pipe_r >= 0:
                try:
                    r, _, _ = select.select([_sigint_pipe_r], [], [], 0.05)
                except (OSError, ValueError):
                    break
                if r:
                    try:
                        os.read(_sigint_pipe_r, 1)
                    except OSError:
                        pass
                    self._warmup_abort.set()
            else:
                time.sleep(0.05)

    def reveal_prompt(self):
        """Ctrl+P: re-show the prompt (unhide) while the warmup keeps running."""
        self._warmup_hidden = False
        self._warmup_last_active = time.time()

    def _warmup_worker(self):
        """Run :meth:`generate_intro` and clean up warmup state when it finishes.

        Restores the prompt environment, stops the animation loop, and clears the
        stop events so a subsequent warmup starts fresh.
        """
        try:
            self.generate_intro(self._warmup_abort)
        except Exception:
            pass
        finally:
            self._warmup_active = False
            self._warmup_stop.set()
            anim = getattr(self, "_warmup_anim_thread", None)
            if anim is not None and anim.is_alive():
                anim.join(timeout=2.0)
            backup = getattr(self, "_warmup_prompt_backup", {}) or {}
            try:
                XSH.env["UPDATE_PROMPT_ON_KEYPRESS"] = backup.get("UPDATE_PROMPT_ON_KEYPRESS", False)
                XSH.env["PROMPT_REFRESH_INTERVAL"] = backup.get("PROMPT_REFRESH_INTERVAL", 0.0)
                pe = backup.get("prompt_end")
                if pe is not None:
                    XSH.env.setdefault("PROMPT_FIELDS", {})["prompt_end"] = pe
            except Exception:
                pass

    def generate_intro(self, abort_event=None):
        """Generate and display the assistant intro the same way as at startup.

        Shows the "warming up" spinner, streams the intro with a transient Live
        panel, then speaks it (TTS karaoke) and logs it. Used both at startup
        and when the user starts a new session interactively (``assistant``).

        ``abort_event`` (optional): a ``threading.Event`` that, once set (e.g. by
        the SIGINT watcher on Ctrl+C), stops generation early; the partial intro
        is then NOT spoken and ``None`` is returned.

        Returns the intro text on success, or ``None`` if aborted or failed.
        """
        from rich.console import Console
        from rich.live import Live
        from rich.markdown import Markdown
        from rich.text import Text

        from assistant.natural_language.interface import get_random_thinking_sentence

        ki = self.kernel_interface
        intro_chunks = []
        intro_live = [None]
        first_token = [True]

        events.on_timingprobe.fire(name="pre_intro")
        try:
            ki.spinner.text = "Model is warming up... (Press [CTRL] + [C] to skip)"
            ki.spinner.start()

            def _on_event(event):
                etype = event.get("type", "")
                if etype == "status":
                    _stext = f"{event['text']} (Press [CTRL] + [C] to skip warmup)"
                    if _stext != ki.spinner.text:
                        ki.spinner.text = _stext
                elif etype == "response_stream" and first_token[0]:
                    first_token[0] = False
                    if intro_live[0] is not None:
                        intro_live[0].stop()
                    ki.spinner.stop()

            def _on_event_full(event):
                etype = event.get("type", "")
                _on_event(event)
                if etype == "response_stream":
                    chunk = event.get("text", "")
                    if chunk:
                        intro_chunks.append(chunk)
                # Build the visible display from the intro text. The intro is a
                # warmup (layer 1): zero tools and no reflection, so the model's
                # reasoning is never shown (TTS already speaks only the visible text).
                display_text = "".join(intro_chunks)
                if intro_live[0] is None:
                    _console = getattr(self, "console", None) or Console()
                    intro_live[0] = Live(
                        Markdown(display_text),
                        console=_console,
                        refresh_per_second=4,
                        transient=True,
                    )
                    intro_live[0].start()
                else:
                    intro_live[0].update(Markdown(display_text))

            ki.get_intro(on_event=_on_event_full, abort_event=abort_event)
        except KeyboardInterrupt:
            if self.is_debug:
                sys.stderr.write("[DEBUG] Intro aborted by Ctrl+C\n")
                sys.stderr.flush()
            if intro_live[0] is not None:
                intro_live[0].update(Text(""))
                _join_live(intro_live[0])
                intro_live[0] = None
            self.console.print("\x1b[2J\x1b[H", end="")
            try:
                ki.agent_client.abort()
            except Exception:
                pass
            return None
        except Exception as e:
            if intro_live[0] is not None:
                _join_live(intro_live[0])
                intro_live[0] = None
            self.log_lm_error(e, intro=True)
            return None
        finally:
            ki.spinner.text = get_random_thinking_sentence()
            ki.spinner.stop()

        # Generation phase complete: stop the SIGINT watcher (if any) so it does
        # not race TTS's own Ctrl+C handling on the shared SIGINT pipe.
        _warmup_done = getattr(self, "_warmup_done", None)
        if _warmup_done is not None:
            _warmup_done.set()

        # Aborted via the watcher (bg-thread path): do NOT speak the partial intro.
        if abort_event is not None and abort_event.is_set():
            if intro_live[0] is not None:
                _join_live(intro_live[0])
                intro_live[0] = None
            return None
        events.on_timingprobe.fire(name="post_intro")

        if not intro_chunks:
            return None
        intro_text = "".join(intro_chunks)
        if self.is_debug:
            sys.stderr.write(
                f"[DEBUG] Intro text len={len(intro_text)}, chunks={len(intro_chunks)}\n"
            )
            sys.stderr.flush()
        if self.is_debug:
            sys.stderr.write("[DEBUG] Calling say() for intro\n")
            sys.stderr.flush()
        try:
            self.say(intro_text, live=intro_live[0])
        except (KeyboardInterrupt, SystemExit):
            # TTS interruption — preserve the streamed intro text.
            if intro_live[0] is not None:
                _join_live(intro_live[0])
                intro_live[0] = None
        except Exception as e:
            if intro_live[0] is not None:
                _join_live(intro_live[0])
                intro_live[0] = None
            self.log_lm_error(e, intro=True)
            return None
        if intro_live[0] is not None:
            _join_live(intro_live[0])
            intro_live[0] = None
        if intro_text.strip():
            self.log_response(Markdown(intro_text.strip()))
            return intro_text.strip()
        return None

    def stop_speaking(self):
        """Stop TTS playback immediately."""
        self._tts_stop_event.set()

        # TTS playback stops immediately when _tts_stop_event is set.
        # The TTS worker thread is daemon — no need to join; it exits on
        # its own when the queue is empty.
        # Reset playback engine in a background thread so it doesn't block.
        def _reset_playback_bg():
            try:
                if (
                    hasattr(self, "kernel_interface")
                    and self.kernel_interface
                    and hasattr(self.kernel_interface, "say_interface")
                    and hasattr(self.kernel_interface.say_interface, "engine")
                    and hasattr(
                        self.kernel_interface.say_interface.engine, "playback_engine"
                    )
                ):
                    self.kernel_interface.say_interface.engine.playback_engine.stop()
                    self.kernel_interface.say_interface.engine.playback_engine.restart()
            except Exception:
                pass

        threading.Thread(target=_reset_playback_bg, daemon=True).start()
        # Drain queue and reset state so next response can start TTS fresh
        while not self._tts_queue.empty():
            try:
                self._tts_queue.get_nowait()
                self._tts_queue.task_done()
            except Exception:
                break
        self._tts_stop_event.clear()
        self._tts_worker_started = False
        self.is_speaking = False
        self.console.print()

    def _fix_cwd(self):
        self.precwd = os.getcwd()
