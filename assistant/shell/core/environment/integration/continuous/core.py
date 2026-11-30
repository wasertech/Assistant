"""Core logic for the @assistant issue-comment bot.

Shared by the GitHub and GitLab webhook handlers:

- ``parse_assistant_commands`` — extract the text after each ``@assistant``
  handle in a comment body (one command per matching line).
- ``execute_commands`` — run those commands through ``assistant <file>``
  and capture stdout/stderr.
- ``format_reply`` — render the result as the standard markdown reply.
"""

import os
import platform
import subprocess
import sys
import tempfile
import time
from typing import List, Optional, Tuple

HANDLE = "@assistant"


def parse_assistant_commands(body: str, author: Optional[str] = None, allowed_authors: Optional[List[str]] = None) -> List[str]:
    """Extract the text that follows ``@assistant`` on each line of *body*.

    Only lines containing the handle are kept; everything after the handle
    (stripped) becomes one command. If *allowed_authors* is given and
    *author* is not in it, an empty list is returned.
    """
    if allowed_authors and author:
        if author.lower() not in [a.lower() for a in allowed_authors]:
            return []
    commands = []
    for line in (body or "").splitlines():
        idx = line.find(HANDLE)
        while idx != -1:
            rest = line[idx + len(HANDLE):].strip()
            if rest:
                commands.append(rest)
            idx = line.find(HANDLE, idx + len(HANDLE))
    return commands


def execute_commands(commands: List[str], workdir: Optional[str] = None, config_path: Optional[str] = None, timeout: int = 300) -> Tuple[str, str, float]:
    """Run *commands* through ``assistant <file>`` and return (stdout, stderr, elapsed)."""
    if not commands:
        return "", "no @assistant command found in the comment", 0.0
    workdir = workdir or os.getcwd()
    with tempfile.NamedTemporaryFile(mode="w", suffix=".xsh", delete=False) as f:
        for cmd in commands:
            f.write(cmd + "\n")
        script_path = f.name
    env = dict(os.environ)
    env.setdefault("NO_COLOR", "1")
    argv = [sys.executable, "-m", "assistant", script_path]
    if config_path:
        argv += ["--config", config_path]
    start = time.time()
    try:
        proc = subprocess.run(argv, cwd=workdir, env=env, capture_output=True, text=True, timeout=timeout)
        elapsed = time.time() - start
        return proc.stdout or "", (proc.stderr or "").strip(), elapsed
    except subprocess.TimeoutExpired:
        return "", f"command timed out after {timeout}s", time.time() - start
    finally:
        try:
            os.unlink(script_path)
        except OSError:
            pass


def _git(workdir: str, *args: str) -> str:
    try:
        out = subprocess.run(["git", *args], cwd=workdir, capture_output=True, text=True, timeout=10)
        return (out.stdout or "").strip()
    except Exception:
        return ""


def format_reply(input_text: str, output: str, errors: str, elapsed: float, workdir: Optional[str] = None, assistant_version: Optional[str] = None) -> str:
    """Render the standard markdown reply for a bot execution."""
    workdir = workdir or os.getcwd()
    branch = _git(workdir, "rev-parse", "--abbrev-ref", "HEAD") or "unknown"
    python_version = platform.python_version()
    if assistant_version is None:
        try:
            import assistant

            assistant_version = assistant.__version__
        except Exception:
            assistant_version = "unknown"
    output_block = (output or "").rstrip() or "(no output)"
    if errors:
        output_block += "\n\n**stderr:**\n```\n" + errors.rstrip() + "\n```"
    return (
        "### *Assistant*:\n"
        f"> {input_text}\n"
        "\n"
        "```shell\n"
        f"{workdir} on {branch} via Python v{python_version} took {elapsed:.1f}s\n"
        f"?  {input_text}\n"
        "Assistant ────────────────────────\n"
        f"{output_block}\n"
        "────────────────────────────\n"
        "```\n"
        "\n"
        f"_Using verison: `{assistant_version}`_"
    )
