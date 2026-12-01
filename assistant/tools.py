import ast
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib

from assistant.natural_language.kernel.directives import ERROR_TRACEBACK
from assistant.natural_language.xonsh import XONSH_HINT

from xonsh.built_ins import XSH

from assistant.shell.core.builtin.util import BUILTIN_COMMANDS, expand_envvars, interpret
from assistant.shell.core.interface.user.prompt.toolkit.shell import _is_simple_subprocess
from assistant.search_objects import (
    ConversationSearchResult,
    MemorySearchResult,
    _inject as _inject_search_result,
)

# Regex to strip ANSI escape sequences from terminal output
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _to_printable(text):
    """Neutralise unpaired UTF-16 surrogates in *text*.

    When a subprocess writes binary (e.g. ``cat`` of an SQLite file) xonsh
    decodes the raw bytes with ``surrogateescape``, producing strings that hold
    lone surrogates. Those crash ``str.encode()`` on a strict UTF-8 stream (Rich
    printing, JSON transport to the LLM) with ``UnicodeEncodeError: surrogates
    not allowed`` — which is exactly what crashed the shell in the logs.
    Re-encoding with ``errors="replace"`` turns each lone surrogate into a
    harmless printable replacement.
    """
    if not isinstance(text, str) or not text:
        return text
    try:
        return text.encode("utf-8", "replace").decode("utf-8")
    except Exception:
        return text


def _escape_string_newlines(code):
    """Escape physical newlines inside (non-triple-)quoted string literals.

    xonsh, like Python, rejects a real newline inside a ``"..."`` or ``'...'``
    literal, yet the LLM writing shell code naturally emits multi-line double-
    quoted arguments (e.g. a ``git commit -m "feat: x\\n\\n- item"`` message).
    Rewriting the embedded newlines as the two-char ``\\n`` escape makes the
    string valid, while the value the subprocess later receives is unchanged
    (xonsh decodes ``\\n`` back to a real newline). Triple-quoted strings
    already support multi-line, so they are left untouched.
    """
    out = []
    i = 0
    n = len(code)
    while i < n:
        ch = code[i]
        if ch not in ('"', "'"):
            out.append(ch)
            i += 1
            continue
        if code.startswith(ch * 3, i):
            # triple-quoted string: keep physical newlines
            triple_quote = ch * 3
            end = code.find(triple_quote, i + 3)
            if end == -1:
                out.append(code[i:])
                break
            out.append(code[i : end + 3])
            i = end + 3
            continue
        # single/double-quoted literal: escape embedded newlines up to the
        # closing quote, honouring backslash escapes and nested quotes.
        start = i
        i += 1
        while i < n:
            c = code[i]
            if c == "\\":
                i += 2
                continue
            if c == ch:
                i += 1
                break
            if c == "\n":
                out.append(code[start:i])
                out.append("\\n")
                start = i + 1
                i += 1
                continue
            i += 1
        else:
            # unterminated quote to end of input
            out.append(code[start:].replace("\n", "\\n"))
            break
        if start < i:
            out.append(code[start : i - 1].replace("\n", "\\n"))
            out.append(code[i - 1])
    return "".join(out)


def _split_xonsh_statements(code):
    """Split *code* into complete, executable xonsh statements.

    Uses the same completion test as xonsh's own interactive REPL: a statement
    is finished when it (after transform_command + deindent) compiles with
    mode="single". While it is not complete (SyntaxError: line continuation,
    unterminated string, open block) more lines are accumulated, and the whole
    statement is then executed as a single unit. This replaces the previous
    naive line-by-line split, which dropped the first line of an unterminated
    quoted command and then ran the dangling lines as separate commands (e.g.
    a multi-line ``git commit -m "..."`` whose ``-`` mention lines were
    mis-read as the ``cd -`` alias).

    Relying solely on the compile-completeness test is NOT enough: a multi-line
    ``with open(...) as f:`` block compiles successfully as a standalone unit
    once its (indented) suite has at least one statement, so the naive test
    finalizes the statement at the first suite line and orphans the rest of the
    indented body (e.g. ``f.write(content)`` later raises "I/O operation on a
    closed file"). To prevent that, a statement boundary is only recognized
    when the accumulated code compiles AND the current line genuinely starts a
    fresh top-level statement — that is, it is at column zero while no quoted
    string / bracket group is still open, it is not a continuation header
    (``else``/``elif``/``except``/``finally``), a blank line, or a backslash-
    continued expression. Indented suite lines and (triple-)quoted string
    content are never taken as boundaries, so indentation is preserved and the
    whole block is grouped and executed as a unit.
    """
    from xonsh.shell import transform_command
    try:
        from xonsh.shell import deindent
    except ImportError:
        # xonsh <=0.22 dropped ``xonsh.shell.deindent``; replicate its behavior
        # (dedent + lstrip on a leading line-continuation) so multi-line blocks
        # compile identically across versions.
        from textwrap import dedent

        def deindent(src):
            src = dedent(src)
            first_line = src.split("\n", 1)[0]
            if first_line and first_line[0].isspace() and first_line.rstrip().endswith("\\"):
                src = src.lstrip()
            return src

    # Header lines that can only continue an already-open compound statement
    # (even though they are at column zero), so they must not split it.
    _CONTINUE_HEAD = re.compile(r"^\s*(else\s*:|elif\b|except\b|finally\s*:)")

    def _complete(src):
        src = src if src.endswith("\n") else src + "\n"
        try:
            src = transform_command(src, show_diff=False)
            src = deindent(src)
            XSH.execer.compile(src, mode="single", glbs=XSH.ctx, locs=XSH.ctx)
            return True
        except SyntaxError:
            return False
        except Exception:
            return True

    statements = []
    buf = []
    # Persistent scanner state so we correctly skip over (triple-)quoted
    # strings, comment bytes, and bracketed groups that span many lines.
    quote = None  # '"' | "'" | None
    triple = False
    brackets = []
    backslash_cont = False  # previous non-blank line ended with a backslash

    def _scan(line, comment):
        """Advance the persistent scanner through ``line``."""
        nonlocal quote, triple, brackets
        i, n = 0, len(line)
        while i < n:
            c = line[i]
            if comment:
                break  # rest of the line is a comment
            if triple:
                if line.startswith(quote * 3, i):
                    triple = False
                    quote = None
                    i += 3
                    continue
                i += 1
                continue
            if quote is not None:
                if c == "\\":
                    i += 2
                    continue
                if c == quote:
                    quote = None
                i += 1
                continue
            if c in ('"', "'"):
                if line.startswith(c * 3, i):
                    triple = True
                    quote = c
                    i += 3
                else:
                    quote = c
                    i += 1
                continue
            if c == "#":
                comment = True
                i += 1
                continue
            if c in "([{":
                brackets.append(c)
            elif c in ")]}":
                if brackets:
                    # Loose balancing — enough for boundary detection.
                    brackets.pop()
            i += 1

    for line in code.split("\n"):
        # at the *start* of this line (before it is scanned): are we still
        # inside an open string/bracket group from the previous lines?
        at_top = quote is None and not triple and not brackets
        stripped = line.strip()
        indent = len(line) - len(line.lstrip(" \t"))

        # A statement boundary closes the buffer once the accumulated code
        # is a complete statement and this current line clearly
        # starts a new top-level one (column zero outside any string/bracket).
        if (
            buf
            and at_top
            and (
                stripped == ""  # blank line
                or (
                    indent == 0
                    and not backslash_cont
                    and not _CONTINUE_HEAD.match(line)
                )
            )
            and "\n".join(buf).strip()
        ):
            if _complete("\n".join(buf)):
                statements.append("\n".join(buf))
                buf = []

        buf.append(line)
        # Track whether this line ends in a backslash continuation (so a
        # following column-zero line is not mistaken for a boundary).
        backslash_cont = bool(stripped) and line.rstrip().endswith("\\")
        _scan(line, False)

    if buf:
        statements.append("\n".join(buf))
    return statements


XONSH_TOOL = {
    "type": "function",
    "function": {
        "name": "execute",
        "description": (
            "Execute Python code or shell commands in the shared xonsh REPL environment - a Python 3++ interpreter where you mix Python and terminal commands seamlessly.\n"
            "- State persists across calls: variables, imports, cwd survive between executions.\n"
            "- Run ONE command/statement at a time to get immediate feedback; iterate based on output.\n"
            "- Write plain shell syntax (ls -la, grep, cat file) - xonsh handles it natively, no subprocess module needed.\n"
            "- NEVER read binary files with `cat`/`head`/`tail`/`grep`. SQLite DBs (memory/traces, `~/.assistant/*.db`) are binary: `cat`-ing them dumps raw bytes and crashes. Use the dedicated tools — `memory_search`/`memory_add`, `read_file`, `cmd_search` — or a proper SQLite client (`sqlite3`) for schema/rows.\n"
            '- DO NOT use heredoc syntax (`python - <<\'EOF\'`) — it does not work in xonsh. Use `with! Write(...)` (xontrib-macro) or `echo @("""...""".strip())` for file writes and multiline strings.\n'
            "- For research tasks: use built-in help first (`help(topic)`, `obj?`/`obj??`, `$man page`, `$tldr cmd`) before searching the web.\n"
            "Full reference: https://xon.sh\n"
            "Parameters:\n"
            "- code: The xonsh command or Python statement to run. Keep it one operation per call.\n"
            "- capture: Whether to capture subprocess output (default True). Set to False only for interactive tools that must control the terminal directly (e.g., vim, nvim).\n"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "Xonsh code or shell command to execute (e.g., 'cat file.txt', 'ls -la', Python statements).",
                },
                "capture": {
                    "type": "boolean",
                    "description": "Whether to capture subprocess output. True by default for normal commands. Set to False only for interactive tools that need direct terminal access (e.g., vim, nvim, copilot).",
                },
            },
            "required": ["code"],
        },
    },
}

INTERPRET_TOOL = {
    "type": "function",
    "function": {
        "name": "interpret",
        "description": (
            "Interpret how the xonsh REPL understood a Python expression or shell snippet and show the resulting value.\n"
            "- Like typing an expression into the interactive shell: it evaluates the expression and displays the value with type-aware output.\n"
            "- Use it to preview the value of an expression (e.g., `40 + 2`, a variable name, a list comprehension) with no side effects.\n"
            "- Unlike `execute`, it does NOT run statements or commands — it only evaluates a single expression and shows its value.\n"
            "- State persists across calls: variables set via `execute` are visible here.\n"
            "Parameters:\n"
            "- code: The Python expression or xonsh snippet to interpret. Keep it a single expression.\n"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "Python expression or xonsh snippet to interpret (e.g., '40 + 2', a variable name, '[1, 2, 3].index(2)').",
                },
            },
            "required": ["code"],
        },
    },
}

MEMORY_SCOPE_PROP = {
    "scope": {
        "type": "string",
        "description": (
            "Memory scope: 'global' (persistent store across sessions) or "
            "'project' (the current directory's .Assistant.toml). Defaults to 'global'."
        ),
        "enum": ["global", "project"],
    }
}

# memory_delete supports both stores. The global (SQLite) store uses a stable
# rowid; the project scope (.Assistant.toml) resolves the rowid to an index
# over the newest-first list (see memory.rows).
MEMORY_DELETE_SCOPE_PROP = {
    "scope": {
        "type": "string",
        "description": "Which store to delete from: 'global' or 'project'.",
        "enum": ["global", "project"],
        "default": "global",
    }
}

MEMORY_SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "memory_search",
        "description": (
            "Search the persistent memory database for relevant information. "
            "Results are also assigned to `__memory__` in the session "
            "environment (use the xonsh tool to inspect/refine them)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The search query to look for in memory.",
                },
                **MEMORY_SCOPE_PROP,
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of results to return. Defaults to 5.",
                    "default": 5,
                },
                "offset": {
                    "type": "integer",
                    "description": "Skip the first N matching results (pagination). Defaults to 0.",
                    "default": 0,
                },
                "max_chars": {
                    "type": "integer",
                    "description": (
                        "Truncate each memory's content to at most this many "
                        "characters (0 = no truncation). Defaults to 0."
                    ),
                    "default": 0,
                },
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
                },
                **MEMORY_SCOPE_PROP,
            },
            "required": ["text"],
        },
    },
}

PROMPT_USER_TOOL = {
    "type": "function",
    "function": {
        "name": "prompt_user",
        "description": (
            "Ask the user a question and return their answer. Use when the "
            "model needs information only the user knows, needs the user to "
            "confirm a decision, or needs to choose between options. Blocks "
            "until the user answers."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "The question to ask the user.",
                },
                "context": {
                    "type": "string",
                    "description": "Optional markdown context shown alongside the question.",
                },
                "choices": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional answer choices. When given, the user picks one (or types their own).",
                },
                "multi": {
                    "type": "boolean",
                    "description": "Allow multiple choices instead of a single one.",
                },
            },
            "required": ["question"],
            "additionalProperties": False,
        },
    },
}
STORE_SECRET_TOOL = {
    "type": "function",
    "function": {
        "name": "store_secret",
        "description": (
            "Store a secret in the OS keyring (encrypted by the OS, never written "
            "to disk/config/logs). Use this to populate credentials the assistant "
            "needs later, such as the sudo/doas password (store it under key "
            "'sudo' or 'doas')."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "key": {
                    "type": "string",
                    "description": "The keyring key/name to store under (e.g. 'sudo').",
                },
                "secret": {
                    "type": "string",
                    "description": "The secret value to store.",
                },
            },
            "required": ["key", "secret"],
        },
    },
}

RUN_PRIVILEGED_TOOL = {
    "type": "function",
    "function": {
        "name": "run_privileged",
        "description": (
            "Run a shell command with elevated privileges (sudo or doas). The "
            "password is read from the OS keyring and piped to the helper's stdin "
            "(-S for sudo, -P for doas) so it never appears on the command line. "
            "Requires a stored password (store one via 'store_secret' under key "
            "'sudo' or 'doas')."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "The command to run with privileges (e.g. 'apt update').",
                },
            },
            "required": ["command"],
        },
    },
}

MEMORY_DELETE_TOOL = {
    "type": "function",
    "function": {
        "name": "memory_delete",
        "description": "Delete a memory entry by its row ID.",
        "parameters": {
            "type": "object",
            "properties": {
                "rowid": {
                    "type": "integer",
                    "description": "The row ID of the memory entry to delete.",
                },
                **MEMORY_DELETE_SCOPE_PROP,
            },
            "required": ["rowid"],
        },
    },
}

SEARCH_CONVERSATION_TOOL = {
    "type": "function",
    "function": {
        "name": "search_conversation",
        "description": (
            "Full-text search over past conversation transcripts (the saved "
            "sessions in the local trace store). Use this to recall what you "
            "and the user discussed before — memory_search only finds curated "
            "memory rows, not past conversations. Returns snippets of matching "
            "exchanges (user prompt + assistant reply) with their date and "
            "conversation id. Results are also assigned to `__conversation__` "
            "in the session environment (use the xonsh tool to "
            "inspect/refine them)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "Keywords to search for in past conversations "
                        "(any of them must match)."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of matching exchanges to return. Defaults to 8.",
                    "default": 8,
                },
                "offset": {
                    "type": "integer",
                    "description": "Skip the first N matching exchanges (pagination). Defaults to 0.",
                    "default": 0,
                },
                "max_chars": {
                    "type": "integer",
                    "description": (
                        "Truncate each user/assistant snippet to at most this "
                        "many characters (0 = the default 400-char cap). "
                        "Defaults to 0."
                    ),
                    "default": 0,
                },
            },
            "required": ["query"],
        },
    },
}

CMD_SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "cmd_search",
        "description": (
            "Search available commands/binaries from the PATH, xonsh aliases and "
            "session helpers (with their category, a short description, and a "
            "--help/man hint). Use it to discover real commands instead of guessing."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "The command or helper name (or keyword, e.g. 'grep', "
                        "'python', 'compress') to search for."
                    ),
                },
            },
            "required": ["query"],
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


# Global lock to prevent race conditions when monkey-patching XSH.subproc_captured_hiddenobject.
# This ensures only one thread modifies the global state at a time.
_xonsh_capture_lock = threading.Lock()


class _CapturedResult(str):
    """Captured stdout whose truthiness follows the exit code, not the output
    length. ``cmd1 && cmd2`` compiles to a Python ``and`` over the captured
    results; with a plain str an empty-output command (``git add``, ``touch``)
    is falsy and short-circuits the chain, silently skipping ``cmd2``. A real
    shell short-circuits on the return code instead, so we carry it here."""

    def __new__(cls, output: str, returncode: int) -> "_CapturedResult":
        obj = str.__new__(cls, output)
        obj.returncode = returncode
        return obj

    def __bool__(self) -> bool:
        return self.returncode == 0


# Set by _capturing_hiddenobject when a subprocess dies from SIGINT — the user's
# Ctrl+C. xonsh's Popen installs its own SIGINT handler for the duration of a
# subprocess (forwarding the signal to the child, then swallowing it), so no
# KeyboardInterrupt ever reaches execute_xonsh while a command runs; the child's
# exit status (returncode == -SIGINT) is the only reliable trace of the interrupt.
_subproc_sigint_detected = False


def _capturing_hiddenobject(*cmds, envs=None, in_boolop=False):
    """Capture subprocess output like ``subproc_captured_stdout`` while keeping
    shell ``&&``/``||`` semantics: chain operands must be truthy on the exit
    code (empty stdout is still a success), and their repr must carry the
    captured output so the single-mode displayhook prints it.

    xonsh 0.22 compiles ``cmd1 && cmd2`` to a plain Python ``and`` over the
    hiddenobject results; 0.23 passes ``in_boolop=True`` to the last operand
    only. Wrapping every str result covers both, and keeps the exit code
    available for chain short-circuiting and ``subproc_check_boolop``'s
    lastcmd fallback.

    ``run_subproc`` is called directly (not via ``subproc_captured_stdout``):
    that helper additionally raises on a non-zero exit when
    ``$XONSH_SUBPROC_RAISE_ERROR`` is set, which would break the *first*
    operand of ``cmd || fallback`` (it is compiled without ``in_boolop`` and
    legitimately exits non-zero). The statement-level raise is still handled
    by xonsh's ``subproc_check_boolop`` AST wrapper via the lastcmd fallback.

    Capture uses ``captured="object"`` so both stdout and stderr are piped.
    Many tools (``git push``, ``git clone``, ``rsync``…) write all their
    progress to stderr; ``captured="stdout"`` would drop it, leaking it to
    are concatenated so progress surfaces in the tool result.
    A child killed by SIGINT (the user's Ctrl+C) sets ``_subproc_sigint_detected``
    so execute_xonsh can abort the turn — xonsh swallows the signal itself while
    a subprocess runs, so no KeyboardInterrupt reaches the caller.
    """
    from xonsh.built_ins import XSH
    from xonsh.procs.specs import run_subproc

    def _mark_sigint(returncode):
        # A child killed by SIGINT (returncode == -SIGINT) is the user's Ctrl+C.
        global _subproc_sigint_detected

        if returncode == -signal.SIGINT:
            _subproc_sigint_detected = True

    try:
        cp = run_subproc(cmds, captured="object", envs=envs, in_boolop=in_boolop)
    except TypeError:
        # xonsh < 0.23: run_subproc has no in_boolop kwarg.
        cp = run_subproc(cmds, captured="object", envs=envs)
    try:
        if isinstance(cp, str) or not hasattr(cp, "out"):
            # Non-pipeline return (defensive) — fall back to a plain wrapped str.
            rc = getattr(XSH.lastcmd, "returncode", None)
            _mark_sigint(rc)
            return _CapturedResult(str(cp), rc if rc is not None else 0)
        out = (cp.out or "").rstrip("\n")
        err = (cp.err or "").rstrip("\n")
    except subprocess.CalledProcessError as e:
        # XONSH_SUBPROC_CMD_RAISE_ERROR=True: a non-zero exit raises on the
        # first .out access. Mark a SIGINT-killed child — xonsh swallowed the
        # signal while the subprocess ran — and let the error propagate;
        # execute_xonsh's finally turns the flag into a KeyboardInterrupt.
        _mark_sigint(e.returncode)
        raise
    combined = out if not err else (out + "\n" + err if out else err)
    combined = _to_printable(combined)
    # ``cmd1 && cmd2 && cmd3`` compiles to a Python ``and`` whose VALUE is only
    # the last operand's result; the single-mode displayhook prints just that
    # value, so intermediate operands' outputs (held in their own
    # _CapturedResult) would be discarded. Write repr(combined) straight to
    # the already-redirected stdout so every operand's output accumulates, and
    # return an empty _CapturedResult so the displayhook prints nothing extra.
    # repr() (not raw text) is required: the post-processing pipeline undoes
    # repr-formatted output, so raw writes would corrupt quoted/backslash text.
    if combined:
        print(repr(combined))
    _mark_sigint(cp.returncode)
    return _CapturedResult("", cp.returncode)


# Session-exit commands that must terminate the shell, exactly like the user
# typing them (``exit``, ``quit``, ``sys.exit()``, ``os._exit()``,
# ``raise SystemExit``). Matched as a whole statement so that ``my_exit()``
# or ``def exit():`` are not caught.
_EXIT_CMD_RE = re.compile(
    r"^\s*(?:"
    r"(?:exit|quit)(?:\s*\(\s*\d*\s*\)|\s+\d+)?"
    r"|(?:sys\.exit|os\._exit)\s*\(\s*\d*\s*\)"
    r"|raise\s+SystemExit"
    r")\s*;?\s*$",
    re.IGNORECASE,
)

# Commands that clear the terminal screen (like the user typing ``clear``).
_CLEAR_CMDS = ("clear", "cls")


def _extract_exit_code(code):
    """Return the integer exit code embedded in an exit command, else 0."""
    m = re.search(r"\d+", code)
    return int(m.group()) if m else 0


def _is_clear_command(code):
    """True if *code* is a whole-statement terminal-clear command."""
    return code.strip().rstrip(";").strip().lower() in _CLEAR_CMDS

YES_MESSAGE = "Affirmative."


def _is_yes_command(code: str) -> bool:
    """True if *code* is a bare ``yes`` (whole-statement affirmation).

    ``yes`` is the external coreutils command that repeats "yes" indefinitely.
    A natural-language "yes" must not be run as that repeating builtin; it is
    instead handled as an affirmation (see ``execute_xonsh``).
    """
    return bool(re.match(r"^\s*yes\s*;?\s*$", code, re.IGNORECASE))


# Tool error results must not leak foreign exception chains. When the agent's
# code runs while another exception is still active in the frame (e.g. xonsh
# fires on_command_not_found from inside its own ``except FileNotFoundError``
# block when routing a command-not-found to the LLM), CPython links the two
# via ``__context__`` and ``traceback.format_exception`` prints the foreign
# error first — polluting the result with an error the model never caused.
# The split is explained in-band by the ERROR_TRACEBACK directive (System
# Directives for Assistant).


class AssistantShellSessionTraceback:
    """A tool error's traceback in two views: local and full chain.

    Attributes:
        local: The exception formatted with any foreign ``__context__``
            detached — only the agent's own code error. This is what the tool
            result shows.
        full: The same exception with its full chain intact, including any
            foreign context.
    """

    __slots__ = ("local", "full")

    def __init__(self, local_tb: str, full_tb: str):
        self.local = local_tb
        self.full = full_tb

    @property
    def has_chain(self) -> bool:
        """True when a foreign exception was linked to the local one."""
        return self.full != self.local

    def __str__(self) -> str:
        if not self.has_chain:
            return self.local
        return f"{self.local}\n{ERROR_TRACEBACK.render()}"

    def __repr__(self) -> str:
        chain = " (with foreign exception chain)" if self.has_chain else ""
        return f"<AssistantShellSessionTraceback{chain}>"


def _split_traceback(exc_info):
    """Split *exc_info* into a local and a full traceback string.

    ``local_tb``: the exception formatted with implicit chaining
    (``__context__``) detached — only the agent's own code error. Explicit
    ``raise ... from`` chains (``__cause__``) are the code's own intent and
    are kept.
    ``full_tb``: the same exception with its full chain intact, including any
    foreign context.

    The exception object is restored before returning.
    """
    import traceback

    etype, value, tb = exc_info
    if value is None:
        text = "".join(traceback.format_exception(*exc_info)).strip()
        return text, text
    saved_context = value.__context__
    value.__context__ = None
    try:
        local_tb = "".join(traceback.format_exception(etype, value, tb)).strip()
    finally:
        value.__context__ = saved_context
    full_tb = "".join(traceback.format_exception(etype, value, tb)).strip()
    return local_tb, full_tb


def _format_error(ctx, exc_info):
    """Format *exc_info* for a tool error result.

    Returns an :class:`AssistantShellSessionTraceback`: ``local`` is the
    traceback with any foreign exception chain detached; ``full`` keeps the
    chain intact. The instance is stored in the shared heap as
    ``ctx["__last_error__"]``, so both the agent (via the xonsh tool) and the
    user (in the REPL) can inspect it — e.g. ``print(__last_error__.full)``.
    """
    local_tb, full_tb = _split_traceback(exc_info)
    err = AssistantShellSessionTraceback(local_tb, full_tb)
    ctx["__last_error__"] = err
    return err


# TODO(yes): special-case the `yes` command per the README rule (never overwrite Python/Xonsh keywords with built-in intents) so NL "yes" isn't executed as the repeating xonsh `yes` builtin (yes.md issue).

def _iter_source_order(tree):
    """Yield statements in source/execution order (module-level first).

    ``ast.walk`` yields nodes breadth-first, which scrambles import order and
    breaks duplicate-import detection. This walks ``body``/``orelse``/
    ``finalbody`` depth-first so imports are visited the order they appear.
    """

    def _walk(nodes):
        for node in nodes:
            yield node
            for attr in ("body", "orelse", "finalbody"):
                sub = getattr(node, attr, None)
                if sub:
                    yield from _walk(sub)

    yield from _walk(tree.body)


def _collect_store_names(tree):
    """Names bound by assignment anywhere in *tree* (conservative guard).

    Used to avoid removing an import that *restores* a name the block rebound
    (e.g. ``y = 5`` then ``from os import y``). Over-counting is safe: it only
    makes us *keep* an import, never wrongly remove one.
    """
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
    return names


def _import_binding_names(node):
    """Names an import statement binds in the executing namespace."""
    if isinstance(node, ast.Import):
        return [a.asname or a.name.split(".")[0] for a in node.names]
    if isinstance(node, ast.ImportFrom):
        return [a.asname or a.name for a in node.names]
    return []


def _import_source(node):
    """Compact source reconstruction of an import node (for the "shame" note)."""
    if isinstance(node, ast.Import):
        return " ".join(
            f"import {a.name} as {a.asname}" if a.asname else f"import {a.name}"
            for a in node.names
        )
    if isinstance(node, ast.ImportFrom):
        mod = node.module or ""
        parts = [
            f"{a.name} as {a.asname}" if a.asname else a.name for a in node.names
        ]
        return f"from {mod} import {', '.join(parts)}"
    return ""


def _splice_import_removals(code, removed_spans):
    """Remove redundant import statements from *code* by character offset.

    *removed_spans* is a list of ``(lo, start_col, hi, end_col)`` tuples (1-based
    line numbers, 0-based columns). Single-line imports are spliced out precisely
    so code that shares their line (e.g. ``import sys; sys.exit(5)``) is
    preserved; multi-line imports fall back to removing the whole line range.
    """
    lines = code.splitlines()
    per_line: dict[int, list[tuple[int, float]]] = {}
    for lo, start_col, hi, end_col in removed_spans:
        if lo == hi:
            per_line.setdefault(lo, []).append((start_col, end_col))
        else:
            for idx in range(lo, hi + 1):
                per_line.setdefault(idx, []).append((0, float("inf")))

    kept: list[str] = []
    for idx, line in enumerate(lines, start=1):
        intervals = per_line.get(idx)
        if not intervals:
            kept.append(line)
            continue

        # A full-line removal (multi-line import) drops the line outright.
        if any(col == float("inf") for _, col in intervals):
            continue

        intervals.sort()
        parts: list[str] = []
        prev = 0
        for start_col, end_col in intervals:
            if start_col > prev:
                parts.append(line[prev:start_col])
            prev = max(prev, end_col)
        if prev < len(line):
            parts.append(line[prev:])
        # Drop the separators left behind by the removed statement
        # (``import os; print(os)`` -> ``; print(os)`` -> ``print(os)``).
        spliced = "".join(parts).strip().strip(";").strip()
        if spliced:
            kept.append(spliced)

    optimized = "\n".join(kept)
    optimized = re.sub(r"\n{3,}", "\n\n", optimized).strip()
    return optimized


def optimize_code(code, ctx=None):
    """Remove redundant imports from submitted model code.

    Two no-op import patterns are detected and removed:

    1. **Duplicate imports** within the same submitted block (e.g. ``import os``
       written twice) — the later occurrence is a no-op.
    2. **Already-imported imports** — a target name already bound in the session
       context (``ctx``): the "``cd`` into the cwd you're already in" no-op.

    Returns ``(optimized_code, warnings)``. ``warnings`` is one human-readable
    string per removed import; callers surface them as negative feedback
    ("shame") so the model learns to skip redundant imports.

    Never raises: code that fails to parse (e.g. a shell command such as
    ``git commit -m "..."``) is returned unchanged with no warnings.
    """
    if not code:
        return code, []

    try:
        tree = ast.parse(code)
    except SyntaxError:
        return code, []

    ctx_names = set(ctx.keys()) if ctx else set()
    assigned_names = _collect_store_names(tree)
    seen_import_names: set[str] = set()
    removed_spans: list[tuple[int, int, int, int]] = []
    warnings: list[str] = []

    for node in _iter_source_order(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        if getattr(node, "end_lineno", None) is None:
            continue  # can't locate source; leave it untouched

        binding_names = _import_binding_names(node)
        if not binding_names:
            continue

        # Never remove an import that *restores* a name the block rebound.
        if any(name in assigned_names for name in binding_names):
            seen_import_names.update(binding_names)
            continue

        all_redundant = True
        reasons: list[str] = []
        for name in binding_names:
            if name in seen_import_names:
                reasons.append("duplicate in block")
            elif name in ctx_names:
                reasons.append("already imported in session")
            else:
                all_redundant = False
                break

        if not all_redundant or not reasons:
            seen_import_names.update(binding_names)
            continue

        lo = node.lineno
        hi = getattr(node, "end_lineno", lo)
        removed_spans.append((lo, node.col_offset, hi, node.end_col_offset))
        warnings.append(f"{_import_source(node)} ({'; '.join(reasons)})")
        seen_import_names.update(binding_names)

    if not removed_spans:
        return code, []

    optimized = _splice_import_removals(code, removed_spans)
    return optimized, warnings


def execute_xonsh(args: dict, sigint_pipe_r=-1, sigint_pipe_w=None) -> dict:
    """Execute xonsh code in the current process.

    Args:
        args: Arguments dict containing 'code' key and optional 'capture' boolean
        sigint_pipe_r: File descriptor for SIGINT signal pipe (for interrupting blocking ops)
    """
    global _subproc_sigint_detected

    import io as _io
    import os
    from contextlib import redirect_stderr, redirect_stdout

    code = args.get("code", "")
    if not code:
        return {"content": "", "is_error": False}

    # A session-exit command (exit, quit, sys.exit(), ...) must end the
    # session exactly like the user typing it — not return a "SystemExit"
    # tool error to the LLM and keep the shell alive. Raising SystemExit
    # unwinds through the existing handlers in _route_to_nlp and cmdloop
    # (TTS stop, agent abort, buffer reset, TTY restore), identical to the
    # user typing ``sys.exit()``.
    if _EXIT_CMD_RE.match(code.strip()):
        raise SystemExit(_extract_exit_code(code.strip()))

    # ``clear`` must clear the real terminal (like the user typing ``clear``),
    # not have its escape sequence captured and ANSI-stripped by the exec loop.
    if _is_clear_command(code):
        from assistant.shell.extra.command.util import TERMINAL_CLEAR

        out = sys.__stdout__ if sys.__stdout__ is not None else sys.stdout
        out.write(TERMINAL_CLEAR)
        out.flush()
        return {"content": "Screen cleared.", "is_error": False}

    # A bare whole-statement ``yes`` is a natural-language affirmation, not the
    # external coreutils command that repeats "yes" forever. Per the README rule
    # (never overwrite Python/Xonsh keywords with built-in intents), it must not
    # be run as the repeating builtin — return an affirmation instead.
    if _is_yes_command(code):
        return {"content": YES_MESSAGE, "is_error": False}

    # Determine whether to capture subprocess output.
    # Default is True for non-interactive commands (cat, ls, grep, etc.).
    # Set to False for interactive commands (vim, nvim, copilot, etc.)
    # that need the terminal and user input.
    capture = args.get("capture", True)

    try:
        import builtins as _builtins

        # Same guard as Orchestrator.__init__: the xonsh session must be
        # fully set up (builtins.__xonsh__, execer, env, commands_cache,
        # aliases, events…) before compiling/running any xonsh code. The
        # previous manual reinit (XSH.execer = Execer(), XSH.env = Env())
        # left XSH.builtins / XSH.commands_cache at None, which made
        # !(), @$() and pipe chains fail with obscure TypeErrors /
        # AttributeErrors deep inside xonsh.procs.specs.
        if not (
            hasattr(_builtins, "__xonsh__") and hasattr(_builtins.__xonsh__, "execer")
        ):
            from xonsh.main import setup

            setup()

        from xonsh.built_ins import XSH
        from xonsh.codecache import run_compiled_code
        from xonsh.execer import Execer
        from xonsh.procs.proxies import STDOUT_DISPATCHER

        # Defensive: a partially corrupted session (execer/env None, e.g. after
        # test cleanup) is rebuilt via the canonical loader — NOT by hand
        # (manually setting XSH.execer/XSH.env leaves XSH.builtins and
        # XSH.commands_cache at None, which breaks !(), @$() and pipes).
        if getattr(XSH, "execer", None) is None or getattr(XSH, "env", None) is None:
            XSH.load(execer=Execer())

        if "__xonsh__" not in XSH.ctx:
            XSH.ctx["__xonsh__"] = XSH
        if not hasattr(XSH, "shell"):
            XSH.shell = None

        stdout_capture = _io.StringIO()
        stderr_capture = _io.StringIO()
        # Raw-builtin output (echo/interpret) is plain text, NOT repr-encoded
        # like compiled single-mode output. Keep it in a separate stream so it
        # can skip the repr()-undo post-processing, which would otherwise turn
        # a literal `\n`/`\t` into a real newline/tab and break `echo -E`.
        raw_capture = _io.StringIO()

        # Execute directly in the live xonsh context (XSH.ctx), NOT a copy.
        # A shallow copy (dict(XSH.ctx)) made every variable assignment vanish
        # at the end of the call: `ma_var = 'x'` then `print(ma_var)` in a
        # SECOND call raised NameError. Real shells persist state between
        # commands; tools_worker.py and ptk_shell/shell.py both run against
        # XSH.ctx directly. The LLM learned to compensate by re-defining vars
        # inside the same call — polluting the training traces with
        # redundant re-assignments. Keep the live context (verified 2026-08-09:
        # `ma_var = 'hello_persist'` + `print(ma_var)` in two calls → OK).
        ctx = XSH.ctx
        # Drop redundant imports from the submitted code *before* execution so the
        # model isn't rewarded for no-op imports (the "cd into the cwd you're
        # already in" no-op). Runs against the live context (XSH.ctx) so imports of
        # already-imported modules are detected. The returned warnings are surfaced
        # below as negative feedback ("shame") so the model learns to skip them.
        optimized_code, _removed_imports = optimize_code(code, ctx)
        code = optimized_code

        if capture:
            # Monkey-patch subproc_captured_hiddenobject to capture output.
            # xonsh compiles shell commands (cat, ls, grep, etc.) as calls to
            # subproc_captured_hiddenobject, but that function doesn't actually
            # capture the output for threadable commands (they write to the real
            # terminal). subproc_captured_stdout properly captures subprocess
            # output at the OS fd level. _capturing_hiddenobject adds the missing
            # half: ``cmd1 && cmd2`` chains must short-circuit on the exit code
            # (git add prints nothing, yet ``git add … && git status`` must run
            # git status), which plain captured strings get wrong (empty output
            # is falsy).
            with _xonsh_capture_lock:
                old_hiddenobject = XSH.subproc_captured_hiddenobject
                XSH.subproc_captured_hiddenobject = _capturing_hiddenobject

            # Disable colorization temporarily - LLM doesn't need ANSI tokens
            # When xonsh is in interactive mode, output gets tokenized with pygments
            # which breaks plain text capture (tokens like Token.Literal.String.Single)
            old_color_style = XSH.env.get("COLOR_RESULTS", True)
            XSH.env["COLOR_RESULTS"] = False
            old_input_color = XSH.env.get("COLOR_INPUT", True)
            XSH.env["COLOR_INPUT"] = False

        # Set up signal handler for interruptible blocking operations (Python 3.14+)
        # signal.signal() can only be called from the main thread — if we're in
        # a worker thread (e.g. LLM agent tool execution), skip it gracefully.
        old_handler = None
        # Set by the SIGINT handler below. xonsh's pipeline wait loop can
        # swallow the KI it raises (child killed by SIGINT -> CalledProcessError
        # or a silent empty result), so the finally block re-raises from this
        # flag to guarantee the abort reaches Orchestrator._process_tool_calls.
        sigint_raised = False
        # Reset from any previous call — a stale True would abort an unrelated
        # turn (the flag must only ever reflect THIS execution).
        _subproc_sigint_detected = False
        if sigint_pipe_r >= 0:
            import signal as _sig

            pipe_fd = {"fd": sigint_pipe_r}

            def _check_sigint(signum, frame):
                """Record the interrupt and raise KeyboardInterrupt."""
                nonlocal sigint_raised
                sigint_raised = True
                # Write to pipe so other select.select() loops can detect it
                if sigint_pipe_w is not None:
                    try:
                        os.write(sigint_pipe_w, b"\x01")
                    except OSError:
                        pass
                try:
                    os.read(pipe_fd["fd"], 1)
                except OSError:
                    pass
                raise KeyboardInterrupt("Interrupted by user")

            # Install handler only for this function's scope.
            # Fails with ValueError in non-main threads — that's OK, we just
            # lose the SIGINT interruption feature for this call.
            try:
                old_handler = _sig.signal(_sig.SIGINT, _check_sigint)
            except ValueError:
                pass

        # Mark this run as an agent xonsh-tool call so builtins can adapt to
        # the context — ``assistant`` then starts a proper new session WITHOUT
        # the self-intro and returns a clean one-line confirmation. Restored
        # (or popped) in the finally below; previous value is preserved.
        old_tool_call = XSH.env.get("ASSISTANT_TOOL_CALL")
        XSH.env["ASSISTANT_TOOL_CALL"] = True
        try:
            # The LLM writes shell code, which can be multi-line: quoted
            # arguments spanning physical lines (e.g. a ``git commit -m``
            # message), backslash continuations, if/for blocks. Splitting on
            # "\n" and compiling each line alone drops the opening line of an
            # unterminated quoted command (SyntaxError without the
            # "no further code" marker) and then runs the dangling lines as
            # separate commands. Instead, group the code into complete
            # statements using xonsh's own completion test, escape physical
            # newlines inside quoted literals (xonsh rejects those outright),
            # then compile and execute each whole statement as one unit.
            code = _escape_string_newlines(code)
            statements = _split_xonsh_statements(code)
            exc_info = (None, None, None)
            first_error_line = None
            statement_start = 1

            # Capture the exit flag before running so the post-execution check
            # only reacts to a change caused by this call (the exit/quit alias
            # sets XSH.exit; the cmdloop's `while XSH.exit is None` is the
            # canonical "should exit" signal).
            old_exit_flag = getattr(XSH, "exit", None)

            for block in statements:
                stripped = block.strip()
                if not stripped or stripped.startswith("#"):
                    statement_start += block.count("\n") + 1
                    continue  # skip empty lines and comments

                # Fast-path simple builtin subprocess calls (echo/interpret)
                # through raw dispatch, mirroring shell.py:_try_builtin. xonsh's
                # tokenizer pre-expands \n \t inside double-quoted string
                # literals at compile time, destroying the escape info before
                # the builtin sees its args — so `echo -E "a\nb"` (literal
                # backslash-n) would arrive as a real newline and -E could not
                # restore it. Raw dispatch hands interpret() the un-parsed
                # rest string, where its own -e/-E escape handling works.
                m = re.match(r"^(\S+)\s*(.*)", stripped, re.DOTALL)
                if m:
                    cmd_name = m.group(1).lower()
                    cmd_info = BUILTIN_COMMANDS.get(cmd_name)
                    fn = cmd_info.get("fn") if cmd_info else None
                    if fn is not None and _is_simple_subprocess(stripped):
                        rest = m.group(2).strip()
                        # xonsh 0.25 race guard: alias workers (ProcProxyThread.run)
                        # globally swap sys.stdout to STDOUT_DISPATCHER for their
                        # lifetime; if this thread's write resolves its target
                        # during that window, unregistered threads fall back to the
                        # dispatcher's import-time-pinned `default` (the real
                        # terminal) and captured output is silently lost. Registering
                        # this thread pins every resolution to raw_capture.
                        with redirect_stdout(raw_capture), redirect_stderr(
                            stderr_capture
                        ), STDOUT_DISPATCHER.register(raw_capture):
                            try:
                                if cmd_info.get("raw"):
                                    fn(rest, cmd_name=cmd_name)
                                else:
                                    rest = expand_envvars(rest)
                                    if rest:
                                        fn(rest.split())
                                    else:
                                        fn([])
                            except SystemExit:
                                raise
                            except Exception as builtin_err:
                                err = _format_error(
                                    ctx,
                                    (
                                        type(builtin_err),
                                        builtin_err,
                                        builtin_err.__traceback__,
                                    ),
                                )
                                return {
                                    "content": (
                                        f"Error running {cmd_name} at line "
                                        f"{statement_start}:\n{err}"
                                    ),
                                    "is_error": True,
                                }
                        statement_start += block.count("\n") + 1
                        continue

                try:
                    line_obj = XSH.execer.compile(
                        stripped + "\n", mode="single", glbs=ctx, locs=ctx
                    )
                except (SyntaxError, TypeError) as compile_err:
                    msg = str(compile_err)
                    # "no further code" means the statement is multi-line
                    # Python/xonsh syntax (if/for block, continuation) that
                    # only compiles as a whole in exec mode.
                    if "no further code" in msg or "expected Module" in msg:
                        try:
                            block_obj = XSH.execer.compile(
                                stripped, mode="exec", glbs=ctx, locs=ctx
                            )
                        except Exception as block_err:
                            err = _format_error(
                                ctx,
                                (type(block_err), block_err, block_err.__traceback__),
                            )
                            return {
                                "content": (
                                    f"Error compiling block at line "
                                    f"{statement_start}: {block_err}\n{err}"
                                ),
                                "is_error": True,
                            }
                        with redirect_stdout(stdout_capture), redirect_stderr(
                            stderr_capture
                        ), STDOUT_DISPATCHER.register(stdout_capture):
                            run_compiled_code(block_obj, ctx, ctx, "exec")
                        if _subproc_sigint_detected:
                            break
                        statement_start += block.count("\n") + 1
                        continue
                    else:
                        # Genuine syntax error - report it instead of silently
                        # dropping the line (which hid multi-line commands).
                        import traceback

                        tb = (
                            f"Error compiling statement at line "
                            f"{statement_start}: {compile_err}"
                        )
                        return {"content": tb, "is_error": True}

                with redirect_stdout(stdout_capture), redirect_stderr(
                    stderr_capture
                ), STDOUT_DISPATCHER.register(stdout_capture):
                    line_exc = run_compiled_code(line_obj, ctx, ctx, "single")
                    if line_exc != (None, None, None):
                        exc_info = line_exc
                        first_error_line = statement_start
                        break  # stop on first runtime error
                # User interrupted: a subprocess died from SIGINT. In
                # XONSH_SUBPROC_CMD_RAISE_ERROR=False mode (the real app's
                # setting) that produces no exception, so stop running further
                # statements here; the finally below raises KI.
                if _subproc_sigint_detected:
                    break
                statement_start += block.count("\n") + 1

            # Propagate a session-exit request so the shell unwinds exactly as
            # if the user had typed the command, instead of the LLM receiving a
            # "SystemExit" tool error and the session living on. Catches the
            # cases the pre-execution regex misses (e.g. ``import sys;
            # sys.exit()``) and the exit/quit alias (which sets XSH.exit rather
            # than raising).
            if exc_info != (None, None, None) and isinstance(exc_info[1], SystemExit):
                raise exc_info[1]
            if old_exit_flag is None and getattr(XSH, "exit", None) is not None:
                raise SystemExit(XSH.exit)

            output = stdout_capture.getvalue()
            errors = stderr_capture.getvalue()

            # Check for runtime exceptions
            if exc_info != (None, None, None):
                err = _format_error(ctx, exc_info)
                parts = []
                if errors:
                    parts.append(errors)
                if first_error_line:
                    parts.append(f"Error at line {first_error_line}:")
                parts.append(str(err))
                return {"content": "\n".join(parts), "is_error": True}

            combined = ""
            if errors:
                combined = errors
            if output:
                combined = (
                    output.strip() if not combined else combined + "\n" + output.strip()
                )

            if not combined:
                combined = ""

            # Strip ANSI escape sequences - LLM doesn't need terminal colors
            combined = _ANSI_RE.sub("", combined)

            # Remove quotes added by repr() in single-mode execution.
            # INTRINSIC_PRINT calls repr() on the _CapturedResult object,
            # which adds quotes around each line of output.
            lines = combined.split("\n")
            combined = "\n".join(
                (
                    line[1:-1]
                    if len(line) >= 2 and line[0] == line[-1] and line[0] in ("'", '"')
                    else line
                )
                for line in lines
            )
            # Only unescape the escape sequences repr() produces. The unicode_escape
            # codec is ASCII-only and corrupts non-ASCII UTF-8 (e.g. "é" bytes
            # 0xC3 0xA9 decode as "Ã©"). Preserve literal backslashes first with a
            # sentinel so "\\\\n" (repr'd backslash+n) stays backslash+n, not a newline.
            _REPR_BS = "\x00BS\x00"  # sentinel - NUL never appears in command output
            combined = combined.replace("\\\\", _REPR_BS)
            combined = combined.replace("\\n", "\n")
            combined = combined.replace("\\r", "\r")
            combined = combined.replace("\\t", "\t")
            # repr() escapes non-printable and non-ASCII-BMP characters as \xHH, \uHHHH,
            # \UHHHHHHHH - decode them back so the LLM sees real UTF-8 characters.
            combined = re.sub(
                r"\\U([0-9a-fA-F]{8})|\\u([0-9a-fA-F]{4})|\\x([0-9a-fA-F]{2})",
                lambda m: chr(int(m.group(1) or m.group(2) or m.group(3), 16)),
                combined,
            )
            combined = combined.replace(_REPR_BS, "\\")
            # Drop any unpaired surrogates captured from binary subprocess
            # output (surrogateescape) so the result can be JSON-encoded, sent
            # to the LLM, or printed to a strict UTF-8 stream without raising
            # UnicodeEncodeError.
            combined = _to_printable(combined)

            # Append raw-builtin output (echo/interpret) verbatim. It was
            # captured separately so the repr()-undo above never touched it.
            raw_output = raw_capture.getvalue()
            if raw_output:
                raw_output = raw_output.strip()
                if combined:
                    combined = combined + "\n" + raw_output
                else:
                    combined = raw_output

            # Surface optimize_code's removed-import feedback ("shame") so the
            # model learns to skip redundant imports. This rides on the tool
            # result content, the only channel back to the model.
            if _removed_imports:
                _shame = (
                    "[note] Redundant import(s) removed — already present in "
                    "this session. Avoid re-importing a module that's already "
                    "imported; it's a no-op."
                )
                combined = f"{_shame}\n\n{combined}" if combined else _shame
            return {"content": combined, "is_error": False}

        except KeyboardInterrupt as e:
            # Re-raise KeyboardInterrupt so it can be handled by parent
            raise

        except Exception as e:
            err = _format_error(XSH.ctx, (type(e), e, e.__traceback__))
            errors = stderr_capture.getvalue()
            if errors:
                return {"content": f"{str(e)}\n{errors}\n{err}", "is_error": True}
            return {"content": f"{str(e)}\n{err}", "is_error": True}

        finally:
            # Restore old signal handler (only if we successfully set one)
            if sigint_pipe_r >= 0 and old_handler is not None:
                try:
                    _sig.signal(_sig.SIGINT, old_handler)
                except ValueError:
                    pass
            # Restore original subproc_captured_hiddenobject if we monkey-patched
            if capture:
                with _xonsh_capture_lock:
                    XSH.subproc_captured_hiddenobject = old_hiddenobject
                XSH.env["COLOR_RESULTS"] = old_color_style
                XSH.env["COLOR_INPUT"] = old_input_color
            # Restore the tool-call marker (set before the try above).
            if old_tool_call is None:
                XSH.env.pop("ASSISTANT_TOOL_CALL", None)
            else:
                XSH.env["ASSISTANT_TOOL_CALL"] = old_tool_call
            # A SIGINT arrived while xonsh was running the command. xonsh's own
            # per-subprocess SIGINT handler swallows it — no KI ever reaches us
            # mid-execution — so detect the interrupt two ways and re-raise
            # here: sigint_raised (handler fired on non-subproc code) or
            # _subproc_sigint_detected (child killed by SIGINT). Raising in
            # finally replaces any in-flight return/exception; KI is a
            # BaseException, so neither `except Exception` clause can catch it.
            # The abort then reaches Orchestrator._process_tool_calls (agent.py)
            # and the pending box renders as an "Aborted" error box.
            if sigint_raised or _subproc_sigint_detected:
                raise KeyboardInterrupt("Interrupted by user")
    except Exception as e:
        return {"content": f"Xonsh execution error: {e}", "is_error": True}


def interpret_tool(args: dict) -> dict:
    """Interpret a Python expression / xonsh snippet via the `interpret` builtin.

    Mirrors typing an expression into the interactive xonsh REPL: evaluates it
    and returns the displayed value. Unlike ``execute_xonsh`` (which runs
    statements/commands), this only evaluates a single expression — no side
    effects. No SIGINT pipes: the agent passes them only to functions whose
    signature declares them (see ``execute_xonsh``), so this takes ``args``
    only.

    Args:
        args: Tool arguments. Expects ``{"code": <str>}``.

    Returns:
        {"content": <str>, "is_error": bool}.
    """
    code = args.get("code", "")
    if not code or not str(code).strip():
        return {"content": "", "is_error": False}

    import builtins as _builtins

    # Same guard as Orchestrator.__init__ and execute_xonsh: the xonsh session
    # must be fully set up (builtins.__xonsh__, execer, env, commands_cache,
    # aliases, events…) before the `interpret` builtin can compile/eval.
    if not (
        hasattr(_builtins, "__xonsh__") and hasattr(_builtins.__xonsh__, "execer")
    ):
        from xonsh.main import setup

        setup()

    from xonsh.built_ins import XSH
    from xonsh.execer import Execer

    # Defensive: a partially corrupted session (execer/env None, e.g. after
    # test cleanup) is rebuilt via the canonical loader.
    if getattr(XSH, "execer", None) is None or getattr(XSH, "env", None) is None:
        XSH.load(execer=Execer())

    if "__xonsh__" not in XSH.ctx:
        XSH.ctx["__xonsh__"] = XSH
    if not hasattr(XSH, "shell"):
        XSH.shell = None

    # `interpret` prints via `_print_colorized`, which falls back to plain
    # `print()` when stdout is redirected (not a tty). Redirect into a buffer
    # so we capture the clean, ANSI-free text instead of it leaking to the
    # real terminal.
    import _io
    from contextlib import redirect_stdout

    buf = _io.StringIO()
    try:
        # Pass the code as a single-token list: `interpret` tokenizes `args`.
        # A bare string would be split on whitespace; a one-item list preserves
        # the code verbatim.
        with redirect_stdout(buf):
            interpret([str(code)])
            content = buf.getvalue()
    except Exception as e:
        return {"content": f"Interpretation error: {e}", "is_error": True}

    return {"content": content.rstrip("\n"), "is_error": False}


def execute_memory_search(args: dict) -> dict:
    query = args.get("query", "")
    scope = (
        args.get("scope", "global")
        if args.get("scope") in ("global", "project")
        else "global"
    )
    limit = int(args.get("limit", 5))
    offset = int(args.get("offset", 0) or 0)
    max_chars = int(args.get("max_chars", 0) or 0)
    from assistant.memory import memory

    try:
        results = memory.search(
            query=query, limit=limit, scope=scope, offset=offset, max_chars=max_chars
        )
        entries = results.get("results", [])
        if not entries:
            return {"content": "No matching memories found.", "is_error": False}
        res_str = "\n".join(f"- {e['content']}" for e in entries)
        _inject_search_result(
            "__memory__",
            MemorySearchResult(
                {
                    "query": query,
                    "results": entries,
                    "offset": offset,
                    "scope": scope,
                }
            ),
        )
        return {
            "content": res_str,
            "is_error": False,
            "results": entries,
            "result_kind": "memory",
        }
    except Exception as e:
        return {"content": f"Memory search error: {e}", "is_error": True}


def execute_memory_add(args: dict) -> dict:
    text = args.get("text", "")
    scope = (
        args.get("scope", "global")
        if args.get("scope") in ("global", "project")
        else "global"
    )
    from assistant.memory import memory

    try:
        msg = [{"role": "assistant", "content": text}]
        memory.add(msg, scope=scope)
        return {"content": "Successfully added to memory.", "is_error": False}
    except Exception as e:
        return {"content": f"Memory add error: {e}", "is_error": True}

def execute_prompt_user(args: dict) -> dict:
    """Ask the user a question and return their answer to the model."""
    from assistant.shell.core.interface.user.prompt.prompt import prompt_user

    question = args.get("question", "").strip()
    if not question:
        return {"content": "prompt_user requires a non-empty 'question'.", "is_error": True}

    try:
        result = prompt_user(
            question=question,
            context=args.get("context"),
            choices=args.get("choices"),
            multi=bool(args.get("multi", False)),
        )
    except Exception as e:  # pragma: no cover - interactive failure
        return {"content": f"Could not ask the user: {e}", "is_error": True}

    if result.get("cancelled"):
        return {"content": "The user did not answer (cancelled).", "is_error": False}
    return {"content": result.get("answer", ""), "is_error": False}


def execute_store_secret(args: dict) -> dict:
    """Store a secret in the OS keyring (encrypted by the OS)."""
    from assistant.shell.core.interface.user.prompt.secret import store_secret

    key = args.get("key", "").strip()
    secret = args.get("secret", "")
    if not key:
        return {"content": "store_secret requires a 'key'.", "is_error": True}

    if store_secret(key, secret):
        return {"content": f"Secret '{key}' stored in the keyring.", "is_error": False}
    return {
        "content": "Could not store secret: no keyring backend is available.",
        "is_error": True,
    }


def execute_run_privileged(args: dict) -> dict:
    """Run a command with elevated privileges (sudo/doas) using a keyring password.

    The sudo/doas password is read from the OS keyring and piped to the helper's
    stdin (-S for sudo, -P for doas) so it never appears on the command line or
    in process arguments.
    """
    import shutil

    from assistant.shell.core.interface.user.prompt.secret import (
        get_secret,
        run_with_secret,
    )

    command = args.get("command", "").strip()
    if not command:
        return {"content": "run_privileged requires a 'command'.", "is_error": True}

    # Prefer sudo, fall back to doas based on what is installed. Each entry is
    # (program, stdin flag, keyring key for the stored password).
    candidates = []
    if shutil.which("sudo"):
        candidates.append(("sudo", "-S", "sudo"))
    if shutil.which("doas"):
        candidates.append(("doas", "-P", "doas"))
    if not candidates:
        return {
            "content": "Neither sudo nor doas is available on this system.",
            "is_error": True,
        }

    for program, stdin_flag, pw_key in candidates:
        password = get_secret(pw_key)
        if not password:
            continue
        result = run_with_secret([program, *command.split()], password, stdin_flag=stdin_flag)
        output = result.stdout or ""
        if result.stderr:
            output = f"{output}\n{result.stderr}".rstrip()
        return {
            "content": output,
            "is_error": result.returncode != 0,
        }

    return {
        "content": (
            f"No {', '.join(p for _, _, p in candidates)} password found in the "
            f"keyring. Store one first via 'store_secret' (key 'sudo' or 'doas')."
        ),
        "is_error": False,
    }


def execute_search_conversation(args: dict) -> dict:
    """Search past conversation transcripts for relevant prior exchanges."""
    try:
        from assistant.traces.store import get_store
    except Exception as e:  # pragma: no cover - import-time setup
        return {"content": f"Conversation search unavailable: {e}", "is_error": True}
    query = args.get("query", "")
    if not query or not query.strip():
        return {"content": "", "is_error": False}
    limit = int(args.get("limit", 8))
    offset = int(args.get("offset", 0) or 0)
    max_chars = int(args.get("max_chars", 0) or 0)
    try:
        results = get_store().search_conversation(
            query=query, limit=limit, offset=offset, max_chars=max_chars
        )
    except Exception as e:
        return {"content": f"Conversation search error: {e}", "is_error": True}
    if not results:
        return {
            "content": "No past conversations match that search.",
            "is_error": False,
        }
    lines = []
    for r in results:
        when = (r.get("created_at") or "")[:16]
        subject_sub = f" (subject: {r.get('subject')})" if r.get("subject") else ""
        lines.append(
            f"{r.get('conversation_id')} {when} step {r.get('step')}{subject_sub}"
        )
        if r.get("user"):
            lines.append(f"  user: {r['user']}")
        if r.get("assistant"):
            lines.append(f"  assistant: {r['assistant']}")
    # ``content`` stays a flat string for the LLM context; ``results`` is the
    # structured payload the shell renders cleanly (question once, steps
    # distinct) instead of the repeated per-step ``user`` lines.
    structured = []
    for r in results:
        structured.append(
            {
                "conversation_id": r.get("conversation_id"),
                "created_at": (r.get("created_at") or "")[:16],
                "step": r.get("step"),
                "subject": r.get("subject"),
                "user": r.get("user"),
                "assistant": r.get("assistant"),
            }
        )
    _inject_search_result(
        "__conversation__",
        ConversationSearchResult(
            {"query": query, "results": structured, "offset": offset}
        ),
    )
    return {
        "content": "\n".join(lines),
        "is_error": False,
        "results": structured,
        "result_kind": "conversation",
    }


def execute_memory_delete(args: dict) -> dict:
    rowid = args.get("rowid")
    scope = args.get("scope", "global")
    from assistant.memory import memory

    try:
        if rowid is None:
            return {"content": "rowid is required.", "is_error": True}
        success = memory.delete(int(rowid), scope=scope)
        if success:
            return {"content": "Memory entry deleted.", "is_error": False}
        return {"content": "Memory entry not found.", "is_error": True}
    except Exception as e:
        return {"content": f"Memory delete error: {e}", "is_error": True}


def execute_cmd_search(args: dict) -> dict:
    """Resolve helpers from the environment index (PATH, aliases, ctx)."""
    from assistant.envindex import env_index, render_entries

    query = args.get("query", "")
    if not query or not query.strip():
        return {"content": "Error: Empty search query.", "is_error": True}
    try:
        results = env_index.search(query=query, limit=10)
        entries = results.get("results", [])
        if not entries:
            return {"content": f"No commands found for '{query}'.", "is_error": False}
        return {
            "content": render_entries(entries),
            "is_error": False,
            "results": entries,
            "result_kind": "cmd",
        }
    except Exception as e:
        return {"content": f"Command search error: {e}", "is_error": True}


def execute_web_search(args: dict) -> dict:
    import json
    import urllib.parse
    import urllib.request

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
        with urllib.request.urlopen(
            req, timeout=cfg.get_tool_timeout("web_search")
        ) as response:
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
    from assistant.config import get_config

    cfg = get_config()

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
        with urllib.request.urlopen(
            req, timeout=cfg.get_tool_timeout("read_webpage")
        ) as response:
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


# TODO(ask): agent tool `prompt_user` — structured questioning for the model (single/multi-choice + free-text fallback, markdown context), same exec paths as the `ask` builtin;
# renders via questionnary/ptk/Rich (see TODO(ask) in assistant.shell.core.builtin.util); answer returned to the model as clean text.
# Central Registry
TOOL_REGISTRY = {
    "execute": {"spec": XONSH_TOOL, "fn": execute_xonsh},
    "interpret": {"spec": INTERPRET_TOOL, "fn": interpret_tool},
    "memory_search": {"spec": MEMORY_SEARCH_TOOL, "fn": execute_memory_search},
    "memory_add": {"spec": MEMORY_ADD_TOOL, "fn": execute_memory_add},
    "prompt_user": {"spec": PROMPT_USER_TOOL, "fn": execute_prompt_user},
    "store_secret": {"spec": STORE_SECRET_TOOL, "fn": execute_store_secret},
    "run_privileged": {"spec": RUN_PRIVILEGED_TOOL, "fn": execute_run_privileged},
    "search_conversation": {
        "spec": SEARCH_CONVERSATION_TOOL,
        "fn": execute_search_conversation,
    },
    "memory_delete": {"spec": MEMORY_DELETE_TOOL, "fn": execute_memory_delete},
    "cmd_search": {"spec": CMD_SEARCH_TOOL, "fn": execute_cmd_search},
    "web_search": {"spec": WEB_SEARCH_TOOL, "fn": execute_web_search},
    "read_webpage": {"spec": READ_WEBPAGE_TOOL, "fn": execute_read_webpage},
    "read_file": {"spec": READ_FILE_TOOL, "fn": execute_read_file},
    "edit_file": {"spec": EDIT_FILE_TOOL, "fn": execute_edit_file},
    "write_file": {"spec": WRITE_FILE_TOOL, "fn": execute_write_file},
}
