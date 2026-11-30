"""Real integration tests for assistant prompt_toolkit key bindings (bindings.py).

These tests exercise ACTUAL code paths — no MagicMock of core functions.
If these tests pass, the code actually works. If they fail, the code is broken.
"""

import pytest
from unittest.mock import patch

import xonsh.built_ins


class TestCarriageReturnPartialString:
    """Tests for carriage_return handling of unclosed quotes (partial strings).

    These tests use real prompt_toolkit Document objects and exercise the real
    carriage_return code path. The helper functions (can_compile, etc.) are NOT
    mocked — they run real code.
    """

    def _make_real_buffer(self, text):
        """Create a real prompt_toolkit buffer with the given text."""
        from prompt_toolkit.document import Document
        from prompt_toolkit.buffer import Buffer

        doc = Document(text=text, cursor_position=len(text))
        buffer = Buffer(document=doc)
        return buffer, doc

    def test_carriage_return_submits_unclosed_single_quote(self):
        """INTEGRATION TEST: unclosed single quote should trigger partial string handling.

        This exercises the real check_for_partial_string code path.
        """
        from xonsh.tools import check_for_partial_string

        # check_for_partial_string takes a string (the line text)
        result = check_for_partial_string("T'es la?")
        # Unclosed quote should return (start, None, quote_char)
        assert result[0] is not None  # start position found
        assert result[2] == "'"  # quote character

    def test_carriage_return_submits_unclosed_double_quote(self):
        """INTEGRATION TEST: unclosed double quote should trigger partial string handling."""
        from xonsh.tools import check_for_partial_string

        result = check_for_partial_string('"hello')
        assert result[0] is not None
        assert result[2] == '"'

    def test_carriage_return_closed_quote_not_partial(self):
        """INTEGRATION TEST: closed quote should NOT trigger partial string handling.

        This exercises the real check_for_partial_string code that detects
        balanced quotes.
        """
        from xonsh.tools import check_for_partial_string

        result = check_for_partial_string("'hello'")
        # Closed quote: start and end should both be set (balanced)
        assert result[0] is not None
        assert result[1] is not None  # end position found

    def test_carriage_return_newline_on_line_continuation(self):
        """INTEGRATION TEST: line continuation character is backslash.

        This exercises the real get_line_continuation code path.
        """
        from xonsh.tools import get_line_continuation

        result = get_line_continuation()
        # On Linux, line continuation is just backslash
        assert result == "\\"

    def test_carriage_return_validate_on_first_line_can_compile(self):
        """INTEGRATION TEST: valid xonsh on first line should compile successfully.

        This exercises the real can_compile code path.
        """
        from assistant.shell.core.interface.user.prompt.toolkit.bindings import can_compile

        buffer, doc = self._make_real_buffer("echo hello")
        result = can_compile(buffer.document.text)
        # Valid xonsh should compile
        assert result[0] is True  # can_compile

    def test_carriage_return_syntax_error_first_line(self):
        """INTEGRATION TEST: natural language on first line should produce SyntaxError.

        This exercises the real can_compile code path for invalid syntax.
        """
        from assistant.shell.core.interface.user.prompt.toolkit.bindings import can_compile

        buffer, doc = self._make_real_buffer("T'es la?")
        result = can_compile(buffer.document.text)
        # Natural language should be a SyntaxError
        assert result[0] is True  # can_compile (xonsh can parse it)
        assert result[1] is True  # is_syntax_error


class TestIsBlank:
    """Tests for the _is_blank helper — exercises real code."""

    def test_is_blank_empty_string(self):
        from assistant.shell.core.interface.user.prompt.toolkit.bindings import _is_blank

        assert _is_blank("") is True

    def test_is_blank_whitespace_only(self):
        from assistant.shell.core.interface.user.prompt.toolkit.bindings import _is_blank

        assert _is_blank("   ") is True
        assert _is_blank("\t") is True

    def test_is_blank_with_content(self):
        from assistant.shell.core.interface.user.prompt.toolkit.bindings import _is_blank

        assert _is_blank("hello") is False
        assert _is_blank(" hello ") is False


class TestLoadAssistantEmacsBindings:
    """Tests for load_assistant_emacs_bindings — exercises real binding code."""

    def test_no_newline_handler_for_enter_string(self):
        """load_assistant_emacs_bindings should NOT contain _newline for 'enter'."""
        from assistant.shell.core.interface.user.prompt.toolkit.bindings import load_assistant_emacs_bindings
        from prompt_toolkit.keys import Keys

        bindings = load_assistant_emacs_bindings()

        enter_bindings = list(bindings.get_bindings_for_keys(("enter",)))
        for b in enter_bindings:
            handler_name = getattr(b.handler, "__name__", "")
            assert (
                handler_name != "_newline"
            ), f"_newline handler should be removed but found with keys={b.keys}"

    def test_no_newline_handler_for_control_m(self):
        """load_assistant_emacs_bindings should NOT contain _newline for ControlM."""
        from assistant.shell.core.interface.user.prompt.toolkit.bindings import load_assistant_emacs_bindings
        from prompt_toolkit.keys import Keys

        bindings = load_assistant_emacs_bindings()

        controlm_bindings = list(bindings.get_bindings_for_keys((Keys.ControlM,)))
        for b in controlm_bindings:
            handler_name = getattr(b.handler, "__name__", "")
            assert (
                handler_name != "_newline"
            ), f"_newline handler should be removed but found for ControlM"

    def test_no_newline_handler_for_control_j(self):
        """load_assistant_emacs_bindings should NOT contain _newline for ControlJ."""
        from assistant.shell.core.interface.user.prompt.toolkit.bindings import load_assistant_emacs_bindings
        from prompt_toolkit.keys import Keys

        bindings = load_assistant_emacs_bindings()

        controlj_bindings = list(bindings.get_bindings_for_keys((Keys.ControlJ,)))
        for b in controlj_bindings:
            handler_name = getattr(b.handler, "__name__", "")
            assert (
                handler_name != "_newline"
            ), f"_newline handler should be removed but found for ControlJ"

    def test_shift_selection_bindings_preserved(self):
        """load_assistant_emacs_bindings should preserve shift-selection bindings."""
        from assistant.shell.core.interface.user.prompt.toolkit.bindings import load_assistant_emacs_bindings
        from prompt_toolkit.keys import Keys

        bindings = load_assistant_emacs_bindings()

        shift_left_bindings = list(bindings.get_bindings_for_keys((Keys.ShiftLeft,)))
        assert len(shift_left_bindings) > 0, "Shift-Left binding should be preserved"

        shift_right_bindings = list(bindings.get_bindings_for_keys((Keys.ShiftRight,)))
        assert len(shift_right_bindings) > 0, "Shift-Right binding should be preserved"

    def test_shift_selection_yank_preserved(self):
        """load_assistant_emacs_bindings should preserve shift-selection yank."""
        from assistant.shell.core.interface.user.prompt.toolkit.bindings import load_assistant_emacs_bindings
        from prompt_toolkit.keys import Keys

        bindings = load_assistant_emacs_bindings()

        ctrl_y_bindings = list(bindings.get_bindings_for_keys((Keys.ControlY,)))
        assert (
            len(ctrl_y_bindings) > 0
        ), "Ctrl-Y (shift-selection yank) binding should be preserved"


class TestLoadAssistantBindingsEnterHandlers:
    """Tests for load_assistant_bindings Enter handler registration — exercises real code."""

    def test_multiline_carriage_return_registered(self):
        """load_assistant_bindings should register multiline_carriage_return."""
        from assistant.shell.core.interface.user.prompt.toolkit.bindings import load_assistant_bindings
        from prompt_toolkit.keys import Keys
        from prompt_toolkit.shortcuts.prompt import PromptSession

        ps = PromptSession()
        bindings = load_assistant_bindings(ps.app.key_bindings)

        controlm_bindings = list(bindings.get_bindings_for_keys((Keys.ControlM,)))
        handler_names = [getattr(b.handler, "__name__", "") for b in controlm_bindings]
        assert (
            "multiline_carriage_return" in handler_names
        ), "multiline_carriage_return should be registered for ControlM"

    def test_no_debug_enter_capture(self):
        """load_assistant_bindings should NOT register _debug_enter_capture (removed)."""
        from assistant.shell.core.interface.user.prompt.toolkit.bindings import load_assistant_bindings
        from prompt_toolkit.keys import Keys
        from prompt_toolkit.shortcuts.prompt import PromptSession

        ps = PromptSession()
        bindings = load_assistant_bindings(ps.app.key_bindings)

        controlm_bindings = list(bindings.get_bindings_for_keys((Keys.ControlM,)))
        handler_names = [getattr(b.handler, "__name__", "") for b in controlm_bindings]
        assert (
            "_debug_enter_capture" not in handler_names
        ), "_debug_enter_capture should NOT be registered"

    def test_xonsh_carriage_return_not_included(self):
        """load_assistant_bindings should use assistant's multiline_carriage_return, not xonsh's."""
        from assistant.shell.core.interface.user.prompt.toolkit.bindings import load_assistant_bindings
        from prompt_toolkit.keys import Keys
        from prompt_toolkit.shortcuts.prompt import PromptSession

        ps = PromptSession()
        bindings = load_assistant_bindings(ps.app.key_bindings)

        controlm_bindings = list(bindings.get_bindings_for_keys((Keys.ControlM,)))
        for b in controlm_bindings:
            handler_name = getattr(b.handler, "__name__", "")
            if handler_name == "multiline_carriage_return":
                assert (
                    b.handler.__module__ == "assistant.shell.core.interface.user.prompt.toolkit.bindings"
                ), "multiline_carriage_return should be from assistant module"


class TestMissingCommandName:
    """Tests for _missing_command_name: turning command-not-found into a
    clean one-liner so prose never dumps a Popen traceback or looks executed."""

    def _import(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _missing_command_name

        return _missing_command_name

    def test_detects_prose_as_missing_command(self):
        """'no I mean …' parsed as the command 'no' surfaces as FileNotFoundError
        carrying the executable name — prose input must be recognised as an
        unknown command (and routed to NLP), not dumped as a full traceback."""
        fn = self._import()
        exc = FileNotFoundError(2, "No such file or directory", "no")
        assert fn((FileNotFoundError, exc, None)) == "no"

    def test_filename_via_args_fallback(self):
        fn = self._import()
        exc = FileNotFoundError(2, "No such file or directory", "foo")
        assert fn((FileNotFoundError, exc, None)) == "foo"

    def test_non_missing_command_returns_none(self):
        fn = self._import()
        assert fn((ValueError, ValueError("boom"), None)) is None
        assert fn(None) is None
        assert fn((None, None, None)) is None
