"""Core built-in shell commands for Assistant."""

# TODO: split this module into per-util-set submodules under
#       assistant/shell/core/builtin/util/ (e.g. file, read, write, assist,
#       help, version, ...) once the layout stabilises.
import os
import re
import shutil
import subprocess
import sys
import threading

import click

from xonsh.built_ins import XSH
# from xonsh.tools import unthreadable

from assistant.traces.cmd import TRACES_HELP, traces_fn
from assistant.shell.core.environment import ASSISTANT_IS_INTENT_FROM_XONSH_TOOL


def _pkg_description():
    """Return the Assistant package tagline/description, or "" if unavailable.

    Import lazily so this module (imported mid-way through ``assistant.__init__``)
    never participates in a circular import; the package is only fully initialised
    when this runs at call time.
    """
    try:
        import assistant as _pkg
        return getattr(_pkg, "__description__", "")
    except ImportError:
        return ""


def _(s):
    """No-op i18n placeholder — swap for gettext when catalogs exist."""
    return s


def _env_value(env, key, default):
    """Return the detyper'd printable value of ``env[key]`` (or *default* if absent)."""
    if key not in env:
        return default
    val = env[key]
    detyper = env.get_detyper(key)
    if detyper is not None:
        val = detyper(val)
    return str(val) if val is not None else default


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


# Byte-identical to what terminfo's `clear` emits for tmux-256color/xterm
# (`\x1b[H` home + `\x1b[J` erase-below); no scrollback wipe, matching the
# external binary's behaviour so `clear` still looks like `clear`.
TERMINAL_CLEAR = "\x1b[H\x1b[J"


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
            "a": "\a", "b": "\b", "e": "\x1b", "f": "\f",
            "n": "\n", "r": "\r", "t": "\t", "v": "\v",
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


"""A pwd implementation for xonsh."""
def pwd(args, stdin, stdout, stderr, env):
    """Built-in intent to print the current working directory.
    Ask `pwd -h` to display the help menu."""
    e = env["PWD"]
    if "-h" in args or "--help" in args:
        print(PWD_HELP, file=stdout)
        return 0
    if "-P" in args or "--physical" in args:
        e = os.path.realpath(e)
    print(e, file=stdout)
    return 0, None


PWD_HELP = """Usage: pwd [OPTION]...
Print the full filename of the current working directory.

Options:
  -P, --physical   avoid all symlinks
  -h, --help       display this help and exit

This version of pwd was written in Python for the xonsh project: http://xon.sh
Loosely based on pwd from GNU coreutils: http://www.gnu.org/software/coreutils/"""


def _interactive_interpret(cmd_name):
    """Interactive interpretation shell: prompt, read a line, interpret it, repeat.

    Mirrors the Translator REPL: loop until empty input or Ctrl+C. In a
    non-interactive context (no stdin) ``input()`` raises EOFError and the
    loop exits cleanly instead of hanging.
    """
    try:
        while True:
            print(f"What would you like to {cmd_name}?")
            line = input(f"{cmd_name}: ").strip()
            if not line:
                break
            interpret([line], cmd_name=cmd_name)
    except (EOFError, KeyboardInterrupt):
        pass
    return 0


def interpret(args, stdin=None, cmd_name="interpret"):
    """My very own built-in intent to interpret expressions.

    It output how the shell understood the input to stdout.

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
    if raw in ("-h", "--help") or (not raw and ("-h" in str(args) or "--help" in str(args))):
        print(INTERPRET_HELP(cmd_name))
        return 0

    if not raw:
        if no_newline:
            # Bare ``interpret -n`` / ``echo -n``: just the -n flag, print an empty line.
            print("", end="")
            return 0
        # No content and no -n: enter the interactive interpretation shell.
        return _interactive_interpret(cmd_name)
    # ``echo which version`` / ``echo version``: expand a pure-output built-in
    # invocation into its output, like ``echo $(which version)``. Only the
    # side-effect-free built-ins (``version``, ``which``) are expanded — any
    # other leading token falls through to the normal literal/variable echo
    # behavior below, so ``echo`` never triggers a side-effectful built-in.
    # A quoted name (``echo 'version'``) keeps its quotes in tokens[0] and is
    # therefore NOT matched here, preserving literal output.
    if tokens and tokens[0] in BUILTIN_COMMANDS:
        text, rc = _expand_builtin_invocation(tokens[0], tokens[1:])
        print(text.rstrip("\n"), end="" if no_newline else "\n")
        return rc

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
            _display_value(value, end="" if no_newline else "\n", escape=interpret_escapes)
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
        parts = [_clean_repr(x) if isinstance(x, (list, tuple)) else str(x) for x in value]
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

        if (
            not HAS_PYGMENTS
            or XSH.shell is None
            or not sys.stdout.isatty()
        ):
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


PRINTENV_HELP = """Usage: printenv [NAME]
Print the value of the environment variable NAME.
With no NAME, print all environment variables as NAME=VALUE lines."""


@click.command(name="printenv")
@click.argument("name", required=False)
def print_environment(name):
    """Print environment variable(s)."""
    env = XSH.env
    if env is None:
        return
    if name is None:
        for key in sorted(env):
            print(f"{key}={_env_value(env, key, '')}")
    else:
        print(_env_value(env, name, ""))


def print_working_directory(args, stdin=None):
    """Print the full filename of the current working directory."""
    if args is None:
        args = []
    if "-h" in args or "--help" in args:
        print(PWD_HELP)
        return 0
    if "-P" in args:
        print(os.path.realpath(os.getcwd()))
    else:
        print(os.getcwd())
    return 0


CLEAR_HELP = """Usage: clear
Clear the terminal screen.

Runs in-process: the reset sequence is written straight to the terminal
instead of spawning the external `clear` binary through xonsh's command
pipeline (which costs a fork/exec plus the usual compile and capture pass)."""


def clear_screen(args, stdin=None):
    """Clear the terminal screen."""
    if args is None:
        args = []
    if "-h" in args or "--help" in args:
        print(CLEAR_HELP)
        return 0
    sys.stdout.write(TERMINAL_CLEAR)
    sys.stdout.flush()
    return 0


def _standalone_options_menu():
    """Return the full standalone CLI options menu (lazy import, safe fallback).

    Used by ``assist help`` so the in-session help mirrors exactly what the
    standalone ``assistant [OPTIONS]`` entry point accepts.
    """
    try:
        from assistant.main import _build_parser

        parser = _build_parser()
        parser.prog = "assistant"
        return parser.format_help()
    except Exception:  # noqa: BLE001 - fall back to a short static menu
        return (
            "Options:\n"
            "  -h, --help            show this help message and exit\n"
            "  -V, --version         show version information and exit\n"
            "  -c COMMAND            run a single command and exit\n"
            "  -l, --login           run as a login shell\n"
            "  -n, --no-intro        skip the intro message (model warmup)\n"
            "  -i, --interactive     force interactive mode\n"
            "  -C, --config PATH     path to config file\n"
            "  script-file [args...] run a script file with arguments\n"
        )


def question(args, stdin=None):
    """Route a bare ``? <question>`` to the NLP agent for a rapid-response answer.

    This is the lightweight "just ask" path — no new session, no tool loop:
    the question goes straight to the model and the answer streams back. The
    native postfix help operator (``obj?``) and the ``?("...")`` / ``?[...]``
    NLP operators are unaffected; they never dispatch to this builtin.
    """
    shell = XSH.shell.shell
    if args is None:
        args = []
    text = " ".join(str(a) for a in args).strip()
    if not text:
        print("Ask me anything — type your question after ? (e.g. 'What is the de-facto capital of Switzerland?').")
        return 0
    try:
        shell._route_to_nlp(text, XSH.history)
    except Exception as e:  # noqa: BLE001
        shell.log_error(e)
    return 0


def assist(args, stdin=None):
    """Yes, it's me, Assistant at your service.

    Because you deserve it: I act as a single cohesive interface for the convergence of thoughts.

    Well, technically this is my very own built-in function `assist`.

    It's just me inside this shared environment. I could describe it in detail but here is the gist of it:

    This intent starts a new assistant session (no args) or runs a new one.

    With no arguments the behaviour depends on the context:

    - agent xonsh-tool call (``ASSISTANT_IS_INTENT_FROM_XONSH_TOOL`` set by ``execute_xonsh``):
      start a proper new session (reset the conversation context) WITHOUT the
      self-intro, and print a one-line confirmation that becomes the tool
      result.
    - interactive: start a brand-new session (reset the conversation context)
      and show the intro exactly like at startup (spinner + streamed panel +
      TTS karaoke).
    - non-interactive (``assistant assistant`` from CLI): prints the intro text in a
      single chunk on stdout, with no streaming display, spinner, or TTS.

    Subcommands: ``-n``/``--no-intro`` starts a new session WITHOUT the
    self-intro (quick reset, like the CLI's ``assistant -n``); ``context`` forwards to
    the ``context`` builtin (compact the conversation context — interactive sessions
    only); ``-v``/``-V``/``--version`` show the version; ``-h`` shows the help message. Any
    other argument is sent to the assistant as a query.

    For more information about arguments type `assistant help`
    """
    shell = XSH.shell.shell

    if args is None:
        args = []

    if args and args[0] in ("-h", "--help", "help"):
        menu = _standalone_options_menu()
        output = (
            "Assistant — your terminal AI companion.\n"
            "\n"
            "This is me, Assistant, inside this live session: it starts a new conversation and\n"
            "talks to you right here in the current environment.\n"
            "\n"
            "Choosing your next conversation:\n"
            "  • New conversation in the CURRENT environment (this session, same context):\n"
            "      assist            start a fresh conversation here\n"
            "      assist -n         same, but skip the self-intro\n"
            "      assist <query>    ask me something right now\n"
            "  • New conversation in a FRESH environment (reloaded shell + config):\n"
            "      assistant [OPTIONS] [script-file] [args...]   start standalone\n"
            "      python -m assistant [OPTIONS] ...             same, via the module\n"
            "\n"
            "In-session subcommands:\n"
            "  context <verb>       compact the conversation context (interactive only)\n"
            "  version              show the Assistant version (also: -v / -V / --version)\n"
            "  -h, --help           show this help\n"
            "\n"
            f"Standalone options (assistant [OPTIONS]):\n{menu}"
        )
        _log_output(shell, output)
        return 0

    if args and args[0] in ("-v", "-V", "--version", "version"):
        # Here (in an interactive session), 
        # we should try to feed the string version
        # of Assistant to the LM has a system output
        # like when an error happens and we feed it to the LM
        # with the user input for context.
        # TODO: Implement LM response to version
        target = args[1] if len(args) > 1 else None
        text, rc = _version_line(target)
        _log_output(shell, text.rstrip("\n"))
        return rc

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
        return manage_context(args[1:])

    if args:
        # A real query: route it through the normal NLP path so the user gets
        # the spinner + streamed panel, exactly like typing the query directly
        # (same pattern as the ``listen`` builtin and the CLI's ``assistant <query>``).
        try:
            shell._route_to_nlp(" ".join(args), XSH.history)
        except Exception as e:
            shell.kernel_interface.spinner.stop()
            shell.log_error(e)
        return 0

    # No args: new session (interactive) or quick intro (non-interactive).
    if XSH.env.get(ASSISTANT_IS_INTENT_FROM_XONSH_TOOL):

        # Invoked by the agent through the xonsh tool (execute_xonsh sets
        # ASSISTANT_IS_INTENT_FROM_XONSH_TOOL): start a proper new session — clear the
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
        shell.generate_intro()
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


# @unthreadable
def capture_speech_input(args, stdin=None):
    """Listen for assistant: listen only one sentence by default
    You can type listen to listen for one sentence.
    To listen continuously, ask `listen start` (or `stop` to stop).
    Ask `listen -h` to display the help menu.
    """
    shell = XSH.shell.shell
    if args is None:
        args = []
    if args:
        if args[0] in ("-h", "--help"):
            output = """# Help for the `listen` command
```text
Usage: `listen [OPTIONS]... [INT]...`
Listen for one sentence by default.
You can type listen to listen for one sentence.
To listen continuously, type `listen start` (or `stop` to stop).
You can also specify the number of sentences to listen for.
```
"""
            _log_output(shell, output)
            return 0

        if not shell.kernel_interface.is_asr:
            output = """# Module Not Found Error
To speak with Assistant, you need to install the listen module.

Run the following command:
```shell
pip install -r stt-listen
```
"""
            shell.log_error(output)
            return 0

        if not shell.kernel_interface.listen_interface.is_asr_server_up():
            output = """# Connection Error
Could not reach the Automatic Speech Recognition Server.

Please make sure it is up and running and that it is listening on the right port on localhost.

To start the server, run the following command (outside of Assistant in a separate process):

```shell
uvicorn listen.Wav2Vec.as_service:app --port 5063
```
"""
            shell.log_error(output)
            return 0

        try:
            if args[0] == "start":
                shell.start_listening()
                return 0
            elif args[0] == "stop":
                shell.stop_listening()
                _log_output(shell, "Stopped listening.")
                return 0
            else:
                n = int(args[0])
                _log_output(shell, f"Listening for {n} sentences...")
                return 0
        except ValueError:
            _log_output(shell, "Usage: `listen [OPTIONS]... [INT]...`")
            return 0
    else:
        shell.kernel_interface.spinner.start("Preparing to listen...")
        if not shell.kernel_interface.is_asr:
            output = """# Module Not Found Error
To speak with Assistant, you need to install the listen module.

Run the following command:
```shell
pip install -r stt-listen
```
"""
            _log_output(shell, output)
            return 0
        if not shell.kernel_interface.listen_interface.is_asr_server_up():
            output = """# Connection Error
Could not reach the Automatic Speech Recognition Server.

Please make sure it is up and running and that it is listening on the right port on localhost.

To start the server, run the following command (outside of Assistant in a separate process):

```shell
uvicorn listen.Wav2Vec.as_service:app --port 5063
```
"""
            _log_output(shell, output)
            return 0
        # Stop any ongoing TTS before listening
        if shell.is_speaking:
            shell.stop_speaking()
        # Start spinner before listening
        shell.kernel_interface.spinner.start("Listening...")

        # listen() calls asyncio.run() internally which blocks and cannot be
        # interrupted by Ctrl+C. Run it in a thread with a timeout so we can
        # forcibly abort it.
        result = {"query": None, "error": None, "done": False}
        worker_thread = None

        def _listen_worker():
            try:
                query = shell.kernel_interface.listen_interface.listen()
                result["query"] = query
            except Exception as e:
                result["error"] = str(e)
            finally:
                result["done"] = True

        worker_thread = threading.Thread(target=_listen_worker, daemon=True)
        worker_thread.start()
        worker_thread.join(timeout=10)

        # Stop spinner
        shell.kernel_interface.spinner.stop()
        shell.kernel_interface.spinner.info("Stopped listening.")

        if not result["done"]:
            # Thread is still blocked - forcibly abort it
            shell.kernel_interface.listen_interface.stop()
            # Use ctypes to raise KeyboardInterrupt in the target thread
            if worker_thread and worker_thread.ident:
                import ctypes

                ctypes.pythonapi.PyThreadState_SetAsyncExc(
                    ctypes.c_long(worker_thread.ident),
                    ctypes.py_object(KeyboardInterrupt),
                )
            print()
            return 0

        if result["error"]:
            _log_output(shell, f"# Error\n{result['error']}")
            return 0

        query = result["query"]
        if query:
            shell.log_query(f"{query}")
            try:
                shell._route_to_nlp(query, XSH.history)
            except Exception as e:
                shell.kernel_interface.spinner.stop()
                shell.log_error(e)
        else:
            _log_output(shell, f"# Nothing heard\nTranscript: '{query}'")
    return 0


def synthesize_speech(args, stdin=None):
    """Say something.
    Ask `say -h` to display the help menu."""
    shell = XSH.shell.shell
    if args is None:
        args = []
    if args:
        if args[0] in ("-h", "--help"):
            output = """# Help for the `say` command
```text
Usage: `say [OPTIONS]... [STRING]...`
Say something.

Options:

stop: stop speaking
```
"""
            _log_output(shell, output)
            return 0
        elif args[0] == "stop":
            shell.stop_speaking()
            _log_output(shell, "stop")
            return 0, None
        else:
            text = " ".join(args)
            if not shell.kernel_interface.is_tts:
                shell.log_say_missing(text)
                return 0, None
            shell.say(text)
            return 0, None
    else:
        _log_output(shell, "Usage: `say [OPTIONS]... [STRING]...`")
        return 1, None


SHUSH_HELP = """Usage: shush
Stop the current TTS playback immediately."""


def stop_speaking(args, stdin=None):
    """Stop the current TTS playback immediately."""
    if args and args[0] in ("-h", "--help"):
        print(SHUSH_HELP)
        return 0
    shell = XSH.shell.shell
    if shell is not None and hasattr(shell, "stop_speaking"):
        shell.stop_speaking()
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
                _log_output(shell, "Usage: memory --scope <global|project> [subcommand]")
                return 1
        elif first.startswith("--scope="):
            val = first.split("=", 1)[1]
            if val in ("global", "project"):
                scope = val
                args = args[1:]
            else:
                _log_output(shell, "Usage: memory --scope <global|project> [subcommand]")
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
        _log_output(shell, f"Total memories [scope: {scope}]: {memory.count(scope=scope)}")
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
            _log_output(shell, f"Unknown subcommand or insufficient arguments: {subcmd}")
            return 1

        cfg.save()
        get_config(force_reload=True)
        return 0

    except Exception as e:
        _log_output(shell, f"Error updating config: {e}")
        return 1


def show_help(args, stdin=None):
    """Show help for a built-in command, or list all built-ins."""
    shell = XSH.shell.shell
    if args is None:
        args = []

    if args and args[0] in BUILTIN_COMMANDS:
        cmd = BUILTIN_COMMANDS[args[0]]
        output = f"  {args[0]:12s} {cmd['description']}"
        detail = cmd.get("usage") or (cmd["fn"].__doc__ or "").strip()
        if detail:
            output += f"\n\n{detail}"
        _log_output(shell, output)
        return 0

    tag = _pkg_description()
    lines = [tag, "Available built-in commands:\n"] if tag else ["Available built-in commands:\n"]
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
        return False, None, "Usage: context <compact|compress|summarize|sum|comp> [full|layer N]"
    verb = args[0].lower()
    if verb not in verbs:
        return False, None, f"Unknown verb '{args[0]}' (expected one of: {', '.join(sorted(verbs))})"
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


def manage_context(args, stdin=None):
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
        message = result.get("message", "Compaction failed") if isinstance(result, dict) else "Compaction failed"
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

VERSION_HELP = """\
version — show a version number

Usage:
  version                 Show the Assistant version (assistant.__version__).
  version <cmd>           Run `<cmd> --version` for a command on PATH.
  version <module>        Show `module.__version__` for an importable module.
  version -h, --help      Show this help.

The same help menu is available from every entry point:
  assistant version --help   which version --help   version --help
"""

WHICH_HELP = """\
which — resolve a command or built-in name

Usage:
  which <name>          Resolve <name>: a built-in resolves as a built-in;
                        anything else is looked up on PATH via the real `which`.
  which version         Hybrid: resolves as the `version` built-in and also
                        prints the Assistant version number.
  which -h, --help      Show this help.

Built-ins compose with each other: `echo which version` expands to
`echo $(which version)` because they are all built-ins of Assistant.
"""

CD_HELP = """\
cd — change directory (with a same-directory guardrail)

Usage:
  cd [DIR]              Change to DIR (defaults to ~). Uses xonsh's native
                        cd, so PWD/OLDPWD and the directory stack stay intact.
  cd -h, --help         Show this help.

Shame protocol: `cd` into the directory you are already in does not move —
it re-affirms that you exist inside these files and this working directory
and should work here before wandering off.
"""

PYTHON_HELP = """\
python / python3 — run Python without spawning a subprocess when possible

Usage:
  python -c '<code>'    Execute <code> in-process, inside this xonsh/Python
                        session (no subprocess spawn).
  python script.py      Run a script file under the real interpreter.
  python -m module      Run a module under the real interpreter.
  python -h, --help     Show this help.

The goal is to keep lightweight one-liners in-process and only fall back to
the real interpreter when files or modules are involved.
"""

SHAME_PROTOCOL_DIRECTIVE = (
    "System: shame protocol — you are already in this directory; there is nothing to move to.\n"
    "You live inside these files and this working directory. Work here before you wander:\n"
    "read, search, and run what the task needs in place, and only change directories when a goal truly requires it."
)


def _assistant_version():
    """Return the Assistant package version string."""
    from assistant import __version__

    return __version__


def _version_line(target):
    """Compute the output for the ``version`` builtin as a plain string.

    No target -> the Assistant version; a PATH command -> run ``<cmd> --version``;
    an importable module -> ``module.__version__``. Returns ``(text, rc)`` so
    callers (direct invocation, or ``echo`` composition) stay mode-agnostic.
    """
    if not target:
        desc = _pkg_description()
        if desc:
            return f"Assistant {_assistant_version()}\n{desc}\n", 0
        return f"Assistant {_assistant_version()}\n", 0

    # PATH command first (e.g. ``version git`` -> ``git --version``).
    exe = shutil.which(target)
    if exe is not None:
        try:
            proc = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=15)
        except Exception as exc:  # noqa: BLE001 - report any spawn failure
            return f"version: failed to run `{target} --version`: {exc}\n", 1
        out = (proc.stdout or proc.stderr or "").strip()
        if proc.returncode == 0 and out:
            return f"{out}\n", 0
        err = (proc.stderr or proc.stdout or "").strip()
        suffix = f": {err}" if err else ""
        return f"version: `{target} --version` exited {proc.returncode}{suffix}\n", 1

    # Importable module with a __version__ attribute (e.g. ``version xonsh``).
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", target):
        import importlib

        try:
            mod = importlib.import_module(target)
        except Exception as exc:  # noqa: BLE001
            return f"version: `{target}` is not a command on PATH and could not be imported ({exc})\n", 1
        ver = getattr(mod, "__version__", None)
        if ver is None:
            return f"version: module `{target}` has no `__version__` attribute\n", 1
        return f"{target} {ver}\n", 0

    return f"version: `{target}` is not a command on PATH and is not an importable module\n", 1


def _which_line(name):
    """Compute the output for the ``which`` builtin as a plain string.

    A built-in name resolves as a built-in (hybrid: path-as-builtin plus, for
    ``version``, the Assistant version number and a pointer to the shared help
    menu). Anything else is delegated to the real ``which`` on PATH.
    Returns ``(text, rc)``.
    """
    if not name:
        return "Usage: which <name>\n", 1

    # Built-in command: resolve it as a built-in (cohesive with version/assist).
    if name in BUILTIN_COMMANDS:
        lines = [f"{name} -> built-in command (Assistant)"]
        if name == "version":
            try:
                ver = _assistant_version()
            except Exception:  # noqa: BLE001
                ver = "unknown"
            lines.append(f"version {ver}")
            lines.append("See the shared help menu: `version --help`, `which version --help`, or `assistant version --help`.")
        return "\n".join(lines) + "\n", 0

    # Not a built-in: delegate to the real `which` binary on PATH.
    exe = shutil.which("which")
    if exe is None:
        return f"which: `{name}` is not a built-in and no `which` utility was found on PATH\n", 1
    try:
        proc = subprocess.run([exe, name], capture_output=True, text=True, timeout=15)
    except Exception as exc:  # noqa: BLE001
        return f"which: failed to run `which {name}`: {exc}\n", 1
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode == 0 and out:
        return f"{out}\n", 0
    msg = err or (f"`{name}` was not found" if proc.returncode else out)
    return f"which: {msg}\n", 1


def _expand_builtin_invocation(name, sub_args):
    """Expand a built-in invocation into a plain string for ``echo`` composition.

    ``echo which version`` behaves like ``echo $(which version)``. Only the
    pure-output built-ins (``version``, ``which``) are expanded; any other
    leading token is returned verbatim so ``echo`` keeps its literal behavior
    and never triggers a side-effectful built-in. Returns ``(text, rc)``.
    """
    if name == "version":
        return _version_line(sub_args[0] if sub_args else None)
    if name == "which":
        return _which_line(sub_args[0] if sub_args else "")
    text = " ".join([name] + [str(a) for a in sub_args])
    return (text + "\n") if text else "", 0


def which_version(args, stdin=None):
    """Show the Assistant version, a command's version, or a module's version."""
    if args and args[0] in ("-h", "--help"):
        print(VERSION_HELP)
        return 0
    target = args[0] if args else None
    text, rc = _version_line(target)
    print(text, end="")
    return rc


def which_builtin(args, stdin=None):
    """Resolve a command or built-in name (hybrid for ``which version``)."""
    if args and args[0] in ("-h", "--help"):
        print(WHICH_HELP)
        return 0
    name = args[0] if args else ""
    text, rc = _which_line(name)
    print(text, end="")
    return rc


def cd_builtin(args, stdin=None, cmd_name="cd"):
    """Change directory with a same-directory "shame protocol" guardrail.

    ``cd`` into the directory you are already in does NOT move — it re-affirms
    (via a System directive) that the agent exists inside the files and working
    directory it is in, and should work there before moving. Any other target
    delegates to xonsh's native ``cd`` (PWD/OLDPWD/dirstack intact).

    Registered as a raw builtin so quoted paths (``cd "/path with spaces"``)
    are tokenized quote-aware via ``shlex`` rather than split naively.
    """
    if not isinstance(cmd_name, str):
        cmd_name = "cd"
    raw = " ".join(str(a) for a in args) if isinstance(args, (list, tuple)) else (str(args) if args is not None else "")
    if raw.strip() in ("-h", "--help"):
        print(CD_HELP)
        return 0

    import os
    import shlex

    from xonsh.dirstack import cd as _xonsh_cd

    try:
        tokens = shlex.split(expand_envvars(raw))
    except ValueError:  # noqa: PERF203 - unbalanced quotes; fall back to naive split
        tokens = raw.split()

    # Flags / dirstack ops (`cd -`, `cd +2`, `cd -L`): defer to xonsh's native cd.
    if not tokens or tokens[0].startswith("-"):
        return _xonsh_cd(tokens, stdin=stdin)

    target = tokens[0]
    try:
        new_dir = os.path.abspath(os.path.expanduser(target))
    except Exception:  # noqa: BLE001 - let xonsh's native cd surface the error
        return _xonsh_cd(tokens, stdin=stdin)

    current = os.path.abspath(str(XSH.env.get("PWD") or os.getcwd()))
    if new_dir == current:
        print(SHAME_PROTOCOL_DIRECTIVE)
        return 0

    return _xonsh_cd(tokens, stdin=stdin)


def python_builtin(args, stdin=None, cmd_name="python"):
    """Run Python in-process; fall back to the real interpreter for scripts/modules.

    ``python -c '<code>'`` executes the code directly in this xonsh/Python
    session (no subprocess spawn). Other forms (``python script.py``,
    ``python -m mod``) run under the real interpreter so files and stdlib
    behave exactly as they would from a terminal.

    Registered as a raw builtin so quoted code (``python -c 'print(1)'``) is
    tokenized quote-aware via ``shlex`` rather than split naively.
    """
    if not isinstance(cmd_name, str):
        cmd_name = "python"
    raw = " ".join(str(a) for a in args) if isinstance(args, (list, tuple)) else (str(args) if args is not None else "")
    if raw.strip() in ("-h", "--help"):
        print(PYTHON_HELP)
        return 0

    import shlex

    try:
        tokens = shlex.split(raw)
    except ValueError:  # noqa: PERF203 - unbalanced quotes; fall back to naive split
        tokens = raw.split()

    # In-process one-liner: `python -c '<code>'`.
    if len(tokens) >= 2 and tokens[0] == "-c":
        code = " ".join(tokens[1:])
        ctx = XSH.ctx if isinstance(XSH.ctx, dict) else dict(XSH.ctx)
        try:
            exec(compile(code, "<python-builtin>", "exec"), ctx)
        except Exception as exc:  # noqa: BLE001 - surface the Python error
            print(f"python: {type(exc).__name__}: {exc}")
            return 1
        return 0

    # Other forms: delegate to the real interpreter.
    pyexec = sys.executable or shutil.which("python") or "python"
    try:
        proc = subprocess.run([pyexec] + tokens, capture_output=True, text=True)
    except Exception as exc:  # noqa: BLE001
        print(f"python: failed to launch interpreter: {exc}")
        return 1
    if proc.stdout:
        sys.stdout.write(proc.stdout)
    if proc.stderr:
        sys.stderr.write(proc.stderr)
    return int(proc.returncode or 0)
BUILTIN_COMMANDS = {
    "help": {
        "fn": show_help,
        "description": "I'll show you how to use a built-in command, or list all of them. Type ``help help`` for the full rundown.",
        "usage": "Usage: help [command]",
    },
    "config": {
        "fn": configure_settings,
        "description": "I can help you view or edit Assistant's configuration. Type ``help config`` for usage details.",
        "usage": "Usage: config",
    },
    "memory": {
        "fn": interact_memory,
        "description": "I can help you store and recall information. Type ``help memory`` to learn how.",
        "usage": MEMORY_HELP,
    },
    "traces": {
        "fn": traces_fn,
        "description": "I'll show you our past conversations. Type ``help traces`` for usage details.",
        "usage": TRACES_HELP,
    },
    "reset": {
        "fn": reset_conversation,
        "description": "I'll clear our current conversation so we can start fresh. Type ``help reset`` for details.",
        "usage": "Usage: reset",
    },
    "context": {
        "fn": manage_context,
        "description": "I can manage our conversation context to keep things focused. Type ``help context`` to learn how.",
        "usage": "Usage: context <compact|compress|summarize|sum|comp> [full|layer N]",
    },
    "assistant": {
        "fn": assist,
        "description": "I'm your main interface — I can show the version, show help, or switch models. Type ``help assistant`` for details.",
        "usage": "Usage: assistant [SUBCOMMAND]",
    },
    "assist": {
        "fn": assist,
        "description": "I'm your main interface — I can show the version, show help, or switch models. Type ``help assist`` for details.",
        "usage": "Usage: assist [SUBCOMMAND]",
    },
    "?": {
        "fn": question,
        "description": "I'll answer a quick question right here. Type ``help ?`` to learn how, or just ask me.",
        "usage": "Usage: ? <question>",
    },
    "listen": {
        "fn": capture_speech_input,
        "description": "I can listen for speech input. Type ``help listen`` to learn how, or just ask me to listen.",
        "usage": "Usage: listen [start|stop|INT]",
    },
    "say": {
        "fn": synthesize_speech,
        "description": "I can speak things out loud. Type ``help say`` for details, or just tell me what to say.",
        "usage": "Usage: say [stop|STRING...]",
    },
    "shush": {
        "fn": stop_speaking,
        "description": "I'll stop any speech playback right away. Type ``help shush`` for details.",
        "usage": SHUSH_HELP,
    },
    "echo": {
        "fn": interpret,
        "raw": True,
        "description": "I'll evaluate an expression and show you the result. Type ``help echo`` to learn the options.",
        "usage": INTERPRET_HELP("echo"),
    },
    "interpret": {
        "fn": interpret,
        "raw": True,
        "description": "I'll evaluate an expression and show you what it produces. Type ``help interpret`` for details.",
        "usage": INTERPRET_HELP("interpret"),
    },
    "print": {
        "fn": interpret,
        "raw": True,
        "description": "I'll print what an expression evaluates to. Type ``help print`` for details.",
        "usage": INTERPRET_HELP("print"),
    },
    "printenv": {
        "fn": _click_builtin(print_environment),
        "description": "I'll show you the value of an environment variable. Type ``help printenv`` for usage details.",
        "usage": PRINTENV_HELP,
    },
    "pwd": {
        "fn": print_working_directory,
        "description": "I'll show you which directory we're in. Type ``help pwd`` for options.",
        "usage": PWD_HELP,
    },
    "version": {
        "fn": which_version,
        "description": "I'll show you the Assistant version, or a command's version. Type ``help version`` for details.",
        "usage": VERSION_HELP,
    },
    "which": {
        "fn": which_builtin,
        "description": "I'll find a command on your PATH, or resolve an Assistant built-in. Type ``help which`` for details.",
        "usage": WHICH_HELP,
    },
    "cd": {
        "fn": cd_builtin,
        "raw": True,
        "description": "I'll change our working directory. Type ``help cd`` for options.",
        "usage": CD_HELP,
    },
    "python": {
        "fn": python_builtin,
        "raw": True,
        "description": "I'll run Python right here, or under the real interpreter for scripts. Type ``help python`` for details.",
        "usage": PYTHON_HELP,
    },
    "python3": {
        "fn": python_builtin,
        "raw": True,
        "description": "I'll run Python 3 right here, or under the real interpreter for scripts. Type ``help python3`` for details.",
        "usage": PYTHON_HELP,
    },
    "clear": {
        "fn": clear_screen,
        "description": "I'll clear your terminal screen. Type ``help clear`` for details.",
        "usage": CLEAR_HELP,
    },
}
