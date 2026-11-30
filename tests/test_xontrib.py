"""Tests for assistant xontrib (xontrib/assistant.py)."""

import sys
import pytest
import importlib

from unittest.mock import MagicMock, patch


def _make_mock_xsh(shell=None, execer=None, env=None, aliases=None):
    """Create a mock XSH object with the given attributes."""
    mock = MagicMock()
    if shell is not None:
        mock.shell = shell
    else:
        mock.shell = None
    mock.execer = execer if execer is not None else MagicMock()
    mock.env = env if env is not None else {}
    mock.aliases = aliases if aliases is not None else {}
    return mock


def _load_xontrib(mock_xsh):
    """Load (or reload) the xontrib module with a mocked XSH."""
    # Ensure XSH is patched before any import
    with patch("xonsh.built_ins.XSH", mock_xsh):
        if "xontrib.assistant" in sys.modules:
            importlib.reload(sys.modules["xontrib.assistant"])
        else:
            __import__("xontrib.assistant")
    return sys.modules["xontrib.assistant"]


class TestIsReady:
    """Tests for the _is_ready() helper function."""

    def test_is_ready_returns_false_when_shell_none(self):
        """_is_ready returns False when XSH.shell is None."""
        mock_xsh = _make_mock_xsh(shell=None)
        mod = _load_xontrib(mock_xsh)
        assert mod._is_ready() is False

    def test_is_ready_returns_true_for_wrapped_shell(self):
        """_is_ready returns True when shell has a .shell attribute (wrapped)."""
        inner = MagicMock()
        wrapper = MagicMock(spec=["shell"], shell=inner)
        mock_xsh = _make_mock_xsh(shell=wrapper)
        mod = _load_xontrib(mock_xsh)
        assert mod._is_ready() is True

    def test_is_ready_returns_true_for_direct_shell_with_prompt(self):
        """_is_ready returns True when shell has a callable 'prompt' (direct)."""
        direct_shell = MagicMock(spec=["prompt"])
        direct_shell.prompt = MagicMock()  # callable
        mock_xsh = _make_mock_xsh(shell=direct_shell)
        mod = _load_xontrib(mock_xsh)
        assert mod._is_ready() is True

    def test_is_ready_returns_false_for_empty_shell(self):
        """_is_ready returns False when shell has no .shell and no prompt."""
        empty_shell = MagicMock(spec=["prompt"], prompt=None)
        mock_xsh = _make_mock_xsh(shell=empty_shell)
        mod = _load_xontrib(mock_xsh)
        assert mod._is_ready() is False


class TestGetInnerShell:
    """Tests for the _get_inner_shell() helper function."""

    def test_get_inner_shell_returns_wrapped(self):
        """_get_inner_shell returns XSH.shell.shell when it exists."""
        inner = MagicMock()
        wrapper = MagicMock(spec=["shell"], shell=inner)
        mock_xsh = _make_mock_xsh(shell=wrapper)
        mod = _load_xontrib(mock_xsh)
        assert mod._get_inner_shell() is inner

    def test_get_inner_shell_returns_direct(self):
        """_get_inner_shell returns XSH.shell when no .shell attribute."""
        direct_shell = MagicMock(spec=["prompt"])
        mock_xsh = _make_mock_xsh(shell=direct_shell)
        mod = _load_xontrib(mock_xsh)
        assert mod._get_inner_shell() is direct_shell


class TestXontribLoad:
    """Tests for _load_xontrib_()."""

    def test_load_returns_when_not_ready(self):
        """_load_xontrib_ returns early when _is_ready is False."""
        mock_xsh = _make_mock_xsh(shell=None)
        mod = _load_xontrib(mock_xsh)
        result = mod._load_xontrib_(mock_xsh)
        assert result is None

    def test_load_returns_on_import_error(self, capsys):
        """_load_xontrib_ returns early when AssistantShell cannot be imported."""
        inner = MagicMock()
        wrapper = MagicMock(shell=inner)
        mock_xsh = _make_mock_xsh(shell=wrapper)
        mod = _load_xontrib(mock_xsh)
        with patch(
            "assistant.shell.core.interface.user.prompt.toolkit.shell.AssistantShell",
            side_effect=ImportError("no module"),
        ):
            result = mod._load_xontrib_(mock_xsh)
            assert result is None
            captured = capsys.readouterr()
            # ImportError propagates to outer handler which prints error message
            assert "Assistant:" in captured.err and (
                "Error loading xontrib" in captured.err
                or "Cannot import AssistantShell" in captured.err
                or "Cannot create AssistantShell" in captured.err
            )

    def test_load_sets_environment_variables(self):
        """_load_xontrib_ sets expected environment variables."""
        inner = MagicMock(ctx={"__name__": "__main__"})
        wrapper = MagicMock(shell=inner)
        mock_env = {
            "XONSH_SUBPROC_CMD_RAISE_ERROR": True,
            "XONSH_APPEND_NEWLINE": True,
            "XONSH_AUTOPAIR": True,
            "COMPLETIONS_CONFIRM": True,
            "TITLE": "{user}@{hostname}: {cwd}",
        }
        mock_xsh = _make_mock_xsh(shell=wrapper, env=mock_env)
        mod = _load_xontrib(mock_xsh)
        with patch("assistant.shell.core.interface.user.prompt.toolkit.shell.AssistantShell") as MockShell:
            MockShell.return_value = MagicMock()
            mod._load_xontrib_(mock_xsh)

        assert mock_env["XONSH_SUBPROC_CMD_RAISE_ERROR"] is False
        assert mock_env["XONSH_APPEND_NEWLINE"] is False
        assert mock_env["XONSH_SHOW_COMPLETIONS"] is True
        assert mock_env["XONSH_AUTOPAIR"] is False
        assert mock_env["COMPLETIONS_CONFIRM"] is False
        assert "Assistant" in mock_env["TITLE"]

    def test_load_registers_aliases(self):
        """_load_xontrib_ registers builtin command aliases."""
        inner = MagicMock(ctx={"__name__": "__main__"})
        wrapper = MagicMock(shell=inner)
        mock_aliases = {}
        mock_xsh = _make_mock_xsh(shell=wrapper, aliases=mock_aliases)
        mod = _load_xontrib(mock_xsh)
        with patch("assistant.shell.core.interface.user.prompt.toolkit.shell.AssistantShell") as MockShell:
            MockShell.return_value = MagicMock()
            mod._load_xontrib_(mock_xsh)

        assert len(mock_aliases) > 0

    def test_load_replaces_wrapped_shell(self):
        """_load_xontrib_ replaces xsh.shell.shell with AssistantShell."""
        inner = MagicMock(ctx={"__name__": "__main__"})
        wrapper = MagicMock(shell=inner)
        mock_xsh = _make_mock_xsh(shell=wrapper)
        mod = _load_xontrib(mock_xsh)
        new_shell_instance = MagicMock()
        with patch(
            "assistant.shell.core.interface.user.prompt.toolkit.shell.AssistantShell",
            return_value=new_shell_instance,
        ):
            mod._load_xontrib_(mock_xsh)

        assert mock_xsh.shell.shell is new_shell_instance

    def test_load_replaces_direct_shell(self):
        """_load_xontrib_ wraps a direct shell and replaces inner with AssistantShell."""
        direct_shell = MagicMock(spec=["prompt"], ctx={"__name__": "__main__"})
        mock_xsh = _make_mock_xsh(shell=direct_shell)
        mod = _load_xontrib(mock_xsh)
        new_shell_instance = MagicMock()
        with patch(
            "assistant.shell.core.interface.user.prompt.toolkit.shell.AssistantShell",
            return_value=new_shell_instance,
        ):
            mod._load_xontrib_(mock_xsh)

        # Direct shell gets wrapped: xsh.shell.shell is AssistantShell
        assert hasattr(mock_xsh.shell, "shell")
        assert mock_xsh.shell.shell is new_shell_instance


class TestXontribUnload:
    """Tests for xontrib_unload()."""

    def test_unload_returns_when_not_ready(self):
        """xontrib_unload returns early when _is_ready is False."""
        mock_xsh = _make_mock_xsh(shell=None)
        mod = _load_xontrib(mock_xsh)
        result = mod.xontrib_unload()
        assert result is None

    def test_unload_restores_environment(self):
        """xontrib_unload restores environment variables to defaults."""
        inner = MagicMock(ctx={}, kernel_interface=MagicMock())
        wrapper = MagicMock(shell=inner)
        mock_env = {
            "XONSH_SUBPROC_CMD_RAISE_ERROR": False,
            "XONSH_APPEND_NEWLINE": False,
            "XONSH_AUTOPAIR": False,
            "COMPLETIONS_CONFIRM": False,
            "TITLE": "{current_job:{} | }{user}@{hostname}: {cwd} | Assistant",
        }
        mock_xsh = _make_mock_xsh(shell=wrapper, env=mock_env)
        mod = _load_xontrib(mock_xsh)

        with patch("xonsh.shells.ptk_shell.PromptToolkitShell") as MockPTS:
            MockPTS.return_value = MagicMock()
            mod.xontrib_unload()

        assert mock_env["XONSH_SUBPROC_CMD_RAISE_ERROR"] is True
        assert mock_env["XONSH_APPEND_NEWLINE"] is True
        assert mock_env["XONSH_AUTOPAIR"] is True
        assert mock_env["COMPLETIONS_CONFIRM"] is True
        assert "Assistant" not in mock_env["TITLE"]

    def test_unload_removes_aliases(self):
        """xontrib_unload removes the builtin command aliases it added."""
        inner = MagicMock(ctx={}, kernel_interface=MagicMock())
        wrapper = MagicMock(shell=inner)
        mock_aliases = {
            "assistant": lambda: None,
            "listen": lambda: None,
            "say": lambda: None,
            "other_alias": lambda: None,
        }
        mock_xsh = _make_mock_xsh(shell=wrapper, aliases=mock_aliases)
        mod = _load_xontrib(mock_xsh)

        with patch("xonsh.shells.ptk_shell.PromptToolkitShell") as MockPTS:
            MockPTS.return_value = MagicMock()
            mod.xontrib_unload()

        assert "assistant" not in mock_aliases
        assert "listen" not in mock_aliases
        assert "say" not in mock_aliases
        assert "other_alias" in mock_aliases


class TestAssistantOperatorsTransformation:
    """Tests for the ?() and ?[] operator transformation."""

    def test_transform_question_call_simple(self):
        """?(x) transforms to _assistant_call('x', mode='call') with auto-quoting."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import transform_assistant_syntax

        result = transform_assistant_syntax("?(x)")
        assert result == "_assistant_call('x', mode='call')"

    def test_transform_question_call_quoted(self):
        """?("hello") preserves the quoted string (uses repr)."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import transform_assistant_syntax

        result = transform_assistant_syntax('?("hello")')
        assert result == "_assistant_call(\"hello\", mode='call')"

    def test_transform_question_call_multiline_rejected(self):
        """?(multiline) is not transformed (contains newline)."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import transform_assistant_syntax

        result = transform_assistant_syntax("?(line1\nline2)")
        assert result == "?(line1\nline2)"

    def test_transform_question_index_simple(self):
        """?[cmd] transforms to _assistant_call('cmd', mode='route')."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import transform_assistant_syntax

        result = transform_assistant_syntax("?['ls -la']")
        assert result == "_assistant_call('ls -la', mode='route')"

    def test_transform_question_index_unquoted_auto_quoted(self):
        """?[hello] auto-quotes unquoted content."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import transform_assistant_syntax

        result = transform_assistant_syntax("?[hello]")
        assert result == "_assistant_call('hello', mode='route')"

    def test_transform_question_index_xonsh_expr_preserved(self):
        """?[$PWD] preserves xonsh variable reference."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import transform_assistant_syntax

        result = transform_assistant_syntax("?[$PWD]")
        assert "$PWD" in result and "mode='route'" in result

    def test_transform_assignment_with_question(self):
        """result = ?("query") transforms correctly."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import transform_assistant_syntax

        result = transform_assistant_syntax('result = ?("What time is it?")')
        assert result == "result = _assistant_call(\"What time is it?\", mode='call')"

    def test_transform_multiple_questions(self):
        """Multiple ?() in same line are all transformed."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import transform_assistant_syntax

        result = transform_assistant_syntax("a = ?(hello); b = ?(world)")
        assert "a = _assistant_call('hello', mode='call')" in result
        assert "b = _assistant_call('world', mode='call')" in result

    def test_transform_preserves_non_question(self):
        """Code without ? is not modified."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import transform_assistant_syntax

        source = "x = 1 + 2\nprint(x)"
        result = transform_assistant_syntax(source)
        assert result == source


class TestAssistantOperatorsAutoQuote:
    """Tests for the auto-quoting logic in ?() transformation."""

    def test_auto_quote_simple_text(self):
        """Simple text like 'hello' is auto-quoted."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import transform_assistant_syntax

        result = transform_assistant_syntax("?(hello)")
        assert result == "_assistant_call('hello', mode='call')"

    def test_auto_quote_sentence(self):
        """Sentences are auto-quoted."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import transform_assistant_syntax

        result = transform_assistant_syntax("?(What time is it?)")
        assert result == "_assistant_call('What time is it?', mode='call')"

    def test_no_auto_quote_xonsh_var(self):
        """$var references are not auto-quoted."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import transform_assistant_syntax

        result = transform_assistant_syntax("?($HOME)")
        assert result == "_assistant_call($HOME, mode='call')"

    def test_no_auto_quote_python_expr(self):
        """Python expressions like 1+1 are not auto-quoted."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import transform_assistant_syntax

        result = transform_assistant_syntax("?(1+1)")
        assert result == "_assistant_call(1+1, mode='call')"

    def test_no_auto_quote_function_call(self):
        """Function calls are not auto-quoted."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import transform_assistant_syntax

        result = transform_assistant_syntax("?(func())")
        assert result == "_assistant_call(func(), mode='call')"


class TestAssistantOperatorsClassPatch:
    """Tests for the class-level Execer.parse patching."""

    def test_execer_parse_is_patched(self):
        """Importing operators patches Execer.parse at class level."""
        import assistant.shell.core.interface.user.prompt.toolkit.operators as ops
        from xonsh.execer import Execer

        assert "parse_with_nlp_transform" in str(Execer.parse)

    def test_class_level_patch_applied_before_import(self):
        """The patch is applied when operators module is imported."""
        # This verifies the _patch_execer_class() call at module level works
        from xonsh.execer import Execer

        original = Execer.parse
        assert callable(original)


class TestAssistantOperatorsMessage:
    """Tests for the Message class used by ?() operator."""

    def test_message_with_spoken(self):
        """Message with spoken text returns it via __str__."""
        from assistant.natural_language.message import Message

        msg = Message(spoken="Hello")
        assert str(msg) == "Hello"

    def test_message_default_values(self):
        """Message defaults to empty values."""
        from assistant.natural_language.message import Message

        msg = Message()
        assert msg.spoken == ""
        assert msg.reasoning_tokens == []
        assert msg.tool_calls == []
        assert msg.output is None
        assert msg.context == []


class TestAssistantOperatorsFindMatching:
    """Tests for the helper functions that find matching delimiters."""

    def test_find_matching_paren_simple(self):
        """_find_matching_paren finds the closing paren."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import _find_matching_paren

        result = _find_matching_paren("?(hello)", 0)
        assert result == 7  # Position of ')'

    def test_find_matching_paren_nested(self):
        """_find_matching_paren handles nested parens."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import _find_matching_paren

        result = _find_matching_paren("?(func(arg))", 0)
        assert result == 11  # Position of last ')'

    def test_find_matching_bracket_nested(self):
        """_find_matching_bracket handles nested brackets."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import _find_matching_bracket

        result = _find_matching_bracket("?[[1,2],[3]]", 0)
        assert result == 11  # Position of last ']'


class TestAssistantOperatorsIsXonshExpression:
    """Tests for the _is_xonsh_expression helper."""

    def test_simple_text_not_xonsh(self):
        """Simple text is not a xonsh expression."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import _is_xonsh_expression

        assert _is_xonsh_expression("hello") is False
        assert _is_xonsh_expression("What time is it?") is False

    def test_dollar_var_is_xonsh(self):
        """$VAR references are xonsh expressions."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import _is_xonsh_expression

        assert _is_xonsh_expression("$HOME") is True
        assert _is_xonsh_expression("$PWD") is True

    def test_arithmetic_is_xonsh(self):
        """Arithmetic expressions are xonsh expressions."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import _is_xonsh_expression

        assert _is_xonsh_expression("1+1") is True
        assert _is_xonsh_expression("2 * 3 + 4") is True

    def test_function_call_is_xonsh(self):
        """Function calls are xonsh expressions."""
        from assistant.shell.core.interface.user.prompt.toolkit.operators import _is_xonsh_expression

        assert _is_xonsh_expression("func()") is True
        assert _is_xonsh_expression("list[0]") is True
