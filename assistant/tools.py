import os
import sys
import tempfile
import signal
import threading
import subprocess
import time
import re
import pty
import select
import fcntl
import struct
import shutil
import termios
import html
import urllib
import termios

from assistant.config import get_config

_sigttou_received = threading.Event()
_agent_execution_context = False


def _is_python_runner(code: str) -> str:
    """Check if code should be run as Python via python interpreter.

    Returns "python" for Python code that should run via python3 -c,
    "execer" for xonsh-specific code that needs execer,
    "shell" for simple shell commands.
    """
    stripped = code.strip()
    if not stripped:
        return "execer"
    # Multi-line code is likely Python or complex bash (handled elsewhere)
    if "\n" in stripped:
        return "execer"
    # Xonsh-specific syntax - needs execer
    xonsh_special_chars = ["$(", "!(", "@(", "${"]
    if any(s in stripped for s in xonsh_special_chars) or "`" in stripped:
        return "execer"
    # Xonsh environment variable at start (standalone like $HOME)
    if re.match(r"^\$[a-zA-Z_][a-zA-Z0-9_]*$", stripped):
        return "execer"
    # Xonsh environment variable assignment: $VAR = value
    if re.match(r"^\$[a-zA-Z_][a-zA-Z0-9_]*\s*=", stripped):
        return "execer"
    # Xonsh path objects: p'/path' or p"/path"
    if stripped.startswith("p'") or stripped.startswith('p"'):
        return "execer"
    # Xonsh @.imp module access: @.imp.json, @.imp.pandas, etc.
    if "@.imp." in stripped:
        return "execer"
    # Xonsh environment variable attribute/method access: $VAR.attr or $VAR.method()
    xonsh_env_attr = re.compile(r"^\$[a-zA-Z_][a-zA-Z0-9_]*\.[a-zA-Z_]")
    if xonsh_env_attr.match(stripped):
        return "execer"
    # Xonsh alias assignment: aliases['key'] = ...
    if stripped.startswith("aliases["):
        return "execer"
    # Xonsh xontrib command
    if stripped.startswith("xontrib "):
        return "execer"
    # Xonsh bang subprocess: cmd!(args)
    if "!(" in stripped:
        return "execer"
    # Python list/set/dict comprehensions or generator expressions
    if re.match(r"^\[.+\s+for\s+.+in\s+", stripped):
        return "execer"
    if re.match(r"^\{.+\s+for\s+.+in\s+", stripped):
        return "execer"
    if re.match(r"^\(.+\s+for\s+.+in\s+", stripped):
        return "execer"

    # Python keywords / syntax at the start of the line
    first_token = stripped.split()[0] if stripped.split() else ""

    # Xonsh builtin commands
    xonsh_builtins = {"xonfig", "history"}
    if first_token in xonsh_builtins:
        return "execer"

    # Natural Language Heuristics:
    if stripped.endswith("?"):
        return "execer"
    if re.match(r"^[,;]\s", stripped):
        return "execer"
    if stripped.startswith("..."):
        return "execer"
    _nl_short_responses = {"oui", "non", "yes", "no", "salut", "bonjour", "hello", "hi"}
    if first_token.lower() in _nl_short_responses:
        return "execer"
    _nl_starters = {
        "salut",
        "hello",
        "hi",
        "assistant",
        "alors",
        "dis",
        "peux-tu",
        "comment",
        "pourquoi",
        "est-ce",
    }
    if first_token.lower() in _nl_starters:
        if len(stripped.split()) > 1 or stripped.endswith("!"):
            return "execer"

    # Python arithmetic expressions at start
    if re.match(r"^[\d\.\-\+\*\/\%\s]+$", stripped):
        return "execer"
    # Xonsh-specific keywords that should NOT be treated as Python
    # "alias" is a xonsh builtin for creating command aliases
    _xonsh_keywords = {"alias", "xonfig", "history", "xontrib"}
    if first_token in _xonsh_keywords:
        return "execer"

    _python_keywords = {
        "import",
        "from",
        "def",
        "class",
        "return",
        "yield",
        "lambda",
        "raise",
        "try",
        "except",
        "finally",
        "with",
        "assert",
        "del",
        "global",
        "nonlocal",
        "pass",
        "break",
        "continue",
        "if",
        "else",
        "elif",
        "for",
        "while",
        "match",
        "case",
        "async",
        "await",
    }
    if first_token in _python_keywords:
        return "python"
    # Python function calls / assignments: x = ..., foo(...)
    # But allow shell commands with VAR=val syntax
    if "=" in stripped and "==" not in stripped:
        lhs = stripped.split("=", 1)[0].strip()
        if lhs.isidentifier():
            rhs = stripped.split("=", 1)[1]
            if " " in stripped.split("=")[0]:
                return "python"
            elif " " in rhs and not rhs.startswith(" "):
                pass
            else:
                # Check if RHS looks like a shell command being assigned to a variable
                # e.g., shell_cmd = "date +%s" should be execer (xonsh can interpolate)
                if re.match(r'^"[^"]*\+[^"]*"$|^"[^"]*\|[^"]*"$', rhs.strip()):
                    return "execer"
                return "python"
    # Python function calls: f(x), math.sin(x)
    if stripped.endswith(")"):
        if "(" in stripped:
            caller = stripped.split("(", 1)[0].strip()
            if all(c.isalnum() or c in "_." for c in caller) and caller:
                # Special case: exec("command") should be xonsh, not python
                if caller == "exec":
                    return "execer"
                return "python"
    # print(...) is Python
    if stripped.startswith("print(") or stripped.startswith("print ("):
        return "python"

    # EXEC FUNCTION: exec("shell command") should be xonsh, not python3
    # exec() in Python doesn't execute shell commands, but xonsh can help
    if re.match(r"^\s*exec\s*\(", stripped):
        return "execer"

    # Python subprocess calls

    subprocess_pattern = re.compile(
        r"^\s*(subprocess\.(run|call|Popen|check_output|check_call|DEVNULL)|"
        r"import\s+subprocess\s*;?\s*subprocess\.|"
        r"from\s+subprocess\s+import.*\s*;?\s*subprocess\.)",
        re.IGNORECASE,
    )
    if subprocess_pattern.search(stripped):
        return "execer"

    # Robust NL detection: if not executable and doesn't match shell patterns, treat as NL
    has_shell_ops = any(op in stripped for op in ["|", "||", "&&", ">", ">>", "<<"])
    has_var_prefix = re.match(
        r"^[A-Za-z_][A-Za-z0-9_]*=", stripped.split()[0] if stripped else ""
    )
    is_cd_cmd = stripped.startswith("cd ")

    if has_shell_ops or has_var_prefix or is_cd_cmd:
        # Has shell operators or VAR=value prefix or cd command - it's likely shell
        pass
    elif " " in stripped or any(c in stripped for c in "-|&;`$(){}<>\n"):
        # Multi-word: if first token is not an executable and not a known pattern, it's likely NL
        if not shutil.which(first_token):
            return "execer"
    else:
        # Single word without special chars: if not executable, treat as NL
        if not shutil.which(first_token):
            return "execer"

    return "shell"


def _is_simple_shell_command(code: str) -> bool:
    """Check if code is a simple external shell command (not Python/xonsh-specific).

    Returns True for shell commands, False for Python/xonsh code.
    """
    return _is_python_runner(code) == "shell"


def _is_python_code(code: str) -> bool:
    """Check if code is Python code that should run via python interpreter."""
    stripped = code.strip()
    if not stripped:
        return False
    if "\n" in stripped:
        return True
    if any(s in stripped for s in ["$(", "!(", "@(", "${"]):
        return True
    if re.match(r"^\$[a-zA-Z_][a-zA-Z0-9_]*$", stripped):
        return True
    if re.match(r"^\$[a-zA-Z_][a-zA-Z0-9_]*\s*=", stripped):
        return True
    if stripped.startswith("p'") or stripped.startswith('p"'):
        return True
    if "@.imp." in stripped:
        return True
    xonsh_env_attr = re.compile(r"^\$[a-zA-Z_][a-zA-Z0-9_]*\.[a-zA-Z_]")
    if xonsh_env_attr.match(stripped):
        return True
    if stripped.startswith("aliases["):
        return True
    if stripped.startswith("xontrib "):
        return True
    if "!(" in stripped:
        return True
    if re.match(r"^\[.+\s+for\s+.+in\s+", stripped):
        return True
    if re.match(r"^\{.+\s+for\s+.+in\s+", stripped):
        return True
    if re.match(r"^\(.+\s+for\s+.+in\s+", stripped):
        return True
    first_token = stripped.split()[0] if stripped.split() else ""
    if stripped.endswith("?"):
        return True
    if re.match(r"^[,;]\s", stripped):
        return True
    if stripped.startswith("..."):
        return True
    _nl_starters = {
        "salut",
        "hello",
        "hi",
        "assistant",
        "alors",
        "dis",
        "peux-tu",
        "comment",
        "pourquoi",
        "est-ce",
    }
    if first_token.lower() in _nl_starters:
        if len(stripped.split()) > 1 or stripped.endswith("!"):
            return True
    if re.match(r"^[\d\.\-\+\*\/\%\s]+$", stripped):
        return True
    _python_keywords = {
        "import",
        "from",
        "def",
        "class",
        "return",
        "yield",
        "lambda",
        "raise",
        "try",
        "except",
        "finally",
        "with",
        "assert",
        "del",
        "global",
        "nonlocal",
        "pass",
        "break",
        "continue",
        "if",
        "else",
        "elif",
        "for",
        "while",
        "match",
        "case",
        "async",
        "await",
    }
    if first_token in _python_keywords:
        return True
    if "=" in stripped and "==" not in stripped:
        lhs = stripped.split("=", 1)[0].strip()
        if lhs.isidentifier():
            rhs = stripped.split("=", 1)[1]
            if " " in stripped.split("=")[0]:
                return True
            elif " " in rhs and not rhs.startswith(" "):
                pass
            else:
                return True
    if stripped.endswith(")"):
        if "(" in stripped:
            caller = stripped.split("(", 1)[0].strip()
            if all(c.isalnum() or c in "_." for c in caller) and caller:
                return True
    if stripped.startswith("print(") or stripped.startswith("print ("):
        return True
    return False


def _handle_cd_in_command(code: str) -> tuple[bool, str]:
    """Handle cd commands in shell code, executing them in the parent process.

    Returns a tuple of (handled, remaining_code).
    - handled=True means cd was executed and remaining_code is what should run
    - handled=False means no cd was found to handle
    """

    # Match cd at start of first line, capture everything after the first line as remaining
    # Handle both "cd dir\nnext command" AND "cd dir && next command"
    cd_pattern = re.compile(r"^\s*cd\s+(\S+)(.*)$", re.IGNORECASE | re.MULTILINE)
    match = cd_pattern.match(code)
    if match:
        target_dir = match.group(1)
        rest_of_line = match.group(2).strip()

        # Get everything after the first line as remaining
        lines = code.split("\n")
        remaining_from_newlines = "\n".join(lines[1:]).strip()

        # Combine rest_of_line (after && on same line) and remaining from newlines
        if rest_of_line:
            # Remove leading && if present
            rest_of_line = rest_of_line.lstrip("&").strip()
            if remaining_from_newlines:
                remaining = f"{rest_of_line}\n{remaining_from_newlines}"
            else:
                remaining = rest_of_line
        else:
            remaining = remaining_from_newlines

        # Expand ~ to HOME
        if target_dir.startswith("~"):
            target_dir = os.path.expanduser(target_dir)

        try:
            os.chdir(target_dir)

            # Update shell's precwd so prompt updates correctly
            try:
                from xonsh import XSH

                if hasattr(XSH, "shell") and hasattr(XSH.shell, "shell"):
                    XSH.shell.shell._fix_cwd()
            except Exception:
                pass

            home = os.environ.get("HOME", "~")
            cwd = os.getcwd().replace(home, "~")
            # Return success message showing new directory instead of running echo ""
            if remaining:
                # Prepend directory change message to the output
                return True, remaining
            else:
                return True, f'echo "Changed directory to {cwd}"'
        except FileNotFoundError:
            return True, f'echo "cd: {target_dir}: No such file or directory"'
        except Exception as e:
            return True, f'echo "cd: {target_dir}: {e}"'

    return False, code


# Bash control structures that indicate complex/multi-line bash
_BASH_ONLY_KEYWORDS = {
    "then",
    "do",
    "fi",
    "done",
    "esac",
    "function",
}

_SHARED_KEYWORDS = {
    "if",
    "else",
    "elif",
    "for",
    "while",
    "until",
    "case",
    "in",
}


def _is_complex_bash(code: str) -> bool:
    """Detect if code contains complex bash structures that xonsh cannot parse.

    Xonsh's execer.exec() can only handle simple single-line shell commands.
    Multi-line structures with if/fi, for/done, etc. will raise SyntaxError.

    Returns True if the code should be executed via subprocess instead of xonsh.
    """
    import re

    if not code or not code.strip():
        return False

    lines = code.strip().split("\n")

    # Single line - check for complex bash on single line (semicolon separated)
    if len(lines) == 1:
        # Check for line continuation character
        if lines[0].rstrip().endswith("\\"):
            return True
        # Check for heredoc
        if "<<" in lines[0]:
            return True
        # Check for control keywords separated by semicolons
        stripped = lines[0].strip().lower()
        # Split on semicolons to check each segment
        segments = re.split(r";", stripped)
        for seg in segments:
            seg = seg.strip()
            if not seg:
                continue
            words = seg.split()
            if not words:
                continue
            first_word = words[0]
            if first_word in _BASH_ONLY_KEYWORDS:
                return True
            if first_word in _SHARED_KEYWORDS:
                content_no_comment = seg.split("#")[0].strip()
                if ":" in content_no_comment:
                    if re.search(
                        r"\bthen\b|\bdo\b|\bfi\b|\bdone\b", content_no_comment
                    ):
                        return True
                    continue
                return True
        return False

    # Multi-line code - check for bash control structures
    for line in lines:
        stripped_full = line.strip().lower()
        # Skip empty lines and comments
        if not stripped_full or stripped_full.startswith("#"):
            continue

        # Check for control keywords at start of line or after semicolon
        segments = re.split(r"[;|&]", stripped_full)
        for seg in segments:
            seg = seg.strip()
            if not seg:
                continue
            words = seg.split()
            if not words:
                continue

            first_word = words[0]
            if first_word in _BASH_ONLY_KEYWORDS:
                return True

            if first_word in _SHARED_KEYWORDS:
                # If it's a shared keyword, check if it looks like Python/Xonsh
                # Python/Xonsh lines with these keywords typically have a colon
                content_no_comment = seg.split("#")[0].strip()
                if ":" in content_no_comment:
                    # If it has a colon but also bash keywords like 'then' or 'do', it's bash
                    # Use word boundary to avoid matching 'fi' in 'file', 'do' in 'done', etc.
                    if re.search(
                        r"\bthen\b|\bdo\b|\bfi\b|\bdone\b", content_no_comment
                    ):
                        return True
                    continue
                return True

        # Check for heredoc markers
        if "<<" in stripped_full:
            return True

    return False


def _sigttou_handler(signum, frame):
    _sigttou_received.set()


XONSH_TOOL = {
    "type": "function",
    "function": {
        "name": "xonsh",
        "description": ("Execute xonsh code.\n"),
        "parameters": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "Xonsh code to evaluate and execute.",
                }
            },
            "required": ["code"],
        },
    },
}

MEMORY_SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "memory_search",
        "description": "Search the persistent memory database for relevant information.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The search query to look for in memory.",
                }
            },
            "required": ["query"],
        },
    },
}

MEMORY_ADD_TOOL = {
    "type": "function",
    "function": {
        "name": "memory_add",
        "description": "Add new information to the persistent memory database.",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "The text to store in memory.",
                }
            },
            "required": ["text"],
        },
    },
}

WEB_SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "web_search",
        "description": "Search the web using SearXNG. Returns search results with titles, URLs, and snippets. Use for finding current information, news, documentation, or any web content.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The search query.",
                },
                "num_results": {
                    "type": "integer",
                    "description": "Maximum number of results to return (1-10).",
                    "default": 5,
                },
            },
            "required": ["query"],
        },
    },
}

READ_WEBPAGE_TOOL = {
    "type": "function",
    "function": {
        "name": "read_webpage",
        "description": (
            "Fetch and extract readable text content from a web page URL. "
            "Returns the main textual content of the page, stripped of HTML tags and scripts. "
            "Useful for reading documentation, articles, API references, etc."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "The full URL of the web page to read.",
                },
                "max_length": {
                    "type": "integer",
                    "description": "Maximum number of characters to return (default: 8000).",
                    "default": 8000,
                },
            },
            "required": ["url"],
        },
    },
}

READ_FILE_TOOL = {
    "type": "function",
    "function": {
        "name": "read_file",
        "description": (
            "Read the contents of a (text) file from the local filesystem. "
            "Mostly used to read text files, prefer parsing option when applicable. "
            "Returns the file contents with line numbers. "
            "Use start_line and end_line to read specific sections of large files."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Absolute or relative path to the file to read.",
                },
                "start_line": {
                    "type": "integer",
                    "description": "First line to read (1-indexed, inclusive). Omit to start from beginning.",
                },
                "end_line": {
                    "type": "integer",
                    "description": "Last line to read (1-indexed, inclusive). Omit to read to end.",
                },
            },
            "required": ["path"],
        },
    },
}

EDIT_FILE_TOOL = {
    "type": "function",
    "function": {
        "name": "edit_file",
        "description": (
            "Edit a (text) file by replacing exact text content. "
            "Specify the file path, the exact text to find (old_text), and the replacement text (new_text). "
            "The old_text must match exactly (including whitespace and indentation). "
            "Only the first occurrence is replaced by default; set replace_all to true to replace all occurrences."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Absolute or relative path to the file to edit.",
                },
                "old_text": {
                    "type": "string",
                    "description": "The exact text to find in the file. Must match exactly including whitespace.",
                },
                "new_text": {
                    "type": "string",
                    "description": "The replacement text.",
                },
                "replace_all": {
                    "type": "boolean",
                    "description": "If true, replace all occurrences. Default: false (replace first only).",
                    "default": False,
                },
            },
            "required": ["path", "old_text", "new_text"],
        },
    },
}

WRITE_FILE_TOOL = {
    "type": "function",
    "function": {
        "name": "write_file",
        "description": (
            "Create or overwrite a file with the given content. "
            "Parent directories are created automatically if they don't exist. "
            "Use this to create new files or completely replace existing file contents."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Absolute or relative path to the file to write.",
                },
                "content": {
                    "type": "string",
                    "description": "The full content to write to the file.",
                },
                "create_dirs": {
                    "type": "boolean",
                    "description": "If true (default), create parent directories if they don't exist.",
                    "default": True,
                },
            },
            "required": ["path", "content"],
        },
    },
}


def _run_interactive(code: str, reset: bool = True) -> int:
    """Run *code* as a shell command with full foreground terminal control.

    Unlike plain subprocess.run(shell=True), this function:
    1. Resets the terminal to a sane state (in case a prior process left it in
       raw mode after being killed).
    2. Gives the child its own process group (os.setpgid).
    3. Transfers the controlling terminal to that group (os.tcsetpgrp) so TUI
       programs such as nvim, htop, less, etc. work correctly.
    4. Reclaims the terminal when the child exits.
    """
    our_pgid = os.getpgrp()

    # Open controlling terminal; fall back to simple run if unavailable.
    try:
        tty_fd = os.open("/dev/tty", os.O_RDWR)
    except OSError:
        return subprocess.run(code, shell=True).returncode

    # Reset terminal only if explicitly requested (e.g., if a prior TUI was killed).
    if reset:
        subprocess.run(["stty", "sane"], stdin=tty_fd, stderr=subprocess.DEVNULL)

        # Also reset VT100 terminal emulator state (ANSI).
        # We disable mouse tracking and bracketed paste that may have been left active.
        reset_seq = (
            b"\x1b[?2004l\x1b[?1000l\x1b[?1001l\x1b[?1002l\x1b[?1003l"
            b"\x1b[?1005l\x1b[?1006l\x1b[?1015l\x1b[?1016l"
        )
        try:
            os.write(tty_fd, reset_seq)
        except OSError:
            pass

    # Ignore SIGTTOU in *parent* while we call tcsetpgrp (otherwise we'd
    # send ourselves SIGTTOU when changing the terminal foreground group).
    old_ttou = signal.signal(signal.SIGTTOU, signal.SIG_IGN)
    returncode = 1
    try:
        proc = subprocess.Popen(
            code,
            shell=True,
            stdin=sys.stdin,
            stdout=sys.stdout,
            stderr=sys.stderr,
            preexec_fn=lambda: os.setpgid(0, 0),  # child owns its process group
        )
        child_pgid = proc.pid  # after setpgid(0,0), pgid == pid

        # Hand the terminal to the child's group
        try:
            os.tcsetpgrp(tty_fd, child_pgid)
        except OSError:
            pass

        try:
            proc.wait()
        except KeyboardInterrupt:
            proc.send_signal(signal.SIGINT)
            proc.wait()

        returncode = proc.returncode
    finally:
        # Reclaim the terminal and restore signal handler
        try:
            os.tcsetpgrp(tty_fd, our_pgid)
        except OSError:
            pass
        os.close(tty_fd)
        signal.signal(signal.SIGTTOU, old_ttou)

    return returncode


def _run_smart_shell(code: str, command_name: str = None) -> tuple[str, int, bool]:
    """Run code in a PTY environment, detecting ANSI sequences for TUI awareness.

    Returns (output, returncode, is_tui)
    """
    master_fd, slave_fd = pty.openpty()
    is_tui = False

    # Set up environment for PTY
    env = os.environ.copy()
    env["TERM"] = env.get("TERM", "xterm-256color")

    # Set terminal size to match parent terminal
    try:
        import fcntl
        import termios

        # Get current terminal size
        parent_fd = sys.stdin.fileno()
        current_size = fcntl.ioctl(parent_fd, termios.TIOCGWINSZ, b"\x00" * 8)
        rows, cols, xpixel, ypixel = struct.unpack("HHHH", current_size)

        # Set PTY slave to same size
        slave_size = struct.pack("HHHH", rows, cols, xpixel, ypixel)
        fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, slave_size)
    except (ImportError, OSError, AttributeError):
        # If we can't set terminal size, continue anyway
        pass

    # Fork child process
    pid = os.fork()
    if pid == 0:  # Child
        # Close master, set slave as controlling terminal
        os.close(master_fd)
        os.setsid()  # Create new session
        try:
            os.tcsetpgrp(slave_fd, os.getpid())  # Set as foreground process group
        except OSError:
            pass  # Ignore if not possible (e.g., in tests)

        # Set slave as stdin/stdout/stderr
        os.dup2(slave_fd, 0)
        os.dup2(slave_fd, 1)
        os.dup2(slave_fd, 2)

        # Close extra slave fd
        if slave_fd > 2:
            os.close(slave_fd)

        # Execute the command
        os.execle("/bin/bash", "/bin/bash", "-c", code, env)
        os._exit(1)  # Should not reach here

    # Parent process
    os.close(slave_fd)

    # Make master non-blocking
    fcntl.fcntl(
        master_fd, fcntl.F_SETFL, fcntl.fcntl(master_fd, fcntl.F_GETFL) | os.O_NONBLOCK
    )

    # Read loop
    buffer = b""
    while True:
        try:
            ready, _, _ = select.select([master_fd], [], [], 0.1)
            if ready:
                data = os.read(master_fd, 1024)
                if not data:
                    break
                buffer += data
            else:
                # Check if child is still alive
                try:
                    os.waitpid(pid, os.WNOHANG)
                except OSError:
                    break
        except OSError:
            break

    # Wait for child to finish
    _, status = os.waitpid(pid, 0)
    returncode = os.WEXITSTATUS(status) if os.WIFEXITED(status) else 1

    # Decode output
    try:
        decoded = buffer.decode("utf-8", errors="replace")
    except UnicodeDecodeError:
        decoded = buffer.decode("latin-1", errors="replace")

    # Detect ANSI sequences for TUI
    ansi_pattern = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")
    cursor_pattern = re.compile(r"\x1b\[[0-9;]*[Hf]")
    clear_pattern = re.compile(r"\x1b\[[02]J")

    ansi_count = len(ansi_pattern.findall(decoded))
    cursor_moves = len(cursor_pattern.findall(decoded))
    clears = len(clear_pattern.findall(decoded))

    # Known TUI commands that should always run interactively
    known_tuis = {
        "vim",
        "nvim",
        "vi",
        "nano",
        "emacs",
        "htop",
        "top",
        "nvtop",
        "less",
        "more",
        "man",
        "info",
        "screen",
        "tmux",
        "mutt",
        "mail",
        "bpytop",
        "btop",
        "iftop",
        "nload",
        "iotop",
        "powertop",
    }

    # Check if command is a known TUI
    if command_name:
        cmd_base = command_name.split("/")[-1]  # Get basename
        if cmd_base in known_tuis:
            is_tui = True
    else:
        # Fallback to ANSI detection for unknown commands
        # - Screen clears indicate full-screen apps
        # - Many cursor movements suggest interactive positioning
        # - Very high ANSI count with cursor moves suggests complex interface
        is_tui = (
            clears > 0 or cursor_moves > 10 or (ansi_count > 50 and cursor_moves > 5)
        )

    os.close(master_fd)
    return decoded, returncode, is_tui


def _execute_complex_bash(
    code: str,
    orig_term_attrs,
    run_interactive_fn,
) -> dict:
    """Execute complex bash code that xonsh cannot parse (multi-line with if/fi, etc.).

    Uses subprocess to run the code with similar TUI detection as the main execute_xonsh.
    """

    # Use PTY for complex bash
    try:
        # Extract command name for TUI detection
        command_name = code.strip().split()[0] if code.strip() else ""
        output, returncode, is_tui = _run_smart_shell(code, command_name)

        if is_tui:
            # Run interactively
            try:
                rc = run_interactive_fn(code, reset=False)
                prefix = "[interactive] " if _agent_execution_context else ""
                return {
                    "content": f"{prefix}Command exited with code {rc}.",
                    "is_error": rc != 0,
                }
            except Exception as e:
                return {
                    "content": f"Interactive fallback failed: {e}",
                    "is_error": True,
                }

        # Clean ANSI for output
        out = re.sub(r"\x1b\]0;[^\x07]*\x07", "", output)
        out = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", out)
        out = out.strip()

        from assistant.config import get_config as _gc

        cfg = _gc()
        max_len = cfg.max_command_output_length
        if len(out) > max_len:
            out = (
                out[:max_len]
                + "\n...[OUTPUT TRUNCATED] Output too large. Please explore it by window using tools like 'head', 'tail', 'grep' and such."
            )

        return {"content": out, "is_error": returncode != 0}
    except Exception as e:
        return {"content": f"PTY execution failed: {e}", "is_error": True}


def _execute_python_code(code: str, ctx: dict) -> None:
    """Execute Python code (statements or expressions) in xonsh context.

    Tries exec() first (statements: def, class, import, assignments),
    then eval() (expressions: variable names, calculations).
    For potentially interactive commands (help(), input()), uses subprocess
    with timeout to avoid blocking on stdin.
    """
    import subprocess as _subprocess

    code = code.strip()
    if not code:
        return

    # Check if this looks like an interactive Python call that needs stdin
    # help(), input(), and similar that block waiting for user input
    if re.match(r"^\s*help\s*\(\s*\)", code):
        try:
            result = _subprocess.run(
                ["python", "-c", code],
                input="quit\n",
                capture_output=True,
                text=True,
                timeout=3,
            )
            if result.stdout:
                print(result.stdout)
            if result.stderr:
                print(result.stderr, file=sys.stderr)
            return
        except _subprocess.TimeoutExpired:
            print(
                "Error: Command requires interactive terminal. Use 'run_interactive' command or execute directly in terminal.",
                file=sys.stderr,
            )
            return

    # For input() calls, try to provide empty input to avoid hanging
    if re.match(r"^\s*input\s*\(\s*\)", code):
        try:
            result = _subprocess.run(
                ["python", "-c", code],
                input="\n",
                capture_output=True,
                text=True,
                timeout=2,
            )
            if result.stdout:
                print(result.stdout)
            if result.stderr:
                print(result.stderr, file=sys.stderr)
            return
        except _subprocess.TimeoutExpired:
            print(
                "Error: Command requires interactive terminal. Use 'run_interactive' command or execute directly in terminal.",
                file=sys.stderr,
            )
            return

    exec_error = None
    try:
        exec(code, ctx, ctx)
    except SyntaxError as e:
        exec_error = e
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return

    if exec_error is not None:
        try:
            result = eval(code, ctx, ctx)
            if result is not None:
                print(repr(result), file=sys.stdout)
        except SyntaxError:
            pass
        except Exception as e:
            print(f"Error: {e}", file=sys.stderr)


def execute_xonsh(args: dict) -> dict:
    """Execute code in the persistent xonsh environment.

    Detects interactive/TUI commands via three mechanisms:
    1. Xonsh SIGTTOU/SIGTTIN suspension message (gping, htop)
    2. Terminal attributes changed (nvim, vi set raw mode)
    3. Output contains 'not to a terminal' warning (vim, less)
    On detection, kills the stuck process and re-runs interactively.
    """

    code = args.get("code", "")
    global _agent_execution_context
    _agent_execution_context = True
    try:
        import builtins

        # Ensure xonsh environment is initialized
        if not (
            hasattr(builtins, "__xonsh__") and hasattr(builtins.__xonsh__, "execer")
        ):
            from xonsh.main import setup

            setup()

        # Check again after setup()
        if not (
            hasattr(builtins, "__xonsh__") and hasattr(builtins.__xonsh__, "execer")
        ):
            return {"content": "Xonsh environment not ready.", "is_error": True}

        execer = builtins.__xonsh__.execer
        ctx = builtins.__xonsh__.ctx

        # Disable pagers so tools like git/man don't invoke less/more
        # which would change terminal attributes and trigger interactive detection.
        _pager_vars = {
            "GIT_PAGER": "cat",
            "PAGER": "cat",
            "MANPAGER": "cat",
            "GIT_TERMINAL_PROMPT": "0",
        }
        _pager_env_backup = {k: os.environ.get(k) for k in _pager_vars}
        _xonsh_env_backup = {}
        for _k, _v in _pager_vars.items():
            os.environ[_k] = _v
        # Also set in xonsh's own env (xonsh may not read os.environ for subprocess env)
        try:
            if hasattr(builtins, "__xonsh__") and hasattr(builtins.__xonsh__, "env"):
                _xenv = builtins.__xonsh__.env
                for _k, _v in _pager_vars.items():
                    _xonsh_env_backup[_k] = _xenv.get(_k)
                    _xenv[_k] = _v
        except Exception:
            pass

        try:
            # Save terminal state before execution
            try:
                orig_term_attrs = termios.tcgetattr(sys.stdin.fileno())
            except (termios.error, OSError, ValueError):
                orig_term_attrs = None

            # PRE-DETECTION 2: If it's complex bash (multi-line with if/fi, for/done, etc.),
            # execute via subprocess instead of xonsh execer which cannot parse these structures
            if _is_complex_bash(code):
                return _execute_complex_bash(code, orig_term_attrs, _run_interactive)

            # Handle cd commands early - before checking if it's simple shell command
            # This ensures cd + multi-line commands work correctly
            cd_handled, remaining_code = _handle_cd_in_command(code)
            if cd_handled:
                if not remaining_code:
                    return {"content": "Changed directory.", "is_error": False}
                # Use the remaining code for further processing
                code = remaining_code
                # Re-check if the remaining code can run via subprocess
                # (cd was handled, so we check what remains)
                # If remaining is multi-line, we need to handle it specially
                # to ensure output is captured (execer path doesn't capture subprocess output)
                if "\n" in code:
                    return _execute_complex_bash(
                        code, orig_term_attrs, _run_interactive
                    )

            # Detect if this is a simple external shell command vs Python/xonsh code.
            # Simple shell commands are run via subprocess.run for reliable output capture.
            # Xonsh's execer in uncaptured mode connects subprocesses to saved terminal fds,
            # which bypasses our dup2 redirect and leaks output to the terminal.
            _runner = _is_python_runner(code)

            # Get timeout config early (needed for multiple execution paths)
            from assistant.config import get_config

            _cfg = get_config()
            _timeout = _cfg.command_timeout

            command_name = code.strip().split()[0] if code.strip() else ""
            interactive_xonsh_builtins = {"xonfig"}
            if _runner == "execer" and command_name in interactive_xonsh_builtins:
                # Check if stdin is a TTY for interactive commands
                if not os.isatty(sys.stdin.fileno()):
                    return {
                        "content": f"Command '{code}' requires an interactive terminal. Please run it directly in a terminal session.",
                        "is_error": True,
                    }
                try:
                    code_obj = builtins.__xonsh__.execer.compile(code)
                    builtins.__xonsh__.execer.exec(code_obj, builtins.__xonsh__.ctx)
                    return {"content": "", "is_error": False}
                except Exception as e:
                    return {"content": f"Error: {e}", "is_error": True}

            # For all other "execer" code (multi-line with $(date), aliases, etc.),
            # use xonsh -c subprocess instead of the execer which has issues with
            # For all other 'execer' code (multi-line with $(date), aliases, etc.),
            # use xonsh -c subprocess instead of the execer which has issues with
            # frame globals for multi-line code
            if _runner == "execer":
                # Pre-process: Convert xonsh 'alias foo = cmd' syntax to aliases dict
                # This is needed because 'xonsh -c' doesn't handle the alias keyword properly
                # but aliases['foo'] = 'cmd' works correctly
                # Do this first so it's handled along with other xonsh syntax
                code_to_execute = code
                if "alias " in code and "aliases[" not in code:
                    # Find all alias definitions and convert them all
                    # Use finditer to get all matches in reverse order
                    alias_pattern = re.compile(
                        r"^alias ([a-zA-Z_][a-zA-Z0-9_]*)\b", re.MULTILINE
                    )
                    matches = list(alias_pattern.finditer(code_to_execute))
                    for match in reversed(matches):
                        alias_name = match.group(1)
                        # Find the full line for this alias
                        line_start = match.start()
                        line_end = code_to_execute.find("\n", line_start)
                        if line_end == -1:
                            line_end = len(code_to_execute)
                        full_line = code_to_execute[line_start:line_end]

                        # Extract the command part (after '=')
                        if "=" in full_line:
                            alias_cmd = full_line.split("=", 1)[1].strip()
                            # Remove surrounding quotes if present
                            if (
                                alias_cmd.startswith("\u0027")
                                and alias_cmd.endswith("\u0027")
                            ) or (
                                alias_cmd.startswith('"') and alias_cmd.endswith('"')
                            ):
                                alias_cmd = alias_cmd[1:-1]
                            # Replace this line
                            replacement = (
                                f"aliases[{repr(alias_name)}] = {repr(alias_cmd)}"
                            )
                            code_to_execute = (
                                code_to_execute[:line_start]
                                + replacement
                                + code_to_execute[line_end:]
                            )

                # Check for xonsh-specific syntax that needs xonsh -c
                # (now using code_to_execute which has alias conversion applied)
                xonsh_syntax_chars = ["$(", "!(", "@(", "${", "`"]
                if (
                    any(s in code_to_execute for s in xonsh_syntax_chars)
                    or "aliases[" in code_to_execute
                ):
                    # Use xonsh -c subprocess for command substitution
                    shell_result = subprocess.run(
                        ["xonsh", "-c", code_to_execute],
                        capture_output=True,
                        text=True,
                        timeout=_timeout,
                    )
                    out = shell_result.stdout.strip()
                    err = shell_result.stderr.strip()
                    res = out
                    if err:
                        res += f"\nError: {err}"
                    return {"content": res, "is_error": shell_result.returncode != 0}

            if _runner == "python" and not _is_complex_bash(code):
                import subprocess as _sp

                try:
                    result = _sp.run(
                        ["python3", "-c", code],
                        capture_output=True,
                        text=True,
                        timeout=_timeout,
                    )
                    out = result.stdout.strip()
                    err = result.stderr.strip()

                    res = out
                    if err:
                        res += f"\nError: {err}"

                    from assistant.config import get_config

                    cfg = get_config()
                    max_len = cfg.max_command_output_length
                    if len(res) > max_len:
                        res = (
                            res[:max_len] + "\n...[OUTPUT TRUNCATED] Output too large."
                        )

                    return {"content": res, "is_error": result.returncode != 0}
                except _sp.TimeoutExpired:
                    return {"content": "Python command timed out", "is_error": True}
                except Exception as e:
                    return {"content": f"Python execution error: {e}", "is_error": True}

            if _runner == "shell" and not _is_complex_bash(code):
                # Check if this is a known TUI command - if so, run interactively without PTY testing
                command_name = code.strip().split()[0] if code.strip() else ""
                known_tuis = {
                    "vim",
                    "nvim",
                    "vi",
                    "nano",
                    "emacs",
                    "htop",
                    "top",
                    "nvtop",
                    "less",
                    "more",
                    "man",
                    "info",
                    "screen",
                    "tmux",
                    "mutt",
                    "mail",
                    "bpytop",
                    "btop",
                    "iftop",
                    "nload",
                    "iotop",
                    "powertop",
                    "xonfig",
                }
                if command_name in known_tuis:
                    # Known TUI - run interactively directly
                    try:
                        rc = _run_interactive(code, reset=True)
                        prefix = "[interactive] " if _agent_execution_context else ""
                        return {
                            "content": f"{prefix}Command exited with code {rc}.",
                            "is_error": rc != 0,
                        }
                    except Exception as e:
                        return {
                            "content": f"Interactive execution failed: {e}",
                            "is_error": True,
                        }

                # Not a known TUI - try PTY execution first
                try:
                    output, returncode, is_tui = _run_smart_shell(code, command_name)

                    if is_tui:
                        # Detected as TUI during PTY run - run interactively
                        try:
                            rc = _run_interactive(code, reset=True)
                            prefix = (
                                "[interactive] " if _agent_execution_context else ""
                            )
                            return {
                                "content": f"{prefix}Command exited with code {rc}.",
                                "is_error": rc != 0,
                            }
                        except Exception as e:
                            return {
                                "content": f"Interactive fallback failed: {e}",
                                "is_error": True,
                            }

                    # Clean up ANSI codes for non-TUI output
                    out = re.sub(r"\x1b\]0;[^\x07]*\x07", "", output)
                    out = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", out)
                    out = out.strip()

                    from assistant.config import get_config as _gc

                    cfg = _gc()
                    max_len = cfg.max_command_output_length
                    if len(out) > max_len:
                        out = (
                            out[:max_len]
                            + "\n...[OUTPUT TRUNCATED] Output too large. Please explore it by window using tools like 'head', 'tail', 'grep' and such."
                        )

                    return {"content": out, "is_error": returncode != 0}
                except Exception as e:
                    return {"content": f"PTY execution failed: {e}", "is_error": True}

                    return {"content": out, "is_error": returncode != 0}
                except Exception as e:
                    return {"content": f"PTY execution failed: {e}", "is_error": True}

            # --- Python / xonsh-specific code path (execer) ---
            # (timeout already obtained earlier at line 1154)

            # SPECIAL CASE: Detect Python code that tries to execute shell commands
            # but would fail because exec() or int() don't work as expected with shell strings

            # Pattern 1: exec("shell command") -> extract and run as shell
            exec_match = re.match(r"^\s*exec\s*\(\s*['\"](.+?)['\"]\s*\)\s*$", code)
            if exec_match:
                shell_cmd = exec_match.group(1)
                result = subprocess.run(
                    ["bash", "-c", shell_cmd],
                    capture_output=True,
                    text=True,
                    timeout=_timeout,
                )
                out = result.stdout.strip()
                err = result.stderr.strip()
                res = out
                if err:
                    res += f"\nError: {err}"
                return {"content": res, "is_error": result.returncode != 0}

            # Pattern 2: int("shell command") -> run command and convert to int
            int_exec_match = re.match(r"^\s*int\s*\(\s*['\"](.+?)['\"]\s*\)\s*$", code)
            if int_exec_match:
                shell_cmd = int_exec_match.group(1)
                result = subprocess.run(
                    shell_cmd,
                    shell=True,
                    capture_output=True,
                    text=True,
                    timeout=_timeout,
                )
                try:
                    int_val = int(result.stdout.strip())
                    return {"content": str(int_val), "is_error": False}
                except ValueError:
                    return {
                        "content": f"Error: cannot convert '{result.stdout.strip()}' to int",
                        "is_error": True,
                    }

            # SPECIAL CASE: Multi-line code with int() or exec() that won't work in Python
            # Try running as Python first - if it fails with ValueError/SyntaxError,
            # it's likely because user is trying to execute shell commands incorrectly
            if "\n" in code and ("int(" in code or "exec(" in code):
                result = subprocess.run(
                    ["python3", "-c", code],
                    capture_output=True,
                    text=True,
                    timeout=_timeout,
                )
                out = result.stdout.strip()
                err = result.stderr.strip()
                res = out
                if err:
                    res += f"\nError: {err}"
                return {"content": res, "is_error": result.returncode != 0}

            # SPECIAL CASE: Alias assignment followed by alias call
            # xonsh aliases are session-scoped, so we need to run them together
            if "aliases[" in code and code.strip().split("\n")[-1].strip().split()[
                0
            ] not in ("import", "def", "class", "if", "for", "while"):
                # Combine all lines into one xonsh command
                combined_result = subprocess.run(
                    ["xonsh", "-c", code],
                    capture_output=True,
                    text=True,
                    timeout=_timeout,
                )
                out = combined_result.stdout.strip()
                err = combined_result.stderr.strip()
                res = out
                if err:
                    res += f"\nError: {err}"
                return {"content": res, "is_error": combined_result.returncode != 0}

            # SPECIAL CASE: Convert xonsh 'alias foo = cmd' syntax to aliases dict
            # This is needed because 'xonsh -c' doesn't handle the alias keyword properly
            # but aliases['foo'] = 'cmd' works correctly
            alias_syntax_match = re.search(
                r"^alias\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*(.+)$", code, re.MULTILINE
            )
            if alias_syntax_match:
                alias_name = alias_syntax_match.group(1)
                alias_cmd = alias_syntax_match.group(2).strip()
                # Remove surrounding quotes if present
                if (alias_cmd.startswith("'") and alias_cmd.endswith("'")) or (
                    alias_cmd.startswith('"') and alias_cmd.endswith('"')
                ):
                    alias_cmd = alias_cmd[1:-1]
                # Convert to aliases dict syntax - replace the alias line
                converted_code = re.sub(
                    r"^alias\s+" + re.escape(alias_name) + r"\s*=.*$",
                    f"aliases['{alias_name}'] = {repr(alias_cmd)}",
                    code,
                    flags=re.MULTILINE,
                )
                shell_result = subprocess.run(
                    ["xonsh", "-c", converted_code],
                    capture_output=True,
                    text=True,
                    timeout=_timeout,
                )
                out = shell_result.stdout.strip()
                err = shell_result.stderr.strip()
                res = out
                if err:
                    res += f"\nError: {err}"
                return {"content": res, "is_error": shell_result.returncode != 0}

            try:
                # Execute the code using an external xonsh interpreter
                shell_result = subprocess.run(
                    ["xonsh", "-c", code],
                    capture_output=True,
                    text=True,
                    timeout=_timeout,
                )
                out = shell_result.stdout.strip()
                err = shell_result.stderr.strip()

                res = out
                if err:
                    res += f"\nError: {err}"

                from assistant.config import get_config

                cfg = get_config()
                max_len = cfg.max_command_output_length
                if len(res) > max_len:
                    res = (
                        res[:max_len]
                        + "\n...[OUTPUT TRUNCATED] Output too large. Please explore it by window using tools like 'head', 'tail', 'grep' and such."
                    )

                return {"content": res, "is_error": shell_result.returncode != 0}
            except subprocess.TimeoutExpired:
                return {"content": "Xonsh command timed out", "is_error": True}
            except Exception as e:
                return {"content": f"Xonsh execution error: {e}", "is_error": True}

        finally:
            # Restore pager environment variables
            for _k, _orig in _pager_env_backup.items():
                if _orig is None:
                    os.environ.pop(_k, None)
                else:
                    os.environ[_k] = _orig
            # Restore xonsh env
            try:
                if (
                    _xonsh_env_backup
                    and hasattr(builtins, "__xonsh__")
                    and hasattr(builtins.__xonsh__, "env")
                ):
                    _xenv = builtins.__xonsh__.env
                    for _k, _orig in _xonsh_env_backup.items():
                        if _orig is None:
                            _xenv.pop(_k, None)
                        else:
                            _xenv[_k] = _orig
            except Exception:
                pass

            _agent_execution_context = False

    except Exception as e:
        return {"content": f"Execution error: {e}", "is_error": True}

    finally:
        # Restore pager environment variables
        for _k, _orig in _pager_env_backup.items():
            if _orig is None:
                os.environ.pop(_k, None)
            else:
                os.environ[_k] = _orig
        # Restore xonsh env
        try:
            if (
                _xonsh_env_backup
                and hasattr(builtins, "__xonsh__")
                and hasattr(builtins.__xonsh__, "env")
            ):
                _xenv = builtins.__xonsh__.env
                for _k, _orig in _xonsh_env_backup.items():
                    if _orig is None:
                        _xenv.pop(_k, None)
                    else:
                        _xenv[_k] = _orig
        except Exception:
            pass

        _agent_execution_context = False


def execute_memory_search(args: dict) -> dict:
    query = args.get("query", "")
    from assistant.memory import memory

    try:
        results = memory.search(query=query, limit=5)
        entries = results.get("results", [])
        if not entries:
            return {"content": "No matching memories found.", "is_error": False}
        res_str = "\n".join(f"- {e['content']}" for e in entries)
        return {"content": res_str, "is_error": False}
    except Exception as e:
        return {"content": f"Memory search error: {e}", "is_error": True}


def execute_memory_add(args: dict) -> dict:
    text = args.get("text", "")
    from assistant.memory import memory

    try:
        msg = [{"role": "assistant", "content": text}]
        memory.add(msg)
        return {"content": "Successfully added to memory.", "is_error": False}
    except Exception as e:
        return {"content": f"Memory add error: {e}", "is_error": True}


def execute_web_search(args: dict) -> dict:
    import urllib.parse
    import urllib.request
    import json

    from assistant.config import get_config

    cfg = get_config()
    query = args.get("query", "")
    num_results = min(max(args.get("num_results", 5), 1), 10)

    if not query:
        return {"content": "Error: Empty search query.", "is_error": True}

    searxng_url = cfg.searxng_url.rstrip("/")

    try:
        params = urllib.parse.urlencode({"q": query, "format": "json"})
        url = f"{searxng_url}/search?{params}"

        req = urllib.request.Request(url, headers={"User-Agent": "Assistant/1.0"})
        with urllib.request.urlopen(req, timeout=15) as response:
            data = json.loads(response.read().decode("utf-8"))

        results = data.get("results", [])[:num_results]

        if not results:
            return {"content": "No results found.", "is_error": False}

        formatted = []
        for i, r in enumerate(results, 1):
            title = r.get("title", "No title")
            link = r.get("url", "")
            snippet = r.get("content", "")
            engine = r.get("engine", "unknown")
            formatted.append(
                f"{i}. {title}\n   URL: {link}\n   {snippet}\n   (Source: {engine})"
            )

        return {"content": "\n".join(formatted), "is_error": False}

    except urllib.error.URLError as e:
        return {
            "content": f"SearXNG connection error: {e}. Is SearXNG running at {searxng_url}?",
            "is_error": True,
        }
    except json.JSONDecodeError as e:
        return {"content": f"JSON parse error: {e}", "is_error": True}
    except Exception as e:
        return {"content": f"Web search error: {e}", "is_error": True}


def execute_read_webpage(args: dict) -> dict:
    """Fetch a web page and extract its readable text content."""

    url = args.get("url", "")
    max_length = min(max(args.get("max_length", 8000), 500), 50000)

    if not url:
        return {"content": "Error: No URL provided.", "is_error": True}

    # Ensure URL has a scheme
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.5",
            },
        )
        with urllib.request.urlopen(req, timeout=20) as response:
            content_type = response.headers.get("Content-Type", "")
            charset = "utf-8"
            if "charset=" in content_type:
                charset = content_type.split("charset=")[-1].split(";")[0].strip()
            raw = response.read()
            html = raw.decode(charset, errors="replace")

        # Simple HTML to text extraction
        # Remove script/style blocks
        html = re.sub(
            r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL | re.IGNORECASE
        )
        html = re.sub(
            r"<style[^>]*>.*?</style>", "", html, flags=re.DOTALL | re.IGNORECASE
        )
        html = re.sub(r"<!--.*?-->", "", html, flags=re.DOTALL)

        # Extract title
        title_match = re.search(
            r"<title[^>]*>(.*?)</title>", html, re.DOTALL | re.IGNORECASE
        )
        title = title_match.group(1).strip() if title_match else ""

        # Convert some HTML elements to text markers
        html = re.sub(
            r"<br\s*/?>|</p>|</div>|</li>|</tr>", "\n", html, flags=re.IGNORECASE
        )
        html = re.sub(r"<li[^>]*>", "• ", html, flags=re.IGNORECASE)
        html = re.sub(r"<h[1-6][^>]*>", "\n## ", html, flags=re.IGNORECASE)
        html = re.sub(r"</h[1-6]>", "\n", html, flags=re.IGNORECASE)

        # Strip remaining HTML tags
        text = re.sub(r"<[^>]+>", "", html)

        # Decode HTML entities

        text = html.unescape(text)

        # Clean up whitespace
        lines = [line.strip() for line in text.split("\n")]
        lines = [line for line in lines if line]  # remove empty lines
        text = "\n".join(lines)

        # Collapse multiple blank lines
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = text.strip()

        if not text:
            return {
                "content": f"Page at {url} returned no readable text content.",
                "is_error": False,
            }

        # Prepend title if found
        if title:
            text = f"Title: {title}\n\n{text}"

        # Truncate
        if len(text) > max_length:
            text = (
                text[:max_length]
                + "\n\n...[CONTENT TRUNCATED] Use a larger max_length or extract specific sections."
            )

        return {"content": text, "is_error": False}

    except urllib.error.HTTPError as e:
        return {
            "content": f"HTTP error {e.code}: {e.reason} for URL: {url}",
            "is_error": True,
        }
    except urllib.error.URLError as e:
        return {"content": f"URL error: {e.reason} for URL: {url}", "is_error": True}
    except Exception as e:
        return {"content": f"Error reading webpage: {e}", "is_error": True}


def execute_read_file(args: dict) -> dict:
    """Read the contents of a file from the local filesystem."""
    path = args.get("path", "")
    start_line = args.get("start_line", None)
    end_line = args.get("end_line", None)

    if not path:
        return {"content": "Error: No file path provided.", "is_error": True}

    path = os.path.expanduser(path)

    if not os.path.isabs(path):
        path = os.path.abspath(path)

    if not os.path.exists(path):
        return {"content": f"Error: File not found: {path}", "is_error": True}

    if os.path.isdir(path):
        return {
            "content": f"Error: Path is a directory, not a file: {path}",
            "is_error": True,
        }

    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()

        total_lines = len(lines)

        # Apply line range
        if start_line is not None:
            start_line = max(1, start_line)
        else:
            start_line = 1

        if end_line is not None:
            end_line = min(total_lines, end_line)
        else:
            end_line = total_lines

        if start_line > total_lines:
            return {
                "content": f"Error: start_line ({start_line}) exceeds total lines ({total_lines}).",
                "is_error": True,
            }

        selected = lines[start_line - 1 : end_line]

        # Format with line numbers
        numbered = []
        for i, line in enumerate(selected, start=start_line):
            numbered.append(f"{i:>4}: {line.rstrip()}")

        result = f"File: {path} ({total_lines} lines total, showing {start_line}-{end_line})\n"
        result += "\n".join(numbered)

        # Truncate if too large
        from assistant.config import get_config

        cfg = get_config()
        max_len = cfg.max_command_output_length
        if len(result) > max_len:
            result = (
                result[:max_len]
                + "\n...[OUTPUT TRUNCATED] Use start_line/end_line to read specific sections."
            )

        return {"content": result, "is_error": False}

    except PermissionError:
        return {
            "content": f"Error: Permission denied reading file: {path}",
            "is_error": True,
        }
    except Exception as e:
        return {"content": f"Error reading file: {e}", "is_error": True}


def execute_edit_file(args: dict) -> dict:
    """Edit a file by replacing exact text content."""
    path = args.get("path", "")
    old_text = args.get("old_text", "")
    new_text = args.get("new_text", "")
    replace_all = args.get("replace_all", False)

    if not path:
        return {"content": "Error: No file path provided.", "is_error": True}

    if not old_text:
        return {"content": "Error: old_text cannot be empty.", "is_error": True}

    path = os.path.expanduser(path)

    if not os.path.isabs(path):
        path = os.path.abspath(path)

    if not os.path.exists(path):
        return {"content": f"Error: File not found: {path}", "is_error": True}

    if os.path.isdir(path):
        return {
            "content": f"Error: Path is a directory, not a file: {path}",
            "is_error": True,
        }

    try:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()

        # Count occurrences
        count = content.count(old_text)

        if count == 0:
            return {
                "content": "Error: old_text not found in file. Make sure it matches exactly, including whitespace and indentation.",
                "is_error": True,
            }

        # Perform replacement
        if replace_all:
            new_content = content.replace(old_text, new_text)
            replaced_count = count
        else:
            new_content = content.replace(old_text, new_text, 1)
            replaced_count = 1

        with open(path, "w", encoding="utf-8") as f:
            f.write(new_content)

        return {
            "content": f"Successfully replaced {replaced_count} occurrence(s) in {path}.",
            "is_error": False,
        }

    except PermissionError:
        return {
            "content": f"Error: Permission denied writing to file: {path}",
            "is_error": True,
        }
    except Exception as e:
        return {"content": f"Error editing file: {e}", "is_error": True}


def execute_write_file(args: dict) -> dict:
    """Create or overwrite a file with the given content."""
    path = args.get("path", "")
    content = args.get("content", "")
    create_dirs = args.get("create_dirs", True)

    if not path:
        return {"content": "Error: No file path provided.", "is_error": True}

    path = os.path.expanduser(path)

    if not os.path.isabs(path):
        path = os.path.abspath(path)

    if os.path.isdir(path):
        return {
            "content": f"Error: Path is a directory, not a file: {path}",
            "is_error": True,
        }

    try:
        # Create parent directories if needed
        parent = os.path.dirname(path)
        if create_dirs and parent and not os.path.exists(parent):
            os.makedirs(parent, exist_ok=True)

        existed = os.path.exists(path)

        with open(path, "w", encoding="utf-8") as f:
            f.write(content)

        line_count = content.count("\n") + (
            1 if content and not content.endswith("\n") else 0
        )
        action = "Overwrote" if existed else "Created"
        return {
            "content": f"{action} {path} ({line_count} lines, {len(content)} bytes).",
            "is_error": False,
        }

    except PermissionError:
        return {
            "content": f"Error: Permission denied writing to: {path}",
            "is_error": True,
        }
    except Exception as e:
        return {"content": f"Error writing file: {e}", "is_error": True}


# Central Registry
TOOL_REGISTRY = {
    "xonsh": {"spec": XONSH_TOOL, "fn": execute_xonsh},
    "memory_search": {"spec": MEMORY_SEARCH_TOOL, "fn": execute_memory_search},
    "memory_add": {"spec": MEMORY_ADD_TOOL, "fn": execute_memory_add},
    "web_search": {"spec": WEB_SEARCH_TOOL, "fn": execute_web_search},
    "read_webpage": {"spec": READ_WEBPAGE_TOOL, "fn": execute_read_webpage},
    "read_file": {"spec": READ_FILE_TOOL, "fn": execute_read_file},
    "edit_file": {"spec": EDIT_FILE_TOOL, "fn": execute_edit_file},
    "write_file": {"spec": WRITE_FILE_TOOL, "fn": execute_write_file},
}
