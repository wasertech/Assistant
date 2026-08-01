"""Standalone entry point for xonsh worker subprocess.

This module is intentionally minimal - no heavy imports at module level.
When multiprocessing spawn re-imports this file, there's nothing interruptible
to trigger a traceback on SIGINT.
"""

import signal
import sys


def _handle_sigint(signum, frame):
    """Handle SIGINT by exiting immediately with code 130."""
    os._exit(130)


signal.signal(signal.SIGINT, _handle_sigint)

import builtins
import json
import os
from xonsh.main import setup as xonsh_setup
from xonsh.built_ins import XSH
from xonsh.codecache import run_compiled_code
from xonsh.shells.base_shell import Tee


def main():
    """Execute the xonsh worker logic."""
    # Read code and pipe fd from command line args
    data = json.loads(sys.argv[1])
    code = data["code"]
    pipe_fd = data["pipe_fd"]

    # Setup xonsh if not already done
    if not (hasattr(builtins, "__xonsh__") and hasattr(builtins.__xonsh__, "execer")):
        xonsh_setup()

    enc = XSH.env.get("XONSH_ENCODING", "utf-8")
    err = XSH.env.get("XONSH_ENCODING_ERRORS", "surrogateescape")
    tee = Tee(encoding=enc, errors=err)

    try:
        code_obj = XSH.execer.compile(code, mode="single", glbs=XSH.ctx, locs=None)
        exc_info = run_compiled_code(code_obj, XSH.ctx, None, "single")

        if exc_info != (None, None, None):
            raise exc_info[1]

        output = tee.getvalue().strip() if tee.getvalue() else ""
        result = {"content": output, "is_error": False}
    except Exception as e:
        import traceback

        tb = traceback.format_exc()
        result = {"content": f"{str(e)}\n{tb}", "is_error": True}

    # Write result to pipe via fd
    with open(pipe_fd, "w") as f:
        json.dump(result, f)


if __name__ == "__main__":
    main()
