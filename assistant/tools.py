import os
import time
import subprocess
import re
import urllib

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

import os
import signal
import sys
import time
import subprocess
import re
import urllib


def _kill_process_tree(proc):
    """Terminate a process and its children."""
    try:
        import psutil

        parent = psutil.Process(proc.pid)
        for child in parent.children(recursive=True):
            try:
                child.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        parent.kill()
    except ImportError:
        proc.terminate()
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        if proc.is_alive():
            proc.terminate()
    try:
        proc.join(timeout=2)
    except Exception:
        pass
    if proc.is_alive():
        proc.kill()
        try:
            proc.join(timeout=2)
        except Exception:
            pass


def execute_xonsh(args: dict) -> dict:
    """Execute xonsh code in a separate process to allow interruption."""
    import json

    code = args.get("code", "")
    if not code:
        return {"content": "", "is_error": False}

    pipe_fd = None
    result_file = None
    p = None

    try:
        import tempfile

        tmp_dir = tempfile.mkdtemp()
        result_file = os.path.join(tmp_dir, "xonsh_result.json")
        pipe_fd = result_file

        worker_script = """
import sys
import json
import signal as sig
import os

def handle_sigint(signum, frame):
    os._exit(130)

sig.signal(sig.SIGINT, handle_sigint)

pipe_fd = sys.argv[1]
code = sys.argv[2]

import builtins

if not (hasattr(builtins, "__xonsh__") and hasattr(builtins.__xonsh__, "execer")):
    from xonsh.main import setup as xonsh_setup
    xonsh_setup()

from xonsh.built_ins import XSH
from xonsh.codecache import run_compiled_code
from xonsh.shells.base_shell import Tee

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
    result = {"content": f"{str(e)}\\n{tb}", "is_error": True}

with open(pipe_fd, "w") as f:
    json.dump(result, f)
"""

        p = subprocess.Popen(
            [sys.executable, "-c", worker_script, pipe_fd, code],
            creationflags=0 if sys.platform != "win32" else 0,
        )

        if hasattr(os, "setpgid"):
            try:
                os.setpgid(p.pid, p.pid)
            except OSError:
                pass

        timeout = 60
        start_time = time.time()
        while not os.path.exists(result_file):
            if p.poll() is not None:
                return {
                    "content": "Worker process terminated unexpectedly.",
                    "is_error": True,
                }
            elapsed = time.time() - start_time
            if elapsed > timeout:
                return {
                    "content": f"Execution timed out after {timeout}s",
                    "is_error": True,
                }
            time.sleep(0.1)

        with open(result_file, "r") as f:
            result = json.load(f)

        p.wait(timeout=5)
        if p.poll() is None:
            _kill_process_tree(p)

        return result

    except KeyboardInterrupt:
        if p is not None and p.poll() is None:
            try:
                if hasattr(os, "setpgid"):
                    os.killpg(p.pid, signal.SIGINT)
                else:
                    os.kill(p.pid, signal.SIGINT)
                time.sleep(0.3)
            except (OSError, ProcessLookupError):
                pass
            if p.poll() is None:
                _kill_process_tree(p)
        return {"content": "Interrupted.", "is_error": False}

    finally:
        if result_file and os.path.exists(result_file):
            try:
                os.unlink(result_file)
                tmp_dir = os.path.dirname(result_file)
                if os.path.isdir(tmp_dir):
                    os.rmdir(tmp_dir)
            except OSError:
                pass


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
