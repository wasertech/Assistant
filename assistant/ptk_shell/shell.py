# import warnings
# warnings.filterwarnings("ignore", category="DeprecationWarning", module="prompt_toolkit.eventloop.utils", lineno=118)

# from symtable import Symbol
import traceback
import time
import subprocess
import threading
import asyncio
import os
import sys
import queue
import select
from types import MethodType

# Pipe FDs for SIGINT signal delivery workaround.
# Set by main.py to allow Ctrl+C to interrupt time.sleep() in Python 3.14.
_sigint_pipe_r = -1
_sigint_pipe_w = -1

from prompt_toolkit.application.current import get_app
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory, Suggestion
from prompt_toolkit.clipboard import InMemoryClipboard
from prompt_toolkit.document import Document
from prompt_toolkit.enums import EditingMode
from prompt_toolkit.history import ThreadedHistory
from prompt_toolkit.key_binding.bindings.emacs import (
    load_emacs_shift_selection_bindings,
)
from prompt_toolkit.key_binding.key_bindings import merge_key_bindings
from prompt_toolkit.shortcuts.prompt import PromptSession
from prompt_toolkit.keys import Keys

from xonsh.built_ins import XSH
from xonsh.events import events
from xonsh.lib.lazyimps import pyghooks, pygments, winutils
from xonsh.platform import HAS_PYGMENTS, ON_POSIX, ON_WINDOWS
from xonsh.shell import transform_command
from xonsh.shells.ptk_shell import disable_copy_on_deletion
from xonsh.shells.ptk_shell.completer import PromptToolkitCompleter
from xonsh.shells.ptk_shell.formatter import PTKPromptFormatter
from xonsh.shells.ptk_shell.history import PromptToolkitHistory, _cust_history_matches
from xonsh.tools import print_exception

from rich.console import Console, Group
from rich.live import Live
from rich.markdown import Markdown
from rich.panel import Panel
from rich.spinner import Spinner as RichSpinner
from rich.text import Text

from prompt_toolkit.completion import merge_completers


# from prompt_toolkit.key_binding import KeyBindings
# from prompt_toolkit.keys import Keys

# from prompt_toolkit.filters import Condition
import re
from xonsh.events import events
from xonsh.platform import HAS_PYGMENTS
from types import MethodType
from xonsh.shell import transform_command
from xonsh.shells.base_shell import Tee
from xonsh.codecache import run_compiled_code
from xonsh.tools import (
    XonshError,
    print_exception,
)

# from xonsh.jobs import jobs  # removed in newer xonsh
from xonsh.shells.ptk_shell import PromptToolkitShell, EditingMode
from xonsh.shells.ptk_shell.completer import PromptToolkitCompleter
from xonsh.shells.ptk_shell.formatter import PTKPromptFormatter
from xonsh.shells.ptk_shell.history import PromptToolkitHistory, _cust_history_matches

# from xonsh.base_shell import Tee  # removed in newer xonsh
from xonsh.built_ins import XSH

try:
    from prompt_toolkit.clipboard import DummyClipboard
    from prompt_toolkit.clipboard.pyperclip import PyperclipClipboard

    HAVE_SYS_CLIPBOARD = True
except ImportError:
    HAVE_SYS_CLIPBOARD = False


from assistant import ASSISTANT_PATH, I18N
from assistant.nlp.interface import AssistantInterface

from assistant.ptk_shell.completer import AssistantCompleter
from assistant.ptk_shell.bindings import load_assistant_bindings, load_assistant_emacs_bindings

# from assistant.nlp.chains.callback_handlers import InputOutputAsyncCallbackHandler  # nlp removed
# from assistant.execer import AssistantExecer
from assistant import codecache

# from assistant.procs.specs import AssistantSubprocSpec
# from assistant.procs.pipelines import AssistantCommandPipeline
from assistant.nlp.exit import exit_please
from assistant.nlp.clear import clear_please
from assistant.builtin_cmds import BUILTIN_COMMANDS


def _strip_markdown(text: str) -> str:
    """Strip markdown formatting from text for TTS playback."""
    # Remove code blocks (``` ... ```)
    text = re.sub(r'```[\s\S]*?```', '', text)
    # Remove inline code (` ... `)
    text = re.sub(r'`([^`]+)`', r'\1', text)
    # Remove image links ![alt](url) → just alt text
    text = re.sub(r'!\[([^\]]*)\]\([^)]+\)', r'\1', text)
    # Remove links [text](url) → just text
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)
    # Remove HTML tags
    text = re.sub(r'<[^>]+>', '', text)
    # Remove header markers
    text = re.sub(r'^#{1,6}\s+', '', text, flags=re.MULTILINE)
    # Remove bold/italic markers
    text = re.sub(r'\*\*\*(.+?)\*\*\*', r'\1', text)
    text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)
    text = re.sub(r'\*(.+?)\*', r'\1', text)
    text = re.sub(r'___(.+?)___', r'\1', text)
    text = re.sub(r'__(.+?)__', r'\1', text)
    text = re.sub(r'_(.+?)_', r'\1', text)
    # Remove strikethrough
    text = re.sub(r'~~(.+?)~~', r'\1', text)
    # Remove blockquote markers
    text = re.sub(r'^>\s+', '', text, flags=re.MULTILINE)
    # Remove list markers
    text = re.sub(r'^[-*+]\s+', '', text, flags=re.MULTILINE)
    # Remove horizontal rules
    text = re.sub(r'^[-*_]{3,}\s*$', '', text, flags=re.MULTILINE)
    # Remove line breaks (replace multiple newlines with single space)
    text = re.sub(r'\n{2,}', ' ', text)
    # Clean up whitespace
    text = re.sub(r'\s+', ' ', text).strip()
    return text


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

    def __init__(self, **kwargs):
        if not XSH.env.get("XONSH_DEBUG", False):
            __import__("warnings").filterwarnings(
                "ignore",
                "There is no current event loop",
                DeprecationWarning,
                module="prompt_toolkit.application.application",
            )

        ptk_args = kwargs.pop("ptk_args", {})
        super().__init__(**kwargs)
        if ON_WINDOWS:
            winutils.enable_virtual_terminal_processing()
        self._first_prompt = True
        self.history = ThreadedHistory(PromptToolkitHistory())
        self.push = self._push

        ptk_args.setdefault("history", self.history)
        if not XSH.env.get("XONSH_COPY_ON_DELETE", False):
            disable_copy_on_deletion()
        if HAVE_SYS_CLIPBOARD and (XSH.env.get("XONSH_USE_SYSTEM_CLIPBOARD", True)):
            default_clipboard = PyperclipClipboard()
        else:
            default_clipboard = InMemoryClipboard()
        ptk_args.setdefault("clipboard", default_clipboard)
        self.prompter: PromptSession = PromptSession(**ptk_args)

        self.prompt_formatter = PTKPromptFormatter(self)
        self.pt_completer = merge_completers(
            [
                AssistantCompleter(),
                PromptToolkitCompleter(self.completer, self.ctx, self),
            ]
        )

        # Use the xonsh bindings from parent init (which includes multiline_carriage_return)
        # instead of the default PTK bindings.
        xonsh_bindings = self.key_bindings
        self.key_bindings = load_assistant_bindings(xonsh_bindings)
        self._overrides_deprecation_warning_shown = False

        # Store original `_history_matches` in case we need to restore it
        self._history_matches_orig = self.prompter.default_buffer._history_matches
        # This assumes that PromptToolkitShell is a singleton
        events.on_ptk_create.fire(
            prompter=self.prompter,
            history=self.history,
            completer=self.pt_completer,
            bindings=self.key_bindings,
        )
        # Goes at the end, since _MergedKeyBindings objects do not have
        # an add() function, which is necessary for on_ptk_create events
        self._key_bindings_merge = merge_key_bindings(
            [self.key_bindings, load_assistant_emacs_bindings()]
        )

        self._register_builtins()
        self._ensure_kernel_interface_listening_setup()

        callbacks = []
        self.is_listening = False
        self.is_speaking = False
        self._tts_stop_event = threading.Event()
        self._tts_thread = None
        self._tts_queue = queue.Queue()
        self._tts_worker_started = False
        
        # Lazy init: defer AssistantInterface creation to avoid ~4s warmup on startup
        object.__setattr__(self, '_kernel_interface', None)
        
        self.is_debug = bool(
            XSH.env.get(
                "DEBUG",
                True if os.environ.get("DEBUG", "False").lower() == "true" else False,
            )
        )

    @property
    def kernel_interface(self):
        """Lazy-loaded property for AssistantInterface to avoid warmup on startup."""
        if not hasattr(self, '_kernel_interface') or self._kernel_interface is None:
            from assistant.nlp.interface import AssistantInterface
            
            callbacks = []
            self._kernel_interface = AssistantInterface(
                verbose=self.is_debug, callbacks=callbacks
            )
            self._kernel_interface._shell = self  # Allow operators to access shell ctx
        
        return self._kernel_interface

    @property
    def is_asr(self):
        """Lazy check if ASR is available."""
        ki = self.kernel_interface
        return hasattr(ki) and ki is not None and ki.is_asr


    def _ensure_kernel_interface_listening_setup(self):
        """Setup kernel interface related handlers when first accessed."""
        from xonsh.events import events
        
        # Handler for command suggestions in prompt (only add once)
        if not hasattr(self, '_suggestion_handler_added'):
            @events.on_prompt_rendered
            def handler_before_render(app, **kwargs):
                if not app.current_buffer.text and (
                    suggestion := XSH.env.get("XONSH_PROMPT_NEXT_CMD_SUGGESTION")
                ):
                    app.current_buffer.suggestion = Suggestion(suggestion)
                    XSH.env["XONSH_PROMPT_NEXT_CMD_SUGGESTION"] = ""

            self.prompter.app.before_render.add_handler(handler_before_render)
            object.__setattr__(self, '_suggestion_handler_added', True)
        
        # Register command not found handler for LLM routing
        @events.on_command_not_found
        def _on_command_not_found(cmd, **kwargs):
            """Called when xonsh can't find a command. Routes to LLM if available."""
            if not cmd or not cmd[0]:
                return None  # Let error be raised

            # Only try LLM if kernel interface is available
            if not hasattr(self, "kernel_interface") or self.kernel_interface is None:
                return None

            try:
                self._route_to_nlp(" ".join(cmd), XSH.history)
                return [sys.executable, "-c", ""]
            except Exception as e:
                self.log_error(e)

            return None  # Let original error be raised

    def _register_builtins(self):
        """Register built-in commands as xonsh aliases for LLM visibility."""
        for name, cmd_info in BUILTIN_COMMANDS.items():
            fn = cmd_info.get("fn")
            if fn is not None:
                XSH.aliases[name] = fn

    def default(self, line, raw_line=None):
        """Implements code execution."""
        line = line if line.endswith("\n") else line + "\n"
        if not self.need_more_lines:  # this is the first line
            if not raw_line:
                self.src_starts_with_space = False
            else:
                self.src_starts_with_space = raw_line[0].isspace()

        src, code = self.push(line)
        if code is None:
            return

        events.on_precommand.fire(cmd=src)

        env = XSH.env
        hist = XSH.history  # pylint: disable=no-member
        ts1 = None
        enc = env.get("XONSH_ENCODING")
        err = env.get("XONSH_ENCODING_ERRORS")
        co = env.get("XONSH_CAPTURE_ALWAYS")
        env["XONSH_CAPTURE_ALWAYS"] = True if not co else co
        tee = Tee(encoding=enc, errors=err)
        ts0 = time.time()
        exc_info = (None, None, None)
        error_msg = None
        try:
            exc_info = run_compiled_code(code, self.ctx, None, "single")
            if exc_info != (None, None, None):
                raise exc_info[1]
            ts1 = time.time()
            if hist is not None and hist.last_cmd_rtn is None:
                hist.last_cmd_rtn = 0  # returncode for success
        except XonshError as e:
            error_msg = e.args[0] if e.args else str(e)
            print(error_msg, file=sys.stderr)
            if hist is not None and hist.last_cmd_rtn is None:
                hist.last_cmd_rtn = 1  # return code for failure
        except (SystemExit, KeyboardInterrupt) as err:
            raise err
        except BaseException:
            error_msg = "".join(traceback.format_exception(*exc_info)).strip()
            print(error_msg, file=sys.stderr)
            if hist is not None and hist.last_cmd_rtn is None:
                hist.last_cmd_rtn = 1  # return code for failure
        finally:
            ts1 = ts1 or time.time()
            tee_out = tee.getvalue()
            info = self._append_history(
                inp=src,
                ts=[ts0, ts1],
                spc=self.src_starts_with_space,
                tee_out=tee_out,
                cwd=self.precwd,
            )
            cmd_rtn = info.get("rtn") if info else None
            if not isinstance(exc_info[1], SystemExit):
                events.on_postcommand.fire(
                    cmd=info["inp"],
                    rtn=info["rtn"],
                    out=info.get("out", None),
                    ts=info["ts"],
                )
            if (
                tee_out
                and env.get("XONSH_APPEND_NEWLINE")
                and not tee_out.endswith(os.linesep)
            ):
                print(os.linesep, end="")
            tee.close()
            self._fix_cwd()

        env["XONSH_CAPTURE_ALWAYS"] = co

        cmd_failed = False
        if cmd_rtn is not None and cmd_rtn != 0:
            cmd_failed = True

        if self.is_debug:
            print(
                f"[DEBUG default] cmd_failed={cmd_failed}, error_msg={repr(error_msg)[:80]}, cmd_rtn={cmd_rtn}",
                file=sys.stderr,
            )

        if (
            (cmd_failed or error_msg)
            and hasattr(self, "kernel_interface")
            and self.kernel_interface is not None
        ):
            original_cmd = (raw_line or line).strip().rstrip("\n")
            nlp_error = (
                error_msg
                if error_msg
                else f"Command returned non-zero exit code {cmd_rtn}"
            )
            try:
                self._route_to_nlp(original_cmd, hist, error=nlp_error)
                return True
            except Exception as e:
                if self.is_debug:
                    print(f"[DEBUG default] _route_to_nlp failed: {e}", file=sys.stderr)
                pass

        if XSH.exit is not None:  # pylint: disable=no-member
            return True

    def is_line_which_builtin(self, line) -> bool:
        llss = line.lower().strip().split()
        builtin_names = list(BUILTIN_COMMANDS.keys()) + ["which", "pwd"]
        return (
            True
            if llss[0] == "which" and len(llss) > 1 and llss[1] in builtin_names
            else False
        )

    def _handle_nlp_event(self, event, think_ctx, resp_ctx, live_ctx,
                          spinner_ctx,
                          is_intro=False):
        """Handle a single NLP event from the Orchestrator.

        Unified event handler reused by _route_to_nlp and other flows.
        """
        etype = event.get("type", "")

        def _stop_spinner():
            """Stop spinner live context."""
            if spinner_ctx.get("live") is not None:
                spinner_ctx["live"].stop()
                spinner_ctx["live"] = None

        def _stop_thinking():
            """Stop thinking live context."""
            if think_ctx.get("live") is not None:
                think_ctx["live"].stop()
                think_ctx["live"] = None

        def _stop_response():
            """Stop response live context."""
            if resp_ctx.get("live") is not None:
                resp_ctx["live"].stop()
                resp_ctx["live"] = None

        def _stop_tool_output():
            """Stop tool output live context."""
            if live_ctx.get("live") is not None:
                live_ctx["live"].stop()
                live_ctx["live"] = None

        def _try_streaming_tts():
            """Speak each complete sentence as it arrives during streaming.
            
            Enqueues sentences to a worker thread for sequential playback.
            Tracks spoken_text to avoid duplicate playback.
            """
            if not self.kernel_interface.is_tts:
                return
            # Check if TTS was aborted — don't enqueue more sentences
            if self._tts_stop_event.is_set():
                return
            if not self._tts_worker_started:
                self._tts_worker_started = True
                self._tts_thread = threading.Thread(
                    target=self._tts_worker, daemon=True
                )
                self._tts_thread.start()
            accumulated = resp_ctx["full_response"]
            spoken_text = resp_ctx.get("spoken_text", "")
            unsaid = accumulated[len(spoken_text):] if spoken_text else accumulated
            if not unsaid:
                return
            # Find complete sentences in the unsaid portion
            sentence_end = -1
            for i, ch in enumerate(unsaid):
                if ch in '.!?':
                    sentence_end = i
                elif ch == '\n':
                    sentence_end = i
            if sentence_end >= 0:
                sentence = unsaid[:sentence_end + 1].strip()
                if sentence and len(sentence) >= 3:
                    clean_sentence = _strip_markdown(sentence)
                    if clean_sentence and len(clean_sentence) >= 2:
                        resp_ctx["spoken_text"] = accumulated[:len(spoken_text) + sentence_end + 1]
                        self._tts_stop_event.clear()
                        try:
                            self._tts_queue.put(clean_sentence)
                        except Exception:
                            pass
            elif len(unsaid.strip()) >= 40:
                # No sentence end yet but enough text — speak what we have
                partial = unsaid.strip()
                clean_partial = _strip_markdown(partial)
                if clean_partial and len(clean_partial) >= 2:
                    resp_ctx["spoken_text"] = accumulated
                    self._tts_stop_event.clear()
                    try:
                        self._tts_queue.put(clean_partial)
                    except Exception:
                        pass

        # Handle status events with Rich Spinner + Live
        if etype == "status":
            _stop_spinner()
            _stop_thinking()
            _stop_response()
            _stop_tool_output()
            spinner = RichSpinner("dots", event["text"], speed=0.8)
            spinner_ctx["live"] = Live(
                spinner, refresh_per_second=2, transient=True, console=self.console
            )
            spinner_ctx["live"].start()
        elif etype == "thinking_stream":
            _stop_spinner()
            _stop_response()
            _stop_tool_output()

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
                        refresh_per_second=2,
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
            _stop_spinner()
            _stop_thinking()
            _stop_tool_output()

            chunk = event.get("text", "")
            if chunk:
                resp_ctx["chunks"].append(chunk)
                resp_ctx["full_response"] += chunk
                if resp_ctx["live"] is None:
                    resp_ctx["live"] = Live(
                        Markdown("".join(resp_ctx["chunks"])),
                        refresh_per_second=5,
                        transient=True,
                        console=self.console,
                    )
                    resp_ctx["live"].start()
                else:
                    resp_ctx["live"].update(Markdown("".join(resp_ctx["chunks"])))

                # Try to start/flush streaming TTS
                _try_streaming_tts()

        elif etype == "response_done":
            joined = resp_ctx.get("full_response", "")
            if not resp_ctx.get("saved_response_set"):
                resp_ctx["saved_response"] = joined
                resp_ctx["saved_response_set"] = True
                resp_ctx["chunks"] = []
            # If tool_command already logged pre-tool text, log only the post-tool final answer
            if resp_ctx.get("pre_tool_logged"):
                pre_tool_len = resp_ctx.get("pre_tool_len", 0)
                post_tool_text = joined[pre_tool_len:] if pre_tool_len > 0 else joined
                if post_tool_text and post_tool_text.strip():
                    self.log_response(Markdown(post_tool_text.strip()))
                    resp_ctx["response_logged"] = True
                    resp_ctx["final_answer_text"] = post_tool_text.strip()
            elif not resp_ctx.get("response_logged") and joined and joined.strip():
                # No tool calls happened in this session — log the full response
                self.log_response(Markdown(joined.strip()))
                resp_ctx["response_logged"] = True
                resp_ctx["final_answer_text"] = joined.strip()
            # Speak any remaining unsaid text
            spoken_text = resp_ctx.get("spoken_text", "")
            unsaid = joined[len(spoken_text):] if spoken_text else joined
            if unsaid and unsaid.strip() and not self._tts_stop_event.is_set():
                clean_unsaid = _strip_markdown(unsaid)
                if clean_unsaid and len(clean_unsaid) >= 2:
                    self._tts_stop_event.clear()
                    try:
                        self._tts_queue.put(clean_unsaid)
                    except Exception:
                        pass
            if resp_ctx.get("live") is not None:
                resp_ctx["live"].stop()
                resp_ctx["live"] = None
            resp_ctx["handled"] = True

        elif etype == "tool_command":
            _stop_spinner()
            _stop_thinking()
            _stop_tool_output()
            if resp_ctx.get("full_response"):
                if resp_ctx.get("live") is not None:
                    resp_ctx["live"].transient = False
                    resp_ctx["live"].stop()
                    resp_ctx["live"] = None
                if not resp_ctx.get("response_logged"):
                    self.log_response(Markdown(resp_ctx["full_response"].strip()))
                    resp_ctx["response_logged"] = True
                resp_ctx["pre_tool_logged"] = True
                resp_ctx["pre_tool_len"] = len(resp_ctx["full_response"])
            # Stop any ongoing TTS playback before tool execution
            _thread_was_alive = False
            if not self._tts_stop_event.is_set():
                self._tts_stop_event.set()
                # Stop playback engine immediately
                try:
                    if (
                        hasattr(self, "kernel_interface")
                        and self.kernel_interface
                        and hasattr(self.kernel_interface, "say_interface")
                        and hasattr(self.kernel_interface.say_interface, "engine")
                        and hasattr(self.kernel_interface.say_interface.engine, "playback_engine")
                    ):
                        self.kernel_interface.say_interface.engine.playback_engine.restart()
                except Exception:
                    pass
                if self._tts_thread and self._tts_thread.is_alive():
                    _thread_was_alive = True
                    try:
                        self._tts_thread.join(timeout=2)
                    except Exception:
                        pass
                self._tts_stop_event.clear()
                # Drain queue
                while not self._tts_queue.empty():
                    try:
                        self._tts_queue.get_nowait()
                        self._tts_queue.task_done()
                    except Exception:
                        break
            # Restart the TTS worker thread so it can process post-tool response text
            if _thread_was_alive or self._tts_thread is None:
                self._tts_worker_started = True
                self._tts_thread = threading.Thread(
                    target=self._tts_worker, daemon=True
                )
                self._tts_thread.start()
            resp_ctx["chunks"] = []
            self.log_tool_command(
                event.get("tool", "unknown"), event["command"], event.get("args")
            )
        elif etype == "tool_output_stream":
            _stop_spinner()
            _stop_thinking()

            chunk = event.get("chunk", "")
            if chunk:
                live_ctx["chunks"].append(chunk)
                output_so_far = "".join(live_ctx["chunks"]).strip()
                if live_ctx["live"] is None:
                    live_ctx["live"] = Live(
                        Panel(
                            Text(output_so_far, style="dim"),
                            title=Text("📤 Output", style="bold green"),
                            border_style="green",
                            padding=(0, 1),
                        ),
                        console=self.console,
                        refresh_per_second=2,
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
            _stop_spinner()
            _stop_thinking()
            _stop_tool_output()
            # Stop live display if active
            if live_ctx.get("live") is not None:
                live_ctx["live"].stop()
                live_ctx["live"] = None
            else:
                # No streaming happened, show static panel
                self.log_tool_output(event["output"], event.get("is_error", False))

    def _route_to_nlp(self, raw_line, hist=None, error=None):
        """Route input to the NLP agent. Used when xonsh can't parse the input."""
        if self.is_debug:
            print(
                f"[DEBUG _route_to_nlp] Called with raw_line={repr(raw_line)[:50]}, error={repr(error)[:50]}",
                file=sys.stderr,
            )
        if not raw_line or not raw_line.strip():
            return ""
        # Accumulators for streaming output
        live_ctx = {"live": None, "chunks": []}
        think_ctx = {"live": None, "chunks": []}
        resp_ctx = {"live": None, "chunks": [], "full_response": "", "response_logged": False}
        spinner_ctx = {"live": None}

        def _stop_all():
            """Stop all live contexts."""
            if spinner_ctx.get("live") is not None:
                spinner_ctx["live"].stop()
                spinner_ctx["live"] = None
            if think_ctx.get("live") is not None:
                think_ctx["live"].stop()
                think_ctx["live"] = None
            if resp_ctx.get("live") is not None:
                resp_ctx["live"].stop()
                resp_ctx["live"] = None
            if live_ctx.get("live") is not None:
                live_ctx["live"].stop()
                live_ctx["live"] = None

        def _start_spinner(text="Recalling memories..."):
            _stop_all()
            spinner = RichSpinner("dots", text, speed=0.8)
            spinner_ctx["live"] = Live(
                spinner, refresh_per_second=2, transient=True, console=self.console
            )
            spinner_ctx["live"].start()

        def _on_event(event):
            if self.is_debug:
                print(
                    f"[DEBUG _on_event] type={event.get('type', '')}, text={repr(event.get('text', event.get('chunk', '')))[:80]}",
                    file=sys.stderr,
                )
            self._handle_nlp_event(
                event, think_ctx, resp_ctx, live_ctx,
                spinner_ctx,
            )

        _start_spinner("Recalling memories...")

        # Track if the response was already handled by streaming events
        resp_ctx["handled"] = False
        response = ""

        def _on_event_wrapper(event):
            if event.get("type") == "response_done":
                resp_ctx["handled"] = True
            _on_event(event)

        try:
            # Build query with optional error context for better NLP interpretation
            query = raw_line.strip()
            if error:
                query = f"{'\n@ '.join(query.split('\n')).strip('\n')}\n\nXonsh: Error: {error}"

            # Execution loop
            response = self.kernel_interface.assistant(
                query, on_event=_on_event_wrapper
            )

            # Finalize the block with the rule if it was started
            if resp_ctx.get("header_printed"):
                self._print_rule("cyan")
        except (KeyboardInterrupt, SystemExit):
            self._tts_stop_event.set()
            # Stop any ongoing TTS playback immediately
            try:
                if (
                    hasattr(self, "kernel_interface")
                    and self.kernel_interface
                    and hasattr(self.kernel_interface, "say_interface")
                    and hasattr(self.kernel_interface.say_interface, "engine")
                    and hasattr(self.kernel_interface.say_interface.engine, "playback_engine")
                ):
                    self.kernel_interface.say_interface.engine.playback_engine.stop()
            except Exception:
                pass
            # Drain the TTS queue so worker thread has nothing to process
            while not self._tts_queue.empty():
                try:
                    self._tts_queue.get_nowait()
                    self._tts_queue.task_done()
                except Exception:
                    break
            try:
                if self._tts_thread and self._tts_thread.is_alive():
                    self._tts_thread.join(timeout=2)
            except Exception:
                pass
            _stop_all()
            # Abort any ongoing API request
            try:
                self.kernel_interface.agent_client.abort()
            except:
                pass
            raise
        except Exception as e:
            _stop_all()
            self.log_error(e)
            sorry = self.kernel_interface.get_random_sorry_sentence()
            if sorry:
                self.log_response(Markdown(sorry))
        finally:
            _stop_all()

        # History update
        if hist is not None:
            hist.last_cmd_rtn = 0

        return response or ""

    def _try_builtin(self, line):
        """Try to dispatch a built-in command. Returns True if handled."""
        stripped = line.strip()
        if not stripped:
            return False
        m = re.match(r'^(\S+)\s*(.*)', stripped, re.DOTALL)
        if not m:
            return False
        cmd_name = m.group(1).lower()
        if cmd_name in BUILTIN_COMMANDS:
            cmd_info = BUILTIN_COMMANDS[cmd_name]
            fn = cmd_info.get("fn")
            if fn is not None:
                rest = m.group(2).strip()
                if rest:
                    fn(rest.split())
                else:
                    fn([])
                return True
        return False

    def singleline(
        self, auto_suggest=None, enable_history_search=True, multiline=True, **kwargs
    ):
        """Reads a single line of input from the shell. The store_in_history
        kwarg flags whether the input should be stored in PTK's in-memory
        history.
        """
        events.on_pre_prompt_format.fire()
        env = XSH.env

        next_command: str | Document = ""
        if next_cmd_raw := env.get("XONSH_PROMPT_NEXT_CMD", ""):
            env["XONSH_PROMPT_NEXT_CMD"] = ""
            cursor_marker = "<cursor>"
            if cursor_marker in next_cmd_raw:
                cursor_pos = next_cmd_raw.index(cursor_marker)
                text = next_cmd_raw.replace(cursor_marker, "")
                next_command = Document(text, cursor_pos)
            else:
                next_command = next_cmd_raw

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
        if HAS_PYGMENTS:
            self.styler.style_name = env.get("XONSH_COLOR_STYLE")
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
            "multiline": multiline,
            "editing_mode": editing_mode,
            "prompt_continuation": self.continuation_tokens,
            "enable_history_search": enable_history_search,
            "reserve_space_for_menu": menu_rows,
            "key_bindings": self._key_bindings_merge,
            "complete_style": complete_style,
            "complete_while_typing": complete_while_typing,
            "include_default_pygments_style": False,
            "refresh_interval": refresh_interval,
            "complete_in_thread": complete_in_thread,
        }
        if env["ENABLE_ASYNC_PROMPT"]:
            # once the prompt is done, update it in background as each future is completed
            prompt_args["pre_run"] = self.prompt_formatter.start_update
        else:
            for attr, val in self.get_lazy_ptk_kwargs():
                prompt_args[attr] = val

        cursor_shape = env.get("XONSH_PROMPT_CURSOR_SHAPE")
        if cursor_shape:
            prompt_args["cursor"] = cursor_shape

        events.on_pre_prompt.fire()

        # Enable xterm modifyOtherKeys mode so the terminal sends
        # distinct escape sequences for Shift+Enter, Ctrl+Enter, etc.
        # Mode 2 = all keys except those with well-known behavior.
        output = self.prompter.app.output
        output.write_raw("\x1b[>4;1m")
        output.flush()
        try:
            while True:
                try:
                    line = self.prompter.prompt(**prompt_args)
                    break
                except KeyboardInterrupt:
                    if self.is_speaking:
                        self._tts_stop_event.set()
                        try:
                            if self._tts_thread and self._tts_thread.is_alive():
                                self._tts_thread.join(timeout=5)
                        except Exception:
                            pass
                        self.is_speaking = False
                        self.console.print()
                        continue
                    else:
                        raise
                except Exception as e:
                    # Retry on EINTR (errno 4) — tcsetattr in prompt_toolkit's
                    # raw_mode() is not automatically retried by Python (PEP 475
                    # doesn't cover termios).  This happens when a signal (e.g.
                    # SIGCHLD from a process launcher like `uv run`) arrives
                    # during terminal setup.
                    if getattr(e, "args", (None,))[0] == 4:
                        continue
                    raise
        finally:
            # Disable modifyOtherKeys to avoid affecting child processes.
            output.write_raw("\x1b[>4;0m")
            output.flush()
        events.on_post_prompt.fire()
        return line

    def _push(self, line):
        """Pushes a line onto the buffer and compiles the code in a way that
        enables multiline input.
        """
        code = None
        self.buffer.append(line)
        if self.need_more_lines:
            return None, code
        src = "".join(self.buffer)
        src = transform_command(src)
        try:
            code = self.execer.compile(
                src, mode="single", glbs=self.ctx, locs=None, compile_empty_tree=False
            )
            self.reset_buffer()
        except SyntaxError as e:
            # Don't print SyntaxError - route to LLM instead
            self.reset_buffer()
            if hasattr(self, "kernel_interface") and self.kernel_interface is not None:
                self._route_to_nlp(line.strip())
                return src, None
            print_exception()
            return src, None
        except Exception as e:  # pylint: disable=broad-except
            self.reset_buffer()
            if self.is_debug:
                import sys
                print(f"[DEBUG _push] Exception: {e}, routing to NLP", file=sys.stderr)
            if hasattr(self, "kernel_interface") and self.kernel_interface is not None:
                self._route_to_nlp(
                    f">>> {line.strip()}\n{str(type(e))}: {str(e)}\n{str(e.__traceback__)}\n"
                )
                return src, None
            print_exception()
            return src, None
        return src, code

    def cmdloop(self, intro=None):
        """Enters a loop that reads and execute input from user."""
        if intro:
            self.say(intro)
        auto_suggest = AutoSuggestFromHistory()
        while XSH.exit is None:
            try:
                line = self.singleline(auto_suggest=auto_suggest)
                if not line:
                    self.emptyline()
                else:
                    raw_line = line
                    line = self.precmd(line)
                    if self._try_builtin(raw_line):
                        if XSH.history is not None and XSH.history.last_cmd_rtn is None:
                            XSH.history.last_cmd_rtn = 0
                        continue
                    self.default(line, raw_line)
            except (KeyboardInterrupt, SystemExit) as e:
                self.reset_buffer()
                if isinstance(e, KeyboardInterrupt):
                    if XSH.env.get("XONSH_HISTORY_SIGINT_FLUSH", True):
                        """
                        Development tools like PyCharm send SIGINT before SIGKILL.
                        This is the last chance to save history in this case.
                        """
                        if XSH.env.get("XONSH_DEBUG", False):
                            print("Flushing history after SIGINT.", file=sys.stderr)
                        XSH.history.flush()
                if isinstance(e, SystemExit):
                    get_app().reset()  # Reset TTY mouse and keys handlers.
                    self.restore_tty_sanity()  # Reset TTY SIGINT handlers.
                    raise
            except EOFError:
                if XSH.env.get("IGNOREEOF"):
                    print('Use "exit" to leave the shell.', file=sys.stderr)
                else:
                    break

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

    def log_query(self, query, query_title=None):
        if not query_title:
            query_title = os.environ.get('USERNAME', 'user').capitalize()
        self._print_separator(query_title, "green")
        from rich.text import Text

        self.console.print(Text(query, style="italic green"))
        self._print_rule("green")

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

    def _start_streaming_tts_with_live(self, live, text):
        """Start streaming TTS playback for the given text using an existing Live context.

        Used by the intro flow where a Live is already created.
        Stops the existing Live, creates a karaoke display, plays audio,
        then restores the Markdown display.
        """
        if not self.kernel_interface.is_tts:
            return

        tts_engine = None
        try:
            tts_engine = self.kernel_interface.say_interface.engine
        except Exception:
            return

        chunks = []
        bg_done = threading.Event()

        def _debug_log(msg):
            if self.is_debug:
                try:
                    with open("/tmp/assistant_tts_debug.log", "a") as f:
                        f.write(f"{msg}\n")
                except Exception:
                    pass

        def _generate_chunks():
            try:
                nonlocal chunks
                _debug_log("_generate_chunks: starting")
                chunks = tts_engine._get_chunks(text)
                _debug_log(f"_generate_chunks: done, chunks={len(chunks)}")
            except Exception as e:
                _debug_log(f"_generate_chunks: exception: {e}")
                pass
            finally:
                bg_done.set()

        bg_thread = threading.Thread(target=_generate_chunks, daemon=True)
        bg_thread.start()
        _debug_log("_generate_chunks: thread started, waiting...")
        bg_thread.join(timeout=30)

        _debug_log(f"_generate_chunks: join returned, chunks={len(chunks)}")

        if not chunks:
            return

        _aborted = threading.Event()

        def _build_display(current_index):
            display_text = Text()
            for j, c in enumerate(chunks):
                chunk_text = c["text"]
                if j < current_index:
                    display_text.append(chunk_text, style="white")
                elif j == current_index:
                    display_text.append(chunk_text, style="bold white")
                else:
                    display_text.append(chunk_text, style="dim")
            return display_text

        def _play_chunks_with_karaoke():
            try:
                _debug_log(f"_play_chunks_with_karaoke: starting, chunks={len(chunks)}")
                for i in range(len(chunks)):
                    if _aborted.is_set():
                        _debug_log(f"_play_chunks_with_karaoke: aborted at i={i}")
                        return
                    _debug_log(f"_play_chunks_with_karaoke: updating display for i={i}")
                    karaoke_live.update(_build_display(i))
                    _debug_log(f"_play_chunks_with_karaoke: i={i}, done_event={chunks[i].get('done_event') is not None}")

                    if i < len(chunks) - 1:
                        chunk = chunks[i]
                        if chunk.get("done_event") is not None:
                            _debug_log(f"_play_chunks_with_karaoke: waiting for done_event at i={i}")
                            # Wait for this chunk to finish playing before
                            # advancing to the next one. Use a short timeout
                            # so Ctrl+C can interrupt.
                            while not chunk["done_event"].is_set():
                                if _aborted.is_set():
                                    _debug_log(f"_play_chunks_with_karaoke: aborted while waiting at i={i}")
                                    return
                                # In Python 3.14, Event.wait() does NOT deliver SIGINT.
                                # Use time.sleep with periodic _aborted checks instead.
                                time.sleep(0.05)
                            _debug_log(f"_play_chunks_with_karaoke: done_event set at i={i}")
                _debug_log("_play_chunks_with_karaoke: completed all chunks")
            except Exception as e:
                _debug_log(f"_play_chunks_with_karaoke: exception: {e}")
                import traceback
                _debug_log(f"_play_chunks_with_karaoke: traceback: {traceback.format_exc()}")
                pass

        karaoke_live = None
        try:
            if live is not None:
                live.stop()
                live = None

            karaoke_live = Live(
                _build_display(0),
                refresh_per_second=4,
                transient=True,
                console=self.console,
            )
            karaoke_live.start()

            karaoke_thread = threading.Thread(
                target=_play_chunks_with_karaoke, daemon=True
            )
            karaoke_thread.start()
            # In Python 3.14, SIGINT from terminal Ctrl+C does NOT interrupt
            # time.sleep() or Event.wait(). We use select.select() on a pipe
            # that the SIGINT handler writes to, so Ctrl+C wakes us up.
            while karaoke_thread.is_alive():
                _debug_log("main thread: checking if thread is alive")
                try:
                    if _sigint_pipe_r >= 0:
                        # Use select on the SIGINT pipe — when signal handler
                        # writes to the pipe, select returns and we can check
                        # _aborted and raise KeyboardInterrupt.
                        _debug_log("main thread: calling select.select on pipe")
                        r, _, _ = select.select([_sigint_pipe_r], [], [], 0.01)
                        if r:
                            try:
                                os.read(_sigint_pipe_r, 1)
                            except OSError:
                                pass
                            _debug_log("main thread: SIGINT pipe data received")
                            _aborted.set()
                            raise KeyboardInterrupt()
                        _debug_log("main thread: select.select returned, no data")
                    else:
                        # Fallback: use time.sleep if pipe not available (xontrib mode)
                        # Check _tts_stop_event periodically since time.sleep()
                        # doesn't respond to SIGINT in Python 3.14.
                        _debug_log("main thread: calling time.sleep(0.1) (no pipe)")
                        time.sleep(0.1)
                        if self._tts_stop_event.is_set():
                            _debug_log("main thread: _tts_stop_event is set, aborting")
                            _aborted.set()
                            break
                        _debug_log("main thread: time.sleep(0.1) returned normally")
                except KeyboardInterrupt:
                    _debug_log("main thread: KeyboardInterrupt raised")
                    _aborted.set()
                    if os.environ.get('DEBUG', '').lower() in ('1', 'true', 'yes'):
                        import traceback
                        with open("/tmp/assistant_tts_debug.log", "a") as f:
                            f.write(f"_start_streaming_tts_with_live: KeyboardInterrupt from time.sleep:\n{traceback.format_stack()}\n")
                    raise
                if _aborted.is_set():
                    _debug_log("main thread: _aborted is set in loop, breaking")
                    break

            if _aborted.is_set():
                _debug_log("main thread: _aborted is set, returning")
                return

            _debug_log("main thread: updating final display")
            karaoke_live.update(_build_display(len(chunks) - 1))
            _debug_log("main thread: final display updated")
        except (KeyboardInterrupt, SystemExit):
            _debug_log("main thread: KeyboardInterrupt/SystemExit caught")
            if os.environ.get('DEBUG', '').lower() in ('1', 'true', 'yes'):
                import traceback
                with open("/tmp/assistant_tts_debug.log", "a") as f:
                    f.write(f"_start_streaming_tts_with_live: KeyboardInterrupt/SystemExit:\n{traceback.format_stack()}\n")
            _aborted.set()
            tts_engine.playback_engine.stop()
            raise
        except Exception:
            pass
        finally:
            if karaoke_live is not None:
                karaoke_live.stop()

    def log_error(self, error):
        self.kernel_interface.spinner.stop()
        self._print_separator("Error", "red")

        if not isinstance(error, str):
            error = str(error)
        error_md = Markdown(error)
        self.console.print(error_md)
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

    def _listen_loop(self):
        """Background thread loop for continuous listening."""
        while not self.asr_stop_event.is_set():
            if self.kernel_interface.listen_interface.is_asr_server_up():
                self.kernel_interface.spinner.info("Listening...")
                query = self.kernel_interface.listen_interface.listen()
                self.kernel_interface.spinner.info("Stopped listening.")
                if self.asr_stop_event.is_set():
                    break
                if query:
                    self.log_query(query)
                    try:
                        self._route_to_nlp(query, XSH.history)
                    except Exception as e:
                        self.log_error(e)
                else:
                    self.log_error("Nothing heard.")
            else:
                self.log_error("ASR Server is not up. Stopping.")
                break
        self.is_listening = False
        self.kernel_interface.spinner.info("Stopped listening.")

    def start_listening(self):
        if not self.kernel_interface.is_asr:
            self.log_error("# Connection Error\nCould not reach the ASR Server.")
            return False
        if self.is_listening:
            self.log_error("Already listening.")
            return False
        # Clear stop event and start background thread
        self.asr_stop_event.clear()
        self.bg_listen_thread = threading.Thread(
            target=self._listen_loop, daemon=True
        )
        self.is_listening = True
        self.bg_listen_thread.start()
        self.kernel_interface.spinner.info("Started listening in background.")
        return True

    def stop_listening(self):
        self.asr_stop_event.set()
        # Stop the listen interface (which stops the microphone)
        try:
            self.kernel_interface.listen_interface.stop()
        except Exception:
            pass
        # Wait for background thread to finish
        try:
            if self.bg_listen_thread and self.bg_listen_thread.is_alive():
                self.bg_listen_thread.join(timeout=2)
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

    def _say_bg(self, text):
        """Background TTS speech — called from non-daemon thread."""
        self.is_speaking = True
        try:
            self.say(text)
        except BaseException:
            pass
        finally:
            self.is_speaking = False

    def _tts_worker(self):
        """Sequential TTS worker thread — processes sentences from queue in order."""
        while not self._tts_stop_event.is_set():
            try:
                text = self._tts_queue.get(timeout=0.2)
            except KeyboardInterrupt:
                self._tts_stop_event.set()
                break
            except Exception:
                continue
            if self._tts_stop_event.is_set():
                self._tts_queue.task_done()
                break
            self.is_speaking = True
            try:
                self._say_sync(text)
            except KeyboardInterrupt:
                self._tts_stop_event.set()
                break
            except BaseException:
                pass
            finally:
                self.is_speaking = False
            self._tts_queue.task_done()

    def _say_sync(self, text):
        """Synchronous TTS — runs asyncio in a separate thread so Ctrl+C can interrupt."""
        if not self.kernel_interface.is_tts:
            return
        clean_text = _strip_markdown(text)
        self._tts_stop_event.clear()
        tts_engine = self.kernel_interface.say_interface.engine
        chunks = []
        for t in clean_text.split("\n"):
            _t = tts_engine.split_sentences(t)
            for _text in _t:
                if self._tts_stop_event.is_set():
                    return
                done_event = threading.Event()
                tts_failed = [False]
                def _do_tts():
                    try:
                        asyncio.run(
                            asyncio.wait_for(
                                tts_engine.tts(
                                    _text,
                                    language=(
                                        "EN" if I18N.lower() == "en" else I18N.upper()
                                    ),
                                    speaker=(
                                        "af_heart" if I18N.lower() == "en" else "ff_siwis"
                                    ),
                                    style_wav=f"{tts_engine.config['tts']['speaker_wav']}",
                                    save_output=False,
                                ),
                                timeout=30
                            )
                        )
                        done_event.set()
                    except asyncio.TimeoutError:
                        tts_failed[0] = True
                        done_event.set()
                    except Exception:
                        tts_failed[0] = True
                        done_event.set()
                tts_thread = threading.Thread(target=_do_tts, daemon=True)
                tts_thread.start()
                # Wait for TTS generation with periodic stop-event checks
                # In Python 3.14, Event.wait() does NOT deliver SIGINT.
                # Use time.sleep with periodic stop-event checks instead.
                while not done_event.is_set():
                    if self._tts_stop_event.is_set():
                        tts_thread.join(timeout=1)
                        return
                    time.sleep(0.1)
                if tts_failed[0]:
                    return
                chunks.append({"text": _text, "done_event": done_event})
        for chunk in chunks:
            if self._tts_stop_event.is_set():
                return
            if chunk.get("done_event") is not None:
                while not chunk["done_event"].is_set():
                    if self._tts_stop_event.is_set():
                        return
                    time.sleep(0.1)
                if self._tts_stop_event.is_set():
                    return

    def say(self, text, live=None):
        """Speak text with optional Live display for karaoke."""
        if not self.kernel_interface.is_tts:
            return
        if live is not None:
            self._start_streaming_tts_with_live(live, text)
        else:
            self._say_sync(text)

    def stop_speaking(self):
        """Stop TTS playback immediately."""
        self._tts_stop_event.set()
        try:
            if self._tts_thread and self._tts_thread.is_alive():
                self._tts_thread.join(timeout=5)
        except Exception:
            pass
        try:
            if (
                hasattr(self, "kernel_interface")
                and self.kernel_interface
                and hasattr(self.kernel_interface, "say_interface")
                and hasattr(self.kernel_interface.say_interface, "engine")
                and hasattr(self.kernel_interface.say_interface.engine, "playback_engine")
            ):
                self.kernel_interface.say_interface.engine.playback_engine.stop()
        except Exception:
            pass
        self.is_speaking = False
        self.console.print()

    def _fix_cwd(self):
        self.precwd = os.getcwd()
