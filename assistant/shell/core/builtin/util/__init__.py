"""Assistant: System: Shell: Built-in: Utils
Intelligible deterministic intents built-in the shell to interact with the system with Assistant."""

import os
import re
import sys

import click

from xonsh.built_ins import XSH

# from xonsh.tools import unthreadable

from assistant.traces.cmd import TRACES_HELP, traces_fn
from assistant.shell.extra.command.util import (
    PRINTENV_HELP,
    PWD_HELP,
    CLEAR_HELP,
    SHUSH_HELP,
    capture_speech_input,
    synthesize_speech,
    stop_speaking,
    print_environment,
    print_working_directory,
    clear_screen,
)


def _(s):
    """No-op i18n placeholder — swap for gettext when catalogs exist."""
    return s


def _click_builtin(cmd):
    """Wrap a click.Command into the builtin ``fn(args, stdin=None) -> int`` contract."""

    def wrapper(args, stdin=None):
        try:
            return cmd.main(args=args or [], prog_name=cmd.name, standalone_mode=False)
        except click.ClickException as e:
            e.show()
            return e.exit_code
        except click.Abort:
            return 1
        except SystemExit as e:
            return e.code if e.code is not None else 0

    return wrapper


# POSIX-style env var references: ${NAME} (braced) or $NAME (bare). A name
# starts with a letter or underscore, so dynamic keys like $? and $! are
# never matched and pass through unchanged.
_ENVVAR_RE = re.compile(
    r"\$\{(?P<braced>[A-Za-z_][A-Za-z0-9_]*)\}|\$(?P<bare>[A-Za-z_][A-Za-z0-9_]*)"
)


def expand_envvars(text):
    """Expand ``$VAR`` and ``${VAR}`` in *text* using xonsh's environment.

    Unknown variables are left unchanged. xonsh's ``xonsh.tools.expandvars``
    only matches the bare ``$VAR`` form — its ``${VAR}`` branch is broken
    (see https://github.com/xonsh/xonsh/discussions/6661) — so the assistant
    expands with its own POSIX regex.
    """
    if "$" not in text:
        return text
    env = XSH.env
    if env is None:
        return text

    def _sub(match):
        name = match.group("braced") or match.group("bare")
        if name not in env:
            return match.group(0)
        detyper = env.get_detyper(name)
        val = env[name]
        value = detyper(val) if detyper is not None else val
        return str(value) if value is not None else str(val)

    return _ENVVAR_RE.sub(_sub, text)


# Builtin command results are context-rendered by the shell (Rich markdown inside an
# interactive terminal session, plain stdout text when captured by a pipe/tool/CLI).
def _log_output(shell, content):
    """Emit builtin command output for the current context.

    Inside an interactive Assistant session on a real terminal the shell renders
    the markdown with Rich (``log_command_output``); from the agent's tool capture
    or an external shell/pipe (assistant.main CLI) it falls back to plain stdout
    text so redirect_stdout can catch it and the output stays machine-consumable.
    """
    print_fn = getattr(shell, "log_command_output", None)
    if print_fn is not None:
        print_fn(content)
    else:
        print(content)


def INTERPRET_HELP(cmd_name="interpret"):
    return f"""Usage: {cmd_name} [OPTIONS]... [EXPRESSION]...

Evaluate EXPRESSION as a xonsh expression and print the resulting object
with type-aware, colorized output. If EXPRESSION is not a valid xonsh
expression (or would run a subprocess command), print it as a literal
string instead.

Options:
  -n             do not include the trailing newline
  -e             enable interpretation of backslash escapes (default)
  -E             disable interpretation of backslash escapes
  -U  --empty-unset  treat undefined variables as empty strings (bash-like)
  -h  --help     display this message and exit

This is the Assistant builtin {cmd_name} (echo/interpret).
Backslash escapes are interpreted by default (zsh echo semantics);
-E prints them literally."""


def _strip_single_quoted(raw):
    """Return the inner text if ``raw`` is exactly one quoted string literal.

    Accepts a single ``"..."`` or ``'...'`` literal (double quotes preferred
    for GNU-echo style). Handles escaped quotes (``\\\"`` / ``\\\\'``) inside
    the literal. Returns None when ``raw`` is not a single quoted literal.

    Used by ``interpret`` to treat quoted strings as literal text, bypassing
    xonsh's parser — which pre-expands ``\\n``/``\\t`` inside quotes regardless
    of -e/-E, making it impossible to print them literally otherwise.
    """
    if len(raw) < 2:
        return None
    q = raw[0]
    if q not in ('"', "'") or raw[-1] != q:
        return None
    out = []
    i = 1
    while i < len(raw) - 1:
        ch = raw[i]
        if ch == "\\" and i + 1 < len(raw) - 1 and raw[i + 1] == q:
            out.append("\\" + q)  # keep the escaped quote verbatim
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _interpret_escapes(s):
    """Interpret GNU-echo backslash escapes in ``s`` (non-ASCII preserved).

    Handles \\a \\b \\c \\e \\f \\n \\r \\t \\v \\\\ \\0ooo \\xHH. Unknown
    escapes are kept verbatim; ``\\c`` suppresses all output after it. This is
    a hand-written replacement for the buggy ``s.encode().decode("unicode_escape")``
    which mis-decoded non-ASCII text (mojibake) and lacked \\c.
    """
    out = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch != "\\" or i + 1 >= n:
            out.append(ch)
            i += 1
            continue
        nxt = s[i + 1]
        mapping = {
            "a": "\a",
            "b": "\b",
            "e": "\x1b",
            "f": "\f",
            "n": "\n",
            "r": "\r",
            "t": "\t",
            "v": "\v",
            "\\": "\\",
        }
        if nxt in mapping:
            out.append(mapping[nxt])
            i += 2
        elif nxt == "c":
            break  # \c: suppress the remainder of the line
        elif nxt == "0":
            # \0ooo — up to three octal digits
            j = i + 2
            digits = []
            while j < n and len(digits) < 3 and s[j] in "01234567":
                digits.append(s[j])
                j += 1
            if digits:
                out.append(chr(int("".join(digits), 8)))
                i = j
            else:
                out.append("\\0")
                i += 2
        elif nxt == "x":
            # \xHH — one or two hex digits
            j = i + 2
            digits = []
            while j < n and len(digits) < 2 and s[j] in "0123456789abcdefABCDEF":
                digits.append(s[j])
                j += 1
            if digits:
                out.append(chr(int("".join(digits), 16)))
                i = j
            else:
                out.append("\\x")
                i += 2
        else:
            out.append(nxt)  # unknown escape: keep the escaped char verbatim
            i += 2
    return "".join(out)


# TODO(builtin-intent): route built-in intents (e.g. "list files", "list current working directory") directly to a specific agent/model instead of treating them as open-ended NL; add to the completer and update config routing (builtin-intent.md issue).
def interpret(args, stdin=None, cmd_name="interpret"):
    """Output how the shell understood the input to stdout.

    Evaluates the argument as a xonsh expression and displays the
    resulting object with type-aware, colorized output.

    Options:
      -n             do not include the trailing newline
      -e             enable interpretation of backslash escapes (default)
      -E             disable interpretation of backslash escapes
      -U, --empty-unset  treat undefined variables as empty strings (bash-like)
      -h, --help     display this help and exit
    """
    if not isinstance(cmd_name, str):
        # xonsh alias dispatch calls (args, stdin, cmd_name) positionally, so
        # cmd_name can receive the stdin stream. Recover a usable name.
        cmd_name = "interpret"
    # Normalize to tokens (dispatch passes either a list or a raw string)
    if args is None:
        args = []
    tokens = [str(a) for a in args] if isinstance(args, (list, tuple)) else args.split()

    no_newline = "-n" in tokens
    empty_unset = "-U" in tokens or "--empty-unset" in tokens
    # Backslash escapes are interpreted by default (zsh echo semantics); -e
    # re-affirms it, -E disables it. When both are given the last one wins.
    interpret_escapes = True
    for tok in tokens:
        if tok == "-e":
            interpret_escapes = True
        elif tok == "-E":
            interpret_escapes = False
    tokens = [
        a
        for a in tokens
        if a not in ("-n", "-e", "-E", "-U", "--empty-unset", "-h", "--help")
    ]
    raw = " ".join(tokens)

    raw = raw.strip()
    if raw in ("-h", "--help") or (
        not raw and ("-h" in str(args) or "--help" in str(args))
    ):
        print(INTERPRET_HELP(cmd_name))
        return 0

    if not raw:
        # Just flags, no content
        print("", end="" if no_newline else "\n")
        return 0

    # A single fully-quoted string literal ("..." or '...') is literal text:
    # strip the quotes, expand env vars, and apply -e/-E escapes manually.
    # This bypasses xonsh's parser, which pre-expands \n \t inside quoted
    # strings regardless of -e/-E — making -E/default unable to print them
    # literally, and corrupting non-ASCII text via unicode_escape.
    inner = _strip_single_quoted(raw)
    if inner is not None:
        output = expand_envvars(inner)
        if interpret_escapes:
            output = _interpret_escapes(output)
        print(output, end="" if no_newline else "\n")
        return 0

    import ast

    # Detect a single bare identifier via pure-Python ast.parse. xonsh-specific
    # syntax (e.g. $HOME inside a larger expression) is not valid Python, so
    # ast.parse rejects it — that's fine, we fall through to xonsh's own
    # compiler below, which understands $VAR.
    try:
        ptree = ast.parse(raw, mode="eval")
    except SyntaxError:
        ptree = None

    # A single bare identifier (e.g. "hello") is either a variable reference
    # or a literal word. Resolve it directly from the context instead of via
    # xonsh's eval: xonsh treats a bare name that is NOT a context variable as
    # a subprocess command, so ``echo hello`` would run ``hello`` and raise
    # "command not found" (which the shell then routes to the LLM). Print the
    # variable's value if it exists, otherwise the literal word.
    if ptree is not None and isinstance(ptree.body, ast.Name):
        from collections.abc import MutableMapping

        # XSH.ctx is xonsh.environ.Env, a MutableMapping but NOT a dict; only
        # resolve it via the mapping interface so bare identifiers (e.g.
        # ``user_config``) resolve to context variables instead of printing
        # literally.
        _ctx = XSH.ctx if isinstance(XSH.ctx, MutableMapping) else {}
        if ptree.body.id in _ctx:
            value = _convert_paths(_ctx[ptree.body.id])
            _display_value(
                value, end="" if no_newline else "\n", escape=interpret_escapes
            )
        else:
            output = expand_envvars(raw)
            if interpret_escapes:
                output = _interpret_escapes(output)
            print(output, end="" if no_newline else "\n")
        return 0

    # Parse with xonsh (understands $VAR and other xonsh-specific syntax that
    # pure-Python ast.parse rejects). If parsing fails, or the input is a
    # subprocess command (which xonsh would execute — a side effect echo must
    # avoid), print the raw string (env-expanded) instead.
    ctx = dict(XSH.ctx) if not isinstance(XSH.ctx, dict) else XSH.ctx
    try:
        xtree = XSH.execer.parse(raw, ctx)
    except Exception:
        xtree = None
    if xtree is None or _contains_subproc(xtree):
        if empty_unset:
            print("", end="" if no_newline else "\n")
        else:
            output = expand_envvars(raw)
            if interpret_escapes:
                output = _interpret_escapes(output)
            print(output, end="" if no_newline else "\n")
        return 0

    # Valid xonsh expression (no subprocess commands) — compile and eval.
    try:
        code = XSH.execer.compile(raw, mode="eval", glbs=ctx, locs=ctx)
        value = eval(code, ctx)
        # A subprocess pipeline (e.g. "hello world") is not a Python
        # expression — fall back to printing the raw string.
        try:
            from xonsh.procs.pipelines import CommandPipeline

            if isinstance(value, CommandPipeline):
                output = expand_envvars(raw)
                if interpret_escapes:
                    output = _interpret_escapes(output)
                print(output, end="" if no_newline else "\n")
                return 0
        except ImportError:
            pass
        value = _convert_paths(value)
        _display_value(value, end="" if no_newline else "\n", escape=interpret_escapes)
        return 0
    except (NameError, KeyError):
        if empty_unset:
            print("", end="" if no_newline else "\n")
        else:
            output = expand_envvars(raw)
            if interpret_escapes:
                output = _interpret_escapes(output)
            print(output, end="" if no_newline else "\n")
        return 0
    except Exception:
        output = expand_envvars(raw)
        if interpret_escapes:
            output = _interpret_escapes(output)
        print(output, end="" if no_newline else "\n")
        return 0


def _contains_subproc(node):
    """Return True if the AST runs a subprocess command echo must not execute.

    xonsh represents subprocess commands as ``Call`` nodes whose ``func``
    references ``__xonsh__.subproc_*``. Explicit captures — ``$(cmd)``
    (``subproc_captured_stdout``), ``!(cmd)`` (``subproc_captured_object``),
    ``@$(cmd)`` (``subproc_captured_inject``) — are safe to evaluate: they
    return the captured value, which is what ``interpret $(cmd).method()``
    wants. Bare commands (``touch x``), ``$[cmd]`` and ``![cmd]`` have no
    explicit capture attribute and would run a command with terminal output —
    echo must not cause that side effect.
    """
    import ast

    subproc_attrs = {
        child.attr
        for child in ast.walk(node)
        if isinstance(child, ast.Attribute)
        and isinstance(child.value, ast.Name)
        and child.value.id == "__xonsh__"
        and child.attr.startswith("subproc")
    }
    if not subproc_attrs:
        return False
    safe_captures = {
        "subproc_captured_stdout",  # $(cmd)
        "subproc_captured_object",  # !(cmd)
        "subproc_captured_inject",  # @$(cmd)
    }
    if subproc_attrs & safe_captures:
        return False
    return True


def _clean_repr(value):
    """Create a clean representation of a value, stripping quotes from list elements.

    For lists/tuples of strings, returns [elem1, elem2] (no quotes).
    For other values, falls back to str(value).
    """
    if isinstance(value, (list, tuple)):
        parts = [
            _clean_repr(x) if isinstance(x, (list, tuple)) else str(x) for x in value
        ]
        inner = ", ".join(parts)
        if isinstance(value, tuple):
            return f"({inner})" if len(value) != 1 else f"({inner},)"
        return f"[{inner}]"
    return str(value)


def _display_value(value, end="\n", escape=False):
    """Display a value with type-aware, colorized output.

    Scalars (str, int, float, bool, None) print cleanly without quotes;
    containers are rendered with clean repr (no quotes on elements). Both are
    colorized through the xonsh lexer when a shell is available, matching how
    xonsh colors typed values (e.g. ``echo 40+2`` shows ``42`` as a number).
    """
    if isinstance(value, (str, int, float, bool)) or value is None:
        text = str(value)
    else:
        text = _clean_repr(value)
    if escape:
        text = _interpret_escapes(text)
    _print_colorized(text, end=end)


def _print_colorized(text, end="\n"):
    """Print text with pygments colorization, falling back to plain text."""
    try:
        from xonsh.built_ins import XSH
        from xonsh.lib.lazyimps import pyghooks, pygments
        from xonsh.platform import HAS_PYGMENTS

        if not HAS_PYGMENTS or XSH.shell is None or not sys.stdout.isatty():
            # No shell/pygments, or stdout redirected (e.g. tool capture):
            # write plain text to sys.stdout so redirect_stdout can catch it.
            # XSH.shell.print_color writes to fd 1 directly, bypassing
            # redirect_stdout and leaking output outside the tool box.
            raise ImportError("no shell or pygments or redirected stdout")
        tokens = list(pygments.lex(text, lexer=pyghooks.XonshLexer()))
        # Drop trailing whitespace tokens (the formatter renders them as a literal \n)
        while tokens and tokens[-1][1].strip() == "":
            tokens.pop()
        XSH.shell.print_color(tokens)
        if end == "":
            sys.stdout.flush()
    except Exception:
        print(text, end=end)


def _convert_paths(obj):
    """Recursively convert pathlib.Path instances to str."""
    import pathlib

    if isinstance(obj, pathlib.Path):
        return str(obj)
    if isinstance(obj, (list, tuple)):
        converted = [_convert_paths(x) for x in obj]
        return type(obj)(converted) if isinstance(obj, tuple) else converted
    if isinstance(obj, dict):
        return {k: _convert_paths(v) for k, v in obj.items()}
    return obj



def _run_script(script_path, extra_args=None, shell=None):
    """Run a script file in the current session (builtin-intent execution).

    Mirrors the CLI's ``assistant <file>`` (XonshMode.script_from_file) block:
    sets ``sys.argv``/``$ARGS``/``XONSH_SOURCE``/``__file__``/``__name__``, puts
    the script's directory on ``sys.path``, and executes it via the execer so
    builtin intents (``say``, ``$ENV``) resolve. Returns the script's exit code;
    the interactive shell then returns to the prompt.
    """
    from xonsh import main as xmain

    from assistant.codecache import run_script_with_cache

    path = os.path.abspath(os.path.expanduser(script_path))
    if not os.path.exists(path):
        print(f"assist: no such file: {script_path}")
        return 1

    try:
        env = XSH.env
        old_argv = sys.argv
        old_sys_path = sys.path.copy()
        sys.argv = [path] + list(extra_args or [])
        env.update(xmain.make_args_env())
        env["XONSH_SOURCE"] = path
        shell.ctx.update({"__file__": path, "__name__": "__main__"})
        script_dir = os.path.dirname(path)
        sys.path.insert(0, script_dir)
        try:
            run_script_with_cache(
                path, shell.execer, glb=shell.ctx, loc=None, mode="exec"
            )
        finally:
            sys.path[:] = old_sys_path
            sys.argv = old_argv
            if shell.ctx.get("__file__") == path:
                shell.ctx.pop("__file__", None)
            if shell.ctx.get("__name__") == "__main__":
                shell.ctx.pop("__name__", None)
    except Exception as e:
        if shell is not None:
            shell.log_error(e)
        return 1
    return 0

def assist(args, stdin=None):
    """Start a new assistant session (no args) or run a direct command.

    With no arguments the behaviour depends on the context:

    - agent xonsh-tool call (``ASSISTANT_TOOL_CALL`` set by ``execute_xonsh``):
      start a proper new session (reset the conversation context) WITHOUT the
      self-intro, and print a one-line confirmation that becomes the tool
      result.
    - interactive: start a brand-new session (reset the conversation context)
      and show the intro exactly like at startup (spinner + streamed panel +
      TTS karaoke).
    - non-interactive (``assistant assistant``): print the intro text in a
      single chunk on stdout, with no streaming display, spinner, or TTS.

    Subcommands: ``-n``/``--no-intro`` starts a new session WITHOUT the
    self-intro (quick reset, like the CLI's ``assistant -n``); ``context`` forwards to
    the ``context`` builtin (compact the conversation context — interactive sessions
    only); ``-v``/``-V``/``--version`` show the version; ``-h`` shows this help. Any
    other argument is sent to the assistant as a query.
    """

    shell = XSH.shell.shell

    if args is None:
        args = []

    if args and args[0] in ("-h", "--help", "help"):
        output = """# Help for the `assistant` command
```text
Usage: assistant [SUBCOMMAND]
  (no args)       New session; from the agent's xonsh tool it confirms without the intro
  -n, --no-intro  New session without the self-intro (quick reset)
  context         Manually compact the conversation context (interactive sessions only)
  -h, --help      Show this help
  -v, -V, --version  Show version
```
"""
        _log_output(shell, output)
        return 0

    if args and args[0] in ("-v", "-V", "--version", "version"):
        from assistant import __version__

        # Here (in an interactive session),
        # we should try to feed the string version
        # of Assistant to the LM has a system output
        # like when an error happens and we feed it to the LM
        # with the user input for context.
        # TODO: Implement LM response to version
        _log_output(shell, f"Version {__version__}")
        return 0

    if args and args[0] in ("-n", "--no-intro"):
        # Quick new session without the self-intro (like the CLI's -n flag):
        # reset the conversation context, no spinner/streamed panel/TTS.
        try:
            shell.kernel_interface.agent_client.clear_context()
        except Exception:
            pass
        print("New session started.")
        return 0

    if args and args[0] == "context":
        # ``assistant context ...``: same builtin as the standalone ``context`` command.
        # Outside an interactive session it explains why and returns 1.
        return context_fn(args[1:])

    if args:
        # A script path: run it in-session (so builtin intents like `say` and
        # `$USERNAME` resolve) without invoking the LLM, then return to the
        # prompt. Mirrors the CLI's ``assistant <file>`` script_from_file block.
        script_path = os.path.expanduser(args[0])
        if os.path.isfile(script_path):
            return _run_script(script_path, args[1:], shell)

        # A real query: run it through the xonsh stack (builtin → python →
        # xonsh), then route to the LM only on failure. This mirrors the
        # interactive shell's own `default()` path so `assistant <cmd>`
        # behaves identically to typing the command directly — builtin
        # intents, scripts, and Python run for real, and anything xonsh
        # can't handle falls through to the LM.
        try:
            shell.default(" ".join(args))
        except Exception as e:
            shell.kernel_interface.spinner.stop()
            shell.log_error(e)
        return 0

    # No args: new session (interactive) or quick intro (non-interactive).
    if XSH.env.get("ASSISTANT_TOOL_CALL"):
        # Invoked by the agent through the xonsh tool (execute_xonsh sets
        # ASSISTANT_TOOL_CALL): start a proper new session — clear the
        # conversation context — WITHOUT the self-intro (spinner, streamed
        # panel, TTS). The printed confirmation is captured as the tool
        # result; the user's next message starts in the fresh session.
        try:
            shell.kernel_interface.agent_client.clear_context()
        except Exception:
            pass
        print("New session started.")
        return 0

    if XSH.env.get("XONSH_INTERACTIVE", False):
        try:
            shell.kernel_interface.agent_client.clear_context()
        except Exception:
            pass
        # Non-blocking: the prompt is already showing (the user typed
        # `assistant`); generate + speak the intro concurrently in a
        # background thread.
        shell.start_warmup_bg()
    else:
        chunks = []

        def _collect(event):
            if event.get("type") == "response_stream":
                c = event.get("text", "")
                if c:
                    chunks.append(c)

        try:
            shell.kernel_interface.get_intro(on_event=_collect)
        except Exception as e:
            shell.log_error(e)
            from assistant.natural_language.apology import get_random_intro_apology

            print(get_random_intro_apology())
            return 0
        intro_text = "".join(chunks).strip()
        if intro_text:
            print(intro_text)
    return 0


def interact_memory(args, stdin=None):
    """Interact with assistant memory.
    Ask `memory -h` to display the help menu."""
    from assistant.memory import memory

    shell = XSH.shell.shell

    if args is None:
        args = []

    # Optional --scope global|project token (defaults to global). Accepted as
    # the first token(s), in either "--scope project" or "--scope=project" form
    # (plus the friendly "scope project" alias), before the subcommand.
    scope = "global"
    if args:
        first = args[0]
        if first == "--scope":
            if len(args) >= 2 and args[1] in ("global", "project"):
                scope = args[1]
                args = args[2:]
            else:
                _log_output(
                    shell, "Usage: memory --scope <global|project> [subcommand]"
                )
                return 1
        elif first.startswith("--scope="):
            val = first.split("=", 1)[1]
            if val in ("global", "project"):
                scope = val
                args = args[1:]
            else:
                _log_output(
                    shell, "Usage: memory --scope <global|project> [subcommand]"
                )
                return 1
        elif first == "scope" and len(args) >= 2 and args[1] in ("global", "project"):
            scope = args[1]
            args = args[2:]

    if not args or args[0] == "list":
        rows = memory.rows(scope=scope)
        if not rows:
            _log_output(shell, "No memories stored.")
        else:
            n = min(len(rows), 10)
            total = memory.count(scope=scope)
            lines = [f"Newest {n} memories (of {total} total) [scope: {scope}]:"]
            for row in rows[:n]:
                rid = row.get("id")
                mem = row.get("content", "")
                display = mem[:120] + "..." if len(mem) > 120 else mem
                lines.append(f"  #{rid} {display}")
            _log_output(shell, "\n".join(lines))
        return 0

    subcmd = args[0]

    if subcmd in ("-h", "--help", "help"):
        _log_output(shell, MEMORY_HELP)
        return 0
    elif subcmd == "delete":
        if len(args) < 2:
            _log_output(shell, "Usage: memory delete <rowid>")
            return 1
        try:
            rowid = int(args[1])
        except ValueError:
            _log_output(shell, f"Invalid rowid: {args[1]}")
            return 1
        try:
            success = memory.delete(rowid, scope=scope)
        except Exception as e:
            _log_output(shell, f"Memory delete error: {e}")
            return 1
        if success:
            _log_output(shell, f"Deleted memory entry {rowid} [scope: {scope}].")
        else:
            _log_output(shell, f"Memory entry {rowid} not found [scope: {scope}].")
        return 0
    elif subcmd == "search":
        if len(args) < 2:
            _log_output(
                shell,
                "Usage: memory search <query> [--limit N] [--status active|archived|all]",
            )
            return 1
        # Parse optional flags (--limit N, --status X) out of the remaining args.
        query_parts: list = []
        limit = 5
        status = "active"
        rest = list(args[1:])
        i = 0
        while i < len(rest):
            tok = rest[i]
            if tok == "--limit" and i + 1 < len(rest):
                try:
                    limit = int(rest[i + 1])
                except ValueError:
                    _log_output(shell, f"Invalid limit: {rest[i + 1]}")
                    return 1
                i += 2
                continue
            if tok == "--status" and i + 1 < len(rest):
                status = rest[i + 1]
                if status not in ("active", "archived", "all"):
                    _log_output(shell, f"Invalid status: {status}")
                    return 1
                i += 2
                continue
            query_parts.append(tok)
            i += 1
        query = " ".join(query_parts)
        if status == "all":
            # Surface all non-deleted rows of the scope, newest first, that
            # match the query (or all rows when the query is empty).
            try:
                all_rows = memory.get_all(scope=scope)
            except Exception as e:
                _log_output(shell, f"Memory search error: {e}")
                return 1
            ql = query.lower()
            matched = [m for m in all_rows if not ql or ql in m.lower()]
            entries = [{"content": m} for m in matched]
        else:
            try:
                results = memory.search(query=query, limit=limit, scope=scope)
            except Exception as e:
                _log_output(shell, f"Memory search error: {e}")
                return 1
            entries = results.get("results", [])
        if not entries:
            _log_output(shell, "No matching memories found.")
        else:
            lines = [f"Found {len(entries)} matching memories [scope: {scope}]:"]
            for i, entry in enumerate(entries, 1):
                mem = entry.get("content", "")
                display = mem[:120] + "..." if len(mem) > 120 else mem
                rid = entry.get("id")
                if rid is not None:
                    lines.append(f"  #{rid} {display}")
                else:
                    lines.append(f"  {i}. {display}")
            _log_output(shell, "\n".join(lines))
        return 0
    elif subcmd == "add":
        if len(args) < 2:
            _log_output(shell, "Usage: memory add <text>")
            return 1
        text = " ".join(args[1:])
        try:
            memory.add([{"role": "user", "content": text}], scope=scope)
        except Exception as e:
            _log_output(shell, f"Memory add error: {e}")
            return 1
        _log_output(shell, f"Memory added ({scope}): {text}")
        _log_output(
            shell,
            f"Total memories [scope: {scope}]: {memory.count(scope=scope)}",
        )
        return 0
    elif subcmd == "count":
        _log_output(
            shell, f"Total memories [scope: {scope}]: {memory.count(scope=scope)}"
        )
        return 0
    elif subcmd == "clear":
        try:
            memory.clear(scope=scope)
        except Exception as e:
            _log_output(shell, f"Memory clear error: {e}")
            return 1
        _log_output(shell, f"All memories cleared [scope: {scope}].")
        return 0
    else:
        _log_output(shell, f"Unknown subcommand: {subcmd}\n\n{MEMORY_HELP}")
        return 1


MEMORY_HELP = """Usage: memory [--scope global|project] [SUBCOMMAND]

The scope selects the memory store: `global` (default, SQLite-backed) or
`project` (the current directory's .Assistant.toml `memories` array).

Subcommands:
  list                 Show recent memories (default)
  search <query>       Search memories (--limit N, --status active|archived|all)
  add <text>           Add a memory manually
  delete <rowid>       Delete a memory entry by row id (global scope only)
  count                Show total memory count
  clear                Clear all memories (soft-delete under SQLite)
  help                 Show this help"""


def configure_settings(args, stdin=None):
    """Run the configuration wizard or update config directly.
    Ask `config -h` to display the help menu."""
    from assistant.config import get_config
    from assistant.setup_wizard import run_setup_wizard

    shell = XSH.shell.shell
    if args is None:
        args = []

    if args and args[0] in ("-h", "--help", "help"):
        output = """# Help for the `config` command
```text
Usage: config [PATH] [SUBCOMMAND] [ARGS...]

Run the configuration wizard or update config directly.

Arguments:
  PATH    Optional path to config file (default: ~/.assistant/config.toml)

Subcommands:
  provider <id> <key> <value>   Update provider setting (e.g., 'ollama' 'endpoint' 'http://...')
  agent <id> <key> <value>     Update agent setting (e.g., 'default' 'model' 'qwen')
  completion <key> <value>     Update completion setting (e.g., 'enabled' 'true')
  execution <key> <value>       Update execution setting (e.g., 'max_turns' '10')

Examples:
  config provider ollama credential 'ollama'
  config agent default model 'qwen'
  config completion enabled false
```
"""
        _log_output(shell, output)
        return 0

    config_path = None
    args_to_process = args[:]
    subcommands = (
        "provider",
        "agent",
        "model",
        "completion",
        "execution",
        "web_search",
        "context",
        "voice",
    )

    # If the first arg is a path (not a subcommand), treat it as config path
    if (
        args_to_process
        and args_to_process[0] not in subcommands
        and not args_to_process[0].startswith("-")
        and ("/" in args_to_process[0] or "." in args_to_process[0])
    ):
        config_path = args_to_process.pop(0)

    # If no subcommands, run the wizard
    if not args_to_process:
        run_setup_wizard(config_path)
        return 0

    subcmd = args_to_process[0]

    # Unknown subcommand
    if subcmd not in subcommands:
        _log_output(
            shell,
            f"Unknown subcommand: {subcmd}\n\nAvailable: {', '.join(subcommands)}",
        )
        return 1

    # Direct update logic
    try:
        cfg = get_config(force_reload=True, path=config_path)
        remaining = args_to_process[1:]

        if subcmd == "provider":
            filtered = [r for r in remaining if r not in ("-h", "--help")]
            if len(filtered) == 1:
                p_id = filtered[0]
                p_cfg = cfg.raw.get("provider", {}).get(p_id)
                if p_cfg:
                    ep = p_cfg.get("endpoint", "N/A")
                    cred = p_cfg.get("credential", "")
                    _log_output(
                        shell,
                        f"# Provider '{p_id}'\n\n- endpoint: `{ep}`\n- credential: `{cred if cred else '[empty]'}`",
                    )
                else:
                    _log_output(shell, f"Provider '{p_id}' not found.")
                return 0
            elif len(remaining) == 0 or any(r in ("-h", "--help") for r in remaining):
                providers = cfg.raw.get("provider", {})
                if not providers:
                    _log_output(shell, "No providers configured.")
                else:
                    lines = ["# Configured providers\n"]
                    for p_id, p_cfg in providers.items():
                        ep = p_cfg.get("endpoint", "N/A")
                        lines.append(f"- **{p_id}**: `{ep}`")
                    _log_output(shell, "\n".join(lines))
                return 0
            elif len(remaining) >= 2:
                p_id = remaining[0]
                key = remaining[1]
                val = " ".join(remaining[2:]) if len(remaining) > 2 else ""
                cfg.set_value(["provider", p_id, key], val)
                _log_output(shell, f"Updated provider '{p_id}': {key} = '{val}'")
            cfg.save()
            return 0

        elif subcmd == "agent":
            filtered = [r for r in remaining if r not in ("-h", "--help")]
            if len(filtered) == 1:
                a_id = filtered[0]
                a_cfg = cfg.raw.get("agent", {}).get(a_id)
                if a_cfg:
                    model = a_cfg.get("model", "N/A")
                    _log_output(shell, f"# Agent '{a_id}'\n\n- model: `{model}`")
                else:
                    _log_output(shell, f"Agent '{a_id}' not found.")
                return 0
            elif len(remaining) == 0 or any(r in ("-h", "--help") for r in remaining):
                agents = cfg.raw.get("agent", {})
                if not agents:
                    _log_output(shell, "No agents configured.")
                else:
                    lines = ["# Configured agents\n"]
                    for a_id, a_cfg in agents.items():
                        model = a_cfg.get("model", "N/A")
                        lines.append(f"- **{a_id}**: model=`{model}`")
                    _log_output(shell, "\n".join(lines))
                return 0
            elif len(remaining) >= 2:
                a_id = remaining[0]
                key = remaining[1]
                val = " ".join(remaining[2:]) if len(remaining) > 2 else ""
                cfg.set_value(["agent", a_id, key], val)
                _log_output(shell, f"Updated agent '{a_id}': {key} = '{val}'")
            else:
                _log_output(shell, "Usage: config agent <id> [key> <value>]")
                return 1

        elif subcmd == "model":
            filtered = [r for r in remaining if r not in ("-h", "--help")]
            if len(filtered) == 1:
                m_id = filtered[0]
                m_cfg = cfg.get_model_config(m_id)
                if m_cfg:
                    lines = [f"# Model: {m_id}\n"]
                    for k, v in m_cfg.items():
                        lines.append(f"- {k}: `{v}`")
                    _log_output(shell, "\n".join(lines))
                else:
                    _log_output(shell, f"Model '{m_id}' not found.")
                return 0
            elif len(remaining) == 0 or any(r in ("-h", "--help") for r in remaining):
                models = cfg.raw.get("model", {})
                if not models:
                    _log_output(shell, "No models configured.")
                else:
                    lines = ["# Configured models\n"]
                    for m_id, m_cfg in models.items():
                        provider = m_cfg.get("provider", "N/A")
                        think = m_cfg.get("think")
                        max_tok = m_cfg.get("max_token", "")
                        details = [f"provider={provider}"]
                        if think:
                            details.append(f"think={think}")
                        if max_tok:
                            details.append(f"max_token={max_tok}")
                        detail_str = f" ({', '.join(details)})"
                        lines.append(f"- **{m_id}**{detail_str}")
                    _log_output(shell, "\n".join(lines))
                return 0
            elif len(remaining) >= 2:
                m_id = remaining[0]
                key = remaining[1]
                val = " ".join(remaining[2:]) if len(remaining) > 2 else ""
                cfg.set_value(["model", m_id, key], val)
                _log_output(shell, f"Updated model '{m_id}': {key} = '{val}'")
            else:
                _log_output(shell, "Usage: config model <id> [key> <value>]")
                return 1

        elif subcmd == "completion":
            filtered = [r for r in remaining if r not in ("-h", "--help")]
            if len(filtered) == 1:
                key = filtered[0]
                val = cfg.raw.get("completion", {}).get(key)
                if val is not None:
                    _log_output(shell, f"# completion.{key}\n\n`{val}`")
                else:
                    _log_output(shell, f"Key '{key}' not found in completion.")
                return 0
            elif len(remaining) == 0 or any(r in ("-h", "--help") for r in remaining):
                comp = cfg.raw.get("completion", {})
                if not comp:
                    _log_output(shell, "No completion settings.")
                else:
                    lines = ["# Completion settings\n"]
                    for k, v in comp.items():
                        lines.append(f"- **{k}**: `{v}`")
                    _log_output(shell, "\n".join(lines))
                return 0
            elif len(remaining) >= 2:
                key = remaining[0]
                val = " ".join(remaining[1:]) if len(remaining) > 1 else ""
                cfg.set_value(["completion", key], val)
                _log_output(shell, f"Updated completion: {key} = '{val}'")
            else:
                _log_output(shell, "Usage: config completion <key> [value]")
                return 1

        elif subcmd == "execution":
            filtered = [r for r in remaining if r not in ("-h", "--help")]
            if len(filtered) == 1:
                key = filtered[0]
                val = cfg.raw.get("execution", {}).get(key)
                if val is not None:
                    _log_output(shell, f"# execution.{key}\n\n`{val}`")
                else:
                    _log_output(shell, f"Key '{key}' not found in execution.")
                return 0
            elif len(remaining) == 0 or any(r in ("-h", "--help") for r in remaining):
                exec_cfg = cfg.raw.get("execution", {})
                if not exec_cfg:
                    _log_output(shell, "No execution settings.")
                else:
                    lines = ["# Execution settings\n"]
                    for k, v in exec_cfg.items():
                        lines.append(f"- **{k}**: `{v}`")
                    _log_output(shell, "\n".join(lines))
                return 0
            elif len(remaining) >= 2:
                key = remaining[0]
                val = " ".join(remaining[1:]) if len(remaining) > 1 else ""
                cfg.set_value(["execution", key], val)
                _log_output(shell, f"Updated execution: {key} = '{val}'")
            else:
                _log_output(shell, "Usage: config execution <key> [value]")
                return 1

        elif subcmd == "web_search":
            filtered = [r for r in remaining if r not in ("-h", "--help")]
            if len(filtered) == 1:
                key = filtered[0]
                val = cfg.raw.get("web_search", {}).get(key)
                if val is not None:
                    _log_output(shell, f"# web_search.{key}\n\n`{val}`")
                else:
                    _log_output(shell, f"Key '{key}' not found in web_search.")
                return 0
            elif len(remaining) == 0 or any(r in ("-h", "--help") for r in remaining):
                ws = cfg.raw.get("web_search", {})
                if not ws:
                    _log_output(shell, "No web_search settings.")
                else:
                    lines = ["# Web search settings\n"]
                    for k, v in ws.items():
                        lines.append(f"- **{k}**: `{v}`")
                    _log_output(shell, "\n".join(lines))
                return 0
            elif len(remaining) >= 2:
                key = remaining[0]
                val = " ".join(remaining[1:]) if len(remaining) > 1 else ""
                cfg.set_value(["web_search", key], val)
                _log_output(shell, f"Updated web_search: {key} = '{val}'")
            else:
                _log_output(shell, "Usage: config web_search <key> [value]")
                return 1

        elif subcmd == "context":
            filtered = [r for r in remaining if r not in ("-h", "--help")]
            if len(filtered) == 1:
                key = filtered[0]
                val = cfg.raw.get("context", {}).get(key)
                if val is not None:
                    _log_output(shell, f"# context.{key}\n\n`{val}`")
                else:
                    _log_output(shell, f"Key '{key}' not found in context.")
                return 0
            elif len(remaining) == 0 or any(r in ("-h", "--help") for r in remaining):
                ctx = cfg.raw.get("context", {})
                if not ctx:
                    _log_output(shell, "No context settings.")
                else:
                    lines = ["# Context settings\n"]
                    for k, v in ctx.items():
                        lines.append(f"- **{k}**: `{v}`")
                    _log_output(shell, "\n".join(lines))
                return 0
            elif len(remaining) >= 2:
                key = remaining[0]
                val = " ".join(remaining[1:]) if len(remaining) > 1 else ""
                cfg.set_value(["context", key], val)
                _log_output(shell, f"Updated context: {key} = '{val}'")
            else:
                _log_output(shell, "Usage: config context <key> [value]")
                return 1

        elif subcmd == "voice":
            filtered = [r for r in remaining if r not in ("-h", "--help")]
            if len(filtered) == 1:
                key = filtered[0]
                val = cfg.raw.get("voice", {}).get(key)
                if val is not None:
                    _log_output(shell, f"# voice.{key}\n\n`{val}`")
                else:
                    _log_output(shell, f"Key '{key}' not found in voice.")
                return 0
            elif len(remaining) == 0 or any(r in ("-h", "--help") for r in remaining):
                vc = cfg.raw.get("voice", {})
                if not vc:
                    _log_output(shell, "No voice settings.")
                else:
                    lines = ["# Voice settings\n"]
                    for k, v in vc.items():
                        lines.append(f"- **{k}**: `{v}`")
                    _log_output(shell, "\n".join(lines))
                return 0
            elif len(remaining) >= 2:
                key = remaining[0]
                val = " ".join(remaining[1:]) if len(remaining) > 1 else ""
                cfg.set_value(["voice", key], val)
                _log_output(shell, f"Updated voice: {key} = '{val}'")
            else:
                _log_output(shell, "Usage: config voice <key> [value]")
                return 1
        else:
            _log_output(
                shell, f"Unknown subcommand or insufficient arguments: {subcmd}"
            )
            return 1

        cfg.save()
        get_config(force_reload=True)
        return 0

    except Exception as e:
        _log_output(shell, f"Error updating config: {e}")
        return 1


def show_help(args, stdin=None):
    """Show available built-in commands."""
    shell = XSH.shell.shell
    if args is None:
        args = []

    if args and args[0] in BUILTIN_COMMANDS:
        cmd = BUILTIN_COMMANDS[args[0]]
        output = f"  {args[0]:12s} {cmd['description']}"
        if cmd.get("usage"):
            output += f"\n\n{cmd['usage']}"
        _log_output(shell, output)
        return 0

    lines = ["Available built-in commands:\n"]
    for name, info in BUILTIN_COMMANDS.items():
        lines.append(f"  {name:12s} {info['description']}")
    lines.append("\nType 'help <command>' for detailed usage.")
    lines.append("Natural language queries are processed by the AI agent.")
    _log_output(shell, "\n".join(lines))
    return 0


def reset_conversation(args, stdin=None):
    """Reset the agent conversation context."""
    shell = XSH.shell.shell
    try:
        client = shell.kernel_interface.agent_client
        client.reset()
        _log_output(shell, "Conversation context has been reset.")
    except Exception as e:
        _log_output(shell, f"Error resetting context: {e}")
    return 0


def _parse_context_args(args):
    """Parse ``context <verb> [full | layer N]`` args.

    Returns ``(ok, layer, error)`` where ``layer`` is None for a full compaction
    or the forced density layer (int); ``error`` is a usage string when not ok.
    """
    verbs = {"compact", "compress", "summarize", "sum", "comp"}
    if not args:
        return (
            False,
            None,
            "Usage: context <compact|compress|summarize|sum|comp> [full|layer N]",
        )
    verb = args[0].lower()
    if verb not in verbs:
        return (
            False,
            None,
            f"Unknown verb '{args[0]}' (expected one of: {', '.join(sorted(verbs))})",
        )
    rest = [a.lower() for a in args[1:]]
    if not rest or rest == ["full"]:
        return True, None, ""
    if rest[0] == "layer":
        if len(rest) < 2:
            return False, None, "Usage: context <verb> layer N"
        try:
            return True, int(rest[1]), ""
        except ValueError:
            return False, None, f"Invalid layer '{args[2]}' (expected an integer)"
    return False, None, f"Unknown scope '{args[1]}' (expected 'full' or 'layer N')"


# TODO(compact): add a standalone `compact` command alongside `context <compact|...>` (compact.md issue).
def context_fn(args, stdin=None):
    """Manually compact the conversation context."""
    shell = XSH.shell.shell
    if not XSH.env.get("XONSH_INTERACTIVE", False):
        # Interactive-only feature: compaction needs the live conversation of an active
        # Assistant session. From the ``assistant`` CLI (assistant.main) or any
        # non-interactive shell there is no conversation to compact.
        _log_output(
            shell,
            "The 'context' command is only available inside an interactive Assistant session.\n"
            "It compacts the live conversation context of the agent you are talking to, so it has\n"
            "no meaning from the 'assistant' CLI (assistant.main) or a non-interactive shell.\n"
            "Start Assistant interactively (e.g. run 'assistant' in a terminal) and use it there.",
        )
        return 1
    ok, layer, error = _parse_context_args(args)
    if not ok:
        _log_output(shell, f"  {error}")
        return 1
    try:
        client = shell.kernel_interface.agent_client
        result = client.compact(mode="full", layer=layer)
    except Exception as e:
        _log_output(shell, f"Error compacting context: {e}")
        return 1
    if not isinstance(result, dict) or not result.get("ok"):
        message = (
            result.get("message", "Compaction failed")
            if isinstance(result, dict)
            else "Compaction failed"
        )
        _log_output(shell, f"  {message}")
        return 1
    scope = f"layer {layer}" if layer is not None else "full"
    _log_output(
        shell,
        f"  Context compacted ({scope}): {result['before_tokens']} -> {result['after_tokens']} tokens "
        f"({result['pct_before']}% -> {result['pct_after']}% of window, {result['tokens_freed']} freed)",
    )
    return 0


# TODO(mcp): built-in mcp/acp server command to expose Assistant to other agents
# TODO(ask): add `ask` builtin -> prompt_user() — question UI (questionnary/ptk/Rich) with question str, markdown context, single/multi-choice + free-text option (oh-my-pi style);
# shared exec paths with the `prompt_user` agent tool (assistant/tools.py) so the model can question the user and get an answer; last option lets the user type their own reply.
def ask_fn(args, stdin=None):
    """Ask the user a question and display their answer.

    Interactive question UI built on the shared ``prompt_user`` exec path used by
    the ``prompt_user`` agent tool, so the builtin and the tool behave identically.
    Supports a markdown context block, single/multi choice, and free-text replies.
    """
    from assistant.shell.core.interface.user.prompt.prompt import prompt_user

    shell = XSH.shell.shell

    # Parse args: question (first positional) + optional flags.
    question = None
    context = None
    choices = None
    multi = False
    positional = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ("--choices", "-c"):
            i += 1
            if i < len(args):
                choices = [c.strip() for c in args[i].split(",") if c.strip()]
        elif arg == "--context":
            i += 1
            if i < len(args):
                context = args[i]
        elif arg in ("--multi", "-m"):
            multi = True
        elif arg in ("-h", "--help"):
            _log_output(shell, ask_fn.__doc__)
            return 0
        elif arg.startswith("-"):
            pass  # ignore unknown flags
        else:
            positional.append(arg)
        i += 1

    if not positional:
        _log_output(
            shell,
            'Usage: ask "<question>" [--choices a,b,c] [--context <markdown>] [--multi]',
        )
        return 1

    question = " ".join(positional)

    if not XSH.env.get("XONSH_INTERACTIVE"):
        _log_output(shell, "ask requires an interactive terminal.")
        return 1

    try:
        result = prompt_user(
            question=question,
            context=context,
            choices=choices,
            multi=multi,
        )
    except Exception as e:
        _log_output(shell, f"Could not ask the user: {e}")
        return 1

    if result.get("cancelled"):
        _log_output(shell, "The user did not answer (cancelled).")
    else:
        _log_output(shell, f"Answer: {result.get('answer', '')}")
    return 0


def bg_fn(args, stdin=None):
    """Background an in-progress response (it keeps generating; use ``fg`` to resume viewing)."""
    shell = XSH.shell.shell
    handle = getattr(shell, "_nl_response", None)
    if not handle or not handle.get("thread"):
        _log_output(shell, "No in-progress response to background.")
        return 1
    if handle.get("done"):
        _log_output(shell, handle.get("response") or "(Response already completed.)")
        return 0
    handle["mode"] = "bg"
    _log_output(shell, "Backgrounded — it keeps generating. Use `fg` to resume viewing.")
    return 0


def fg_fn(args, stdin=None):
    """Foreground a suspended/backgrounded response (resume live rendering)."""
    shell = XSH.shell.shell
    handle = getattr(shell, "_nl_response", None)
    if not handle or not handle.get("thread"):
        _log_output(shell, "No backgrounded response to foreground.")
        return 1
    if handle.get("done"):
        _log_output(shell, handle.get("response") or "(Response already completed.)")
        return 0
    # Flush text captured while backgrounded.
    buffer = handle.get("buffer") or []
    for text in buffer:
        _log_output(shell, text)
    handle["buffer"] = []
    handle["mode"] = "fg"
    # Re-enter the consume loop on this (main/prompt) thread until done or suspended again.
    shell._nl_consume(handle)
    return 0


BUILTIN_COMMANDS = {
    "help": {
        "fn": show_help,
        "description": "Show available commands",
        "usage": "Usage: help [command]",
    },
    "config": {
        "fn": configure_settings,
        "description": "Run the configuration wizard",
        "usage": "Usage: config",
    },
    "memory": {
        "fn": interact_memory,
        "description": "Interact with assistant memory (list/search/add/clear/count)",
        "usage": MEMORY_HELP,
    },
    "traces": {
        "fn": traces_fn,
        "description": "Inspect and regenerate conversation traces (list/show/regen)",
        "usage": TRACES_HELP,
    },
    "reset": {
        "fn": reset_conversation,
        "description": "Reset the agent conversation context",
        "usage": "Usage: reset",
    },
    "context": {
        "fn": context_fn,
        "description": "Manually compact the conversation context",
        "usage": "Usage: context <compact|compress|summarize|sum|comp> [full|layer N]",
    },
    "assistant": {
        "fn": assist,
        "description": "Start a new assistant session (resets the conversation context); -n skips the intro; -v for version, -h for help",
        "usage": "Usage: assistant [SUBCOMMAND]",
    },
    "listen": {
        "fn": capture_speech_input,
        "description": "Listen for speech input (requires ASR module)",
        "usage": "Usage: listen [start|stop|INT]",
    },
    "say": {
        "fn": synthesize_speech,
        "description": "Text-to-speech output (requires TTS module)",
        "usage": "Usage: say [stop|STRING...]",
    },
    "shush": {
        "fn": stop_speaking,
        "description": "Stop the current TTS playback",
        "usage": SHUSH_HELP,
    },
    "echo": {
        "fn": interpret,
        "raw": True,
        "description": "Evaluate xonsh expressions and print the resulting objects",
        "usage": INTERPRET_HELP("echo"),
    },
    "interpret": {
        "fn": interpret,
        "raw": True,
        "description": "Evaluate xonsh expressions and print the resulting objects",
        "usage": INTERPRET_HELP("interpret"),
    },
    "printenv": {
        "fn": _click_builtin(print_environment),
        "description": "Print environment variable(s)",
        "usage": PRINTENV_HELP,
    },
    "pwd": {
        "fn": print_working_directory,
        "description": "Print the current working directory",
        "usage": PWD_HELP,
    },
    "clear": {
        "fn": clear_screen,
        "description": "Clear the terminal screen",
        "usage": CLEAR_HELP,
    },
    "ask": {
        "fn": ask_fn,
        "description": "Ask the user a question and display their answer",
        "usage": 'Usage: ask "<question>" [--choices a,b,c] [--context <markdown>] [--multi]',
    },
    "bg": {
        "fn": bg_fn,
        "description": "Background an in-progress response (keeps generating; resume with fg)",
        "usage": "Usage: bg",
    },
    "fg": {
        "fn": fg_fn,
        "description": "Foreground a suspended/backgrounded response (resume live rendering)",
        "usage": "Usage: fg",
    },
}
