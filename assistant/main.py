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

# from prompt_toolkit.shortcuts import clear
# from xonsh.main import setup
from xonsh.timings import setup_timings
from xonsh.lib.lazyasd import lazyobject
from xonsh.shell import Shell
from xonsh.lib.pretty import pretty
from xonsh.execer import Execer


def ignore_sigtstp():
    signal.signal(signal.SIGTSTP, signal.SIG_IGN)


import xonsh.procs.pipelines as xpp
from xonsh.tools import print_color, to_bool_or_int, display_error_message
from xonsh.platform import HAS_PYGMENTS, ON_WINDOWS
from xonsh.xontribs import auto_load_xontribs_from_entrypoints  # , xontribs_load
from xonsh.lib.lazyimps import pygments, pyghooks
from xonsh.imphooks import install_import_hooks
from xonsh.events import events
from xonsh.environ import xonshrc_context
from xonsh.built_ins import XSH  # , XonshSession
from xonsh.xonfig import print_welcome_screen
from xonsh import main as xmain

from rich.console import Console
from rich.live import Live
from rich.text import Text
from rich.markdown import Markdown
from assistant.codecache import run_script_with_cache, run_code_with_cache
from assistant.ptk_shell.shell import AssistantShell
import assistant.ptk_shell.operators  # noqa: E402 - Must be imported early to patch Execer.parse before instances are created

# from assistant.config import get_config


def get_setup_wizard():
    """Lazy load setup wizard to avoid importing it at startup."""
    from assistant.setup_wizard import run_setup_wizard

    return run_setup_wizard


def get_random_thinking_sentence():
    """Lazy load thinking sentences to avoid importing interface at startup."""
    from assistant.nlp.interface import get_random_thinking_sentence as fn

    return fn


# from assistant import builtin_cmds
# from assistant.history import XonshJsonHistory

events.transmogrify("on_post_init", "LoadEvent")
events.doc(
    "on_post_init",
    """
on_post_init() -> None
Fired after all initialization is finished and we're ready to do work.
NOTE: This is fired before the wizard is automatically started.
""",
)

events.transmogrify("on_exit", "LoadEvent")
events.doc(
    "on_exit",
    """
on_exit() -> None
Fired after all commands have been executed, before tear-down occurs.
NOTE: All the caveats of the ``atexit`` module also apply to this event.
""",
)


events.transmogrify("on_pre_cmdloop", "LoadEvent")
events.doc(
    "on_pre_cmdloop",
    """
on_pre_cmdloop() -> None
Fired just before the command loop is started, if it is.
""",
)

events.transmogrify("on_post_cmdloop", "LoadEvent")
events.doc(
    "on_post_cmdloop",
    """
on_post_cmdloop() -> None
Fired just after the command loop finishes, if it is.
NOTE: All the caveats of the ``atexit`` module also apply to this event.
""",
)

events.transmogrify("on_pre_rc", "LoadEvent")
events.doc(
    "on_pre_rc",
    """
on_pre_rc() -> None
Fired just before rc files are loaded, if they are.
""",
)

events.transmogrify("on_post_rc", "LoadEvent")
events.doc(
    "on_post_rc",
    """
on_post_rc() -> None
Fired just after rc files are loaded, if they are.
""",
)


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
        msg = "{0!r} must be a valid path to a file".format(s)
        raise argparse.ArgumentTypeError(msg)
    return s


@lazyobject
def parser():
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
    return p


def _pprint_displayhook(value):
    if value is None:
        return
    builtins._ = None  # Set '_' to None to avoid recursion
    if isinstance(value, xpp.HiddenCommandPipeline):
        builtins._ = value
        return
    env = XSH.env
    printed_val = None
    if env.get("PRETTY_PRINT_RESULTS"):
        printed_val = pretty(value)
    if not isinstance(printed_val, str):
        # pretty may fail (i.e for unittest.mock.Mock)
        printed_val = repr(value)
    if HAS_PYGMENTS and env.get("COLOR_RESULTS"):
        tokens = list(pygments.lex(printed_val, lexer=pyghooks.XonshLexer()))
        end = "" if env.get("SHELL_TYPE") == "prompt_toolkit" else "\n"
        print_color(tokens, end=end)
    else:
        print(printed_val)  # black & white case
    builtins._ = value


class XonshMode(enum.Enum):
    single_command = 0
    script_from_file = 1
    script_from_stdin = 2
    interactive = 3


def _get_rc_files(shell_kwargs: dict, args, env):
    # determine which RC files to load, including whether any RC directories
    # should be scanned for such files
    rc_cli = shell_kwargs.get("rc")
    if shell_kwargs.get("norc") or args.mode != XonshMode.interactive:
        return (), ()

    if rc_cli:
        # if an explicit --rc was passed, then we should load only that RC
        # file, and nothing else (ignore both XONSHRC and XONSHRC_DIR)
        rc = tuple(r for r in rc_cli if os.path.isfile(r))
        rcd = tuple(r for r in rc_cli if os.path.isdir(r))
        return rc, rcd

    # otherwise, get the RC files from XONSHRC, and RC dirs from XONSHRC_DIR
    rc = env.get("XONSHRC")
    rcd = env.get("XONSHRC_DIR")
    return rc, rcd


def _load_rc_files(shell_kwargs: dict, args, env, execer, ctx):
    events.on_pre_rc.fire()
    # load rc files
    login = shell_kwargs.get("login", True)
    rc, rcd = _get_rc_files(shell_kwargs, args, env)
    XSH.rc_files = xonshrc_context(
        rcfiles=rc, rcdirs=rcd, execer=execer, ctx=ctx, env=env, login=login
    )
    events.on_post_rc.fire()


def _autoload_xontribs(env):
    # TODO: Skips assistant xontrib.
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
    """Starts up the essential services in the proper order.
    This returns the environment instance as a convenience.
    """
    if pre_env is None:
        pre_env = {}
    # create execer, which loads builtins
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
        # save_origin_env=args.save_origin_env,
    )
    events.on_timingprobe.fire(name="post_xonsh_session_load")

    install_import_hooks(execer)

    env = XSH.env
    for k, v in pre_env.items():
        env[k] = v

    _load_rc_files(shell_kwargs, args, env, execer, ctx)
    if not shell_kwargs.get("norc"):
        _autoload_xontribs(env)
    # create shell
    no_intro = shell_kwargs.pop("no_intro", False)
    XSH.shell = Shell(execer=execer, **shell_kwargs)
    events.on_timingprobe.fire(name="post_shell_create")
    events.on_timingprobe.fire(name="pre_assistant_shell_init")
    XSH.shell.shell = AssistantShell(execer=execer, ctx=ctx, no_intro=no_intro)
    events.on_timingprobe.fire(name="post_assistant_shell_init")
    ctx["__name__"] = "__main__"

    # env["ASSISTANT_PATH"] = env.get("HOME") + "/.assistant"
    _lang = env.get("LANG", os.environ.get("LANG", "en_EN.UTF-8")).split(".")[0]
    _lang_parts = _lang.split("_")
    env["I18N"] = _lang_parts[0]
    env["L10N"] = _lang_parts[1] if len(_lang_parts) > 1 else _lang_parts[0]
    env["XONSH_SUBPROC_CMD_RAISE_ERROR"] = False
    env["XONSH_APPEND_NEWLINE"] = False
    env["XONSH_SHOW_COMPLETIONS"] = True
    env["XONSH_AUTOPAIR"] = False
    env["COMPLETIONS_CONFIRM"] = False
    # env["COMPLETIONS_DISPLAY"] = "single"
    env["COMPLETION_IN_THREAD"] = True
    env["UPDATE_COMPLETIONS_ON_KEYPRESS"] = True
    env["TITLE"] = "{current_job:{} | }{user}@{hostname}: {cwd} | Assistant"
    # env["PROMPT"] = (
    #     "{YELLOW}{env_name} {BLUE}{user}@{hostname} {BOLD_GREEN}{cwd}{branch_color}{curr_branch: {}}{RESET} {RED}{last_return_code_if_nonzero:[{BOLD_INTENSE_RED}{}{RED}] }{RESET}\n{BLUE}❯ "
    # )
    # Disable multiline (Enter submits immediately)
    # env["MULTILINE_PROMPT"] = "."
    # Prevent accidental Ctrl+D exit
    # env["IGNOREEOF"] = False # leave up to user choice

    return env


def premain(argv=None):
    """Setup for main xonsh entry point. Returns parsed arguments."""
    if argv is None:
        argv = sys.argv[1:]
    setup_timings(argv)
    setproctitle = get_setproctitle()
    if setproctitle is not None:
        setproctitle(" ".join(["xonsh"] + argv))
    args = parser.parse_args(argv)
    if args.help:
        parser.print_help()
        parser.exit()
    if args.version:
        from assistant.version import print_version

        print_version()
        sys.exit(0)
    shell_kwargs = {
        # "shell_type": args.shell_type,
        "completer": False,
        "login": False,
        # "scriptcache": args.scriptcache,
        # "cacheall": args.cacheall,
        "ctx": XSH.ctx,
    }
    # if args.login or sys.argv[0].startswith("-"):
    #     args.login = True
    #     shell_kwargs["login"] = True
    # if args.norc:
    #     shell_kwargs["norc"] = True
    # elif args.rc:
    #     shell_kwargs["rc"] = args.rc
    # shell_kwargs["inherit_env"] = args.inherit_env
    sys.displayhook = _pprint_displayhook
    if args.command is not None:
        args.mode = XonshMode.single_command
        shell_kwargs["shell_type"] = "none"
        xonsh_mode = "single_command"
    elif args.file is not None:
        args.mode = XonshMode.script_from_file
        shell_kwargs["shell_type"] = "none"
        xonsh_mode = "script_from_file"
    elif not sys.stdin.isatty():  # and not args.force_interactive:
        args.mode = XonshMode.script_from_stdin
        shell_kwargs["shell_type"] = "none"
        xonsh_mode = "script_from_stdin"
    else:
        args.mode = XonshMode.interactive
        shell_kwargs["completer"] = True
        shell_kwargs["login"] = True
        xonsh_mode = "interactive"

    pre_env = {
        # "XONSH_LOGIN": shell_kwargs["login"],
        # "XONSH_INTERACTIVE": args.force_interactive
        # or (args.mode == XonshMode.interactive),
        "XONSH_MODE": xonsh_mode,
    }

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

    # Load -DVAR=VAL arguments.
    # if args.defines is not None:
    #     for x in args.defines:
    #         var = x.split("=", 1)
    #         if len(var) == 2:
    #             var, val = var
    #             pre_env[var] = unquote(val)
    #         elif len(var) == 1:
    #             var = var[0]
    #             if var in os_environ:
    #                 pre_env[var] = os_environ[var]
    #             elif os_environ.get("XONSH_DEBUG", "0") != "0":
    #                 print(
    #                     f"Variable {var!r} is not defined in origin environment.",
    #                     file=sys.stderr,
    #                 )

    # if args.load_origin_env:
    #     origin_env = load_origin_env_from_file()
    #     os.environ.clear()
    #     os.environ.update(origin_env)

    # pre_env["COLOR_RESULTS"] = os.getenv(
    #     "COLOR_RESULTS", str(pre_env["XONSH_INTERACTIVE"])
    # )

    start_services(shell_kwargs, args, pre_env=pre_env)
    return args


def main(argv=None):
    args = premain(argv)
    sys.exit(main_assistant(args))


# def _set_aliases(aliases: dict) -> dict:
#     """Sets the aliases for the current session."""
#     aliases['assistant'] = builtin_cmds.assistant_fn
#     aliases['listen'] = builtin_cmds.listen_fn
#     aliases['say'] = builtin_cmds.say_fn

#     for alias in aliases:
#         XSH.aliases[alias] = aliases[alias]
#     return aliases or {}


def main_assistant(args):
    """Main entry point for assistant"""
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

    # store a sys.exc_info() tuple to record any exception that might occur in the user code that we are about to execute
    # if this does not change, no exceptions were thrown. Otherwise, print a traceback that does not expose xonsh internals
    exc_info = None, None, None

    try:
        if args.mode == XonshMode.interactive:
            # enter the shell

            # Setted again here because it is possible to call main_xonsh() without calling premain(), namely in the tests.
            env["XONSH_INTERACTIVE"] = True

            ignore_sigtstp()
            if (
                env["XONSH_INTERACTIVE"]
                and not env["XONSH_SUPPRESS_WELCOME"]
                and sys.stdin.isatty()  # In case the interactive mode is forced but no tty (input from pipe).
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

                    # Track streaming state
                    _intro_live = [None]  # mutable container for closure
                    _intro_chunks = []
                    _first_token = [True]

                    def _on_event(event):
                        etype = event.get("type", "")
                        if etype == "status":
                            _stext = f"{event['text']} (Press [CTRL] + [C] to skip warmup)"
                            if _stext != shell_obj.kernel_interface.spinner.text:
                                shell_obj.kernel_interface.spinner.text = _stext
                        elif etype == "response_stream" and _first_token[0]:
                            # Switch from spinner to token streaming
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
                    except:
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

            if intro:
                # say() with live= stops the existing Live and creates a karaoke display.
                # After TTS finishes, _intro_live[0] is None — caller renders final markdown.
                try:
                    shell_obj.say(intro, live=_intro_live[0])
                except (KeyboardInterrupt, SystemExit):
                    if _intro_live[0] is not None:
                        _intro_live[0].stop()
                        _intro_live[0] = None

                shell_obj.log_response(intro)
            try:
                shell_obj.cmdloop()
            finally:
                events.on_post_cmdloop.fire()
        elif args.mode == XonshMode.single_command:
            # Inject assistant operators into shell context before execution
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
            # run a script contained in a file
            path = os.path.abspath(os.path.expanduser(args.file))
            if os.path.isdir(path):
                print(f"xonsh: {args.file}: Is a directory.")
                exit_code = 1
            elif os.path.exists(path) and os.path.isfile(path):
                sys.argv = [args.file] + args.args
                env.update(xmain.make_args_env())  # $ARGS is not sys.argv
                env["XONSH_SOURCE"] = path
                shell.ctx.update({"__file__": args.file, "__name__": "__main__"})
                # Add script directory to sys.path[0], matching CPython behavior.
                # See https://docs.python.org/3/library/sys_path_init.html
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
                # print("xonsh: {0}: No such file or directory.".format(args.file))
                # exit_code = 1
                # interpret as command instead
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
            # run a script given on stdin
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
            # print error without tracktrace
            display_error_message(sys.exc_info())
        else:
            # pass error to finally clause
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
