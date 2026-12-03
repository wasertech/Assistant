#! /usr/bin/env python3

import warnings

warnings.filterwarnings(
    "ignore",
    message="No relevant docs were retrieved using the relevance score threshold 0.85",
)

import os
import sys
import enum
import argparse
import builtins
import signal


# Builtin command names that should be treated as commands, not files.
# Keep in sync with assistant.shell.core.builtin.util.BUILTIN_COMMANDS keys.
_BUILTIN_NAMES = frozenset({
    "help", "config", "memory", "traces", "reset", "context",
    "assistant", "listen", "say", "clear", "which", "pwd", "echo", "interpret", "printenv", "shush",
})

# Patch Execer.parse BEFORE any imports that might create Execer instances.
# This must be imported early so that ALL Execer instances get the transformation.
# For fast-path (non-interactive), we skip this import entirely since ?() syntax
# is not used in single-command mode.
def _patch_execer_parse():
    """Patch Execer.parse to handle ?() and ?[] syntax."""
    import assistant.shell.core.interface.user.prompt.toolkit.operators  # noqa: E402


def ignore_sigtstp():
    signal.signal(signal.SIGTSTP, signal.SIG_IGN)


def get_setup_wizard():
    """Lazy load setup wizard to avoid importing it at startup."""
    from assistant.setup_wizard import run_setup_wizard

    return run_setup_wizard


class XonshMode(enum.Enum):
    single_command = 0
    script_from_file = 1
    script_from_stdin = 2
    interactive = 3


def get_setproctitle():
    """Proxy function for loading process title"""
    try:
        from setproctitle import setproctitle as spt
    except (ImportError, ModuleNotFoundError):
        return
    return spt


def path_argument(s):
    """Return a path only if the path is actually legal (file or directory)

    This is very similar to argparse.FileType, except that it doesn't return
    an open file handle, but rather simply validates the path."""

    s = os.path.abspath(os.path.expanduser(s))
    if not os.path.exists(s):
        msg = f"{s!r} must be a valid path to a file or directory"
        raise argparse.ArgumentTypeError(msg)
    return s


def _build_parser():
    """Build the argument parser. No heavy imports."""
    import argparse

    p = argparse.ArgumentParser(
        description="Assistant: a clever shell for your system", add_help=False
    )
    p.add_argument(
        "-h",
        "--help",
        dest="help",
        action="store_true",
        default=False,
        help="Show help and exit.",
    )
    p.add_argument(
        "-V",
        "--version",
        dest="version",
        action="store_true",
        default=False,
        help="Show version information and exit.",
    )
    p.add_argument(
        "-c",
        help="Run a single command and exit.",
        dest="command",
        required=False,
        default=None,
    )
    # p.add_argument(
    #     "-i",
    #     "--interactive",
    #     help="Force running in interactive mode.",
    #     dest="force_interactive",
    #     action="store_true",
    #     default=False,
    # )
    # p.add_argument(
    #     "-l",
    #     "--login",
    #     help="Run as a login shell.",
    #     dest="login",
    #     action="store_true",
    #     default=False,
    # )
    # p.add_argument(
    #     "--rc",
    #     help="RC files to load.",
    #     dest="rc",
    #     nargs="+",
    #     type=path_argument,
    #     default=None,
    # )
    # p.add_argument(
    #     "--no-rc",
    #     help="Do not load any rc files.",
    #     dest="norc",
    #     action="store_true",
    #     default=False,
    # )
    # p.add_argument(
    #     "--no-script-cache",
    #     help="Do not cache scripts as they are run.",
    #     dest="scriptcache",
    #     action="store_false",
    #     default=True,
    # )
    # p.add_argument(
    #     "--cache-everything",
    #     help="Use a cache, even for interactive commands.",
    #     dest="cacheall",
    #     action="store_true",
    #     default=False,
    # )
    # p.add_argument(
    #     "-D",
    #     dest="defines",
    #     help="Define an environment variable, in the form of "
    #     "-DNAME=VAL. May be used many times.",
    #     metavar="ITEM",
    #     action="append",
    #     default=None,
    # )
    # p.add_argument(
    #     "--shell-type",
    #     help="What kind of shell should be used. "
    #     "Possible options: readline, prompt_toolkit, random. "
    #     "Warning! If set this overrides $SHELL_TYPE variable.",
    #     dest="shell_type",
    #     choices=tuple(Shell.shell_type_aliases.keys()),
    #     default=None,
    # )

    p.add_argument(
        "--no-execute",
        help="Parse and compile the code but do not execute it. "
        "Exit non-zero on errors.",
        dest="no_execute",
        action="store_true",
        default=False,
    )
    p.add_argument(
        "-l",
        "--login",
        help="Run as a login shell.",
        dest="login",
        action="store_true",
        default=False,
    )
    p.add_argument(
        "--rc",
        help="The rc files to load. These may be either xonsh/nl files "
        "or directories containing them.",
        dest="rc",
        nargs="+",
        type=path_argument,
        default=None,
    )
    p.add_argument(
        "--no-rc",
        help="Do not load any rc files. --rc will be ignored if --no-rc is set.",
        dest="norc",
        action="store_true",
        default=False,
    )
    p.add_argument(
        "--no-env",
        help="Do not inherit parent environment variables.",
        dest="inherit_env",
        action="store_false",
        default=True,
    )
    p.add_argument(
        "--no-script-cache",
        help="Do not cache scripts as they are run.",
        dest="scriptcache",
        action="store_false",
        default=True,
    )
    p.add_argument(
        "--cache-everything",
        help="Use a cache, even for interactive commands.",
        dest="cacheall",
        action="store_true",
        default=False,
    )
    p.add_argument(
        "-D",
        "--defines",
        help="Define an environment variable, in the form of -DVAR=VAL or "
        "inherit existing variable with -DVAR. May be used many times.",
        dest="defines",
        metavar="ITEM",
        action="append",
        default=None,
    )
    from xonsh.shell import Shell

    p.add_argument(
        "-st",
        "--shell-type",
        help="What kind of shell should be used. "
        f"Possible options: {', '.join(Shell.shell_type_aliases)}. "
        "Warning! If set this overrides $SHELL_TYPE variable.",
        dest="shell_type",
        choices=tuple(Shell.shell_type_aliases.keys()),
        metavar="SHELL_TYPE",
        default=None,
    )
    p.add_argument(
        "--timings",
        help="Prints timing information before the prompt is shown. "
        "This is useful while tracking down performance issues "
        "and investigating startup times.",
        dest="timings",
        action="store_true",
        default=None,
    )
    # p.add_argument(
    #     "--start-services",
    #     action="store_true",
    #     help="Start the Docker services.",
    # )
    p.add_argument(
        "-C",
        "--config",
        default=None,
        help="Path to config file (default: ~/.assistant/config.toml)",
    )
    p.add_argument(
        "-n",
        "--no-intro",
        action="store_true",
        default=False,
        help="Skip the intro message (model warmup).",
    )
    p.add_argument(
        "-i",
        "--interactive",
        action="store_true",
        default=False,
        help="Force interactive mode even when stdin is not a terminal.",
    )
    p.add_argument(
        "file",
        metavar="script-file",
        help="If present, execute the script in script-file or (if not present) execute as a command"
        " and exit.",
        nargs="?",
        default=None,
    )
    p.add_argument(
        "args",
        metavar="args",
        help="Additional arguments to the script (or command) specified "
        "by script-file.",
        nargs=argparse.REMAINDER,
        default=[],
    )
    p.add_argument(
        "--save-origin-env",
        action="store_true",
        help="Save origin environment variables before running assistant. "
        "Use --load-origin-env to run assistant with saved origin environment.",
    )
    p.add_argument(
        "--load-origin-env",
        action="store_true",
        help="Load origin environment variables that were saved before running "
        "assistant by using --save-origin-env",
    )
    return p


# ---------------------------------------------------------------------------
# Full initialization path
# ---------------------------------------------------------------------------


def _pprint_displayhook(value):
    """Full displayhook with syntax highlighting."""
    if value is None:
        return
    builtins._ = None
    import xonsh.procs.pipelines as xpp
    from xonsh.lib.pretty import pretty
    from xonsh.built_ins import XSH
    from xonsh.platform import HAS_PYGMENTS
    from xonsh.lib.lazyimps import pygments, pyghooks
    from xonsh.tools import print_color

    if isinstance(value, xpp.HiddenCommandPipeline):
        builtins._ = value
        return
    env = XSH.env
    printed_val = None
    if env.get("PRETTY_PRINT_RESULTS"):
        printed_val = pretty(value)
    if not isinstance(printed_val, str):
        printed_val = repr(value)
    if HAS_PYGMENTS and env.get("COLOR_RESULTS"):
        tokens = list(pygments.lex(printed_val, lexer=pyghooks.XonshLexer()))
        end = "" if env.get("SHELL_TYPE") == "prompt_toolkit" else "\n"
        print_color(tokens, end=end)
    else:
        print(printed_val)
    builtins._ = value


def _get_rc_files(shell_kwargs, args, env):
    rc_cli = shell_kwargs.get("rc")
    if shell_kwargs.get("norc") or args.mode != XonshMode.interactive:
        return (), ()
    if rc_cli:
        rc = tuple(r for r in rc_cli if os.path.isfile(r))
        rcd = tuple(r for r in rc_cli if os.path.isdir(r))
        return rc, rcd
    rc = env.get("XONSHRC")
    rcd = env.get("XONSHRC_DIR")
    return rc, rcd


def _load_rc_files(shell_kwargs, args, env, execer, ctx):
    from xonsh.events import events
    from xonsh.environ import xonshrc_context
    from xonsh.built_ins import XSH

    events.on_pre_rc.fire()
    login = shell_kwargs.get("login", True)
    rc, rcd = _get_rc_files(shell_kwargs, args, env)
    XSH.rc_files = xonshrc_context(
        rcfiles=rc, rcdirs=rcd, execer=execer, ctx=ctx, env=env, login=login
    )
    events.on_post_rc.fire()


def _autoload_xontribs(env):
    from xonsh.events import events
    from xonsh.xontribs import auto_load_xontribs_from_entrypoints

    events.on_timingprobe.fire(name="pre_xontribs_autoload")
    disabled = env.get("XONTRIBS_AUTOLOAD_DISABLED", False)
    if disabled is True:
        return
    blocked_xontribs = disabled or ()
    auto_load_xontribs_from_entrypoints(
        blocked_xontribs, verbose=bool(env.get("XONSH_DEBUG", False))
    )
    events.on_xontribs_loaded.fire()
    events.on_timingprobe.fire(name="post_xontribs_autoload")


NL_RC_EXTENSIONS = (".nl", ".nlp")


def _is_nl_rc_file(path):
    return os.path.isfile(path) and path.lower().endswith(NL_RC_EXTENSIONS)


def _read_nl_rc_block(path):
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read().strip()
    except OSError:
        return ""
    if not text:
        return ""
    return f"NL RC ({path}):\n{text}"


def _collect_nl_rc(shell_kwargs):
    """Gather Assistant NL rc files (*.nl / *.nlp) into standing context.

    Mirrors _get_rc_files semantics: --no-rc -> none; explicit --rc P... ->
    only .nl/.nlp among those paths/dirs; otherwise -> default assistant dir.
    Result (single text block, "" when empty) is stored on XSH.nl_rc and
    injected into the agent system prompt by assistant.agent.
    """
    if shell_kwargs.get("norc"):
        return ""
    entries = list(shell_kwargs.get("rc") or ())
    if not entries:
        from assistant import DEFAULT_CONFIG_PATH

        entries = [os.path.dirname(DEFAULT_CONFIG_PATH)]
    blocks = []
    for entry in entries:
        if _is_nl_rc_file(entry):
            block = _read_nl_rc_block(entry)
            if block:
                blocks.append(block)
        elif os.path.isdir(entry):
            for name in sorted(os.listdir(entry)):
                path = os.path.join(entry, name)
                if _is_nl_rc_file(path):
                    block = _read_nl_rc_block(path)
                    if block:
                        blocks.append(block)
    return "\n\n".join(blocks)


def _apply_assistant_default_prompt():
    """Apply Assistant's ``?`` trailing prompt symbol over xonsh's stock ``@``.

    Only applied when the user has NOT customized their prompt (the PROMPT
    template is still the xonsh default), so rc files / xontribs (e.g.
    starship) always win.  The ``user@hostname`` separator ``@`` is left
    untouched — only the trailing prompt symbol (prompt_end) becomes ``?``.
    """
    from xonsh.built_ins import XSH
    from xonsh.prompt.base import DEFAULT_PROMPT

    env = getattr(XSH, "env", None)
    if env is None:
        return
    if env.get("PROMPT") != DEFAULT_PROMPT:
        return  # user customized prompt (rc/xontrib, e.g. starship) — leave alone
    fields = env.get("PROMPT_FIELDS")
    if fields is None or fields.get("prompt_end", "@") != "@":
        return
    fields["prompt_end"] = "?"


def _install_assistant_shell(execer, ctx, no_intro):
    """Install AssistantShell over xonsh's shell; degrade gracefully without prompt_toolkit."""
    from xonsh.built_ins import XSH

    try:
        from assistant.shell.core.interface.user.prompt.toolkit.shell import AssistantShell
    except ImportError as exc:
        print(
            f"Warning: the Assistant REPL requires prompt_toolkit ({exc}). "
            "Continuing with xonsh's built-in shell.",
            file=sys.stderr,
        )
        return False
    XSH.shell.shell = AssistantShell(execer=execer, ctx=ctx, no_intro=no_intro)
    return True


def start_services(shell_kwargs, args, pre_env=None):
    """Starts up the essential services in the proper order."""
    if pre_env is None:
        pre_env = {}

    from xonsh.events import events
    from xonsh.execer import Execer
    from xonsh.built_ins import XSH
    from xonsh.imphooks import install_import_hooks
    from xonsh.shell import Shell
    from xonsh.tools import to_bool_or_int

    ctx = shell_kwargs.get("ctx", {})
    debug = to_bool_or_int(os.getenv("XONSH_DEBUG", "0"))
    events.on_timingprobe.fire(name="pre_execer_init")
    execer = Execer(
        filename="<stdin>",
        debug_level=debug,
        scriptcache=shell_kwargs.get("scriptcache", True),
        cacheall=shell_kwargs.get("cacheall", False),
    )
    events.on_timingprobe.fire(name="post_execer_init")
    events.on_timingprobe.fire(name="pre_xonsh_session_load")
    XSH.load(
        ctx=ctx,
        execer=execer,
        inherit_env=shell_kwargs.get("inherit_env", True),
        save_origin_env=args.save_origin_env,
    )
    events.on_timingprobe.fire(name="post_xonsh_session_load")

    install_import_hooks(execer)

    env = XSH.env
    for k, v in pre_env.items():
        env[k] = v

    _load_rc_files(shell_kwargs, args, env, execer, ctx)
    if not shell_kwargs.get("norc"):
        _autoload_xontribs(env)

    _apply_assistant_default_prompt()
    XSH.nl_rc = _collect_nl_rc(shell_kwargs)

    no_intro = shell_kwargs.pop("no_intro", False)
    XSH.shell = Shell(execer=execer, **shell_kwargs)
    events.on_timingprobe.fire(name="post_shell_create")
    events.on_timingprobe.fire(name="pre_assistant_shell_init")
    _install_assistant_shell(execer, ctx, no_intro)
    events.on_timingprobe.fire(name="post_assistant_shell_init")
    ctx["__name__"] = "__main__"

    _lang = env.get("LANG", os.environ.get("LANG", "en_EN.UTF-8")).split(".")[0]
    _lang_parts = _lang.split("_")
    env["I18N"] = _lang_parts[0]
    env["L10N"] = _lang_parts[1] if len(_lang_parts) > 1 else _lang_parts[0]
    env["XONSH_SUBPROC_CMD_RAISE_ERROR"] = False
    env["XONSH_APPEND_NEWLINE"] = False
    env["XONSH_SHOW_COMPLETIONS"] = True
    env["XONSH_AUTOPAIR"] = False
    env["COMPLETIONS_CONFIRM"] = False
    env["COMPLETION_IN_THREAD"] = True
    env["UPDATE_COMPLETIONS_ON_KEYPRESS"] = True
    env["TITLE"] = "{current_job:{} | }{user}@{hostname}: {cwd} | Assistant"

    return env


def premain(argv=None):
    """Setup for main xonsh entry point. Returns parsed arguments."""
    if argv is None:
        argv = sys.argv[1:]

    # Determine mode early, before any heavy imports
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.help:
        parser.print_help()
        parser.exit()
    if args.version:
        from assistant.version import print_version

        print_version()
        sys.exit(0)
    if args.no_execute:
        from xonsh.checker.cli import check_no_execute

        sys.exit(check_no_execute(args))

    # Determine mode
    shell_kwargs = {
        "shell_type": args.shell_type,
        "completer": False,
        "login": False,
        "scriptcache": args.scriptcache,
        "cacheall": args.cacheall,
        "ctx": {},
    }
    if args.login:
        shell_kwargs["login"] = True
    if args.norc:
        shell_kwargs["norc"] = True
    elif args.rc:
        shell_kwargs["rc"] = args.rc
    shell_kwargs["inherit_env"] = args.inherit_env

    if args.command is not None:
        args.mode = XonshMode.single_command
        shell_kwargs["shell_type"] = "none"
        xonsh_mode = "single_command"
    elif args.file is not None and args.file in _BUILTIN_NAMES:
        args.mode = XonshMode.single_command
        args.command = " ".join([args.file] + args.args)
        shell_kwargs["shell_type"] = "none"
        xonsh_mode = "single_command"
    elif args.file is not None:
        args.mode = XonshMode.script_from_file
        shell_kwargs["shell_type"] = "none"
        xonsh_mode = "script_from_file"
    elif not sys.stdin.isatty() and not args.interactive:
        args.mode = XonshMode.script_from_stdin
        shell_kwargs["shell_type"] = "none"
        xonsh_mode = "script_from_stdin"
    else:
        args.mode = XonshMode.interactive
        shell_kwargs["completer"] = True
        shell_kwargs["login"] = True
        xonsh_mode = "interactive"

    # Assistant's interactive REPL only supports prompt_toolkit; xonsh parity
    # still accepts the other shell types (see -st/--shell-type).
    if args.mode == XonshMode.interactive and args.shell_type is not None:
        from xonsh.shell import Shell, has_prompt_toolkit

        _resolved = Shell.shell_type_aliases.get(args.shell_type, args.shell_type)
        if _resolved != "prompt_toolkit" and has_prompt_toolkit():
            # TODO(shell-type): Assistant's interactive REPL only supports prompt_toolkit; implement readline/dumb/random backends later.
            print(
                f"Warning: --shell-type {args.shell_type!r} is not supported by Assistant yet; "
                "falling back to prompt_toolkit (Assistant REPL).",
                file=sys.stderr,
            )
            shell_kwargs["shell_type"] = None  # best -> prompt_toolkit

    pre_env = {
        "XONSH_MODE": xonsh_mode,
        # Truthful interactivity flag (xonsh's own premain does the same):
        # non-interactive CLI modes must not inherit xonsh's built-in default
        # of True, or interactive-only guards (context, assist) misbehave.
        "XONSH_INTERACTIVE": xonsh_mode == "interactive",
    }

    # Load -DVAR=VAL / -DVAR defines (xonsh parity).
    if args.defines is not None:
        from xonsh.environ import os_environ
        from xonsh.lib.string import unquote

        for _item in args.defines:
            var = _item.split("=", 1)
            if len(var) == 2:
                var, val = var
                pre_env[var] = unquote(val)
            elif len(var) == 1:
                var = var[0]
                if var in os_environ:
                    pre_env[var] = os_environ[var]
                elif os_environ.get("XONSH_DEBUG", "0") != "0":
                    print(
                        f"Variable {var!r} is not defined in origin environment.",
                        file=sys.stderr,
                    )

    # Full initialization path (all modes)
    from xonsh.timings import setup_timings

    setup_timings(argv)

    setproctitle = get_setproctitle()
    if setproctitle is not None:
        setproctitle(" ".join(["xonsh"] + argv))

    sys.displayhook = _pprint_displayhook

    from assistant.config import get_config

    config_path = getattr(args, "config", None)
    cfg = (
        get_config(force_reload=True, path=config_path) if config_path else get_config()
    )

    if args.mode == XonshMode.interactive and not cfg.exists():
        wizard = get_setup_wizard()
        if not wizard(config_path):
            print("Setup cancelled or failed. Exiting.")
            sys.exit(1)

    if args.load_origin_env:
        from xonsh.environ import load_origin_env_from_file

        origin_env = load_origin_env_from_file()
        os.environ.clear()
        os.environ.update(origin_env)

    start_services(shell_kwargs, args, pre_env=pre_env)
    return args


def main(argv=None):
    result = premain(argv)
    # premain always returns args; run main_assistant
    sys.exit(main_assistant(result))


def main_assistant(args):
    from xonsh.built_ins import XSH
    from xonsh.events import events
    from xonsh.platform import ON_WINDOWS
    from xonsh.xonfig import print_welcome_screen
    from xonsh import main as xmain
    from assistant.codecache import run_script_with_cache, run_code_with_cache

    if not ON_WINDOWS:

        def func_sig_ttin_ttou(n, f):
            pass

        signal.signal(signal.SIGTTIN, func_sig_ttin_ttou)
        signal.signal(signal.SIGTTOU, func_sig_ttin_ttou)
        # Force KeyboardInterrupt on SIGINT even when Event.wait() is blocked.
        # Python 3.14 does not deliver SIGINT to blocked Event.wait() when
        # the signal comes from an external source (terminal Ctrl+C).
        # A custom handler forces the KeyboardInterrupt to be raised.
        # Create a pipe for signal delivery workaround.
        # In Python 3.14, SIGINT from terminal Ctrl+C does NOT interrupt
        # time.sleep() or Event.wait(). We use a pipe + select approach:
        # the signal handler writes to the pipe, which wakes up select().
        _sigint_pipe_r, _sigint_pipe_w = os.pipe()

        def _force_sigint(n, f):
            try:
                os.write(_sigint_pipe_w, b"\x01")
            except OSError:
                pass

        signal.signal(signal.SIGINT, _force_sigint)

        # Pass pipe FDs and force_sigint handler to shell module for use in TTS playback
        from assistant.shell.core.interface.user.prompt.toolkit import shell as _shell_mod

        _shell_mod._sigint_pipe_r = _sigint_pipe_r
        _shell_mod._sigint_pipe_w = _sigint_pipe_w
        _shell_mod._force_sigint_handler = _force_sigint

    events.on_post_init.fire()

    # Re-verify after on_post_init - xonsh may override the handler
    # xonsh sets 'sys' as a builtin variable, so we use the module-level import
    if not ON_WINDOWS:
        _sigint_handler = signal.getsignal(signal.SIGINT)
        if _sigint_handler != _force_sigint:
            signal.signal(signal.SIGINT, _force_sigint)

    env = XSH.env
    shell = XSH.shell
    history = XSH.history

    exit_code = 0

    if shell and not env["XONSH_INTERACTIVE"]:
        shell.ctx.update({"exit": sys.exit})

    exc_info = None, None, None

    try:
        if args.mode == XonshMode.interactive:
            env["XONSH_INTERACTIVE"] = True
            ignore_sigtstp()
            if (
                env["XONSH_INTERACTIVE"]
                and not env["XONSH_SUPPRESS_WELCOME"]
                and sys.stdin.isatty()
                and not any(os.path.isfile(i) for i in env["XONSHRC"])
                and not any(os.path.isdir(i) for i in env["XONSHRC_DIR"])
            ):
                print_welcome_screen()
            events.on_pre_cmdloop.fire()
            shell_obj = shell.shell

            if not args.no_intro:
                # Non-blocking: show the prompt immediately; generate + speak
                # the intro concurrently in a background thread.
                shell_obj.start_warmup_bg()
            if shell_obj.is_debug:
                sys.stderr.write("[DEBUG] About to call cmdloop()\n")
                sys.stderr.flush()
            try:
                shell_obj.cmdloop()
            finally:
                events.on_post_cmdloop.fire()
        elif args.mode == XonshMode.single_command:
            # If the command is a builtin, call it directly (avoids xonsh parsing issues)
            _cmd_parts = args.command.split()
            _cmd_name = _cmd_parts[0] if _cmd_parts else ""
            _handled_builtin = False
            if _cmd_name in _BUILTIN_NAMES:
                try:
                    from assistant.shell.core.builtin.util import BUILTIN_COMMANDS

                    _cmd_info = BUILTIN_COMMANDS.get(_cmd_name)
                    if _cmd_info and _cmd_info.get("fn"):
                        _fn = _cmd_info["fn"]
                        _fn_args = _cmd_parts[1:] if len(_cmd_parts) > 1 else None
                        # Raw builtins (echo/interpret/...) receive the invoked
                        # name so ``assistant interpret -h`` shows "interpret".
                        if _cmd_info.get("raw"):
                            _result = _fn(_fn_args, cmd_name=_cmd_name)
                        else:
                            _result = _fn(_fn_args)
                        if isinstance(_result, int):
                            exit_code = _result
                        _handled_builtin = True
                except Exception as e:
                    if XSH.env.get("XONSH_DEBUG", False):
                        sys.stderr.write(f"[DEBUG] Builtin '{_cmd_name}' failed: {e}\n")
                    exit_code = 1
            if not _handled_builtin:
                try:
                    from assistant.shell.core.interface.user.prompt.toolkit.operators import _assistant_call, Message

                    shell.ctx["_assistant_call"] = _assistant_call
                    shell.ctx["Message"] = Message
                except Exception:
                    pass
                try:
                    exc_info = run_code_with_cache(
                        args.command.lstrip(),
                        "<string>",
                        shell.execer,
                        glb=shell.ctx,
                        mode="single",
                    )

                    if history is not None and history.last_cmd_rtn is not None:
                        exit_code = history.last_cmd_rtn
                except SyntaxError:
                    # Natural language input - route to NLP instead of failing
                    user_input = args.command.strip()
                    if hasattr(shell, "_route_to_nlp"):
                        try:
                            shell._route_to_nlp(user_input, history)
                        except Exception as e:
                            if XSH.env.get("XONSH_DEBUG", False):
                                sys.stderr.write(f"[DEBUG] _route_to_nlp failed: {e}\n")
                            exit_code = 1
                    else:
                        exit_code = 1

        elif args.mode == XonshMode.script_from_file:
            path = os.path.abspath(os.path.expanduser(args.file))
            if os.path.isdir(path):
                print(f"xonsh: {args.file}: Is a directory.")
                exit_code = 1
            elif os.path.exists(path) and os.path.isfile(path):
                sys.argv = [args.file] + args.args
                env.update(xmain.make_args_env())
                env["XONSH_SOURCE"] = path
                shell.ctx.update({"__file__": args.file, "__name__": "__main__"})
                script_dir = os.path.dirname(path)
                old_sys_path = sys.path.copy()
                sys.path.insert(0, script_dir)
                try:
                    exc_info = run_script_with_cache(
                        args.file, shell.execer, glb=shell.ctx, loc=None, mode="exec"
                    )
                finally:
                    sys.path[:] = old_sys_path
            else:
                user_input = " ".join([args.file] + args.args).strip()
                try:
                    exc_info = run_code_with_cache(
                        user_input,
                        "<string>",
                        shell.execer,
                        glb=shell.ctx,
                        mode="single",
                    )

                    if history is not None and history.last_cmd_rtn is not None:
                        exit_code = history.last_cmd_rtn
                except SyntaxError:
                    # Natural language input - route to NLP instead of failing
                    if hasattr(shell, "_route_to_nlp"):
                        try:
                            shell._route_to_nlp(user_input, history)
                        except Exception as e:
                            if XSH.env.get("XONSH_DEBUG", False):
                                sys.stderr.write(f"[DEBUG] _route_to_nlp failed: {e}\n")
                            exit_code = 1
                    else:
                        exit_code = 1

        elif args.mode == XonshMode.script_from_stdin:
            code = sys.stdin.read()
            exc_info = run_code_with_cache(
                code, "<stdin>", shell.execer, glb=shell.ctx, loc=None, mode="exec"
            )
    except KeyboardInterrupt:
        if XSH.env.get("XONSH_DEBUG", False):
            sys.stderr.write(
                "[DEBUG] KeyboardInterrupt caught in main_assistant outer handler\n"
            )
            sys.stderr.flush()
        if XSH.env.get("XONSH_HISTORY_SIGINT_FLUSH", True):
            try:
                XSH.history.flush()
            except Exception:
                pass
        exit_code = 130
    except SyntaxError:
        exit_code = 1
        debug_level = env.get("XONSH_DEBUG", 0)
        if debug_level == 0:
            from xonsh.tools import display_error_message

            display_error_message(sys.exc_info())
        else:
            exc_info = sys.exc_info()
    except SystemExit:
        exc_info = sys.exc_info()
    finally:
        if exc_info != (None, None, None):
            err_type, err, _ = exc_info
            if err_type is SystemExit:
                code = getattr(exc_info[1], "code", 0)
                if code is None:
                    exit_code = 0
                else:
                    exit_code = code
                    try:
                        exit_code = int(code)
                    except ValueError:
                        pass
                XSH.exit = exit_code
            else:
                exit_code = 1
                xmain.print_exception(None, exc_info)

        if isinstance(XSH.exit, int):
            exit_code = XSH.exit
        events.on_exit.fire(exit_code=exit_code)
        xmain.postmain(args)
    return exit_code
