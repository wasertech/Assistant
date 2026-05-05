"""Tests for assistant prompt_toolkit key bindings (bindings.py)."""

import pytest
from unittest.mock import MagicMock, patch, call

import xonsh.built_ins


def _mock_xsh_env():
    """Create a context manager that mocks XSH.env for carriage_return tests."""
    return patch.object(xonsh.built_ins.XSH, "env", {"INDENT": "    "})


def _mock_xsh_execer():
    """Create a context manager that mocks XSH.execer for carriage_return tests.

    The execer is needed by can_compile and ends_with_colon_token.
    """
    mock_execer = MagicMock()
    mock_execer.compile = MagicMock()
    mock_execer.parser = MagicMock()
    mock_execer.parser.lexer = MagicMock()
    return patch.object(xonsh.built_ins.XSH, "execer", mock_execer)


def _mock_xsh_full():
    """Create a context manager that mocks both XSH.env and XSH.execer."""
    return patch.object(xonsh.built_ins.XSH, "env", {"INDENT": "    "}), \
           patch.object(xonsh.built_ins.XSH, "execer", MagicMock())


class TestCarriageReturnPartialString:
    """Tests for carriage_return handling of unclosed quotes (partial strings)."""

    def _make_mock_buffer(self, text):
        """Create a mock buffer with the given text and cursor at end."""
        mock_buffer = MagicMock()
        mock_doc = MagicMock()
        mock_doc.text = text
        mock_doc.current_line = text.rstrip("\n")
        mock_doc.current_line_after_cursor = ""
        mock_doc.current_line_before_cursor = text.rstrip("\n")
        mock_doc.on_first_line = True
        mock_doc.line_count = 1
        mock_doc.find_next_word_beginning.return_value = None
        mock_buffer.document = mock_doc
        return mock_buffer, mock_doc

    def test_carriage_return_submits_unclosed_single_quote(self):
        """T'es la? with unclosed ' should call validate_and_handle.

        can_compile returns (True, True) for SyntaxError, meaning the line
        should be submitted for NLP routing.
        """
        from assistant.ptk_shell.bindings import carriage_return

        mock_buffer, mock_doc = self._make_mock_buffer("T'es la?")
        mock_cli = MagicMock()

        # check_for_partial_string detects the unclosed '
        with patch(
            "assistant.ptk_shell.bindings.check_for_partial_string",
            return_value=(1, None, "'"),
        ):
            with _mock_xsh_execer():
                with _mock_xsh_env():
                    carriage_return(mock_buffer, mock_cli)

        mock_buffer.validate_and_handle.assert_called_once()
        mock_buffer.newline.assert_not_called()

    def test_carriage_return_submits_unclosed_double_quote(self):
        """"hello with unclosed " should call validate_and_handle."""
        from assistant.ptk_shell.bindings import carriage_return

        mock_buffer, mock_doc = self._make_mock_buffer('"hello')
        mock_cli = MagicMock()

        with patch(
            "assistant.ptk_shell.bindings.check_for_partial_string",
            return_value=(0, None, '"'),
        ):
            with _mock_xsh_execer():
                with _mock_xsh_env():
                    carriage_return(mock_buffer, mock_cli)

        mock_buffer.validate_and_handle.assert_called_once()
        mock_buffer.newline.assert_not_called()

    def test_carriage_return_submits_cest_quoi(self):
        """c'est quoi with unclosed ' should call validate_and_handle."""
        from assistant.ptk_shell.bindings import carriage_return

        mock_buffer, mock_doc = self._make_mock_buffer("c'est quoi")
        mock_cli = MagicMock()

        with patch(
            "assistant.ptk_shell.bindings.check_for_partial_string",
            return_value=(1, None, "'"),
        ):
            with _mock_xsh_execer():
                with _mock_xsh_env():
                    carriage_return(mock_buffer, mock_cli)

        mock_buffer.validate_and_handle.assert_called_once()
        mock_buffer.newline.assert_not_called()

    def test_carriage_return_closed_quote_submits(self):
        """Closed quote 'hello' should NOT trigger in_partial_string branch.
        Since 'hello' is valid xonsh, can_compile returns (True, False) and
        validate_and_handle is called via the else branch."""
        from assistant.ptk_shell.bindings import carriage_return

        mock_buffer, mock_doc = self._make_mock_buffer("'hello'")
        mock_cli = MagicMock()

        # Closed quote: check_for_partial_string returns (start, end, quote)
        with patch(
            "assistant.ptk_shell.bindings.check_for_partial_string",
            return_value=(0, 7, "'"),
        ):
            with patch(
                "assistant.ptk_shell.bindings.can_compile",
                return_value=(True, False),
            ):
                with _mock_xsh_execer():
                    with _mock_xsh_env():
                        carriage_return(mock_buffer, mock_cli)

        # validate_and_handle is called via the else branch (can_compile=True)
        mock_buffer.validate_and_handle.assert_called_once()
        mock_buffer.newline.assert_not_called()

    def test_carriage_return_newline_on_not_first_line(self):
        """Not on first line with non-blank line should insert newline."""
        from assistant.ptk_shell.bindings import carriage_return

        mock_buffer, mock_doc = self._make_mock_buffer("line1\nline2")
        mock_doc.on_first_line = False
        mock_cli = MagicMock()

        with patch(
            "assistant.ptk_shell.bindings.check_for_partial_string",
            return_value=(None, None, None),
        ):
            carriage_return(mock_buffer, mock_cli)

        mock_buffer.newline.assert_called_once()

    def test_carriage_return_newline_on_colon_end(self):
        """Line ending with colon should insert newline with indent."""
        from assistant.ptk_shell.bindings import carriage_return

        mock_buffer, mock_doc = self._make_mock_buffer("if True:")
        mock_cli = MagicMock()

        with patch(
            "assistant.ptk_shell.bindings.check_for_partial_string",
            return_value=(None, None, None),
        ):
            with patch(
                "assistant.ptk_shell.bindings.ends_with_colon_token",
                return_value=True,
            ):
                carriage_return(mock_buffer, mock_cli)

        mock_buffer.newline.assert_called_once()
        mock_buffer.insert_text.assert_called_once()

    def test_carriage_return_newline_on_line_continuation(self):
        """Line ending with backslash should insert newline."""
        from assistant.ptk_shell.bindings import carriage_return

        mock_buffer, mock_doc = self._make_mock_buffer("echo hello \\")
        mock_cli = MagicMock()

        with patch(
            "assistant.ptk_shell.bindings.check_for_partial_string",
            return_value=(None, None, None),
        ):
            with patch(
                "assistant.ptk_shell.bindings.get_line_continuation",
                return_value="\\",
            ):
                carriage_return(mock_buffer, mock_cli)

        mock_buffer.newline.assert_called_once()

    def test_carriage_return_validate_on_first_line_can_compile(self):
        """Valid xonsh on first line should call validate_and_handle."""
        from assistant.ptk_shell.bindings import carriage_return

        mock_buffer, mock_doc = self._make_mock_buffer("echo hello")
        mock_cli = MagicMock()

        with patch(
            "assistant.ptk_shell.bindings.check_for_partial_string",
            return_value=(None, None, None),
        ):
            with patch(
                "assistant.ptk_shell.bindings.can_compile",
                return_value=(True, False),
            ):
                with _mock_xsh_execer():
                    with _mock_xsh_env():
                        carriage_return(mock_buffer, mock_cli)

        mock_buffer.validate_and_handle.assert_called_once()


class TestCarriageReturnCanCompile:
    """Tests for carriage_return can_compile logic.

    Note: can_compile now returns a tuple (can_compile, is_syntax_error).
    - (True, False): valid xonsh code — submit
    - (True, True): SyntaxError — submit for NLP routing
    - (False, False): other compilation error — insert newline (rare)
    """

    def _make_mock_buffer(self, text):
        """Create a mock buffer with the given text and cursor at end."""
        mock_buffer = MagicMock()
        mock_doc = MagicMock()
        mock_doc.text = text
        mock_doc.current_line = text.rstrip("\n")
        mock_doc.current_line_after_cursor = ""
        mock_doc.current_line_before_cursor = text.rstrip("\n")
        mock_doc.on_first_line = True
        mock_doc.line_count = 1
        mock_doc.find_next_word_beginning.return_value = None
        mock_buffer.document = mock_doc
        return mock_buffer, mock_doc

    def test_carriage_return_submits_syntax_error_first_line(self):
        """Natural language on first line with SyntaxError should submit for NLP."""
        from assistant.ptk_shell.bindings import carriage_return

        mock_buffer, mock_doc = self._make_mock_buffer("T'es la?")
        mock_cli = MagicMock()

        with patch(
            "assistant.ptk_shell.bindings.check_for_partial_string",
            return_value=(None, None, None),
        ):
            with patch(
                "assistant.ptk_shell.bindings.can_compile",
                return_value=(True, True),  # SyntaxError case
            ):
                with _mock_xsh_execer():
                    with _mock_xsh_env():
                        carriage_return(mock_buffer, mock_cli)

        mock_buffer.validate_and_handle.assert_called_once()
        mock_buffer.newline.assert_not_called()

    def test_carriage_return_newline_other_error_not_first_line(self):
        """Other compilation error on non-first line should insert newline."""
        from assistant.ptk_shell.bindings import carriage_return

        mock_buffer, mock_doc = self._make_mock_buffer("line1\nT'es la?")
        mock_doc.on_first_line = False
        mock_cli = MagicMock()

        with patch(
            "assistant.ptk_shell.bindings.check_for_partial_string",
            return_value=(None, None, None),
        ):
            with patch(
                "assistant.ptk_shell.bindings.can_compile",
                return_value=(False, False),  # Other error case
            ):
                with _mock_xsh_env():
                    carriage_return(mock_buffer, mock_cli)

        mock_buffer.newline.assert_called_once()
        mock_buffer.validate_and_handle.assert_not_called()


class TestIsBlank:
    """Tests for the _is_blank helper."""

    def test_is_blank_empty_string(self):
        from assistant.ptk_shell.bindings import _is_blank
        assert _is_blank("") is True

    def test_is_blank_whitespace_only(self):
        from assistant.ptk_shell.bindings import _is_blank
        assert _is_blank("   ") is True
        assert _is_blank("\t") is True

    def test_is_blank_with_content(self):
        from assistant.ptk_shell.bindings import _is_blank
        assert _is_blank("hello") is False
        assert _is_blank(" hello ") is False


class TestLoadAssistantEmacsBindings:
    """Tests for load_assistant_emacs_bindings removing Enter handlers.

    Note: load_assistant_emacs_bindings wraps load_emacs_shift_selection_bindings,
    which only contains shift-selection bindings (not the full emacs set).
    The full emacs bindings (Ctrl-A, Ctrl-E, etc.) come from the PromptSession's
    default key bindings via ptk_bindings in load_assistant_bindings.
    """

    def test_no_newline_handler_for_enter_string(self):
        """load_assistant_emacs_bindings should NOT contain _newline for 'enter'."""
        from assistant.ptk_shell.bindings import load_assistant_emacs_bindings
        from prompt_toolkit.keys import Keys

        bindings = load_assistant_emacs_bindings()

        # Check for 'enter' string bindings
        enter_bindings = list(bindings.get_bindings_for_keys(("enter",)))
        for b in enter_bindings:
            handler_name = getattr(b.handler, "__name__", "")
            assert handler_name != "_newline", (
                f"_newline handler should be removed but found with keys={b.keys}"
            )

    def test_no_newline_handler_for_control_m(self):
        """load_assistant_emacs_bindings should NOT contain _newline for ControlM."""
        from assistant.ptk_shell.bindings import load_assistant_emacs_bindings
        from prompt_toolkit.keys import Keys

        bindings = load_assistant_emacs_bindings()

        controlm_bindings = list(bindings.get_bindings_for_keys((Keys.ControlM,)))
        for b in controlm_bindings:
            handler_name = getattr(b.handler, "__name__", "")
            assert handler_name != "_newline", (
                f"_newline handler should be removed but found for ControlM"
            )

    def test_no_newline_handler_for_control_j(self):
        """load_assistant_emacs_bindings should NOT contain _newline for ControlJ."""
        from assistant.ptk_shell.bindings import load_assistant_emacs_bindings
        from prompt_toolkit.keys import Keys

        bindings = load_assistant_emacs_bindings()

        controlj_bindings = list(bindings.get_bindings_for_keys((Keys.ControlJ,)))
        for b in controlj_bindings:
            handler_name = getattr(b.handler, "__name__", "")
            assert handler_name != "_newline", (
                f"_newline handler should be removed but found for ControlJ"
            )

    def test_shift_selection_bindings_preserved(self):
        """load_assistant_emacs_bindings should preserve shift-selection bindings."""
        from assistant.ptk_shell.bindings import load_assistant_emacs_bindings
        from prompt_toolkit.keys import Keys

        bindings = load_assistant_emacs_bindings()

        # Shift-Left should be preserved
        shift_left_bindings = list(bindings.get_bindings_for_keys((Keys.ShiftLeft,)))
        assert len(shift_left_bindings) > 0, "Shift-Left binding should be preserved"

        # Shift-Right should be preserved
        shift_right_bindings = list(bindings.get_bindings_for_keys((Keys.ShiftRight,)))
        assert len(shift_right_bindings) > 0, "Shift-Right binding should be preserved"

    def test_shift_selection_yank_preserved(self):
        """load_assistant_emacs_bindings should preserve shift-selection yank."""
        from assistant.ptk_shell.bindings import load_assistant_emacs_bindings
        from prompt_toolkit.keys import Keys

        bindings = load_assistant_emacs_bindings()

        # Ctrl-Y in shift selection mode should be preserved
        ctrl_y_bindings = list(bindings.get_bindings_for_keys((Keys.ControlY,)))
        assert len(ctrl_y_bindings) > 0, "Ctrl-Y (shift-selection yank) binding should be preserved"


class TestLoadAssistantBindingsEnterHandlers:
    """Tests for load_assistant_bindings Enter handler registration."""

    def test_multiline_carriage_return_registered(self):
        """load_assistant_bindings should register multiline_carriage_return."""
        from assistant.ptk_shell.bindings import load_assistant_bindings
        from prompt_toolkit.keys import Keys
        from prompt_toolkit.shortcuts.prompt import PromptSession

        ps = PromptSession()
        bindings = load_assistant_bindings(ps.app.key_bindings)

        controlm_bindings = list(bindings.get_bindings_for_keys((Keys.ControlM,)))
        handler_names = [getattr(b.handler, "__name__", "") for b in controlm_bindings]
        assert "multiline_carriage_return" in handler_names, (
            "multiline_carriage_return should be registered for ControlM"
        )

    def test_no_debug_enter_capture(self):
        """load_assistant_bindings should NOT register _debug_enter_capture (removed)."""
        from assistant.ptk_shell.bindings import load_assistant_bindings
        from prompt_toolkit.keys import Keys
        from prompt_toolkit.shortcuts.prompt import PromptSession

        ps = PromptSession()
        bindings = load_assistant_bindings(ps.app.key_bindings)

        controlm_bindings = list(bindings.get_bindings_for_keys((Keys.ControlM,)))
        handler_names = [getattr(b.handler, "__name__", "") for b in controlm_bindings]
        assert "_debug_enter_capture" not in handler_names, (
            "_debug_enter_capture should NOT be registered"
        )

    def test_xonsh_carriage_return_not_included(self):
        """load_assistant_bindings should NOT include xonsh's carriage_return."""
        from assistant.ptk_shell.bindings import load_assistant_bindings
        from prompt_toolkit.keys import Keys
        from prompt_toolkit.shortcuts.prompt import PromptSession

        ps = PromptSession()
        bindings = load_assistant_bindings(ps.app.key_bindings)

        controlm_bindings = list(bindings.get_bindings_for_keys((Keys.ControlM,)))
        handler_names = [getattr(b.handler, "__name__", "") for b in controlm_bindings]
        # Our multiline_carriage_return is from assistant.ptk_shell.bindings
        # xonsh's is from xonsh.shells.ptk_shell.key_bindings
        # We should only have our own
        for b in controlm_bindings:
            handler_name = getattr(b.handler, "__name__", "")
            if handler_name == "multiline_carriage_return":
                # Verify it's our handler, not xonsh's
                assert b.handler.__module__ == "assistant.ptk_shell.bindings", (
                    "multiline_carriage_return should be from assistant module"
                )
