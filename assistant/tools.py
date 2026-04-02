import os
import sys
import tempfile
import signal
import threading
import subprocess
import time

_sigttou_received = threading.Event()


def _get_known_tuis() -> set:
    """Get the set of known TUI commands from config."""
    from assistant.config import get_config

    cfg = get_config()
    return set(cfg.tuis)


def _get_first_command(code: str) -> str:
    """Extract the first executable command from code, handling pipes and chaining."""
    if not code or not code.strip():
        return ""

    first_cmd = code.strip().split("\n")[0] if code.strip() else ""

    # Split on shell operators to get just the first command
    for sep in (";", "&&", "||", "|"):
        if sep in first_cmd:
            first_cmd = first_cmd.split(sep)[0]
            break

    # Also handle redirects
    for redirect in (">>", ">", "2>>", "2>"):
        if redirect in first_cmd:
            first_cmd = first_cmd.split(redirect)[0]
            break

    return first_cmd.strip()


def _has_tui_command(code: str) -> bool:
    """Check if code contains a known TUI command (at start or after pipe/chain).

    Returns True if:
    - First command is a known TUI (htop, vim, less, etc.)
    - Any segment after a pipe is a known TUI (e.g., "cat file | less")
    - Any segment after && or || is a known TUI (e.g., "ls && vim file")

    Returns False for non-TUI pipes/chains (e.g., "cat file | head", "echo test | grep foo")
    """
    if not code or not code.strip():
        return False

    first_cmd = _get_first_command(code).lower()
    cmd_base = first_cmd.split()[0] if first_cmd else ""
    known_tuis = _get_known_tuis()

    if cmd_base in known_tuis:
        return True

    if "|" in code:
        for segment in code.split("|"):
            segment_first = (
                segment.strip().split()[0].lower() if segment.strip() else ""
            )
            if segment_first in known_tuis:
                return True

    if "&&" in code:
        for segment in code.split("&&"):
            segment_first = (
                segment.strip().split()[0].lower() if segment.strip() else ""
            )
            if segment_first in known_tuis:
                return True

    if "||" in code:
        for segment in code.split("||"):
            segment_first = (
                segment.strip().split()[0].lower() if segment.strip() else ""
            )
            if segment_first in known_tuis:
                return True

    return False

    first_cmd = _get_first_command(code).lower()
    cmd_base = first_cmd.split()[0] if first_cmd else ""
    known_tuis = _get_known_tuis()

    if cmd_base in known_tuis:
        return True

    if "|" in code:
        for segment in code.split("|"):
            segment_first = (
                segment.strip().split()[0].lower() if segment.strip() else ""
            )
            if segment_first in known_tuis:
                return True

    return False


# Bash control structures that indicate complex/multi-line bash
_BASH_CONTROL_KEYWORDS = {
    # Conditionals
    "if",
    "then",
    "else",
    "elif",
    "fi",
    # Loops
    "for",
    "while",
    "until",
    "do",
    "done",
    # Case statements
    "case",
    "esac",
    "in",
    # Functions
    "function",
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
            if words and words[0] in _BASH_CONTROL_KEYWORDS:
                return True
        return False

    # Multi-line code - check for bash control structures
    for line in lines:
        stripped = line.strip().lower()
        # Skip empty lines and comments
        if not stripped or stripped.startswith("#"):
            continue

        # Check for control keywords at start of line or after semicolon
        words = re.split(r"[;|&]", stripped)[0].split()
        if words and words[0] in _BASH_CONTROL_KEYWORDS:
            return True

        # Check for heredoc markers
        if "<<" in stripped:
            return True

    return False


def _sigttou_handler(signum, frame):
    _sigttou_received.set()


XONSH_TOOL = {
    "type": "function",
    "function": {
        "name": "xonsh",
        "description": (
            "Execute shell commands or Python code.\n"
            "IMPORTANT - Use this tool correctly:\n"
            "1. For SIMPLE shell commands (echo, ls, cat, grep, date, sensors, etc.): write them directly\n"
            "2. For Python code: write Python code with print()\n"
            "3. For COMPLEX BASH scripts (if/then/fi, for/done, while/done, case/esac, multi-line with pipes & conditionals):\n"
            "   - You MUST wrap them in: $(cat << 'BASH'\\nYOUR_BASH_CODE\\nBASH)\n"
            "   - Example: $(cat << 'BASH'\\necho test\\nif true; then echo ok; fi\\nBASH)\n"
            "   - Or use Python subprocess: import subprocess; subprocess.run('your command', shell=True)\n"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "Shell command or Python code to execute.",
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


def _execute_complex_bash(
    code: str,
    orig_term_attrs,
    known_tuis: set,
    run_interactive_fn,
) -> dict:
    """Execute complex bash code that xonsh cannot parse (multi-line with if/fi, etc.).

    Uses subprocess to run the code with similar TUI detection as the main execute_xonsh.
    """
    import re as _re
    import termios as _termios
    import tempfile

    # Check if any known TUI command is being EXECUTED (not just mentioned in a script)
    # Only treat as TUI if it's the first command or a standalone command with proper delimiters
    # This prevents false positives like "top -bn1" in a script being detected as TUI
    import re

    code_lower = code.lower()
    has_tui = False

    # Get first non-empty, non-comment line
    first_cmd = ""
    for line in code.strip().split("\n"):
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            first_cmd = stripped.split(";")[0].split("&")[0].split("|")[0].strip()
            break

    if first_cmd:
        for tui in known_tuis:
            if first_cmd.startswith(tui + " ") or first_cmd == tui:
                has_tui = True
                break

    if has_tui:
        try:
            rc = run_interactive_fn(code, reset=False)
            return {
                "content": f"[interactive] Command exited with code {rc}.",
                "is_error": rc != 0,
            }
        except Exception as e:
            return {"content": f"Interactive fallback failed: {e}", "is_error": True}

    # Non-TUI complex bash - run with subprocess and capture output
    with (
        tempfile.TemporaryFile(mode="w+") as tmp_out,
        tempfile.TemporaryFile(mode="w+") as tmp_err,
    ):
        try:
            # Run the bash code via subprocess, redirecting stdout/stderr to temp files
            proc = subprocess.run(
                code,
                shell=True,
                stdout=tmp_out,
                stderr=tmp_err,
                text=True,
            )
            returncode = proc.returncode
        except Exception as e:
            return {"content": f"Subprocess execution failed: {e}", "is_error": True}

        tmp_out.seek(0)
        tmp_err.seek(0)
        out = tmp_out.read().strip()
        err = tmp_err.read().strip()

        # Check for TUI-related indicators in output (same logic as main execute_xonsh)
        combined = out + "\n" + err
        needs_interactive = False

        # 1) SIGTTOU/SIGTTIN suspension
        sigttou_match = _re.search(
            r"pid (\d+) was suspended with signal.*SIG(?:TTOU|TTIN)", combined
        )
        if sigttou_match:
            suspended_pid = int(sigttou_match.group(1))
            try:
                os.kill(suspended_pid, signal.SIGTERM)
                time.sleep(0.02)
                os.kill(suspended_pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            needs_interactive = True

        # 2) Terminal attributes changed
        if not needs_interactive and orig_term_attrs is not None:
            try:
                new_attrs = _termios.tcgetattr(sys.stdin.fileno())
                if new_attrs != orig_term_attrs:
                    _termios.tcsetattr(
                        sys.stdin.fileno(), _termios.TCSAFLUSH, orig_term_attrs
                    )
                    needs_interactive = True
            except (_termios.error, OSError, ValueError):
                pass

        # 3) Output contains TTY warnings
        if not needs_interactive:
            t_lower = combined.lower()
            if _re.search(
                r"(not to a terminal|pas sur un terminal|inappropriate ioctl|not a terminal|pas un terminal)",
                t_lower,
            ):
                needs_interactive = True
            elif (
                t_lower.strip().startswith("vim") or t_lower.strip().startswith("nvim")
            ) and "terminal" in t_lower:
                needs_interactive = True

        if needs_interactive:
            try:
                rc = run_interactive_fn(code)
                return {
                    "content": f"[interactive] Command exited with code {rc}.",
                    "is_error": rc != 0,
                }
            except Exception as e:
                return {
                    "content": f"Interactive fallback failed: {e}",
                    "is_error": True,
                }

        res = out
        if err:
            res += f"\nError: {err}"
        return {"content": res, "is_error": returncode != 0}


def execute_xonsh(args: dict) -> dict:
    """Execute code in the persistent xonsh environment.

    Detects interactive/TUI commands via three mechanisms:
    1. Xonsh SIGTTOU/SIGTTIN suspension message (gping, htop)
    2. Terminal attributes changed (nvim, vi set raw mode)
    3. Output contains 'not to a terminal' warning (vim, less)
    On detection, kills the stuck process and re-runs interactively.
    """
    import re as _re
    import termios as _termios

    code = args.get("code", "")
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

        # Save terminal state before execution
        try:
            orig_term_attrs = _termios.tcgetattr(sys.stdin.fileno())
        except (_termios.error, OSError, ValueError):
            orig_term_attrs = None

        # PRE-DETECTION 1: Check if it's a known TUI command (at start or after pipe/chain)
        is_tui = _has_tui_command(code)

        if is_tui:
            try:
                rc = _run_interactive(code, reset=False)
                return {
                    "content": f"[interactive] Command exited with code {rc}.",
                    "is_error": rc != 0,
                }
            except Exception as e:
                return {
                    "content": f"Interactive fallback failed: {e}",
                    "is_error": True,
                }

        # PRE-DETECTION 2: If it's complex bash (multi-line with if/fi, for/done, etc.),
        # execute via subprocess instead of xonsh execer which cannot parse these structures
        if _is_complex_bash(code):
            return _execute_complex_bash(
                code, orig_term_attrs, _get_known_tuis(), _run_interactive
            )

        # Main execution path using xonsh execer
        out = ""
        err = ""

        try:
            with (
                tempfile.TemporaryFile(mode="w+") as tmp_out,
                tempfile.TemporaryFile(mode="w+") as tmp_err,
            ):
                saved_out_fd = os.dup(1)
                saved_err_fd = os.dup(2)
                saved_out = sys.stdout
                saved_err = sys.stderr

                try:
                    os.dup2(tmp_out.fileno(), 1)
                    os.dup2(tmp_err.fileno(), 2)
                    sys.stdout = os.fdopen(os.dup(1), "w")
                    sys.stderr = os.fdopen(os.dup(2), "w")

                    # Isolate terminal: prevent xonsh from putting the process in the foreground
                    # by masking os.tcsetpgrp, and ensure writes to /dev/tty trigger SIGTTOU (TOSTOP).
                    _orig_tcsetpgrp = os.tcsetpgrp

                    def _mock_tcsetpgrp(fd, pgrp):
                        pass

                    os.tcsetpgrp = _mock_tcsetpgrp

                    try:
                        orig_lflag = (
                            orig_term_attrs[3] if orig_term_attrs is not None else 0
                        )
                        if orig_term_attrs is not None:
                            attrs = _termios.tcgetattr(sys.stdin.fileno())
                            attrs[3] = attrs[3] | _termios.TOSTOP
                            _termios.tcsetattr(
                                sys.stdin.fileno(), _termios.TCSANOW, attrs
                            )
                    except Exception:
                        pass

                    try:
                        execer.exec(code, glbs=ctx, locs=ctx)
                    finally:
                        os.tcsetpgrp = _orig_tcsetpgrp
                        try:
                            if orig_term_attrs is not None:
                                attrs = _termios.tcgetattr(sys.stdin.fileno())
                                attrs[3] = orig_lflag
                                _termios.tcsetattr(
                                    sys.stdin.fileno(), _termios.TCSANOW, attrs
                                )
                        except Exception:
                            pass

                    sys.stdout.flush()
                    sys.stderr.flush()
                finally:
                    sys.stdout.close()
                    sys.stderr.close()
                    sys.stdout = saved_out
                    sys.stderr = saved_err
                    os.dup2(saved_out_fd, 1)
                    os.dup2(saved_err_fd, 2)
                    os.close(saved_out_fd)
                    os.close(saved_err_fd)

                tmp_out.seek(0)
                tmp_err.seek(0)
                out = tmp_out.read().strip()
                err = tmp_err.read().strip()

            # Post-execution analysis
            combined = out + "\n" + err
            needs_interactive = False

            # 0) Check if output wasn't captured properly (xonsh prompt prefix in output)
            # Only trigger interactive if the output is EMPTY or mostly empty (just prompts)
            xonsh_prefix_matches = _re.findall(r"\x1b\]0;[^@]+@[^|]+\|", out)
            if len(xonsh_prefix_matches) >= 2:
                content_without_prompts = _re.sub(r"\x1b\]0;[^\x07]*\x07", "", out)
                content_without_prompts = content_without_prompts.strip()
                if not content_without_prompts:
                    needs_interactive = True

            # 1) SIGTTOU/SIGTTIN suspension (gping, htop)
            sigttou_match = _re.search(
                r"pid (\d+) was suspended with signal.*SIG(?:TTOU|TTIN)", combined
            )
            if sigttou_match:
                suspended_pid = int(sigttou_match.group(1))
                try:
                    os.kill(suspended_pid, signal.SIGTERM)
                    import time as _time

                    _time.sleep(0.02)
                    os.kill(suspended_pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
                needs_interactive = True

            # 2) Terminal attributes changed (nvim, vi)
            if not needs_interactive and orig_term_attrs is not None:
                try:
                    new_attrs = _termios.tcgetattr(sys.stdin.fileno())
                    if new_attrs != orig_term_attrs:
                        _termios.tcsetattr(
                            sys.stdin.fileno(), _termios.TCSAFLUSH, orig_term_attrs
                        )
                        needs_interactive = True
                except (_termios.error, OSError, ValueError):
                    pass

            # 3) Output contains TTY warnings (vim, less, nvim)
            if not needs_interactive:
                t_lower = combined.lower()
                if _re.search(
                    r"(not to a terminal|pas sur un terminal|inappropriate ioctl|not a terminal|pas un terminal)",
                    t_lower,
                ):
                    needs_interactive = True
                elif (
                    t_lower.strip().startswith("vim")
                    or t_lower.strip().startswith("nvim")
                ) and "terminal" in t_lower:
                    needs_interactive = True
                else:
                    cmd_base = code.strip().split()[0].lower()
                    if cmd_base in ("vi", "vim", "nvim", "htop", "gping"):
                        needs_interactive = True

            if needs_interactive:
                try:
                    rc = _run_interactive(code)
                    return {
                        "content": f"[interactive] Command exited with code {rc}.",
                        "is_error": rc != 0,
                    }
                except Exception as e:
                    return {
                        "content": f"Interactive fallback failed: {e}",
                        "is_error": True,
                    }

            res = out
            if err:
                res += f"\nError: {err}"

            # Clean up xonsh terminal title sequences and other ANSI codes
            import re as _re2

            res = _re2.sub(r"\x1b\]0;[^\x07]*\x07", "", res)
            res = _re2.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", res)
            res = res.strip()

            return {"content": res, "is_error": False}

        except Exception as e:
            return {"content": f"Execution error: {e}", "is_error": True}

    except Exception as e:
        return {"content": f"Execution error: {e}", "is_error": True}


def execute_memory_search(args: dict) -> dict:
    query = args.get("query", "")
    from assistant.memory import memory

    try:
        results = memory.search(query=query, limit=5)
        entries = results.get("results", [])
        if not entries:
            return {"content": "No matching memories found.", "is_error": False}
        res_str = "\n".join(f"- {e['memory']}" for e in entries)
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


# Central Registry
TOOL_REGISTRY = {
    "xonsh": {"spec": XONSH_TOOL, "fn": execute_xonsh},
    "memory_search": {"spec": MEMORY_SEARCH_TOOL, "fn": execute_memory_search},
    "memory_add": {"spec": MEMORY_ADD_TOOL, "fn": execute_memory_add},
    "web_search": {"spec": WEB_SEARCH_TOOL, "fn": execute_web_search},
}
