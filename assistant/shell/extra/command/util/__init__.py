"""Clickify-able builtin commands: ``printenv``, ``pwd``, ``clear``.

Moved out of the monolithic ``assistant.builtin_cmds`` module into this
modular package so the agent loop can import individual builtins without
pulling in the whole command registry.

These builtins are pure (no dependency on ``_log_output``); they print to
stdout directly. Voice builtins live in :mod:`say` / :mod:`listen`.
"""

import os
import sys

import click

from xonsh.built_ins import XSH


from assistant.shell.extra.command.util.say import (  # noqa: F401
    SHUSH_HELP,
    stop_speaking,
    synthesize_speech,
)
from assistant.shell.extra.command.util.listen import capture_speech_input  # noqa: F401


def _env_value(env, key, default):
    """Return the detyper'd printable value of ``env[key]`` (or *default* if absent)."""
    if key not in env:
        return default
    val = env[key]
    detyper = env.get_detyper(key)
    if detyper is not None:
        val = detyper(val)
    return str(val) if val is not None else default


# Byte-identical to what terminfo's `clear` emits for tmux-256color/xterm
# (`\x1b[H` home + `\x1b[J` erase-below); no scrollback wipe, matching the
# external binary's behaviour so `clear` still looks like `clear`.
TERMINAL_CLEAR = "\x1b[H\x1b[J"


PRINTENV_HELP = """Usage: printenv [NAME]
Print the value of the environment variable NAME.
With no NAME, print all environment variables as NAME=VALUE lines."""


PWD_HELP = """Usage: pwd [OPTION]...
Print the full filename of the current working directory.

Options:
  -P, --physical   avoid all symlinks
  -h, --help       display this help and exit

This version of pwd was written in Python for the xonsh project: http://xon.sh
Loosely based on pwd from GNU coreutils: http://www.gnu.org/software/coreutils"""


CLEAR_HELP = """Usage: clear
Clear the terminal screen.

Runs in-process: the reset sequence is written straight to the terminal
instead of spawning the external `clear` binary through xonsh's command
pipeline (which costs a fork/exec plus the usual compile and capture pass)."""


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
