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

import contextlib
import signal
import threading
import traceback
import asyncio

from io import StringIO
from contextlib import redirect_stderr, redirect_stdout
from prompt_toolkit.shortcuts import clear
from xonsh.main import setup
from xonsh import __version__
from xonsh.timings import setup_timings
from xonsh.lib.lazyasd import lazyobject
from xonsh.shell import Shell
from xonsh.lib.pretty import pretty
from xonsh.execer import Execer


def ignore_sigtstp():
    signal.signal(signal.SIGTSTP, signal.SIG_IGN)


from xonsh.tools import print_color, to_bool_or_int
from xonsh.platform import HAS_PYGMENTS, ON_WINDOWS
from xonsh.xontribs import auto_load_xontribs_from_entrypoints, xontribs_load
from xonsh.lib.lazyimps import pygments, pyghooks
from xonsh.imphooks import install_import_hooks
from xonsh.events import events
from xonsh.environ import xonshrc_context
from xonsh.built_ins import XonshSession, XSH
from xonsh import main as xmain

from rich.console import Console
from rich.markdown import Markdown
from assistant.version import print_version
from assistant.codecache import run_script_with_cache, run_code_with_cache

from assistant.config import get_config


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

# from datetime import date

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

events.on_timingprobe.fire(name="pre_setup")
setup()
events.on_timingprobe.fire(name="post_setup")
execer = builtins.__xonsh__.execer
console = Console()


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
    # if isinstance(value, HiddenCommandPipeline):
    #     builtins._ = value
    #     return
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


def start_services(shell_kwargs, args, shell_type, pre_env=None):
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
    XSH.load(ctx=ctx, execer=execer)
    events.on_timingprobe.fire(name="post_execer_init")

    install_import_hooks(execer)

    env = XSH.env
    for k, v in pre_env.items():
        env[k] = v

    if not env.get("DEBUG", False):
        _autoload_xontribs(env)
        events.on_timingprobe.fire(name="pre_load_rc")
        _load_rc_files(shell_kwargs, args, env, execer, ctx)
        events.on_timingprobe.fire(name="post_load_rc")
    # create shell
    events.on_timingprobe.fire(name="pre_shell_create")
    from assistant.ptk_shell.shell import AssistantShell

    no_intro = shell_kwargs.pop("no_intro", False)
    XSH.shell = Shell(execer=execer, shell_type=shell_type, **shell_kwargs)
    events.on_timingprobe.fire(name="post_shell_create")
    events.on_timingprobe.fire(name="pre_assistant_shell_init")
    XSH.shell.shell = AssistantShell(execer=execer, ctx=ctx, no_intro=no_intro)
    events.on_timingprobe.fire(name="post_assistant_shell_init")
    ctx["__name__"] = "__main__"

    env["ASSISTANT_PATH"] = env.get("HOME") + "/.assistant"
    env["SETTINGS_PATH"] = env.get("ASSISTANT_PATH")[0] + "/settings.tml"
    _lang = env.get("LANG", os.environ.get("LANG", "en_EN.UTF-8")).split(".")[0]
    _lang_parts = _lang.split("_")
    env["I18N"] = _lang_parts[0]
    env["L10N"] = _lang_parts[1] if len(_lang_parts) > 1 else _lang_parts[0]
    env["RAISE_SUBPROC_ERROR"] = False
    env["XONSH_APPEND_NEWLINE"] = False
    env["XONSH_SHOW_COMPLETIONS"] = True
    env["XONSH_AUTOPAIR"] = False
    env["COMPLETIONS_CONFIRM"] = False
    env["COMPLETIONS_DISPLAY"] = "single"
    env["COMPLETION_IN_THREAD"] = True
    env["UPDATE_COMPLETIONS_ON_KEYPRESS"] = True
    env["TITLE"] = "{current_job:{} | }{user}@{hostname}: {cwd} | Assistant"
    # env["PROMPT"] = (
    #     "{YELLOW}{env_name} {BLUE}{user}@{hostname} {BOLD_GREEN}{cwd}{branch_color}{curr_branch: {}}{RESET} {RED}{last_return_code_if_nonzero:[{BOLD_INTENSE_RED}{}{RED}] }{RESET}\n{BLUE}❯ "
    # )
    # Disable multiline (Enter submits immediately)
    env["MULTILINE_PROMPT"] = False
    # Prevent accidental Ctrl+D exit
    # env["IGNOREEOF"] = False # leave up to user choice

    return env


def premain(argv=None):
    """Setup for main xonsh entry point. Returns parsed arguments."""
    if argv is None:
        argv = sys.argv[1:]
    # XSH = XonshSession()
    setup_timings(argv)
    setproctitle = get_setproctitle()
    if setproctitle is not None:
        setproctitle(" ".join(["assistant"] + argv))
    args = parser.parse_args(argv)
    if args.help:
        parser.print_help()
        parser.exit()
    if args.version:
        print_version()
        parser.exit()

    cfg = get_config()
    events.on_timingprobe.fire(name="post_config_load")
    config_path = getattr(args, "config", None)
    if config_path:
        cfg = get_config(force_reload=True, path=config_path)

    if not cfg.exists():
        if not get_setup_wizard()(config_path):
            print("Setup cancelled or failed. Exiting.")
            sys.exit(1)

    events.on_timingprobe.fire(name="pre_start_services")
    shell_kwargs = {
        "completer": False,
        "login": False,
        "ctx": XSH.ctx,
        "no_intro": args.no_intro,
    }
    setattr(sys, "displayhook", _pprint_displayhook)
    if args.command is not None:
        args.mode = XonshMode.single_command
        shell_type = "none"
    elif args.file is not None:
        args.mode = XonshMode.script_from_file
        shell_type = "none"
    elif args.no_intro or args.interactive or sys.stdin.isatty():
        args.mode = XonshMode.interactive
        shell_kwargs["completer"] = True
        shell_kwargs["login"] = True
        shell_type = "prompt_toolkit"
    else:
        args.mode = XonshMode.script_from_stdin
        shell_type = "none"

    env = start_services(shell_kwargs, args, shell_type)
    env["XONSH_LOGIN"] = shell_kwargs["login"]
    env["XONSH_INTERACTIVE"] = args.mode == XonshMode.interactive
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
        # We need SIGTTOU to be deliverable to detect interactive commands in tools.py
        signal.signal(signal.SIGTTOU, signal.SIG_DFL)

    events.on_post_init.fire()

    env = XSH.env
    shell = XSH.shell
    history = XSH.history
    # aliases = _set_aliases(XSH.aliases) # initialiazes assistant's aliases

    exit_code = 0

    try:
        if args.mode == XonshMode.interactive:
            # enter the shell
            try:
                wxh = os.get_terminal_size()
                env["SIMULATED_TERM"] = False
                env["XONSH_INTERACTIVE"] = True
                env["WIDTH"] = int(wxh.columns)
                env["HEIGTH"] = int(wxh.lines)

            except OSError:
                env["XONSH_INTERACTIVE"] = False
                env["SIMULATED_TERM"] = True

            ignore_sigtstp()
            events.on_pre_cmdloop.fire()
            shell_obj = shell.shell

            intro = None
            if not shell_obj.no_intro:
                events.on_timingprobe.fire(name="pre_intro")
                try:
                    shell_obj.kernel_interface.spinner.text = (
                        "Model is warming up... (Press [CTRL] + [C] to skip)"
                    )
                    shell_obj.kernel_interface.spinner.start()

                    from rich.live import Live

                    intro_chunks = []
                    with Live("", auto_refresh=True, transient=True) as live:

                        def _on_event(event):
                            etype = event.get("type", "")
                            if etype == "status" and not intro_chunks:
                                # live.update(f"[dim]{event['text']}[/dim]")
                                _stext = f"{event['text']} (Press [CTRL] + [C] to skip warmup)"
                                if _stext != shell_obj.kernel_interface.spinner.text:
                                    shell_obj.kernel_interface.spinner.text = _stext
                            elif etype == "response_stream":
                                if not intro_chunks:
                                    shell_obj.kernel_interface.spinner.stop()

                                chunk = event.get("text", "")
                                intro_chunks.append(chunk)
                                live.update(Markdown("".join(intro_chunks)))
                            elif etype == "response_done":
                                pass  # Handled by return

                        intro = shell_obj.kernel_interface.get_intro(on_event=_on_event)

                    if intro_chunks:
                        intro = "".join(intro_chunks)

                except KeyboardInterrupt:
                    # Abort any ongoing intro request
                    try:
                        shell_obj.kernel_interface.agent_client.abort()
                    except:
                        pass
                    intro = (
                        None  # shell_obj.kernel_interface.get_random_sorry_sentence()
                    )
                except Exception as e:
                    shell_obj.kernel_interface.spinner.stop()
                    shell_obj.log_error(e)
                    intro = shell_obj.kernel_interface.get_random_sorry_sentence()
                finally:
                    shell_obj.kernel_interface.spinner.text = (
                        get_random_thinking_sentence()()
                    )
                    shell_obj.kernel_interface.spinner.stop()
                events.on_timingprobe.fire(name="post_intro")
            try:
                shell_obj.cmdloop(intro=intro)
            except Exception as e:
                raise e
            finally:
                # if intro_thread and intro_thread.is_alive():
                #     intro_ready.set()
                #     intro_thread.join(timeout=1)
                events.on_post_cmdloop.fire()
        elif args.mode == XonshMode.single_command:
            # run a single command and exit
            user_input = args.command.strip()

            # Try builtin first (echo, pwd, listen, etc.)
            if shell.shell._try_builtin(user_input):
                # Builtin was executed, output already rendered
                return 0

            with (
                StringIO() as stdout_buf,
                StringIO() as stderr_buf,
                redirect_stdout(stdout_buf),
                redirect_stderr(stderr_buf),
            ):
                run_code_with_cache(
                    user_input,
                    display_filename="<xonsh-input>",
                    execer=shell.execer,
                    glb=shell.ctx,
                    mode="single",
                )
                stdout, stderr = stdout_buf.getvalue(), stderr_buf.getvalue()
            tee_out = stdout + stderr
            if history is not None and history.last_cmd_rtn is not None:
                exit_code = history.last_cmd_rtn

                if history.last_cmd_rtn == 0 and tee_out.strip():
                    shell.shell.log_response(
                        Markdown(f"""```text
{tee_out.strip()}
```""")
                    )
                else:
                    # Subproc command failed check stdout/err to find why.
                    t = tee_out.split(": ")
                    if all(
                        item in t
                        for item in ["xonsh", "subprocess mode", "command not found"]
                    ):
                        # Xonsh: subprocess mode: did not found command
                        # if shell.shell.kernel_interface.is_nlp_server_up():
                        # Assistant: LM is up
                        tee_out = shell.shell.kernel_interface.assistant(
                            user_input.strip()
                        )
                        if tee_out:
                            shell.shell.log_response(Markdown(tee_out.strip()))
                            exit_code = 0
                        else:
                            exit_code = 1
        elif args.mode == XonshMode.script_from_file:
            # run a script contained in a file
            path = os.path.abspath(os.path.expanduser(args.file))
            if os.path.isfile(path):
                sys.argv = [args.file] + args.args
                env["ARGS"] = sys.argv[:]  # $ARGS is not sys.argv
                env["XONSH_SOURCE"] = path
                shell.ctx.update({"__file__": args.file, "__name__": "__main__"})
                run_script_with_cache(
                    args.file,
                    display_filename="<xonsh-input>",
                    execer=shell.execer,
                    glb=shell.ctx,
                    loc=None,
                    mode="exec",
                )
            else:
                # print("xonsh: {0}: No such file or directory.".format(args.file))
                # exit_code = 1
                # interpret as command instead
                user_input = " ".join([args.file] + args.args).strip()

                # Try builtin first
                if shell.shell._try_builtin(user_input):
                    return 0

                # print(f"You said: {user_input}") # input is interpreted by xonsh alredy here
                with (
                    StringIO() as stdout_buf,
                    StringIO() as stderr_buf,
                    redirect_stdout(stdout_buf),
                    redirect_stderr(stderr_buf),
                ):
                    run_code_with_cache(
                        user_input,
                        display_filename="<xonsh-input>",
                        execer=shell.execer,
                        glb=shell.ctx,
                        mode="single",
                    )
                    stdout, stderr = stdout_buf.getvalue(), stderr_buf.getvalue()
                tee_out = stdout + stderr
                if history is not None and history.last_cmd_rtn is not None:
                    exit_code = history.last_cmd_rtn

                    if exit_code == 0 and tee_out.strip():
                        shell.shell.log_response(
                            Markdown(f"""```text
{tee_out.strip()}
```""")
                        )
                else:
                    exit_code = 1

                if exit_code != 0:
                    # Subproc command failed check stdout/err to find why.
                    # t = tee_out.split(": ")
                    # if all(
                    #     item in t
                    #     for item in ["xonsh", "subprocess mode", "command not found"]
                    # ):
                    # Xonsh: subprocess mode: did not found command
                    # if shell.shell.kernel_interface.is_nlp_server_up():
                    # print("Assitant: using LM to answer...")
                    # Assistant: LM is up
                    answer = shell.shell.kernel_interface.assistant(
                        user_input.strip()
                    ).strip()
                    if answer:
                        shell.shell.log_response(Markdown(answer))
                        exit_code = 0
                    else:
                        exit_code = 1

        elif args.mode == XonshMode.script_from_stdin:
            # run a script given on stdin
            code = sys.stdin.read()
            with (
                StringIO() as stdout_buf,
                StringIO() as stderr_buf,
                redirect_stdout(stdout_buf),
                redirect_stderr(stderr_buf),
            ):
                run_code_with_cache(
                    code,
                    display_filename="<xonsh-input>",
                    execer=shell.execer,
                    glb=shell.ctx,
                    mode="single",
                )
                stdout, stderr = stdout_buf.getvalue(), stderr_buf.getvalue()
            tee_out = stdout + stderr
            if history is not None and history.last_cmd_rtn is not None:
                exit_code = history.last_cmd_rtn

                if history.last_cmd_rtn == 0 and tee_out.strip():
                    shell.shell.log_response(
                        Markdown(f"""```text
{tee_out.strip()}
```""")
                    )
                else:
                    # Subproc command failed check stdout/err to find why.
                    t = tee_out.split(": ")
                    if all(
                        item in t
                        for item in ["xonsh", "subprocess mode", "command not found"]
                    ):
                        # Xonsh: subprocess mode: did not found command
                        # if shell.shell.kernel_interface.is_nlp_server_up():
                        # Assistant: LM is up
                        answer = shell.shell.kernel_interface.assistant(
                            code.strip()
                        ).strip()
                        if answer:
                            shell.shell.log_response(Markdown(answer.strip()))
                            exit_code = 0
                        else:
                            exit_code = 1
    except Exception as e:
        print(e)
        exit_code = 1

    finally:
        events.on_exit.fire()

    xmain.postmain(args)

    return exit_code
