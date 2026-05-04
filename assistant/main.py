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

# Patch Execer.parse BEFORE any imports that might create Execer instances.
# This must be imported early so that ALL Execer instances get the transformation.
# For fast-path (non-interactive), we skip this import entirely since ?() syntax
# is not used in single-command mode.
def _patch_execer_parse():
    """Patch Execer.parse to handle ?() and ?[] syntax."""
    import assistant.ptk_shell.operators  # noqa: E402




def ignore_sigtstp():
    signal.signal(signal.SIGTSTP, signal.SIG_IGN)


def get_setup_wizard():
    """Lazy load setup wizard to avoid importing it at startup."""
    from assistant.setup_wizard import run_setup_wizard

    return run_setup_wizard


def get_random_thinking_sentence():
    """Lazy load thinking sentences to avoid importing interface at startup."""
    from assistant.nlp.interface import get_random_thinking_sentence as fn

    return fn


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
    """Return a path only if the path is actually legal
    This is very similar to argparse.FileType, except that it doesn't return
    an open file handle, but rather simply validates the path."""

    s = os.path.abspath(os.path.expanduser(s))
    if not os.path.isfile(s):
        msg = "{0!r} must be a valid path".format(s)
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
    p.add_argument(
        "--timings",
        help="Prints timing information before the prompt is shown. "
        "This is useful while tracking down performance issues "
        "and investigating startup times.",
        dest="timings",
        action="store_true",
        default=None,
    )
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
    return p


# ---------------------------------------------------------------------------
# Ultra-fast path for simple subprocess commands
# ---------------------------------------------------------------------------

def _ultra_fast_path(args):
    """Execute a simple subprocess command directly without xonsh.

    This bypasses ALL xonsh initialization (imports, Execer, XSH, etc.)
    and uses subprocess.run() directly. Target: < 200ms total.

    Only handles simple commands like "echo hello world", "ls -la", etc.
    Does not handle xonsh-specific syntax ($VAR, ![], ?, pipes, redirects, etc.)
    """
    import subprocess

    # Build the command list
    if args.command is not None:
        cmd_parts = [args.command]
    elif args.file is not None:
        cmd_parts = [args.file] + args.args
    else:
        return None  # Not a simple command

    # Check if the command is simple (no xonsh-specific syntax)
    cmd_str = " ".join(cmd_parts)
    # Skip if command contains xonsh-specific syntax
    if any(c in cmd_str for c in ['$', '!', '?', '|', '>', '<', '&', ';', '`']):
        return None

    # Check if the first token is a known simple command
    cmd_name = cmd_parts[0]
    # Allow common simple commands
    simple_commands = {
        'echo', 'ls', 'pwd', 'date', 'whoami', 'id', 'uname', 'hostname',
        'cat', 'head', 'tail', 'wc', 'sort', 'uniq', 'grep', 'find',
        'mkdir', 'rm', 'cp', 'mv', 'touch', 'chmod', 'chown',
        'print', 'python', 'python3', 'pip', 'pip3',
        'true', 'false', 'sleep', 'test', 'env', 'printenv',
    }
    if cmd_name not in simple_commands:
        return None

    # Execute directly via subprocess
    try:
        result = subprocess.run(
            cmd_parts,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.stdout:
            sys.stdout.write(result.stdout)
        if result.stderr:
            sys.stderr.write(result.stderr)
        return result.returncode
    except Exception:
        return 1


# ---------------------------------------------------------------------------
# Fast-path for single-command / script / stdin modes
# ---------------------------------------------------------------------------

def _fast_path_single_command(args):
    """Execute a single command with minimal initialization.

    This bypasses the full xonsh session setup (rc files, xontribs, shell,
    completers, etc.) and only creates the bare minimum needed to run a
    command. Target: < 500ms total.
    """
    from xonsh.execer import Execer
    from xonsh.built_ins import XSH, get_default_builtins
    from xonsh.environ import Env, default_env
    from xonsh.tools import expand_path
    from assistant.codecache import run_code_with_cache

    # Minimal environment using xonsh defaults
    env = Env(default_env())

    # Create execer (loads builtins)
    execer = Execer(
        filename="<stdin>",
        debug_level=0,
        scriptcache=True,
        cacheall=False,
    )

    # Minimal XSH setup — skip XSH.load() which takes ~0.4s
    builtins_mod = __import__("builtins")
    if not hasattr(builtins_mod, "__xonsh__"):
        builtins_mod.__xonsh__ = XSH
    XSH.ctx = {}
    XSH.env = env
    XSH.execer = execer
    XSH.builtins = get_default_builtins(execer)
    XSH._initial_builtin_names = frozenset(vars(XSH.builtins))
    XSH.commands_cache = type(
        "DummyCC", (), {"aliases": {}, "resolve_alias": lambda s, x: x, "get": lambda s, x: None}
    )()
    XSH.link_builtins()
    XSH.builtins_loaded = True
    XSH.exit = None
    XSH.all_jobs = {}
    XSH.history = type("DummyHistory", (), {"last_cmd_rtn": None})()

    # Add missing attributes needed for subprocess execution
    XSH.expand_path = expand_path

    # Set up shell context with settitle method (needed by subprocess pipeline)
    ctx = {"__name__": "__main__", "exit": sys.exit}

    class MinimalShell:
        def __init__(self):
            self.ctx = ctx
            self.execer = execer
        def settitle(self):
            pass

    shell = MinimalShell()
    XSH.shell = shell

    # Inject assistant operators
    try:
        from assistant.ptk_shell.operators import _assistant_call, Message
        ctx["_assistant_call"] = _assistant_call
        ctx["Message"] = Message
    except Exception:
        pass

    # Execute the command
    exc_info = run_code_with_cache(
        args.command.lstrip(),
        "<string>",
        execer,
        glb=ctx,
        mode="single",
    )

    # Handle exit code
    exit_code = 0
    if exc_info is not None and exc_info != (None, None, None):
        err_type, err, _ = exc_info
        if err_type is SystemExit:
            code = getattr(err, "code", 0)
            if code is not None:
                try:
                    exit_code = int(code)
                except ValueError:
                    exit_code = 0
        else:
            exit_code = 1

    return exit_code


def _fast_path_script_from_file(args):
    """Execute a script file with minimal initialization."""
    from xonsh.execer import Execer
    from xonsh.built_ins import XSH, get_default_builtins
    from xonsh.environ import Env, default_env
    from xonsh.tools import expand_path
    from assistant.codecache import run_script_with_cache, run_code_with_cache

    env = Env(default_env())
    execer = Execer(
        filename="<stdin>",
        debug_level=0,
        scriptcache=True,
        cacheall=False,
    )

    # Minimal XSH setup
    builtins_mod = __import__("builtins")
    if not hasattr(builtins_mod, "__xonsh__"):
        builtins_mod.__xonsh__ = XSH
    XSH.ctx = {}
    XSH.env = env
    XSH.execer = execer
    XSH.builtins = get_default_builtins(execer)
    XSH._initial_builtin_names = frozenset(vars(XSH.builtins))
    XSH.commands_cache = type(
        "DummyCC", (), {"aliases": {}, "resolve_alias": lambda s, x: x, "get": lambda s, x: None}
    )()
    XSH.link_builtins()
    XSH.builtins_loaded = True
    XSH.exit = None
    XSH.all_jobs = {}
    XSH.history = type("DummyHistory", (), {"last_cmd_rtn": None})()

    # Add missing attributes needed for subprocess execution
    XSH.expand_path = expand_path

    path = os.path.abspath(os.path.expanduser(args.file))
    if os.path.isdir(path):
        print(f"xonsh: {args.file}: Is a directory.")
        return 1
    elif os.path.exists(path) and os.path.isfile(path):
        sys.argv = [args.file] + args.args
        ctx = {"__file__": args.file, "__name__": "__main__", "exit": sys.exit}

        class MinimalShell:
            def __init__(self):
                self.ctx = ctx
                self.execer = execer
            def settitle(self):
                pass

        shell = MinimalShell()
        XSH.shell = shell

        old_sys_path = sys.path.copy()
        sys.path.insert(0, os.path.dirname(path))
        try:
            exc_info = run_script_with_cache(
                args.file, execer, glb=ctx, loc=None, mode="exec"
            )
        finally:
            sys.path[:] = old_sys_path

        exit_code = 0
        if exc_info is not None and exc_info != (None, None, None):
            err_type, err, _ = exc_info
            if err_type is SystemExit:
                code = getattr(err, "code", 0)
                if code is not None:
                    try:
                        exit_code = int(code)
                    except ValueError:
                        exit_code = 0
            else:
                exit_code = 1
        return exit_code
    else:
        user_input = " ".join([args.file] + args.args).strip()
        ctx = {"__name__": "__main__", "exit": sys.exit}

        class MinimalShell:
            def __init__(self):
                self.ctx = ctx
                self.execer = execer
            def settitle(self):
                pass

        shell = MinimalShell()
        XSH.shell = shell
        exc_info = run_code_with_cache(
            user_input, "<string>", execer, glb=ctx, mode="single"
        )
        exit_code = 0
        if exc_info is not None and exc_info != (None, None, None):
            err_type, err, _ = exc_info
            if err_type is SystemExit:
                code = getattr(err, "code", 0)
                if code is not None:
                    try:
                        exit_code = int(code)
                    except ValueError:
                        exit_code = 0
            else:
                exit_code = 1
        return exit_code


def _fast_path_script_from_stdin(args):
    """Execute a script from stdin with minimal initialization."""
    from xonsh.execer import Execer
    from xonsh.built_ins import XSH, get_default_builtins
    from xonsh.environ import Env, default_env
    from xonsh.tools import expand_path
    from assistant.codecache import run_code_with_cache

    env = Env(default_env())
    execer = Execer(
        filename="<stdin>",
        debug_level=0,
        scriptcache=True,
        cacheall=False,
    )

    # Minimal XSH setup
    builtins_mod = __import__("builtins")
    if not hasattr(builtins_mod, "__xonsh__"):
        builtins_mod.__xonsh__ = XSH
    XSH.ctx = {}
    XSH.env = env
    XSH.execer = execer
    XSH.builtins = get_default_builtins(execer)
    XSH._initial_builtin_names = frozenset(vars(XSH.builtins))
    XSH.commands_cache = type(
        "DummyCC", (), {"aliases": {}, "resolve_alias": lambda s, x: x, "get": lambda s, x: None}
    )()
    XSH.link_builtins()
    XSH.builtins_loaded = True
    XSH.exit = None
    XSH.all_jobs = {}
    XSH.history = type("DummyHistory", (), {"last_cmd_rtn": None})()

    # Add missing attributes needed for subprocess execution
    XSH.expand_path = expand_path

    ctx = {"__name__": "__main__", "exit": sys.exit}

    class MinimalShell:
        def __init__(self):
            self.ctx = ctx
            self.execer = execer
        def settitle(self):
            pass

    shell = MinimalShell()
    XSH.shell = shell

    code = sys.stdin.read()
    exc_info = run_code_with_cache(
        code, "<stdin>", execer, glb=ctx, loc=None, mode="exec"
    )

    exit_code = 0
    if exc_info is not None and exc_info != (None, None, None):
        err_type, err, _ = exc_info
        if err_type is SystemExit:
            code = getattr(err, "code", 0)
            if code is not None:
                try:
                    exit_code = int(code)
                except ValueError:
                    exit_code = 0
        else:
            exit_code = 1
    return exit_code


# ---------------------------------------------------------------------------
# Full initialization path (interactive mode)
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
    )
    events.on_timingprobe.fire(name="post_xonsh_session_load")

    install_import_hooks(execer)

    env = XSH.env
    for k, v in pre_env.items():
        env[k] = v

    _load_rc_files(shell_kwargs, args, env, execer, ctx)
    if not shell_kwargs.get("norc"):
        _autoload_xontribs(env)

    no_intro = shell_kwargs.pop("no_intro", False)
    XSH.shell = Shell(execer=execer, **shell_kwargs)
    events.on_timingprobe.fire(name="post_shell_create")
    if args.mode == XonshMode.interactive:
        from assistant.ptk_shell.shell import AssistantShell
        events.on_timingprobe.fire(name="pre_assistant_shell_init")
        XSH.shell.shell = AssistantShell(execer=execer, ctx=ctx, no_intro=no_intro)
        events.on_timingprobe.fire(name="post_assistant_shell_init")
    else:
        events.on_timingprobe.fire(name="pre_assistant_shell_init")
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

    # Determine mode
    shell_kwargs = {
        "completer": False,
        "login": False,
        "ctx": {},
    }

    if args.command is not None:
        args.mode = XonshMode.single_command
        shell_kwargs["shell_type"] = "none"
        xonsh_mode = "single_command"
    elif args.file is not None:
        args.mode = XonshMode.script_from_file
        shell_kwargs["shell_type"] = "none"
        xonsh_mode = "script_from_file"
    elif not sys.stdin.isatty():
        args.mode = XonshMode.script_from_stdin
        shell_kwargs["shell_type"] = "none"
        xonsh_mode = "script_from_stdin"
    else:
        args.mode = XonshMode.interactive
        shell_kwargs["completer"] = True
        shell_kwargs["login"] = True
        xonsh_mode = "interactive"

    pre_env = {
        "XONSH_MODE": xonsh_mode,
    }

    # Fast-path: skip full initialization for non-interactive modes
    if args.mode != XonshMode.interactive:
        # Try ultra-fast path for simple subprocess commands (no xonsh imports needed)
        ultra_result = _ultra_fast_path(args)
        if ultra_result is not None:
            return ultra_result

        # Load config only if a custom path is specified
        if getattr(args, "config", None):
            from assistant.config import get_config
            get_config(force_reload=True, path=args.config)

        if args.mode == XonshMode.single_command:
            return _fast_path_single_command(args)
        elif args.mode == XonshMode.script_from_file:
            return _fast_path_script_from_file(args)
        elif args.mode == XonshMode.script_from_stdin:
            return _fast_path_script_from_stdin(args)

    # Full initialization path (interactive mode)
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

    start_services(shell_kwargs, args, pre_env=pre_env)
    return args


def main(argv=None):
    result = premain(argv)
    if isinstance(result, int):
        # Fast-path returned exit code directly
        sys.exit(result)
    # Full path returned args; run main_assistant
    sys.exit(main_assistant(result))


def main_assistant(args):
    from rich.console import Console
    from rich.live import Live
    from rich.text import Text
    from rich.markdown import Markdown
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

    events.on_post_init.fire()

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

            intro = None
            if not args.no_intro:
                events.on_timingprobe.fire(name="pre_intro")
                try:
                    shell_obj.kernel_interface.spinner.text = (
                        "Model is warming up... (Press [CTRL] + [C] to skip)"
                    )
                    shell_obj.kernel_interface.spinner.start()

                    _intro_live = [None]
                    _intro_chunks = []
                    _first_token = [True]

                    def _on_event(event):
                        etype = event.get("type", "")
                        if etype == "status":
                            _stext = f"{event['text']} (Press [CTRL] + [C] to skip warmup)"
                            if _stext != shell_obj.kernel_interface.spinner.text:
                                shell_obj.kernel_interface.spinner.text = _stext
                        elif etype == "response_stream" and _first_token[0]:
                            _first_token[0] = False
                            if _intro_live[0] is not None:
                                _intro_live[0].stop()
                            shell_obj.kernel_interface.spinner.stop()

                    def _on_event_full(event):
                        etype = event.get("type", "")
                        _on_event(event)
                        if etype == "response_stream":
                            chunk = event.get("text", "")
                            if chunk:
                                _intro_chunks.append(chunk)
                                if _intro_live[0] is None:
                                    _console = getattr(shell_obj, "console", None) or Console()
                                    _intro_live[0] = Live(
                                        Markdown("".join(_intro_chunks)),
                                        console=_console,
                                        refresh_per_second=4,
                                        transient=True,
                                    )
                                    _intro_live[0].start()
                                else:
                                    _intro_live[0].update(
                                        Markdown("".join(_intro_chunks))
                                    )

                    intro = shell_obj.kernel_interface.get_intro(on_event=_on_event_full)

                except KeyboardInterrupt:
                    try:
                        shell_obj.kernel_interface.agent_client.abort()
                    except Exception:
                        pass
                    intro = None
                except Exception as e:
                    if _intro_live[0] is not None:
                        _intro_live[0].stop()
                        _intro_live[0] = None
                    shell_obj.kernel_interface.spinner.stop()
                    sys.stderr.write(f"[INTRO ERROR] {e}\n{type(e).__name__}\n")
                    sys.stderr.flush()
                    shell_obj.log_error(e)
                    sorry = shell_obj.kernel_interface.get_random_sorry_sentence()
                    if sorry:
                        try:
                            shell_obj.say(sorry)
                        except Exception:
                            shell_obj.log_response(sorry)
                    intro = None
                finally:
                    shell_obj.kernel_interface.spinner.text = (
                        get_random_thinking_sentence()()
                    )
                    shell_obj.kernel_interface.spinner.stop()
                events.on_timingprobe.fire(name="post_intro")

            if intro and _intro_chunks:
                intro_text = "".join(_intro_chunks)
                try:
                    shell_obj.say(intro_text, live=_intro_live[0])
                except (KeyboardInterrupt, SystemExit):
                    if _intro_live[0] is not None:
                        _intro_live[0].stop()
                        _intro_live[0] = None
                if _intro_live[0] is not None:
                    _intro_live[0].stop()
                    _intro_live[0] = None
                if intro_text.strip():
                    shell_obj.log_response(Markdown(intro_text.strip()))
            try:
                shell_obj.cmdloop()
            finally:
                events.on_post_cmdloop.fire()
        elif args.mode == XonshMode.single_command:
            try:
                from assistant.ptk_shell.operators import _assistant_call, Message
                shell.ctx["_assistant_call"] = _assistant_call
                shell.ctx["Message"] = Message
            except Exception:
                pass
            exc_info = run_code_with_cache(
                args.command.lstrip(),
                "<string>",
                shell.execer,
                glb=shell.ctx,
                mode="single",
            )

            if history is not None and history.last_cmd_rtn is not None:
                exit_code = history.last_cmd_rtn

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
                exc_info = run_code_with_cache(
                    user_input,
                    "<string>",
                    shell.execer,
                    glb=shell.ctx,
                    mode="single",
                )

                if history is not None and history.last_cmd_rtn is not None:
                    exit_code = history.last_cmd_rtn

        elif args.mode == XonshMode.script_from_stdin:
            code = sys.stdin.read()
            exc_info = run_code_with_cache(
                code, "<stdin>", shell.execer, glb=shell.ctx, loc=None, mode="exec"
            )
    except KeyboardInterrupt:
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
