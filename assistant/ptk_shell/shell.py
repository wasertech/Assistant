# import warnings
# warnings.filterwarnings("ignore", category="DeprecationWarning", module="prompt_toolkit.eventloop.utils", lineno=118)

# from symtable import Symbol
import io
import time
import subprocess
import threading
import asyncio
import os
from pydub import AudioSegment
import sys
from types import MethodType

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

from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.spinner import Spinner as RichSpinner
from rich.text import Text

# from rich.console import Console, Group
from rich.live import Live
from rich.markdown import Markdown

from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
from prompt_toolkit.completion import merge_completers
from prompt_toolkit.key_binding.bindings.emacs import (
    load_emacs_shift_selection_bindings,
)
from prompt_toolkit.history import ThreadedHistory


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
from assistant.ptk_shell.bindings import load_assistant_bindings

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

        ptk_bindings = self.prompter.app.key_bindings
        self.key_bindings = load_assistant_bindings(ptk_bindings)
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
            [self.key_bindings, load_emacs_shift_selection_bindings()]
        )
        self._register_builtins()
        self._register_command_not_found_handler()

        callbacks = []
        self.is_listening = False
        self.is_speaking = False
        self.is_debug = bool(
            XSH.env.get(
                "DEBUG",
                True if os.environ.get("DEBUG", "False").lower() == "true" else False,
            )
        )

        self.kernel_interface = AssistantInterface(
            verbose=self.is_debug, callbacks=callbacks
        )
        self.kernel_interface._shell = self  # Allow operators to access shell ctx
        if self.kernel_interface.is_asr:
            self.asr_stop_event = threading.Event()
            self.bg_listen_thread = None
        else:
            self.asr_stop_event = None
            self.bg_listen_thread = None
        self.is_listening = False
        # if self.kernel_interface.is_tts:
        #    self.tts_stop_event = threading.Event()
        #   self.bg_speak_thread = threading.Thread(target=self.speak, kwargs={"stop_event": self.tts_stop_event})

        def handler_before_render(app):
            if not app.current_buffer.text and (
                suggestion := XSH.env.get("XONSH_PROMPT_NEXT_CMD_SUGGESTION")
            ):
                app.current_buffer.suggestion = Suggestion(suggestion)
                XSH.env["XONSH_PROMPT_NEXT_CMD_SUGGESTION"] = ""

        self.prompter.app.before_render.add_handler(handler_before_render)

    def _register_command_not_found_handler(self):
        """Register handler to route unknown commands to the LLM."""
        from xonsh.events import events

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
            error_stream = io.StringIO()
            print_exception(file=error_stream, exc_info=exc_info)
            error_msg = error_stream.getvalue().strip()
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

    def _route_to_nlp(self, raw_line, hist=None, error=None):
        """Route input to the NLP agent. Used when xonsh can't parse the input."""
        if self.is_debug:
            print(
                f"[DEBUG _route_to_nlp] Called with raw_line={repr(raw_line)[:50]}, error={repr(error)[:50]}",
                file=sys.stderr,
            )
        if not raw_line or not raw_line.strip():
            return ""
        # if self.kernel_interface.is_nlp_server_up():
        # Accumulators for streaming output
        live_ctx = {"live": None, "chunks": []}
        think_ctx = {"live": None, "chunks": []}
        resp_ctx = {"live": None, "chunks": []}
        spinner_ctx = {"live": None, "spinner": None}

        def _stop_spinner():
            if spinner_ctx["live"] is not None:
                spinner_ctx["live"].stop()
                spinner_ctx["live"] = None
                spinner_ctx["spinner"] = None

        def _start_spinner(text="Recalling memories..."):
            _stop_spinner()
            console = Console()
            spinner = RichSpinner("dots", text, speed=0.8)
            spinner_ctx["live"] = Live(
                spinner, refresh_per_second=8, transient=True, console=console
            )
            spinner_ctx["live"].start()

        def _on_event(event):
            etype = event.get("type", "")
            if self.is_debug:
                print(
                    f"[DEBUG _on_event] type={etype}, text={repr(event.get('text', ''))[:80]}",
                    file=sys.stderr,
                )

            # Handle status events with Rich Spinner + Live
            if etype == "status":
                _stop_spinner()
                spinner = RichSpinner("dots", event["text"], speed=0.8)
                spinner_ctx["live"] = Live(
                    spinner, refresh_per_second=8, transient=True, console=Console()
                )
                spinner_ctx["live"].start()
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
                _stop_spinner()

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
                _stop_spinner()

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

                _stop_spinner()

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

                _stop_spinner()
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
                _stop_spinner()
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
                _stop_spinner()
                # Stop live display if active
                if live_ctx["live"] is not None:
                    live_ctx["live"].stop()
                    live_ctx["live"] = None
                    live_ctx["chunks"] = []
                else:
                    # No streaming happened, show static panel
                    self.log_tool_output(event["output"], event.get("is_error", False))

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
            elif response and response.strip() and not resp_ctx["handled"]:
                self.log_response(Markdown(response.strip()))
        except (KeyboardInterrupt, SystemExit):
            _stop_spinner()
            if resp_ctx["live"]:
                resp_ctx["live"].stop()
            if think_ctx["live"]:
                think_ctx["live"].stop()
            # Abort any ongoing API request
            try:
                self.kernel_interface.agent_client.abort()
            except:
                pass
            raise
        except Exception as e:
            _stop_spinner()
            self.log_error(e)
            sorry = self.kernel_interface.get_random_sorry_sentence()
            if sorry:
                self.log_response(Markdown(sorry))
        finally:
            _stop_spinner()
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

    def say(self, response: str | list[str]):
        if isinstance(response, str):
            response = response.split("\n")
        is_tts = self.kernel_interface.is_tts

        if not is_tts:
            self.log_response("\n".join(response))
        else:
            try:
                from say.TTS.engine import TTS as TTSEngine

                engine_lang = (
                    "EN"
                    if I18N.lower() == "en"
                    else I18N.upper()
                )
                engine_speaker = (
                    "af_heart"
                    if I18N.lower() == "en"
                    else "ff_siwis"
                )
                tts_engine = TTSEngine(language=engine_lang, speaker=engine_speaker)
                tts_engine.load()
                self.kernel_interface.spinner.start()
                self.is_speaking = True
                for sentence in response:
                    for (
                        _sentence
                    ) in self.kernel_interface.say_interface.engine.split_sentences(
                        sentence
                    ):
                        if not _sentence or not _sentence.strip():
                            continue
                        _sentence = _strip_markdown(_sentence)
                        if not _sentence:
                            continue
                        try:
                            audio = tts_engine.synthesize(_sentence)
                            if audio is not None and len(audio) > 0:
                                wav_bytes = tts_engine.audio_to_bytes(audio)
                                self.kernel_interface.say_interface.engine.playback_engine.add_audio_segment(
                                    AudioSegment.from_file(io.BytesIO(wav_bytes), format="wav")
                                )
                        except (ConnectionRefusedError, OSError):
                            pass
                        except Exception:
                            pass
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
            except (KeyboardInterrupt, SystemExit):
                raise
            except Exception:
                self.kernel_interface.spinner.stop()
                self.is_speaking = False
                self.log_response("\n".join(response))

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
                        answer = self.kernel_interface.assistant(query)
                        if answer:
                            self.say(answer)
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

    def _fix_cwd(self):
        self.precwd = os.getcwd()
