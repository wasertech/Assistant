# import warnings
# warnings.filterwarnings("ignore", category=DeprecationWarning, module="prompt_toolkit.eventloop.utils", lineno=118)

# from symtable import Symbol
import os, sys, re
import time
import xonsh.tools as xt
import subprocess
import threading
import asyncio

# import builtins
import glob
import shlex
import time
from typing import List, Optional

from rich.live import Live
from rich.panel import Panel
from rich.text import Text

# from rich.console import Console, Group
from rich.live import Live
from rich.markdown import Markdown
import signal
import traceback

from io import StringIO
from contextlib import redirect_stderr, redirect_stdout

from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
from prompt_toolkit.completion import merge_completers
from prompt_toolkit.shortcuts import clear

# from prompt_toolkit.key_binding import KeyBindings
# from prompt_toolkit.keys import Keys

# from prompt_toolkit.filters import Condition
from xonsh.events import events
from xonsh.platform import HAS_PYGMENTS

# from xonsh.jobs import jobs  # removed in newer xonsh
from xonsh.shells.ptk_shell import PromptToolkitShell, EditingMode

# from xonsh.base_shell import Tee  # removed in newer xonsh
from xonsh.built_ins import XSH
from assistant import ASSISTANT_PATH, I18N
from assistant.nlp.interface import AssistantInterface

from assistant.ptk_shell.completer import AssistantCompleter

# from assistant.ptk_shell.bindings import load_assistant_bindings

# from assistant.nlp.chains.callback_handlers import InputOutputAsyncCallbackHandler  # nlp removed
# from assistant.execer import AssistantExecer
from assistant import codecache

# from assistant.procs.specs import AssistantSubprocSpec
# from assistant.procs.pipelines import AssistantCommandPipeline
from assistant.nlp.exit import exit_please
from assistant.nlp.clear import clear_please
from assistant.builtin_cmds import BUILTIN_COMMANDS
from assistant.tools import _run_interactive


def _is_natural_language(text: str) -> bool:
    """Detect if input is natural language rather than shell commands.

    Uses multiple heuristics to distinguish conversational input from shell commands.
    """
    if not text or not text.strip():
        return False

    text_lower = text.lower().strip()
    words = text_lower.split()
    if not words:
        return False

    first_word = words[0]

    # Define all sets at the beginning of the function
    common_shell_commands = {
        "ls",
        "grep",
        "python",
        "make",
        "cmake",
        "gcc",
        "g++",
        "git",
        "cd",
        "sudo",
        "pip",
        "ssh",
        "find",
        "echo",
        "which",
        "pwd",
        "export",
        "alias",
        "unalias",
        "cat",
        "less",
        "more",
        "head",
        "tail",
        "cp",
        "mv",
        "rm",
        "mkdir",
        "rmdir",
        "touch",
        "chmod",
        "chown",
        "ps",
        "kill",
        "top",
        "df",
        "du",
        "man",
        "help",
        "source",
        "tar",
        "unzip",
        "zip",
        "apt",
        "yum",
        "dnf",
        "pacman",
        "brew",
        "nala",
        "nala-upgrade",
        "nala-install",
        "apt-get",
        "apt-cache",
        "npm",
        "yarn",
        "docker",
        "docker-compose",
        "kubectl",
        "helm",
        "terraform",
        "ansible",
        "go",
        "rustc",
        "gcc",
        "g++",
        "java",
        "javac",
        "node",
        "php",
        "ruby",
        "perl",
        "awk",
        "sed",
        "xargs",
        "env",
        "history",
        "clear",
        "exit",
        "xonsh",
        "assistant",
        "test",
        "if",
        "for",
        "while",
        "function",
        "def",
        "class",
        "return",
        "import",
        "from",
        "with",
        "as",
        "try",
        "except",
        "finally",
        "raise",
        "break",
        "continue",
        "pass",
        "elif",
        "else",
        "in",
        "is",
        "not",
        "and",
        "or",
        "del",
        "global",
        "nonlocal",
        "lambda",
        "yield",
        "assert",
        "async",
        "await",
        "print",
        "set",
        "get",
        "add",
        "remove",
        "update",
        "create",
        "delete",
        "start",
        "stop",
        "restart",
        "status",
        "version",
        "config",
        "install",
        "uninstall",
        "enable",
        "disable",
        "login",
        "logout",
        "push",
        "pull",
        "clone",
        "commit",
        "branch",
        "merge",
        "checkout",
        "reset",
        "revert",
        "diff",
        "log",
        "remote",
        "fetch",
        "rebase",
        "stash",
        "submodule",
        "init",
        "config",
        "add",
        "mv",
        "rm",
        "status",
        "diff",
        "log",
        "tag",
        "gc",
        "fsck",
        "daemon",
        "upload-pack",
        "receive-pack",
        "archive",
        "blame",
        "bisect",
        "bundle",
        "citool",
        "clean",
        "describe",
        "format-patch",
        "fsck",
        "gc",
        "instaweb",
        "mergetool",
        "notes",
        "prune",
        "reflog",
        "relink",
        "request-pull",
        "rev-parse",
        "shortlog",
        "show-branch",
        "verify-commit",
        "web--browse",
        "worktree",
        "send-email",
        "svn",
        "p4",
        "cvs",
        "hg",
        "bzr",
    }
    shell_operators = {"|", ">", "<", ">>", "2>", "&", "&&", "||", ";", "`", "$(", "${"}
    flags_regex = r"^-{1,2}[a-zA-Z0-9_\-]+"  # Matches -f, --flag, -flag, etc.

    question_starters = {
        "comment",
        "pourquoi",
        "quand",
        "où",
        "qui",
        "que",
        "quel",
        "quelle",
        "quels",
        "quelles",
        "what",
        "how",
        "why",
        "when",
        "where",
        "which",
        "who",
        "whose",
        "how",
        "can",
        "could",
        "would",
        "should",
        "do",
        "does",
        "did",
        "est-ce",
        "y-a-t-il",
        "peux-tu",
        "pourrais-tu",
        "sais-tu",
    }

    imperative_verbs = {
        "donne",
        "donnes",
        "donnez",
        "montre",
        "montres",
        "montrez",
        "explique",
        "expliques",
        "expliquez",
        "aide",
        "aides",
        "aidez",
        "crée",
        "crées",
        "créez",
        "fais",
        "faites",
        "lis",
        "lisez",
        "écris",
        "écrivez",
        "cherche",
        "cherches",
        "cherchez",
        "observe",
        "observes",
        "observez",
        "regarde",
        "regardes",
        "regardez",
        "dis",
        "dites",
        "parle",
        "parles",
        "parlez",
        "écoute",
        "écoutes",
        "écoutez",
        "montre-moi",
        "explique-moi",
        "aide-moi",
        "dis-moi",
        "cherche-moi",
        "show",
        "tell",
        "explain",
        "help",
        "create",
        "make",
        "find",
        "search",
        "look",
        "see",
        "check",
        "get",
        "give",
        "list",
        "display",
        "print",
        "give",
        "do",
        "run",
        "execute",
        "please",
        "can",
        "could",
        "would",
    }

    conversational_indicators = {
        "tu",
        "je",
        "nous",
        "vous",
        "il",
        "elle",
        "ils",
        "elles",
        "me",
        "te",
        "lui",
        "leur",
        "nous",
        "vous",
        "leur",
        "mon",
        "ton",
        "son",
        "notre",
        "votre",
        "leur",
        "s'il",
        "si",
        "mais",
        "ou",
        "et",
        "donc",
        "alors",
        "parce",
        "i",
        "you",
        "we",
        "they",
        "he",
        "she",
        "it",
        "my",
        "your",
        "our",
        "their",
        "the",
        "a",
        "an",
        "this",
        "that",
        "these",
        "those",
        "s'il te plaît",
        "please",
        "merci",
        "thanks",
        "thank",
        "des",
        "du",
        "de",
        "la",
        "le",
        "les",
        "un",
        "une",
        "deux",
        "some",
        "any",
        "many",
        "few",
        "all",
        "every",
        "each",
    }

    tech_terms = {
        "git",
        "branch",
        "commit",
        "push",
        "pull",
        "merge",
        "clone",
        "python",
        "linux",
        "bash",
        "shell",
        "command",
        "script",
        "file",
        "directory",
        "process",
        "memory",
        "cpu",
        "disk",
    }

    # Debug print - always enabled for now
    # print(f"DEBUG NL: text='{text}', first_word='{repr(first_word)}', in imperative_verbs={first_word in imperative_verbs}", file=sys.stderr)

    # --- NEW: Prioritize Shell Command Detection ---
    is_command_like = False

    # If the first word is a common shell command
    if first_word in common_shell_commands:
        is_command_like = True
        # print(f"DEBUG NL: Condition 'first_word in common_shell_commands' is True for '{text}'", file=sys.stderr)
    # If any word looks like a flag
    elif any(re.fullmatch(flags_regex, word) for word in words[1:]):
        is_command_like = True
        # print(f"DEBUG NL: Condition 'any(flags_regex)' is True for '{text}'", file=sys.stderr)
    # If it contains common shell operators
    elif any(op in text for op in shell_operators):
        is_command_like = True
        # print(f"DEBUG NL: Condition 'any(shell_operators)' is True for '{text}'", file=sys.stderr)
    # If it starts with an explicit path
    elif first_word.startswith("./") or first_word.startswith("/"):
        is_command_like = True
        # print(f"DEBUG NL: Condition 'first_word.startswith(./ or /)' is True for '{text}'", file=sys.stderr)

    # print(f"DEBUG NL: Final is_command_like={is_command_like} for '{text}'", file=sys.stderr)
    if is_command_like:
        # print(f"DEBUG NL: Returning False (is_command_like=True) for '{text}'", file=sys.stderr)
        return False
    # --- END NEW ---

    # 1. Check for question words (very strong indicator)
    if first_word in question_starters or any(q in text_lower for q in ["? ", " ?"]):
        # print(f"DEBUG NL: Returning True (question_starters) for '{text}'", file=sys.stderr)
        return True

    # 2. Check for imperative verbs (French/English)
    if first_word in imperative_verbs:
        # print(f"DEBUG NL: Returning True (imperative_verbs) for '{text}'", file=sys.stderr)
        return True

    # 3. Check for conversational patterns
    if first_word in conversational_indicators:
        # print(f"DEBUG NL: Returning True (conversational_indicators) for '{text}'", file=sys.stderr)
        return True

    # 4. Check for polite forms and requests
    if any(
        phrase in text_lower
        for phrase in [
            "peux-tu",
            "pourrais-tu",
            "sais-tu",
            "dis-moi",
            "montre-moi",
            "explique-moi",
            "aide-moi",
            "cherche-moi",
            "donne-moi",
            "can you",
            "could you",
            "would you",
            "please",
            "help me",
            "show me",
            "tell me",
            "give me",
            "find me",
        ]
    ):
        # print(f"DEBUG NL: Returning True (polite forms) for '{text}'", file=sys.stderr)
        return True

    # 5. Check for sentence-like structure (contains multiple words, punctuation)
    if len(words) > 1 and any(char in text for char in [".", "!", "?", ",", ";"]):
        # print(f"DEBUG NL: Returning True (sentence structure) for '{text}'", file=sys.stderr)
        return True

    # 6. Check for development context with multiple tech terms
    tech_word_count = len(set(words).intersection(tech_terms))
    if tech_word_count >= 2 and len(words) > 3:
        # print(f"DEBUG NL: Returning True (tech terms) for '{text}'", file=sys.stderr)
        return True

    # 7. Length and structure check - long inputs with varied words are likely natural language
    if len(words) >= 4 and len(set(words)) >= 3:
        # print(f"DEBUG NL: Returning True (length/structure) for '{text}'", file=sys.stderr)
        return True

    # 8. Check for mixed case or special characters (less likely in simple commands)
    if (
        any(char in text for char in ["'", '"', "(", ")", "[", "]", "{", "}"])
        and len(words) > 1
    ):
        # print(f"DEBUG NL: Returning True (mixed case/special chars) for '{text}'", file=sys.stderr)
        return True

    # print(f"DEBUG NL: Returning False (default) for '{text}'", file=sys.stderr)
    return False


class AssistantShell(PromptToolkitShell):
    _console = None
    _error_console = None

    @property
    def console(self):
        if self._console is None:
            from rich.console import Console

            self._console = Console()
        return self._console

    @property
    def error_console(self):
        if self._error_console is None:
            from rich.console import Console

            self._error_console = Console(stderr=True, style="bold red")
        return self._error_console

    def __init__(self, no_intro=False, **kwargs):
        super().__init__(**kwargs)
        callbacks = []
        self.is_listening = False
        self.is_speaking = False
        self.is_debug = bool(
            XSH.env.get(
                "DEBUG",
                True if os.environ.get("DEBUG", "False").lower() == "true" else False,
            )
        )
        self.no_intro = no_intro
        # callbacks.append(InputOutputAsyncCallbackHandler())  # nlp removed
        self.kernel_interface = AssistantInterface(
            verbose=self.is_debug, callbacks=callbacks
        )
        if self.kernel_interface.is_asr:
            self.asr_stop_event = threading.Event()
            self.bg_listen_thread = threading.Thread(
                target=self.listen, args=(self.asr_stop_event,)
            )
        # if self.kernel_interface.is_tts:
        # self.tts_stop_event = threading.Event()
        # self.bg_speak_thread = threading.Thread(target=self.speak, kwargs={"stop_event": self.tts_stop_event})
        self.last_seen = None
        self.pt_completer = merge_completers([self.pt_completer, AssistantCompleter()])
        # self.execer = AssistantExecer()
        # self.subproc_spec_cls = AssistantSubprocSpec
        # jobs.pipeline_class = AssistantCommandPipeline  # jobs module removed
        self._register_builtins()

    def _register_builtins(self):
        """Register built-in commands as xonsh aliases for LLM visibility."""
        for name, cmd_info in BUILTIN_COMMANDS.items():
            fn = cmd_info.get("fn")
            if fn is not None:
                XSH.aliases[name] = fn

    def default(self, line, raw_line=None):
        """Handle a single line of input."""
        if raw_line is None:
            raw_line = line

        interrupted = False
        try:
            if self.is_debug:
                # Use sys.stderr.write to avoid any potential print-induced latency
                sys.stderr.write(f"[DEBUG] Input: {repr(raw_line)[:50]}\n")
                sys.stderr.flush()
            line = line if line.endswith("\n") else line + "\n"
            if not self.need_more_lines:  # this is the first line
                if not raw_line:
                    self.src_starts_with_space = False
                else:
                    self.src_starts_with_space = raw_line[0].isspace()
            try:
                with (
                    StringIO() as stdout_buf,
                    StringIO() as stderr_buf,
                    redirect_stdout(stdout_buf),
                    redirect_stderr(stderr_buf),
                ):
                    src, code = self.push(line)
                    if "SyntaxError" in stderr_buf.getvalue():
                        raise SyntaxError(stderr_buf.getvalue())
            except Exception as e:
                src, code = line, None
                raise e
        except Exception as e:
            src, code = line, None
            raise e
        if code is None:
            # Xonsh couldn't parse this - route to NLP instead of silently returning
            # This handles cases like $PATH, unknown commands, etc.
            if self.is_debug:
                print(
                    f"[DEBUG] code is None, routing '{line}' to NLP",
                    file=sys.stderr,
                )
            self._route_to_nlp(line, None)
            return

        # Check if this looks like natural language before attempting shell execution
        if _is_natural_language(raw_line):
            if self.is_debug:
                print(
                    f"[DEBUG] Detected natural language, routing '{raw_line}' to NLP",
                    file=sys.stderr,
                )
            self._route_to_nlp(raw_line, None)
            return

        # Intercept all commands and route through our execute_xonsh function
        # which handles PTY execution and automatic TUI detection
        from assistant.tools import execute_xonsh

        result = execute_xonsh({"code": src})
        # If command not found, route to NLP agent instead of showing error
        if result["is_error"] and "command not found" in result["content"].lower():
            self._route_to_nlp(line, None)
            return
        # self.log_response(result["content"])
        print(result["content"])
        if result["is_error"]:
            self._last_return_code = 1
        else:
            self._last_return_code = 0
        return

    def is_line_which_builtin(self, line) -> bool:
        llss = line.lower().strip().split()
        builtin_names = list(BUILTIN_COMMANDS.keys()) + ["which", "pwd"]
        return (
            True
            if llss[0] == "which" and len(llss) > 1 and llss[1] in builtin_names
            else False
        )

    def _route_to_nlp(self, raw_line, hist=None):
        """Route input to the NLP agent. Used when xonsh can't parse the input."""
        if self.is_debug:
            print(
                f"[DEBUG _route_to_nlp] Called with raw_line={repr(raw_line)[:50]}",
                file=sys.stderr,
            )
        if not raw_line or not raw_line.strip():
            return
        # if self.kernel_interface.is_nlp_server_up():
        # Accumulators for streaming output
        live_ctx = {"live": None, "chunks": []}
        think_ctx = {"live": None, "chunks": []}
        resp_ctx = {"live": None, "chunks": []}

        def _on_event(event):
            etype = event.get("type", "")
            if self.is_debug:
                print(
                    f"[DEBUG _on_event] type={etype}, text={repr(event.get('text', ''))[:80]}",
                    file=sys.stderr,
                )

            # Guard to avoid repeated spinner stops/starts
            if etype == "status":
                if getattr(self.kernel_interface.spinner, "text", "") != event["text"]:
                    self.kernel_interface.spinner.text = event["text"]
                if not getattr(self.kernel_interface.spinner, "_spinner_id", None):
                    self.kernel_interface.spinner.start()
            elif etype == "thinking":
                # self.kernel_interface.spinner.stop()
                if think_ctx["live"] is not None:
                    think_ctx["live"].stop()
                    think_ctx["live"] = None
                    final = "".join(think_ctx["chunks"]).strip()
                    if final:
                        self.log_thinking(final)
                    think_ctx["chunks"] = []
                self.log_thinking(event["text"])
                # self.kernel_interface.spinner.start()
            elif etype == "thinking_stream":
                if getattr(self.kernel_interface.spinner, "_spinner_id", None):
                    self.kernel_interface.spinner.stop()

                chunk = event.get("text", "")
                if chunk:
                    think_ctx["chunks"].append(chunk)
                    output_so_far = "".join(think_ctx["chunks"]).strip()
                    if think_ctx["live"] is None:
                        think_ctx["live"] = Live(
                            Panel(
                                Text(output_so_far, style="dim italic"),
                                title=Text("🧠 Thinking", style="dim italic"),
                                border_style="dim",
                                padding=(0, 1),
                            ),
                            console=self.console,
                            refresh_per_second=8,
                            transient=True,
                        )
                        think_ctx["live"].start()
                    else:
                        think_ctx["live"].update(
                            Panel(
                                Text(output_so_far, style="dim italic"),
                                title=Text("🧠 Thinking", style="dim italic"),
                                border_style="dim",
                                padding=(0, 1),
                            )
                        )
            elif etype == "response_stream":
                if getattr(self.kernel_interface.spinner, "_spinner_id", None):
                    self.kernel_interface.spinner.stop()

                # Cleanup thinking context
                if think_ctx["live"] is not None:
                    think_ctx["live"].stop()
                    think_ctx["live"] = None
                    final = "".join(think_ctx["chunks"]).strip()
                    if final:
                        self.log_thinking(final)
                    think_ctx["chunks"] = []

                # Unified block start
                if not resp_ctx.get("header_printed"):
                    self._print_separator("Assistant", "cyan")
                    resp_ctx["header_printed"] = True

                if resp_ctx["live"] is None:
                    resp_ctx["live"] = Live("", auto_refresh=True, transient=False)
                    resp_ctx["live"].start()

                chunk = event.get("text", "")
                if chunk:
                    # Append new chunk to current response session
                    resp_ctx["chunks"].append(chunk)
                    # We might want to keep the whole history of chunks for the final log,
                    # but only show the current turn in the live update?
                    # Actually, for seamlessness, showing the accumulated chunks of the current routing is fine.
                    resp_ctx["live"].update(Markdown("".join(resp_ctx["chunks"])))

            elif etype == "response_done":
                # Finalize the LIVE display for this turn, but don't print the rule yet
                # because we might have another turn (tool call).
                if resp_ctx["live"] is not None:
                    resp_ctx["live"].stop()
                    resp_ctx["live"] = None

                if getattr(self.kernel_interface.spinner, "_spinner_id", None):
                    self.kernel_interface.spinner.stop()

                # Cleanup lingering thinking context
                if think_ctx["live"] is not None:
                    think_ctx["live"].stop()
                    think_ctx["live"] = None
                    final = "".join(think_ctx["chunks"]).strip()
                    if final:
                        self.log_thinking(final)
                    think_ctx["chunks"] = []

                resp_ctx["chunks"] = []
                resp_ctx["handled"] = True
            elif etype == "tool_command":
                if resp_ctx["live"] is not None:
                    resp_ctx["live"].stop()
                    resp_ctx["live"] = None

                if getattr(self.kernel_interface.spinner, "_spinner_id", None):
                    self.kernel_interface.spinner.stop()
                if think_ctx["live"] is not None:
                    think_ctx["live"].stop()
                    think_ctx["live"] = None
                    final = "".join(think_ctx["chunks"]).strip()
                    if final:
                        self.log_thinking(final)
                    think_ctx["chunks"] = []
                self.log_tool_command(
                    event.get("tool", "unknown"), event["command"], event.get("args")
                )
            elif etype == "tool_output_stream":
                if getattr(self.kernel_interface.spinner, "_spinner_id", None):
                    self.kernel_interface.spinner.stop()
                chunk = event.get("chunk", "")
                if chunk:
                    live_ctx["chunks"].append(chunk)
                    output_so_far = "".join(live_ctx["chunks"]).strip()
                    if live_ctx["live"] is None:
                        # self.kernel_interface.spinner.stop()
                        live_ctx["live"] = Live(
                            Panel(
                                Text(output_so_far, style="dim"),
                                title=Text("📤 Output", style="bold green"),
                                border_style="green",
                                padding=(0, 1),
                            ),
                            console=self.console,
                            refresh_per_second=8,
                        )
                        live_ctx["live"].start()
                    else:
                        live_ctx["live"].update(
                            Panel(
                                Text(output_so_far, style="dim"),
                                title=Text("📤 Output", style="bold green"),
                                border_style="green",
                                padding=(0, 1),
                            )
                        )
            elif etype == "tool_output":
                # Stop live display if active
                self.kernel_interface.spinner.stop()
                if live_ctx["live"] is not None:
                    live_ctx["live"].stop()
                    live_ctx["live"] = None
                    live_ctx["chunks"] = []
                else:
                    # No streaming happened, show static panel
                    self.kernel_interface.spinner.stop()
                    self.log_tool_output(event["output"], event.get("is_error", False))
                # self.kernel_interface.spinner.start()

        self.kernel_interface.spinner.text = "Recalling memories..."
        self.kernel_interface.spinner.start()

        # Track if the response was already handled by streaming events
        resp_ctx["handled"] = False

        def _on_event_wrapper(event):
            if event.get("type") == "response_done":
                resp_ctx["handled"] = True
            _on_event(event)

        try:
            # Execution loop
            response = self.kernel_interface.assistant(
                raw_line.strip(), on_event=_on_event_wrapper
            )

            # Finalize the block with the rule if it was started
            if resp_ctx.get("header_printed"):
                self._print_rule("cyan")
            elif response and response.strip() and not resp_ctx["handled"]:
                self.log_response(Markdown(response.strip()))
        except (KeyboardInterrupt, SystemExit):
            if resp_ctx["live"]:
                resp_ctx["live"].stop()
            if think_ctx["live"]:
                think_ctx["live"].stop()
            # Abort any ongoing API request
            try:
                self.kernel_interface.agent_client.abort()
            except:
                pass
            # If interrupted during explaining an error, just stop.
            pass
        except Exception as e:
            self.log_error(e)
        finally:
            self.kernel_interface.spinner.stop()
            # Clean up any lingering live context
            if live_ctx["live"] is not None:
                live_ctx["live"].stop()
            if think_ctx["live"] is not None:
                think_ctx["live"].stop()
            if resp_ctx["live"] is not None:
                resp_ctx["live"].stop()

        # History update
        if hist is not None:
            hist.last_cmd_rtn = 0

    def _try_builtin(self, line):
        """Try to dispatch a built-in command. Returns True if handled."""
        parts = line.strip().split()
        if not parts:
            return False
        cmd_name = parts[0].lower()
        if cmd_name in BUILTIN_COMMANDS:
            cmd_info = BUILTIN_COMMANDS[cmd_name]
            fn = cmd_info.get("fn")
            if fn is not None:
                fn(parts[1:] if len(parts) > 1 else [])
                return True
        return False

    def singleline(
        self,
        auto_suggest=None,
        enable_history_search=True,
        multiline=False,
        **kwargs,
    ):
        """Reads a single line of input from the shell. The store_in_history
        kwarg flags whether the input should be stored in PTK's in-memory
        history.
        """
        events.on_pre_prompt_format.fire()
        env = XSH.env

        if env.get(
            "XONSH_PROMPT_NEXT_CMD", ""
        ):  # using if instead of walrus for compatibility
            next_command = env.get("XONSH_PROMPT_NEXT_CMD")
            env["XONSH_PROMPT_NEXT_CMD"] = ""
        else:
            next_command = ""

        mouse_support = env.get("MOUSE_SUPPORT")
        auto_suggest = auto_suggest if env.get("XONSH_PROMPT_AUTO_SUGGEST") else None
        refresh_interval = env.get("PROMPT_REFRESH_INTERVAL")
        refresh_interval = refresh_interval if refresh_interval > 0 else None
        complete_in_thread = env.get("COMPLETION_IN_THREAD")
        completions_display = env.get("COMPLETIONS_DISPLAY")
        complete_style = self.completion_displays_to_styles[completions_display]

        complete_while_typing = env.get("UPDATE_COMPLETIONS_ON_KEYPRESS")
        if complete_while_typing:
            # PTK requires history search to be none when completing while typing
            enable_history_search = False
        events.on_timingprobe.fire(name="on_pre_prompt_style")
        if HAS_PYGMENTS:
            self.styler.style_name = env.get("XONSH_COLOR_STYLE")
        events.on_timingprobe.fire(name="on_post_prompt_style")
        completer = None if completions_display == "none" else self.pt_completer

        events.on_timingprobe.fire(name="on_pre_prompt_tokenize")

        # clear prompt level cache
        env["PROMPT_FIELDS"].reset()

        get_bottom_toolbar_tokens = self.bottom_toolbar_tokens
        if env.get("UPDATE_PROMPT_ON_KEYPRESS"):
            get_prompt_tokens = self.prompt_tokens
            get_rprompt_tokens = self.rprompt_tokens
        else:
            get_prompt_tokens = self.prompt_tokens()
            get_rprompt_tokens = self.rprompt_tokens()
            if get_bottom_toolbar_tokens:
                get_bottom_toolbar_tokens = get_bottom_toolbar_tokens()
        events.on_timingprobe.fire(name="on_post_prompt_tokenize")

        if env.get("VI_MODE"):
            editing_mode = EditingMode.VI
        else:
            editing_mode = EditingMode.EMACS

        if env.get("XONSH_HISTORY_MATCH_ANYWHERE"):
            from types import MethodType

            def _cust_history_matches(buffer):
                return buffer._history_matches_orig(buffer)  # dummy

            self.prompter.default_buffer._history_matches = MethodType(
                _cust_history_matches, self.prompter.default_buffer
            )
        elif (
            self.prompter.default_buffer._history_matches
            is not self._history_matches_orig
        ):
            self.prompter.default_buffer._history_matches = self._history_matches_orig

        menu_rows = env.get("COMPLETIONS_MENU_ROWS", None)
        if menu_rows:
            # https://github.com/xonsh/xonsh/pull/4477#pullrequestreview-767982976
            menu_rows += 1

        prompt_args = {
            "default": next_command,
            "mouse_support": mouse_support,
            "auto_suggest": auto_suggest,
            "message": get_prompt_tokens,
            "rprompt": get_rprompt_tokens,
            "bottom_toolbar": get_bottom_toolbar_tokens,
            "completer": completer,
            "multiline": False,  # multiline,
            "editing_mode": editing_mode,
            "prompt_continuation": self.continuation_tokens,
            "enable_history_search": enable_history_search,
            "reserve_space_for_menu": menu_rows,
            # "key_bindings": self._key_bindings_merge,
            "complete_style": complete_style,
            "complete_while_typing": complete_while_typing,
            "include_default_pygments_style": False,
            "refresh_interval": refresh_interval,
            "complete_in_thread": complete_in_thread,
            "input_processors": None,
        }
        if env["ENABLE_ASYNC_PROMPT"]:
            # once the prompt is done, update it in background as each future is completed
            # prompt_args["pre_run"] = self.prompt_formatter.start_update
            pass
        else:
            for attr, val in self.get_lazy_ptk_kwargs():
                if attr != "key_bindings":
                    prompt_args[attr] = val

        # Use default PTK keybindings

        # If multiline is enabled, PTK3 handles Enter to submit
        # and Shift+Enter for newline (Esc+Enter also submits)
        # This is handled automatically when multiline=True

        cursor_shape = env.get("XONSH_PROMPT_CURSOR_SHAPE")
        if cursor_shape:
            prompt_args["cursor"] = cursor_shape

        events.on_pre_prompt.fire()
        line = self.prompter.prompt(**prompt_args)
        events.on_post_prompt.fire()
        return line

    def cmdloop(self, intro=None):
        """Enters a loop that reads and execute input from user."""
        if intro:
            self.say(intro)

        # Set environment to handle Ctrl+C and Ctrl+D correctly
        env = XSH.env
        # env["IGNOREEOF"] = False  # Allow Ctrl+D to exit immediately
        env["XONSH_AUTOPAIR"] = False  # Disable auto-pairing of quotes/brackets

        _paragraph = ""

        while not XSH.exit:
            self.kernel_interface.spinner.stop()
            raw_line = None
            try:
                # Use multiline=False for now (Enter sends immediately)
                # Multiline with Shift+Enter doesn't work reliably in all terminals
                line = self.singleline(
                    auto_suggest=AutoSuggestFromHistory(), multiline=False
                )
            except EOFError:
                # Ctrl+D was pressed - exit the shell
                XSH.exit = True
                _paragraph = ""
                break
            except KeyboardInterrupt:
                # Ctrl+C was pressed - cancel current line, don't exit
                _paragraph = ""
                continue

            if self.is_debug:
                self.error_console.print(f"[debug] Received line: {repr(line)}")

            if line is None or line == "\x04":
                if self.is_debug:
                    self.error_console.print("[debug] Exiting on EOF condition")
                break

            if line.strip() == "":
                if _paragraph:
                    _paragraph += "\n"
                continue  # Empty enter, just show a new prompt

            if any(
                [
                    line.strip().endswith("\\\\"),
                    line.strip().endswith("\\n"),
                ]
            ):
                _paragraph += line + "\n"
                continue

            if _paragraph:
                line = _paragraph + line
                _paragraph = ""

            try:
                if line.lower() in exit_please:
                    XSH.exit = True
                elif line.lower() in clear_please:
                    clear()
                    self.kernel_interface.agent_client.clear_context()
                elif self.is_line_which_builtin(line):
                    self.log_response("Using builtin function.")
                elif self._try_builtin(line):
                    pass  # Builtin command was executed
                else:
                    # Looks like a shell/code command — go through xonsh
                    raw_line = line
                    line = self.precmd(line)
                    try:
                        self.default(line, raw_line)
                    except (Exception, SyntaxError, NameError) as e:
                        # Natural language — route directly to NLP, skip xonsh parser
                        if self.is_debug:
                            print(
                                f"[DEBUG] Exception in default: {type(e).__name__}: {e}",
                                file=sys.stderr,
                            )
                        self._route_to_nlp(line)
            except SystemExit:
                # Exit command was called
                XSH.exit = True
                break
            except KeyboardInterrupt:
                continue
            except EOFError:
                if XSH.env.get("IGNOREEOF"):
                    print('Use "exit" to leave the shell.', file=sys.stderr)
                else:
                    break
            except (xt.XonshError, xt.XonshCalledProcessError) as xe:
                if XSH.env.get(
                    "DEBUG",
                    (
                        True
                        if os.environ.get("DEBUG", "False").lower() == "true"
                        else False
                    ),
                ):
                    raise xe
                else:
                    self.handle_xonsh_error(xe, raw_line)
            except NameError as ne:
                # Route to NLP — likely natural language input
                if raw_line:  # and self.kernel_interface.is_nlp_server_up():
                    self._route_to_nlp(raw_line)
                elif XSH.env.get(
                    "DEBUG",
                    (
                        True
                        if os.environ.get("DEBUG", "False").lower() == "true"
                        else False
                    ),
                ):
                    raise ne
                else:
                    self.handle_name_error(ne, raw_line)
            except SyntaxError as se:
                # Route to NLP — likely natural language input
                if raw_line:  # and self.kernel_interface.is_nlp_server_up():
                    self._route_to_nlp(raw_line)
                elif XSH.env.get(
                    "DEBUG",
                    (
                        True
                        if os.environ.get("DEBUG", "False").lower() == "true"
                        else False
                    ),
                ):
                    raise se
                else:
                    self.handle_syntax_error(se, raw_line)
            except Exception as e:
                if XSH.env.get(
                    "DEBUG",
                    (
                        True
                        if os.environ.get("DEBUG", "False").lower() == "true"
                        else False
                    ),
                ):
                    raise e
                else:
                    _e = f"{type(e).__name__}: {str(e)}"
                    self.handle_other_exceptions(_e, raw_line)

    def set_last_seen(self):
        last_seen_file = os.path.join(ASSISTANT_PATH, "history", ".last_seen")
        try:
            os.mkdir(os.path.join(ASSISTANT_PATH, "history"))
        except FileExistsError:
            pass
        with open(last_seen_file, "w") as f:
            f.write(subprocess.check_output(["date"]).decode("utf-8").strip())

    def _get_term_width(self):
        """Get terminal width, with a sensible fallback."""
        try:
            return os.get_terminal_size().columns
        except OSError:
            return 80

    def _is_terminal_noise(self, text: str) -> bool:
        """Check if output is just terminal control codes (noise), not real output."""
        if not text:
            return True
        import re

        cleaned = re.sub(r"\x1b\]0;[^\x07]*\x07", "", text)  # Window title
        cleaned = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", cleaned)  # ANSI codes
        cleaned = re.sub(r"\x1b\?.*h|\x1b\[.*l", "", cleaned)  # Terminal modes
        cleaned = cleaned.strip()
        if re.search(
            r"(commande .* introuvable|command not found|not found$)",
            cleaned,
            re.IGNORECASE,
        ):
            return True
        return len(cleaned) == 0

    def _print_separator(self, label, color):
        """Print a labeled separator line: 'Label ────────────────'"""
        width = self._get_term_width()
        max_label = width - 12  # Keep at least some rule chars
        if len(label) > max_label:
            label = label[: max_label - 1] + "…"
        rule_len = max(width - len(label) - 2, 4)
        line = f"{label} {'─' * rule_len}"
        from rich.text import Text

        self.console.print(Text(line, style=f"bold {color}"))

    def _print_rule(self, color):
        """Print a closing separator line."""
        width = self._get_term_width()
        from rich.text import Text

        self.console.print(Text("─" * width, style=f"dim {color}"))

    def log_query(self, query):
        self._print_separator("Query", "blue")
        from rich.text import Text

        self.console.print(Text(query, style="italic blue"))
        self._print_rule("blue")

    def log_response(self, response):
        self._print_separator("Assistant", "cyan")

        if isinstance(response, str):
            response = Markdown(response)
        self.console.print(response)
        self._print_rule("cyan")

    def log_thinking(self, text):
        """Display agent's inner thoughts in a dim Panel."""
        from rich.panel import Panel
        from rich.text import Text

        panel = Panel(
            Text(text, style="dim italic"),
            title=Text("💭 Thinking", style="dim bold"),
            border_style="dim",
            padding=(0, 1),
        )
        self.console.print(panel)

    def log_tool_command(self, tool_name, command, args=None):
        """Display the command/code being executed in a syntax-highlighted Panel."""
        from rich.panel import Panel
        from rich.text import Text
        from rich.syntax import Syntax

        cmd_display = command.strip()
        title_text = "⚙ Command"
        style = "yellow"

        if tool_name == "xonsh":
            title_text = "⚙ Shell"
            style = "yellow"
        elif tool_name == "web_search":
            title_text = "🔍 Web Search"
            style = "blue"
        elif tool_name in ("memory_search", "memory_add"):
            title_text = "🧠 Memory"
            style = "magenta"
        elif tool_name.startswith("transfer_to_"):
            target = tool_name.replace("transfer_to_", "")
            title_text = f"🔀 Handoff → {target}"
            style = "cyan"

        try:
            if tool_name == "xonsh":
                content = Syntax(
                    cmd_display,
                    "python",
                    theme="monokai",
                    line_numbers=False,
                    word_wrap=True,
                )
            else:
                content = Text(cmd_display, style="bold")
        except Exception:
            content = Text(cmd_display, style="bold")

        panel = Panel(
            content,
            title=Text(title_text, style=f"bold {style}"),
            border_style=style,
            padding=(0, 1),
        )
        self.console.print(panel)

    def log_tool_output(self, output, is_error=False):
        """Display tool execution output in a Rich Panel."""
        from rich.panel import Panel
        from rich.text import Text

        border = "red" if is_error else "green"
        title_style = "bold red" if is_error else "bold green"
        title_text = "❌ Error" if is_error else "📤 Output"
        content = (
            Text(output.strip(), style="dim")
            if output and output.strip()
            else Text("(no output)", style="dim italic")
        )
        panel = Panel(
            content,
            title=Text(title_text, style=title_style),
            border_style=border,
            padding=(0, 1),
        )
        self.console.print(panel)

    def say(self, response: str | list[str]):
        if isinstance(response, str):
            response = response.split("\n")
        is_tts = self.kernel_interface.is_tts

        if not is_tts:
            self.log_response("\n".join(response))
        else:
            try:
                self.kernel_interface.spinner.start()
                self.is_speaking = True
                for sentence in response:
                    for (
                        _sentence
                    ) in self.kernel_interface.say_interface.engine.split_sentences(
                        sentence
                    ):
                        try:
                            asyncio.run(
                                self.kernel_interface.say_interface.engine.tts(
                                    _sentence,
                                    language=(
                                        "EN-NEWEST"
                                        if I18N.lower() == "en"
                                        else I18N.upper()
                                    ),
                                    speaker=(
                                        "en-newest"
                                        if I18N.lower() == "en"
                                        else I18N.lower()
                                    ),
                                    style_wav=f"{self.kernel_interface.say_interface.engine.config['tts']['speaker_wav']}",
                                    save_output=False,
                                )
                            )
                        except (ConnectionRefusedError, OSError):
                            pass
                        except Exception as tts_e:
                            raise tts_e
                        self.kernel_interface.spinner.text = (
                            "Speaking... (Press [Ctrl] + [C] to stop)"
                        )

                    try:
                        self.kernel_interface.say_interface.engine.playback_engine.wait_done()
                    except KeyboardInterrupt:
                        self.kernel_interface.spinner.stop()
                        self.kernel_interface.say_interface.engine.playback_engine.stop()
                        self.is_speaking = False
                        break
                self.kernel_interface.spinner.stop()
                self.is_speaking = False
                self.log_response("\n".join(response))
            except KeyboardInterrupt:
                self.kernel_interface.spinner.stop()
                if hasattr(
                    self.kernel_interface.say_interface.engine, "playback_engine"
                ):
                    self.kernel_interface.say_interface.engine.playback_engine.stop()
                self.is_speaking = False

    def log_error(self, error):
        self.kernel_interface.spinner.stop()
        self._print_separator("Error", "red")

        if isinstance(error, str):
            error = Markdown(error)
        self.error_console.print(error)
        self._print_rule("red")

    def handle_xonsh_error(self, error, raw_line):
        self.kernel_interface.spinner.stop()
        self.log_error(f"# Xonsh\nYou said '{raw_line}' but {error}")

    def handle_name_error(self, error, raw_line):
        self.kernel_interface.spinner.stop()
        self.log_error(f"# NameError\nYou said '{raw_line}' but {error}")

    def handle_syntax_error(self, error, raw_line):
        self.kernel_interface.spinner.stop()
        self.log_error(f"# SyntaxError\nYou said '{raw_line}' but {error}")

    def handle_other_exceptions(self, error, raw_line):
        self.kernel_interface.spinner.stop()
        self.log_error(
            f"# Exception\nYou said '{raw_line}' but assistant raised the following error:\n```{{error}}```\n\nPlease excuse this inconvenience. You can try to running Assistant using DEBUG=True for more information about this error."
        )

    def listen(self, stop_event):
        while not stop_event.is_set():
            if self.kernel_interface.listen_interface.is_asr_server_up():
                self.kernel_interface.spinner.info("Listening...")
                query = self.kernel_interface.listen_interface.listen()
                self.kernel_interface.spinner.info("Stopped listening.")
                if stop_event.is_set():
                    break
                if query:
                    self.log_query(query)
                    answer = self.kernel_interface.assistant(query)
                    if answer:
                        self.say(answer)
                    else:
                        self.log_error("Assistant failed to reply.")
                else:
                    self.log_error("Nothing heard.")
            else:
                self.log_error("ASR Server is not up.")
            if stop_event.is_set():
                break

    def start_listening(self):
        if not self.kernel_interface.is_asr:
            self.log_error("# Connection Error\nCould not reach the ASR Server.")
            return False
        should_exit = False
        try:
            while not should_exit:
                self.is_listening = True
                self.kernel_interface.spinner.info("Listening...")
                query = self.kernel_interface.listen_interface.listen()
                self.is_listening = False
                self.kernel_interface.spinner.info("Stopped listening.")
                if query and len(query.split()) > 1:
                    self.log_query(query)
                    time.sleep(0.1)
                    answer = self.kernel_interface.assistant(query)
                    if answer:
                        self.say(answer)
                    else:
                        self.log_error("Assistant failed to reply.")
                else:
                    self.log_error("Nothing heard.")
        except (KeyboardInterrupt, EOFError) as end:
            should_exit = True
            self.log_error("Stopped listening.")
            raise end
        except Exception as e:
            should_exit = True
            self.log_error("Assistant failed to reply.")
            if XSH.env.get("DEBUG", False):
                raise e
        self.is_listening = False
        return self.is_listening

    def stop_listening(self):
        self.asr_stop_event.set()
        try:
            self.bg_listen_thread.join(1)
            self.asr_stop_event = threading.Event()
            self.bg_listen_thread = threading.Thread(
                target=self.listen, args=(self.asr_stop_event,)
            )
        except Exception:
            pass
        self.is_listening = False
        self.kernel_interface.spinner.info("Stopped listening.")
        return self.is_listening

    def set_last_seen(self):
        last_seen_file = os.path.join(ASSISTANT_PATH, "history", ".last_seen")
        try:
            os.makedirs(os.path.join(ASSISTANT_PATH, "history"), exist_ok=True)
            with open(last_seen_file, "w") as f:
                f.write(str(time.time()))
        except Exception:
            pass

    def _fix_cwd(self):
        self.precwd = os.getcwd()
