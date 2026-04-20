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
            "assistant.ptk_shell.shell.AssistantShell",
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
            "RAISE_SUBPROC_ERROR": True,
            "XONSH_APPEND_NEWLINE": True,
            "XONSH_AUTOPAIR": True,
            "COMPLETIONS_CONFIRM": True,
            "TITLE": "{user}@{hostname}: {cwd}",
        }
        mock_xsh = _make_mock_xsh(shell=wrapper, env=mock_env)
        mod = _load_xontrib(mock_xsh)
        with patch("assistant.ptk_shell.shell.AssistantShell") as MockShell:
            MockShell.return_value = MagicMock()
            mod._load_xontrib_(mock_xsh)

        assert mock_env["RAISE_SUBPROC_ERROR"] is False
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
        with patch("assistant.ptk_shell.shell.AssistantShell") as MockShell:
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
            "assistant.ptk_shell.shell.AssistantShell",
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
            "assistant.ptk_shell.shell.AssistantShell",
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
            "RAISE_SUBPROC_ERROR": False,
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

        assert mock_env["RAISE_SUBPROC_ERROR"] is True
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
