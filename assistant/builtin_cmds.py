"""Implements a simple echo command for xonsh."""

import os
import re
import sys
import threading

import click

from xonsh.built_ins import XSH
# from xonsh.tools import unthreadable

from assistant.traces.cmd import TRACES_HELP, traces_fn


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


# TODO(builtin-display): reconcile builtin output display — pretty-printed Rich rendering for humans vs raw machine-readable stdout for pipes/tools/agents;
# current raw-markdown behavior is temporary until convergence on common ground satisfying both needs (interactive-vs-captured context detection).
def _log_plain(shell, content):
    """Print command output as plain text (no Assistant/Markdown framing).

    Builtin commands like ``memory search`` return data the assistant consumes
    (or the user reads directly); rendering it via ``log_response`` wraps it in
    an "Assistant" response banner, which is wrong for a command result. Plain
    stdout text keeps the output machine-consumable and the terminal clean.
    """
    print_fn = getattr(shell, "log_plain_output", None)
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
    """Print working directory.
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
    if raw in ("-h", "--help") or (not raw and ("-h" in str(args) or "--help" in str(args))):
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
        _log_plain(shell, output)
        return 0

    if args and args[0] in ("-v", "-V", "--version", "version"):
        from assistant import __version__
        # Here (in an interactive session), 
        # we should try to feed the string version
        # of Assistant to the LM has a system output
        # like when an error happens and we feed it to the LM
        # with the user input for context.
        # TODO: Implement LM response to version
        _log_plain(shell, f"Version {__version__}")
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
            _log_plain(shell, output)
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
                _log_plain(shell, "Stopped listening.")
                return 0
            else:
                n = int(args[0])
                _log_plain(shell, f"Listening for {n} sentences...")
                return 0
        except ValueError:
            _log_plain(shell, "Usage: `listen [OPTIONS]... [INT]...`")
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
            _log_plain(shell, output)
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
            _log_plain(shell, output)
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
            _log_plain(shell, f"# Error\n{result['error']}")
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
            _log_plain(shell, f"# Nothing heard\nTranscript: '{query}'")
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
            _log_plain(shell, output)
            return 0
        elif args[0] == "stop":
            shell.stop_speaking()
            _log_plain(shell, "stop")
            return 0, None
        else:
            text = " ".join(args)
            if not shell.kernel_interface.is_tts:
                shell.log_say_missing(text)
                return 0, None
            shell.say(text)
            return 0, None
    else:
        _log_plain(shell, "Usage: `say [OPTIONS]... [STRING]...`")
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
                _log_plain(shell, "Usage: memory --scope <global|project> [subcommand]")
                return 1
        elif first.startswith("--scope="):
            val = first.split("=", 1)[1]
            if val in ("global", "project"):
                scope = val
                args = args[1:]
            else:
                _log_plain(shell, "Usage: memory --scope <global|project> [subcommand]")
                return 1
        elif first == "scope" and len(args) >= 2 and args[1] in ("global", "project"):
            scope = args[1]
            args = args[2:]

    if not args or args[0] == "list":
        rows = memory.rows(scope=scope)
        if not rows:
            _log_plain(shell, "No memories stored.")
        else:
            n = min(len(rows), 10)
            total = memory.count(scope=scope)
            lines = [f"Newest {n} memories (of {total} total) [scope: {scope}]:"]
            for row in rows[:n]:
                rid = row.get("id")
                mem = row.get("content", "")
                display = mem[:120] + "..." if len(mem) > 120 else mem
                lines.append(f"  #{rid} {display}")
            _log_plain(shell, "\n".join(lines))
        return 0

    subcmd = args[0]

    if subcmd in ("-h", "--help", "help"):
        _log_plain(shell, MEMORY_HELP)
        return 0
    elif subcmd == "delete":
        if len(args) < 2:
            _log_plain(shell, "Usage: memory delete <rowid>")
            return 1
        try:
            rowid = int(args[1])
        except ValueError:
            _log_plain(shell, f"Invalid rowid: {args[1]}")
            return 1
        try:
            success = memory.delete(rowid, scope=scope)
        except Exception as e:
            _log_plain(shell, f"Memory delete error: {e}")
            return 1
        if success:
            _log_plain(shell, f"Deleted memory entry {rowid} [scope: {scope}].")
        else:
            _log_plain(shell, f"Memory entry {rowid} not found [scope: {scope}].")
        return 0
    elif subcmd == "search":
        if len(args) < 2:
            _log_plain(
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
                    _log_plain(shell, f"Invalid limit: {rest[i + 1]}")
                    return 1
                i += 2
                continue
            if tok == "--status" and i + 1 < len(rest):
                status = rest[i + 1]
                if status not in ("active", "archived", "all"):
                    _log_plain(shell, f"Invalid status: {status}")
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
                _log_plain(shell, f"Memory search error: {e}")
                return 1
            ql = query.lower()
            matched = [m for m in all_rows if not ql or ql in m.lower()]
            entries = [{"content": m} for m in matched]
        else:
            try:
                results = memory.search(query=query, limit=limit, scope=scope)
            except Exception as e:
                _log_plain(shell, f"Memory search error: {e}")
                return 1
            entries = results.get("results", [])
        if not entries:
            _log_plain(shell, "No matching memories found.")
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
            _log_plain(shell, "\n".join(lines))
        return 0
    elif subcmd == "add":
        if len(args) < 2:
            _log_plain(shell, "Usage: memory add <text>")
            return 1
        text = " ".join(args[1:])
        try:
            memory.add([{"role": "user", "content": text}], scope=scope)
        except Exception as e:
            _log_plain(shell, f"Memory add error: {e}")
            return 1
        _log_plain(shell, f"Memory added ({scope}): {text}")
        _log_plain(
            shell,
            f"Total memories [scope: {scope}]: {memory.count(scope=scope)}",
        )
        return 0
    elif subcmd == "count":
        _log_plain(
            shell, f"Total memories [scope: {scope}]: {memory.count(scope=scope)}"
        )
        return 0
    elif subcmd == "clear":
        try:
            memory.clear(scope=scope)
        except Exception as e:
            _log_plain(shell, f"Memory clear error: {e}")
            return 1
        _log_plain(shell, f"All memories cleared [scope: {scope}].")
        return 0
    else:
        _log_plain(shell, f"Unknown subcommand: {subcmd}\n\n{MEMORY_HELP}")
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
        _log_plain(shell, output)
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
        _log_plain(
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
                    _log_plain(
                        shell,
                        f"# Provider '{p_id}'\n\n- endpoint: `{ep}`\n- credential: `{cred if cred else '[empty]'}`",
                    )
                else:
                    _log_plain(shell, f"Provider '{p_id}' not found.")
                return 0
            elif len(remaining) == 0 or any(r in ("-h", "--help") for r in remaining):
                providers = cfg.raw.get("provider", {})
                if not providers:
                    _log_plain(shell, "No providers configured.")
                else:
                    lines = ["# Configured providers\n"]
                    for p_id, p_cfg in providers.items():
                        ep = p_cfg.get("endpoint", "N/A")
                        lines.append(f"- **{p_id}**: `{ep}`")
                    _log_plain(shell, "\n".join(lines))
                return 0
            elif len(remaining) >= 2:
                p_id = remaining[0]
                key = remaining[1]
                val = " ".join(remaining[2:]) if len(remaining) > 2 else ""
                cfg.set_value(["provider", p_id, key], val)
                _log_plain(shell, f"Updated provider '{p_id}': {key} = '{val}'")
            cfg.save()
            return 0

        elif subcmd == "agent":
            filtered = [r for r in remaining if r not in ("-h", "--help")]
            if len(filtered) == 1:
                a_id = filtered[0]
                a_cfg = cfg.raw.get("agent", {}).get(a_id)
                if a_cfg:
                    model = a_cfg.get("model", "N/A")
                    _log_plain(shell, f"# Agent '{a_id}'\n\n- model: `{model}`")
                else:
                    _log_plain(shell, f"Agent '{a_id}' not found.")
                return 0
            elif len(remaining) == 0 or any(r in ("-h", "--help") for r in remaining):
                agents = cfg.raw.get("agent", {})
                if not agents:
                    _log_plain(shell, "No agents configured.")
                else:
                    lines = ["# Configured agents\n"]
                    for a_id, a_cfg in agents.items():
                        model = a_cfg.get("model", "N/A")
                        lines.append(f"- **{a_id}**: model=`{model}`")
                    _log_plain(shell, "\n".join(lines))
                return 0
            elif len(remaining) >= 2:
                a_id = remaining[0]
                key = remaining[1]
                val = " ".join(remaining[2:]) if len(remaining) > 2 else ""
                cfg.set_value(["agent", a_id, key], val)
                _log_plain(shell, f"Updated agent '{a_id}': {key} = '{val}'")
            else:
                _log_plain(shell, "Usage: config agent <id> [key> <value>]")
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
                    _log_plain(shell, "\n".join(lines))
                else:
                    _log_plain(shell, f"Model '{m_id}' not found.")
                return 0
            elif len(remaining) == 0 or any(r in ("-h", "--help") for r in remaining):
                models = cfg.raw.get("model", {})
                if not models:
                    _log_plain(shell, "No models configured.")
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
                    _log_plain(shell, "\n".join(lines))
                return 0
            elif len(remaining) >= 2:
                m_id = remaining[0]
                key = remaining[1]
                val = " ".join(remaining[2:]) if len(remaining) > 2 else ""
                cfg.set_value(["model", m_id, key], val)
                _log_plain(shell, f"Updated model '{m_id}': {key} = '{val}'")
            else:
                _log_plain(shell, "Usage: config model <id> [key> <value>]")
                return 1

        elif subcmd == "completion":
            filtered = [r for r in remaining if r not in ("-h", "--help")]
            if len(filtered) == 1:
                key = filtered[0]
                val = cfg.raw.get("completion", {}).get(key)
                if val is not None:
                    _log_plain(shell, f"# completion.{key}\n\n`{val}`")
                else:
                    _log_plain(shell, f"Key '{key}' not found in completion.")
                return 0
            elif len(remaining) == 0 or any(r in ("-h", "--help") for r in remaining):
                comp = cfg.raw.get("completion", {})
                if not comp:
                    _log_plain(shell, "No completion settings.")
                else:
                    lines = ["# Completion settings\n"]
                    for k, v in comp.items():
                        lines.append(f"- **{k}**: `{v}`")
                    _log_plain(shell, "\n".join(lines))
                return 0
            elif len(remaining) >= 2:
                key = remaining[0]
                val = " ".join(remaining[1:]) if len(remaining) > 1 else ""
                cfg.set_value(["completion", key], val)
                _log_plain(shell, f"Updated completion: {key} = '{val}'")
            else:
                _log_plain(shell, "Usage: config completion <key> [value]")
                return 1

        elif subcmd == "execution":
            filtered = [r for r in remaining if r not in ("-h", "--help")]
            if len(filtered) == 1:
                key = filtered[0]
                val = cfg.raw.get("execution", {}).get(key)
                if val is not None:
                    _log_plain(shell, f"# execution.{key}\n\n`{val}`")
                else:
                    _log_plain(shell, f"Key '{key}' not found in execution.")
                return 0
            elif len(remaining) == 0 or any(r in ("-h", "--help") for r in remaining):
                exec_cfg = cfg.raw.get("execution", {})
                if not exec_cfg:
                    _log_plain(shell, "No execution settings.")
                else:
                    lines = ["# Execution settings\n"]
                    for k, v in exec_cfg.items():
                        lines.append(f"- **{k}**: `{v}`")
                    _log_plain(shell, "\n".join(lines))
                return 0
            elif len(remaining) >= 2:
                key = remaining[0]
                val = " ".join(remaining[1:]) if len(remaining) > 1 else ""
                cfg.set_value(["execution", key], val)
                _log_plain(shell, f"Updated execution: {key} = '{val}'")
            else:
                _log_plain(shell, "Usage: config execution <key> [value]")
                return 1

        elif subcmd == "web_search":
            filtered = [r for r in remaining if r not in ("-h", "--help")]
            if len(filtered) == 1:
                key = filtered[0]
                val = cfg.raw.get("web_search", {}).get(key)
                if val is not None:
                    _log_plain(shell, f"# web_search.{key}\n\n`{val}`")
                else:
                    _log_plain(shell, f"Key '{key}' not found in web_search.")
                return 0
            elif len(remaining) == 0 or any(r in ("-h", "--help") for r in remaining):
                ws = cfg.raw.get("web_search", {})
                if not ws:
                    _log_plain(shell, "No web_search settings.")
                else:
                    lines = ["# Web search settings\n"]
                    for k, v in ws.items():
                        lines.append(f"- **{k}**: `{v}`")
                    _log_plain(shell, "\n".join(lines))
                return 0
            elif len(remaining) >= 2:
                key = remaining[0]
                val = " ".join(remaining[1:]) if len(remaining) > 1 else ""
                cfg.set_value(["web_search", key], val)
                _log_plain(shell, f"Updated web_search: {key} = '{val}'")
            else:
                _log_plain(shell, "Usage: config web_search <key> [value]")
                return 1

        elif subcmd == "context":
            filtered = [r for r in remaining if r not in ("-h", "--help")]
            if len(filtered) == 1:
                key = filtered[0]
                val = cfg.raw.get("context", {}).get(key)
                if val is not None:
                    _log_plain(shell, f"# context.{key}\n\n`{val}`")
                else:
                    _log_plain(shell, f"Key '{key}' not found in context.")
                return 0
            elif len(remaining) == 0 or any(r in ("-h", "--help") for r in remaining):
                ctx = cfg.raw.get("context", {})
                if not ctx:
                    _log_plain(shell, "No context settings.")
                else:
                    lines = ["# Context settings\n"]
                    for k, v in ctx.items():
                        lines.append(f"- **{k}**: `{v}`")
                    _log_plain(shell, "\n".join(lines))
                return 0
            elif len(remaining) >= 2:
                key = remaining[0]
                val = " ".join(remaining[1:]) if len(remaining) > 1 else ""
                cfg.set_value(["context", key], val)
                _log_plain(shell, f"Updated context: {key} = '{val}'")
            else:
                _log_plain(shell, "Usage: config context <key> [value]")
                return 1

        elif subcmd == "voice":
            filtered = [r for r in remaining if r not in ("-h", "--help")]
            if len(filtered) == 1:
                key = filtered[0]
                val = cfg.raw.get("voice", {}).get(key)
                if val is not None:
                    _log_plain(shell, f"# voice.{key}\n\n`{val}`")
                else:
                    _log_plain(shell, f"Key '{key}' not found in voice.")
                return 0
            elif len(remaining) == 0 or any(r in ("-h", "--help") for r in remaining):
                vc = cfg.raw.get("voice", {})
                if not vc:
                    _log_plain(shell, "No voice settings.")
                else:
                    lines = ["# Voice settings\n"]
                    for k, v in vc.items():
                        lines.append(f"- **{k}**: `{v}`")
                    _log_plain(shell, "\n".join(lines))
                return 0
            elif len(remaining) >= 2:
                key = remaining[0]
                val = " ".join(remaining[1:]) if len(remaining) > 1 else ""
                cfg.set_value(["voice", key], val)
                _log_plain(shell, f"Updated voice: {key} = '{val}'")
            else:
                _log_plain(shell, "Usage: config voice <key> [value]")
                return 1
        else:
            _log_plain(shell, f"Unknown subcommand or insufficient arguments: {subcmd}")
            return 1

        cfg.save()
        get_config(force_reload=True)
        return 0

    except Exception as e:
        _log_plain(shell, f"Error updating config: {e}")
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
        _log_plain(shell, output)
        return 0

    lines = ["Available built-in commands:\n"]
    for name, info in BUILTIN_COMMANDS.items():
        lines.append(f"  {name:12s} {info['description']}")
    lines.append("\nType 'help <command>' for detailed usage.")
    lines.append("Natural language queries are processed by the AI agent.")
    _log_plain(shell, "\n".join(lines))
    return 0


def reset_conversation(args, stdin=None):
    """Reset the agent conversation context."""
    shell = XSH.shell.shell
    try:
        client = shell.kernel_interface.agent_client
        client.reset()
        _log_plain(shell, "Conversation context has been reset.")
    except Exception as e:
        _log_plain(shell, f"Error resetting context: {e}")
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


def context_fn(args, stdin=None):
    """Manually compact the conversation context."""
    shell = XSH.shell.shell
    if not XSH.env.get("XONSH_INTERACTIVE", False):
        # Interactive-only feature: compaction needs the live conversation of an active
        # Assistant session. From the ``assistant`` CLI (assistant.main) or any
        # non-interactive shell there is no conversation to compact.
        _log_plain(
            shell,
            "The 'context' command is only available inside an interactive Assistant session.\n"
            "It compacts the live conversation context of the agent you are talking to, so it has\n"
            "no meaning from the 'assistant' CLI (assistant.main) or a non-interactive shell.\n"
            "Start Assistant interactively (e.g. run 'assistant' in a terminal) and use it there.",
        )
        return 1
    ok, layer, error = _parse_context_args(args)
    if not ok:
        _log_plain(shell, f"  {error}")
        return 1
    try:
        client = shell.kernel_interface.agent_client
        result = client.compact(mode="full", layer=layer)
    except Exception as e:
        _log_plain(shell, f"Error compacting context: {e}")
        return 1
    if not isinstance(result, dict) or not result.get("ok"):
        message = result.get("message", "Compaction failed") if isinstance(result, dict) else "Compaction failed"
        _log_plain(shell, f"  {message}")
        return 1
    scope = f"layer {layer}" if layer is not None else "full"
    _log_plain(
        shell,
        f"  Context compacted ({scope}): {result['before_tokens']} -> {result['after_tokens']} tokens "
        f"({result['pct_before']}% -> {result['pct_after']}% of window, {result['tokens_freed']} freed)",
    )
    return 0


# TODO(mcp): built-in mcp/acp server command to expose Assistant to other agents
# TODO(ask): add `ask` builtin -> prompt_user() — question UI (questionnary/ptk/Rich) with question str, markdown context, single/multi-choice + free-text option (oh-my-pi style);
# shared exec paths with the `prompt_user` agent tool (assistant/tools.py) so the model can question the user and get an answer; last option lets the user type their own reply.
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
}
