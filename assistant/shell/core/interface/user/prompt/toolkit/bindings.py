"""Key bindings for prompt_toolkit xonsh shell."""

import os
import queue
import re
import select
import threading
import time

from prompt_toolkit import search
from prompt_toolkit.application.current import get_app
from prompt_toolkit.enums import DEFAULT_BUFFER
from prompt_toolkit.filters import (
    Condition,
    EmacsInsertMode,
    HasSelection,
    IsMultiline,
    IsSearching,
    ViInsertMode,
    has_suggestion,
)
from prompt_toolkit.input import ansi_escape_sequences
from prompt_toolkit.key_binding.bindings.emacs import (
    load_emacs_shift_selection_bindings,
)
from prompt_toolkit.key_binding.bindings.named_commands import get_by_name
from prompt_toolkit.key_binding.key_bindings import KeyBindings, KeyBindingsBase
from prompt_toolkit.key_binding.key_processor import KeyPressEvent
from prompt_toolkit.keys import Keys

from xonsh.aliases import xonsh_exit
from xonsh.built_ins import XSH
from xonsh.platform import ON_WINDOWS
from xonsh.shell import transform_command
from xonsh.tools import (
    check_for_partial_string,
    ends_with_colon_token,
    get_line_continuation,
)

DEDENT_TOKENS = frozenset(["raise", "return", "pass", "break", "continue"])


def carriage_return(b, cli, *, autoindent=True):
    """Preliminary parser to determine if 'Enter' key should send command to the
    xonsh parser for execution or should insert a newline for continued input.

    Current 'triggers' for inserting a newline are:
    - Not on first line of buffer and line is non-empty
    - Previous character is a colon (covers if, for, etc...)
    - User is in an open paren-block
    - Line ends with backslash
    - Any text exists below cursor position (relevant when editing previous
    multiline blocks)
    """
    doc = b.document
    at_end_of_line = _is_blank(doc.current_line_after_cursor)
    current_line_blank = _is_blank(doc.current_line)

    env = XSH.env
    indent = env.get("INDENT") if autoindent else ""

    partial_string_info = check_for_partial_string(doc.text)
    in_partial_string = (
        partial_string_info[0] is not None and partial_string_info[1] is None
    )

    # indent after a colon
    if ends_with_colon_token(doc.current_line_before_cursor) and at_end_of_line:
        b.newline(copy_margin=autoindent)
        b.insert_text(indent, fire_event=False)
    # if current line isn't blank, check dedent tokens
    elif (
        not current_line_blank
        and doc.current_line.split(maxsplit=1)[0] in DEDENT_TOKENS
        and doc.line_count > 1
    ):
        margin = len(doc.current_line) - len(doc.current_line.lstrip())
        b.newline(copy_margin=autoindent)
        if margin >= len(indent):
            b.delete_before_cursor(count=len(indent))
    elif not doc.on_first_line and not current_line_blank:
        b.newline(copy_margin=autoindent)
    elif doc.current_line.endswith(get_line_continuation()):
        b.newline(copy_margin=autoindent)
    elif doc.find_next_word_beginning() is not None and (
        any(not _is_blank(i) for i in doc.lines_from_current[1:])
    ):
        b.newline(copy_margin=autoindent)
    elif not current_line_blank:
        can_compile_result, is_syntax_error = can_compile(doc.text)
        # If can_compile returns True (including SyntaxError cases), submit
        # the line. SyntaxError means it's not valid Python/xonsh, so it
        # should be routed to NLP via _push.
        if not can_compile_result:
            b.newline(copy_margin=autoindent)
        else:
            b.validate_and_handle()
    # elif current_line_blank and in_partial_string:
    #     b.newline(copy_margin=autoindent)
    else:
        b.validate_and_handle()


def _is_blank(line):
    return len(line.strip()) == 0


def can_compile(src):
    """Returns whether the code can be compiled, i.e. it is valid xonsh.

    Returns a tuple (can_compile, is_syntax_error) where:
    - can_compile: True if the code can be compiled or if it's a SyntaxError
      (SyntaxError means it should be submitted for NLP routing)
    - is_syntax_error: True if compilation failed due to SyntaxError
    """
    src = src if src.endswith("\n") else src + "\n"
    src = transform_command(src, show_diff=False)
    src = src.lstrip()
    try:
        XSH.execer.compile(src, mode="single", glbs=None, locs=XSH.ctx)
        return True, False
    except SyntaxError:
        # SyntaxError means the text is not valid Python/xonsh - it should
        # be submitted to the shell so that _push can catch the error and
        # route it to the NLP agent for natural language processing.
        return True, True
    except Exception:
        return True, False


@Condition
def tab_insert_indent():
    """Check if <Tab> should insert indent instead of starting autocompletion.
    Checks if there are only whitespaces before the cursor - if so indent
    should be inserted, otherwise autocompletion.

    """
    before_cursor = get_app().current_buffer.document.current_line_before_cursor

    return bool(before_cursor.isspace())


@Condition
def tab_menu_complete():
    """Checks whether completion mode is `menu-complete`"""
    return XSH.env.get("COMPLETION_MODE") == "menu-complete"


@Condition
def beginning_of_line():
    """Check if cursor is at beginning of a line other than the first line in a
    multiline document
    """
    app = get_app()
    before_cursor = app.current_buffer.document.current_line_before_cursor

    return bool(
        len(before_cursor) == 0 and not app.current_buffer.document.on_first_line
    )


@Condition
def end_of_line():
    """Check if cursor is at the end of a line other than the last line in a
    multiline document
    """
    d = get_app().current_buffer.document
    at_end = d.is_cursor_at_the_end_of_line
    last_line = d.is_cursor_at_the_end

    return bool(at_end and not last_line)


@Condition
def should_confirm_completion():
    """Check if completion needs confirmation"""
    return (
        XSH.env.get("COMPLETIONS_CONFIRM") and get_app().current_buffer.complete_state
    )


# Copied from prompt-toolkit's key_binding/bindings/basic.py
@Condition
def ctrl_d_condition():
    """Ctrl-D binding is only active when the default buffer is selected and
    empty.
    """
    if XSH.env.get("IGNOREEOF"):
        return False
    else:
        app = get_app()
        buffer_name = app.current_buffer.name

        return buffer_name == DEFAULT_BUFFER and not app.current_buffer.text


@Condition
def autopair_condition():
    """Check if XONSH_AUTOPAIR is set"""
    return XSH.env.get("XONSH_AUTOPAIR", False)


@Condition
def whitespace_or_bracket_before():
    """Check if there is whitespace or an opening
    bracket to the left of the cursor"""
    d = get_app().current_buffer.document
    return bool(
        d.cursor_position == 0
        or d.char_before_cursor.isspace()
        or d.char_before_cursor in "([{"
    )


@Condition
def whitespace_or_bracket_after():
    """Check if there is whitespace or a closing
    bracket to the right of the cursor"""
    d = get_app().current_buffer.document
    return bool(
        d.is_cursor_at_the_end_of_line
        or d.current_char.isspace()
        or d.current_char in ")]}"
    )


def wrap_selection(buffer, left, right=None):
    selection_state = buffer.selection_state

    for start, end in buffer.document.selection_ranges():
        buffer.transform_region(start, end, lambda s: f"{left}{s}{right}")

    # keep the selection of the inner expression
    # e.g. `echo |Hello World|` -> `echo "|Hello World|"`
    buffer.cursor_position += 1
    selection_state.original_cursor_position += 1
    buffer.selection_state = selection_state


def load_assistant_bindings(ptk_bindings: KeyBindingsBase) -> KeyBindingsBase:
    """
    Load custom key bindings.

    Parameters
    ----------
    ptk_bindings :
        The xonsh prompt toolkit bindings. We copy them and add our custom bindings.
    """
    key_bindings = KeyBindings()
    handle = key_bindings.add

    # Copy all bindings from the parent (xonsh) key bindings, EXCEPT the
    # multiline_carriage_return handler which we replace with our own version.
    # If we copy the xonsh handler, it runs first and inserts a newline for
    # SyntaxError lines before our handler gets a chance to submit them.
    for binding in ptk_bindings.bindings:
        handler_name = getattr(binding.handler, "__name__", "")
        if handler_name == "multiline_carriage_return":
            # Skip xonsh's multiline_carriage_return - we provide our own
            continue
        handle(*binding.keys, filter=binding.filter)(binding.handler)
    has_selection = HasSelection()
    insert_mode = ViInsertMode() | EmacsInsertMode()

    # Register Shift+Enter as a distinct key that always inserts a newline.
    # Terminals must support xterm modifyOtherKeys or Kitty keyboard protocol
    # to send a distinguishable sequence for Shift+Enter.
    # We enable modifyOtherKeys mode in ptk_shell/__init__.py.
    SHIFT_ENTER = "\x80"  # single-char key slot (PTK requires single chars)
    # xterm modifyOtherKeys format
    ansi_escape_sequences.ANSI_SEQUENCES["\x1b[27;2;13~"] = SHIFT_ENTER  # type: ignore
    # Kitty keyboard protocol format
    ansi_escape_sequences.ANSI_SEQUENCES["\x1b[13;2u"] = SHIFT_ENTER  # type: ignore
    ansi_escape_sequences.REVERSE_ANSI_SEQUENCES[SHIFT_ENTER] = "\x1b[27;2;13~"  # type: ignore

    @handle(SHIFT_ENTER, filter=insert_mode)
    def shift_enter_newline(event):
        """Shift+Enter always inserts a newline with auto-indent."""
        event.current_buffer.newline(copy_margin=True)

    if XSH.env["XONSH_CTRL_BKSP_DELETION"]:
        # Not all terminal emulators emit the same keys for backspace, therefore
        # ptk always maps backspace ("\x7f") to ^H ("\x08"), and all the backspace bindings are registered for ^H.
        # This means we can't re-map backspace and instead we register a new "real-ctrl-bksp" key.
        # See https://github.com/xonsh/xonsh/issues/4407

        if ON_WINDOWS:
            # On windows BKSP is "\x08" and CTRL-BKSP is "\x7f"
            REAL_CTRL_BKSP = "\x7f"

            # PTK uses a second mapping
            from prompt_toolkit.input import win32 as ptk_win32

            ptk_win32.ConsoleInputReader.mappings[b"\x7f"] = REAL_CTRL_BKSP  # type: ignore
        else:
            REAL_CTRL_BKSP = "\x08"

        # Prompt-toolkit allows using single-character keys that aren't in the `Keys` enum.
        ansi_escape_sequences.ANSI_SEQUENCES[REAL_CTRL_BKSP] = REAL_CTRL_BKSP  # type: ignore
        ansi_escape_sequences.REVERSE_ANSI_SEQUENCES[REAL_CTRL_BKSP] = REAL_CTRL_BKSP  # type: ignore

        @handle(REAL_CTRL_BKSP, filter=insert_mode)
        def delete_word(event):
            """Delete a single word (like ALT-backspace)"""
            get_by_name("backward-kill-word").call(event)

    def _indent_lines(b, indent=True):
        """Indent or dedent selected lines, preserving selection."""
        ind = XSH.env.get("INDENT", " " * 4)
        ind_len = len(ind)
        doc = b.document
        text = doc.text
        sel_ranges = list(doc.selection_ranges())
        if not sel_ranges:
            return
        start, end = sel_ranges[0]
        # expand to full lines
        line_start = text.rfind("\n", 0, start) + 1
        line_end = text.find("\n", end)
        if line_end == -1:
            line_end = len(text)

        selection_state = b.selection_state
        region = text[line_start:line_end]

        if indent:
            new_region = "\n".join(ind + line for line in region.split("\n"))
        else:
            lines = []
            for line in region.split("\n"):
                if line[:ind_len] == ind:
                    lines.append(line[ind_len:])
                else:
                    lines.append(line.lstrip(" "))
            new_region = "\n".join(lines)

        b.transform_region(line_start, line_end, lambda _: new_region)

        # restore selection over the full line range
        delta = len(new_region) - len(region)
        selection_state.original_cursor_position = line_start
        b.cursor_position = line_end + delta
        b.selection_state = selection_state

    @handle(Keys.Tab, filter=has_selection)
    def indent_selection(event):
        """Indent selected lines by INDENT."""
        _indent_lines(event.current_buffer, indent=True)

    @handle(Keys.BackTab, filter=has_selection)
    def dedent_selection(event):
        """Dedent selected lines by INDENT."""
        _indent_lines(event.current_buffer, indent=False)

    @handle(Keys.Tab, filter=tab_insert_indent & ~has_selection)
    def insert_indent(event):
        """
        If there are only whitespaces before current cursor position insert
        indent instead of autocompleting.
        """
        env = XSH.env
        event.cli.current_buffer.insert_text(env.get("INDENT"))

    @handle(Keys.Tab, filter=~tab_insert_indent & tab_menu_complete & ~has_selection)
    def menu_complete_select(event):
        """Start completion in menu-complete mode, or tab to next completion"""
        b = event.current_buffer
        if b.complete_state:
            b.complete_next()
        else:
            b.start_completion(select_first=True)

    @handle(Keys.ControlX, Keys.ControlE, filter=~has_selection)
    def open_editor(event):
        """Open current buffer in editor"""
        event.current_buffer.tempfile_suffix = ".xsh"
        event.current_buffer.open_in_editor(event.cli)

    @handle(Keys.BackTab, filter=insert_mode & ~has_selection)
    def dedent_current_line(event):
        """Dedent current line or navigate completions backward."""
        b = event.current_buffer
        if b.complete_state:
            b.complete_previous()
            return
        indent = XSH.env.get("INDENT", " " * 4)
        indent_len = len(indent)
        doc = b.document
        line = doc.current_line
        if line[:indent_len] == indent:
            # remove one indent level from line start
            cursor_col = doc.cursor_position_col
            line_start = doc.cursor_position - cursor_col
            b.transform_region(line_start, line_start + indent_len, lambda _: "")
            # keep cursor in place (shifted left, but not before col 0)
            b.cursor_position = line_start + max(0, cursor_col - indent_len)

    def generate_parens_handlers(left, right):
        @handle(left, filter=autopair_condition)
        def insert_left_paren(event):
            buffer = event.cli.current_buffer

            if has_selection():
                wrap_selection(buffer, left, right)
            elif whitespace_or_bracket_after():
                buffer.insert_text(left)
                buffer.insert_text(right, move_cursor=False)
            else:
                buffer.insert_text(left)

        @handle(right, filter=autopair_condition)
        def overwrite_right_paren(event):
            buffer = event.cli.current_buffer

            if buffer.document.current_char == right:
                buffer.cursor_position += 1
            else:
                buffer.insert_text(right)

    generate_parens_handlers("(", ")")
    generate_parens_handlers("[", "]")
    generate_parens_handlers("{", "}")

    def generate_quote_handler(quote):
        @handle(quote, filter=autopair_condition)
        def insert_quote(event):
            buffer = event.cli.current_buffer

            if has_selection():
                wrap_selection(buffer, quote, quote)
            elif buffer.document.current_char == quote:
                buffer.cursor_position += 1
            elif whitespace_or_bracket_before() and whitespace_or_bracket_after():
                buffer.insert_text(quote)
                buffer.insert_text(quote, move_cursor=False)
            else:
                buffer.insert_text(quote)

    generate_quote_handler("'")
    generate_quote_handler('"')

    @handle(Keys.Backspace, filter=autopair_condition)
    def delete_brackets_or_quotes(event):
        """Delete empty pair of brackets or quotes"""
        buffer = event.cli.current_buffer
        before = buffer.document.char_before_cursor
        after = buffer.document.current_char

        if any(
            [before == b and after == a for (b, a) in ["()", "[]", "{}", "''", '""']]
        ):
            buffer.delete(1)

        buffer.delete_before_cursor(1)

    @handle(Keys.ControlD, filter=ctrl_d_condition)
    def call_exit_alias(event):
        """Use xonsh exit function"""
        b = event.cli.current_buffer
        b.validate_and_handle()
        xonsh_exit([])

    @handle(Keys.ControlJ, filter=IsMultiline() & insert_mode)
    @handle(Keys.ControlM, filter=IsMultiline() & insert_mode)
    def multiline_carriage_return(event):
        """Wrapper around carriage_return multiline parser"""
        b = event.cli.current_buffer
        carriage_return(b, event.cli)

    @handle(Keys.ControlJ, filter=should_confirm_completion)
    @handle(Keys.ControlM, filter=should_confirm_completion)
    def enter_confirm_completion(event):
        """Ignore <enter> (confirm completion)"""
        event.current_buffer.complete_state = None

    @handle(Keys.Escape, filter=should_confirm_completion)
    def esc_cancel_completion(event):
        """Use <ESC> to cancel completion"""
        event.cli.current_buffer.cancel_completion()

    @handle(Keys.Escape, Keys.ControlJ)
    def execute_block_now(event):
        """Execute a block of text irrespective of cursor position"""
        b = event.cli.current_buffer
        b.validate_and_handle()

    @handle(Keys.Left, filter=beginning_of_line)
    def wrap_cursor_back(event):
        """Move cursor to end of previous line unless at beginning of
        document
        """
        b = event.cli.current_buffer
        b.cursor_up(count=1)
        relative_end_index = b.document.get_end_of_line_position()
        b.cursor_right(count=relative_end_index)

    @handle(Keys.Right, filter=end_of_line)
    def wrap_cursor_forward(event):
        """Move cursor to beginning of next line unless at end of document"""
        b = event.cli.current_buffer
        relative_begin_index = b.document.get_start_of_line_position()
        b.cursor_left(count=abs(relative_begin_index))
        b.cursor_down(count=1)

    @handle(Keys.ControlM, filter=IsSearching())
    @handle(Keys.ControlJ, filter=IsSearching())
    def accept_search(event):
        search.accept_search()

    @handle(Keys.ControlZ)
    def skip_control_z(event):
        """Prevents the writing of ^Z to the prompt, if Ctrl+Z was pressed
        during the previous command.
        """
        pass

    def _get_assistant_shell():
        """Get the AssistantShell instance from XSH, handling both main.py and xontrib modes."""
        # In main.py: XSH.shell is the AssistantShell directly
        # In xontrib: XSH.shell is the outer Shell wrapper, XSH.shell.shell is the AssistantShell
        inner = getattr(XSH.shell, "shell", None)
        if inner is not None and hasattr(inner, "kernel_interface"):
            return inner
        if hasattr(XSH.shell, "kernel_interface"):
            return XSH.shell
        return None

    # TODO(ui): Ctrl+P now always brings back the prompt (abort.md issue):
    # bring_back_prompt stops every live + the spinner via
    # AssistantShell._stop_all_lives() and resets prompt_end back to '?'.
    # The render layer itself is a single unified RichLive (stdout/stderr on
    # top, {prompt}{spinner} in the footer) driven by a render state machine
    # (see ui.md): typing shows the live footer, Enter clears the prompt and
    # renders the user's message as markdown, and model-working shows the
    # prompt with '!' before streaming tokens.
    @handle(Keys.ControlP, filter=insert_mode & ~has_selection)
    def bring_back_prompt(event):
        """Ctrl+P: stop the spinner and reveal the prompt WITHOUT aborting the in-flight request.

        The LLM call keeps running in its background thread; this only tears
        down the transient render (spinner/live) and restores the idle prompt
        marker so the user can read/type while the request continues.
        """
        shell = _get_assistant_shell()
        if shell is None:
            raise KeyboardInterrupt
        # Hide the live warmup spinner/intro block so Ctrl+P reveals the plain
        # prompt while the background warmup thread keeps running.
        try:
            shell.reveal_prompt()
        except Exception:
            pass
        # Stop any active spinner/live context
        try:
            shell._stop_all_lives()
        except Exception:
            pass
        # Restore the normal prompt (prompt_end back to '?') so ctrl+p leaves
        # the prompt waiting for input rather than stuck in an interrupted '!'
        # state. The '!' is a transient working indicator set by the render
        # state machine (see ui.md), not a persistent flag.
        try:
            from xonsh.built_ins import XSH as _XSH
            _XSH.env.setdefault("PROMPT_FIELDS", {})["prompt_end"] = "?"
        except Exception:
            pass
        # Drain TTS if any
        try:
            if hasattr(shell, "_tts_stop_event"):
                shell._tts_stop_event.set()
        except Exception:
            pass
        try:
            shell._tts_queue.empty()
        except Exception:
            pass
        try:
            shell._tts_queue = __import__("queue").Queue()
        except Exception:
            pass
        shell.is_speaking = False
        shell.console.print()

    @handle(Keys.ControlC, filter=~has_selection)
    def interrupt_and_stop_tts(event):
        """Interrupt and stop TTS playback on Ctrl+C.

        Sets the stop event immediately. Also aborts any ongoing listening
        operation so Ctrl+C can break out of a stuck listen. Playback engine
        reset is deferred to a background thread so it doesn't block.
        """
        shell = _get_assistant_shell()
        if shell is None:
            raise KeyboardInterrupt
        # During warmup, reveal the plain prompt (hide the live spinner/intro
        # block) so Ctrl+C aborts cleanly without leaving the spinner on screen.
        try:
            shell.reveal_prompt()
        except Exception:
            pass
        # Abort any in-flight warmup request. The warmup runs its own
        # Orchestrator (not agent_client), so cancel it via its abort event.
        try:
            _wa = getattr(shell, "_warmup_abort", None)
            if _wa is not None:
                _wa.set()
        except Exception:
            pass
        if hasattr(shell, "_tts_stop_event") and shell._tts_stop_event:
            shell._tts_stop_event.set()
        # Abort any ongoing listening operation - this breaks out of the
        # trigger_listen keybinding and the listen builtin cmd.
        try:
            if (
                hasattr(shell, "kernel_interface")
                and hasattr(shell.kernel_interface, "listen_interface")
                and hasattr(shell.kernel_interface.listen_interface, "stop")
            ):
                shell.kernel_interface.listen_interface.stop()
        except Exception:
            pass
        # Reset playback engine in a background thread so it doesn't block.

        def _reset_playback_bg():
            try:
                if (
                    hasattr(shell, "kernel_interface")
                    and hasattr(shell.kernel_interface, "say_interface")
                    and hasattr(shell.kernel_interface.say_interface, "engine")
                    and hasattr(
                        shell.kernel_interface.say_interface.engine, "playback_engine"
                    )
                ):
                    shell.kernel_interface.say_interface.engine.playback_engine.stop()
                    shell.kernel_interface.say_interface.engine.playback_engine.restart()
            except Exception:
                pass

        threading.Thread(target=_reset_playback_bg, daemon=True).start()

        # Drain the TTS queue so the worker thread has nothing left to process.
        while not shell._tts_queue.empty():
            try:
                shell._tts_queue.get_nowait()
                shell._tts_queue.task_done()
            except Exception:
                break

        shell.is_speaking = False

        # Also set the dedicated listen stop event so trigger_listen can abort
        shell._listen_stop_event.set()

        shell.console.print()
        try:
            event.current_buffer.cancel_completion()
        except Exception:
            pass
        raise KeyboardInterrupt

    # ── Voice key bindings ──────────────────────────────────────────────

    def _voice_config():
        """Read voice settings from config."""
        try:
            from assistant.config import get_config

            cfg = get_config(force_reload=False)
            return cfg.raw.get("voice", {})
        except Exception:
            return {}

    @handle(Keys.ControlO, filter=insert_mode & ~has_selection)
    def toggle_tts(event):
        """Toggle TTS on/off. Press Ctrl+O to enable or disable text-to-speech.

        Updates both the runtime is_tts flag and the config voice.tts_enabled.
        """
        shell = XSH.shell.shell
        if not hasattr(shell, "kernel_interface"):
            return
        ki = shell.kernel_interface
        if not hasattr(ki, "is_tts"):
            return
        vc = _voice_config()
        current = vc.get("tts_enabled", True)
        if current:
            if shell.is_speaking:
                shell.stop_speaking()
            ki.is_tts = False
            vc["tts_enabled"] = False
            try:
                from assistant.config import get_config

                cfg = get_config(force_reload=False)
                cfg.raw.setdefault("voice", {})["tts_enabled"] = False
                cfg.save()
            except Exception:
                pass
            shell.console.print("[bold red]TTS disabled[/]")
        else:
            ki.is_tts = True
            vc["tts_enabled"] = True
            try:
                from assistant.config import get_config

                cfg = get_config(force_reload=False)
                cfg.raw.setdefault("voice", {})["tts_enabled"] = True
                cfg.save()
            except Exception:
                pass
            shell.console.print("[bold green]TTS enabled[/]")

    @handle(Keys.ControlQ, filter=insert_mode & ~has_selection)
    def toggle_stt(event):
        """Toggle STT on/off. Press Ctrl+Q to enable or disable speech-to-text.

        Updates both the runtime is_asr flag and the config voice.stt_enabled.
        """
        shell = XSH.shell.shell
        if not hasattr(shell, "kernel_interface"):
            return
        ki = shell.kernel_interface
        if not hasattr(ki, "is_asr"):
            return
        vc = _voice_config()
        current = vc.get("stt_enabled", True)
        if current:
            ki.is_asr = False
            vc["stt_enabled"] = False
            try:
                from assistant.config import get_config

                cfg = get_config(force_reload=False)
                cfg.raw.setdefault("voice", {})["stt_enabled"] = False
                cfg.save()
            except Exception:
                pass
            shell.console.print("[bold red]STT disabled[/]")
        else:
            ki.is_asr = True
            vc["stt_enabled"] = True
            try:
                from assistant.config import get_config

                cfg = get_config(force_reload=False)
                cfg.raw.setdefault("voice", {})["stt_enabled"] = True
                cfg.save()
            except Exception:
                pass
            shell.console.print("[bold green]STT enabled[/]")

    @handle(Keys.ControlSpace, filter=insert_mode & ~has_selection)
    def trigger_listen(event):
        """Trigger one-shot speech recognition. Press Ctrl+Space to listen for a sentence.

        Only works if voice.stt_enabled is True in config.

        Runs in a background thread because the listen module internally calls
        asyncio.run(), which cannot be invoked from an already-running event loop.
        Uses a Rich Live transient spinner that integrates with prompt_toolkit's
        rendering so the prompt redraws cleanly after listening finishes.
        """
        shell = _get_assistant_shell()
        if shell is None:
            return
        if not hasattr(shell, "kernel_interface"):
            return
        ki = shell.kernel_interface
        vc = _voice_config()
        if not vc.get("stt_enabled", True):
            shell.console.print(
                "[bold red]STT disabled - enable it with Ctrl+Q or `config voice stt_enabled true`[/]"
            )
            return
        if not hasattr(ki, "is_asr") or not ki.is_asr:
            shell.console.print(
                "[bold red]STT not available - install the listen module[/]"
            )
            return
        if not hasattr(ki, "listen_interface"):
            shell.console.print("[bold red]Listen interface not available[/]")
            return
        if not ki.listen_interface.is_asr_server_up():
            shell.console.print(
                "[bold red]ASR server not running - start it with:\n"
                "uvicorn listen.Wav2Vec.as_service:app --port 5063[/]"
            )
            return
        # Stop any ongoing TTS before listening
        if shell.is_speaking:
            shell.stop_speaking()

        # Use a thread-safe queue to receive the result from the background thread
        result_queue: queue.Queue = queue.Queue()
        _asr_stop_event = threading.Event()
        worker_thread = None

        # Use Rich Live transient spinner (integrates with prompt_toolkit rendering)
        # instead of ModernHalo which draws on a separate thread and leaves the
        # terminal in a dirty state.
        from rich.spinner import Spinner as RichSpinner
        from rich.live import Live

        spinner = RichSpinner("dots", "Listening...", speed=0.8)
        live = Live(
            spinner, refresh_per_second=2, transient=True, console=shell.console
        )
        live.start()

        def _listen_worker():
            nonlocal worker_thread
            try:
                query = ki.listen_interface.listen()
                result_queue.put(("ok", query))
            except KeyboardInterrupt:
                result_queue.put(("abort", None))
            except Exception as e:
                result_queue.put(("err", e))

        worker_thread = threading.Thread(target=_listen_worker, daemon=True)
        worker_thread.start()

        # Wait for the result with interruptible polling so Ctrl+C can abort
        # listening immediately. In Python 3.14, queue.get() and time.sleep()
        # do NOT respond to SIGINT. We use three mechanisms:
        # 1. SIGINT pipe (when available - main.py mode)
        # 2. shell._listen_stop_event (set by interrupt_and_stop_tts key binding)
        #    — this is a dedicated event NOT cleared by singleline(), unlike
        #    _tts_stop_event which gets cleared in singleline()'s Ctrl+C handler
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _sigint_pipe_r

        _status, _data = None, None
        while _status is None:
            # Check if worker thread already finished (transcription succeeded)
            if not worker_thread or not worker_thread.is_alive():
                try:
                    _status, _data = result_queue.get_nowait()
                except queue.Empty:
                    _status, _data = ("abort", None)
                break
            try:
                if _sigint_pipe_r >= 0:
                    r, _, _ = select.select([_sigint_pipe_r], [], [], 0.02)
                    if r:
                        try:
                            os.read(_sigint_pipe_r, 1)
                        except OSError:
                            pass
                        # Abort listening — stop the microphone and forcibly
                        # abort the worker thread if it's still blocked.
                        ki.listen_interface.stop()
                        _asr_stop_event.set()
                        shell._listen_stop_event.set()
                        if worker_thread and worker_thread.ident:
                            import ctypes

                            ctypes.pythonapi.PyThreadState_SetAsyncExc(
                                ctypes.c_long(worker_thread.ident),
                                ctypes.py_object(KeyboardInterrupt),
                            )
                        _status, _data = ("abort", None)
                        break
                else:
                    time.sleep(0.02)
                # Check shell._listen_stop_event — set by interrupt_and_stop_tts
                # key binding so Ctrl+C can abort even without the SIGINT pipe.
                # This is a dedicated event that singleline() does NOT clear.
                if shell._listen_stop_event.is_set():
                    ki.listen_interface.stop()
                    _asr_stop_event.set()
                    if worker_thread and worker_thread.ident:
                        import ctypes

                        ctypes.pythonapi.PyThreadState_SetAsyncExc(
                            ctypes.c_long(worker_thread.ident),
                            ctypes.py_object(KeyboardInterrupt),
                        )
                    _status, _data = ("abort", None)
                    break
            except KeyboardInterrupt:
                ki.listen_interface.stop()
                _asr_stop_event.set()
                shell._listen_stop_event.set()
                _status, _data = ("abort", None)
                break

        live.stop()

        # Reset TTS state after listen finishes (both abort and success).
        # This is critical because trigger_listen runs synchronously inside
        # the key binding and does NOT propagate KeyboardInterrupt to
        # singleline() — so the cleanup in singleline() never runs when
        # Ctrl+C aborts listening. We also reset after success so that if
        # a previous listen was aborted, the next one works cleanly.
        shell._tts_stop_event.clear()
        shell._listen_stop_event.clear()
        while not shell._tts_queue.empty():
            try:
                shell._tts_queue.get_nowait()
                shell._tts_queue.task_done()
            except Exception:
                break
        shell._tts_worker_started = False
        shell.is_speaking = False

        if _status == "abort":
            shell.console.print()
            return

        if _status == "ok":
            query = _data
            if query:
                shell.log_user_input(query)
                try:
                    shell._route_to_nlp(query, XSH.history)
                except KeyboardInterrupt:
                    # Ctrl+C during NLP response — clean up TTS state and return
                    # to prompt. _route_to_nlp already sets _tts_stop_event and
                    # drains the queue, but we need to ensure the prompt redraws.
                    shell._tts_stop_event.clear()
                    shell._listen_stop_event.clear()
                    while not shell._tts_queue.empty():
                        try:
                            shell._tts_queue.get_nowait()
                            shell._tts_queue.task_done()
                        except Exception:
                            break
                    shell.console.print()
                except Exception as e:
                    shell.log_error(e)
                # Force prompt redraw after _route_to_nlp — the transient Live
                # contexts used inside _route_to_nlp clear the terminal when
                # stopped, and prompt_toolkit may not redraw the prompt
                # automatically after a synchronous key-binding handler returns.
                try:
                    shell.prompter.app.refresh()
                except Exception:
                    pass
            else:
                shell.console.print(f"# Nothing heard\nTranscript: '{query}'")
        else:
            shell.console.print(f"# Error\n{str(_data)}")

    @handle(Keys.ControlX, Keys.ControlX, filter=has_selection)
    def _cut(event):
        """Cut selected text."""
        data = event.current_buffer.cut_selection()
        event.app.clipboard.set_data(data)

    @handle(Keys.ControlX, Keys.ControlC, filter=has_selection)
    def _copy(event):
        """Copy selected text."""
        data = event.current_buffer.copy_selection()
        event.app.clipboard.set_data(data)

    @handle(Keys.ControlC, filter=has_selection)
    def _copy_or_sigint(event):
        """Copy selected text on Ctrl+C if there is a selection."""
        data = event.current_buffer.copy_selection()
        event.app.clipboard.set_data(data)

    @handle(Keys.ControlV, filter=insert_mode | has_selection)
    def _yank(event):
        """Paste selected text."""
        buff = event.current_buffer
        if buff.selection_state:
            buff.cut_selection()
        get_by_name("yank").call(event)

    def create_alias(new_keys, original_keys):
        bindings = ptk_bindings.get_bindings_for_keys(tuple(original_keys))
        for original_binding in bindings:
            handle(*new_keys, filter=original_binding.filter)(original_binding.handler)

    # Complete a single auto-suggestion word
    create_alias([Keys.ControlRight], ["escape", "f"])
    create_alias([Keys.ControlSquareClose], ["escape", "f"])

    @handle(Keys.ControlRight, filter=has_suggestion)
    @handle(Keys.ControlSquareClose, filter=has_suggestion)
    def _fill(event: KeyPressEvent) -> None:
        """
        Fill partial suggestion. This supports VI_MODE
            derived from:
            https://github.com/prompt-toolkit/python-prompt-toolkit/blob/465ab02854763fafc0099a2e38a56328c1cb0625/src/prompt_toolkit/key_binding/bindings/auto_suggest.py#L54
        """

        b = event.current_buffer
        suggestion = b.suggestion

        if suggestion:
            t = re.split(r"([^\s/]+(?:\s+|/))", suggestion.text)
            b.insert_text(next(x for x in t if x))

    # since macOS uses Control as reserved, then we use the alt/option key instead
    # which is mapped as the "escape" key
    create_alias(["escape", "right"], ["escape", "f"])

    return key_bindings


def load_assistant_emacs_bindings() -> KeyBindings:
    """Load emacs shift-selection bindings with _newline handlers removed.

    The default PTK emacs shift-selection bindings include a `_newline` handler
    for Enter/ControlM/ControlJ that conflicts with our custom
    `multiline_carriage_return` handler in `load_assistant_bindings`. This function
    wraps `load_emacs_shift_selection_bindings` and filters out those conflicting
    handlers while preserving all other shift-selection functionality
    (Shift-Left, Shift-Right, Ctrl-Y yank, etc.).
    """
    original = load_emacs_shift_selection_bindings()
    inner = original.key_bindings

    result = KeyBindings()

    for binding in inner._bindings:
        handler_name = getattr(binding.handler, "__name__", "")
        # Skip _newline handlers — we use multiline_carriage_return instead
        if handler_name == "_newline":
            continue
        # Copy the binding over with its filter
        result.add(*binding.keys, filter=binding.filter)(binding.handler)

    return result
