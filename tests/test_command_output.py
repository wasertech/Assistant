"""Context-dependent rendering of builtin command output.

``AssistantShell.log_command_output`` renders Rich markdown only inside an
interactive Assistant session attached to a real terminal; from the agent's
tool capture or an external shell/pipe (assistant.main CLI) it falls back to
plain stdout so the output stays machine-consumable (redirect_stdout-capturable).
"""

import io
import sys

from rich.console import Console
from xonsh.built_ins import XSH

from assistant.shell.core.builtin.util import _log_output
from assistant.shell.core.interface.user.prompt.toolkit.shell import AssistantShell

CONTENT = "# Title\n\ntext"


class _MinimalShell(AssistantShell):
    """AssistantShell without REPL setup — just enough to test output rendering."""

    def __init__(self):
        self._console = Console(record=True, width=80, file=io.StringIO())


def _set_env(monkeypatch, interactive):
    monkeypatch.setattr(XSH, "env", {"XONSH_INTERACTIVE": interactive})


def _set_tty(monkeypatch, tty):
    monkeypatch.setattr(sys.stdout, "isatty", lambda: tty)


class TestLogCommandOutput:
    def test_interactive_tty_renders_rich_markdown(self, monkeypatch, capsys):
        _set_env(monkeypatch, True)
        _set_tty(monkeypatch, True)
        shell = _MinimalShell()

        shell.log_command_output(CONTENT)

        assert capsys.readouterr().out == ""
        rendered = shell.console.export_text()
        assert "Title" in rendered and "text" in rendered
        assert "# Title" not in rendered  # markdown heading consumed, not echoed raw
        assert "Assistant" not in rendered  # command result: no response banner

    def test_interactive_but_captured_is_plain(self, monkeypatch, capsys):
        _set_env(monkeypatch, True)
        _set_tty(monkeypatch, False)  # agent tool capture / piped output
        shell = _MinimalShell()

        shell.log_command_output(CONTENT)

        assert capsys.readouterr().out == CONTENT + "\n"
        assert shell.console.export_text() == ""

    def test_non_interactive_tty_is_plain(self, monkeypatch, capsys):
        _set_env(monkeypatch, False)  # external shell invoking assistant.main on a terminal
        _set_tty(monkeypatch, True)
        shell = _MinimalShell()

        shell.log_command_output(CONTENT)

        assert capsys.readouterr().out == CONTENT + "\n"
        assert shell.console.export_text() == ""

    def test_empty_content_stays_plain(self, monkeypatch, capsys):
        _set_env(monkeypatch, True)
        _set_tty(monkeypatch, True)
        shell = _MinimalShell()

        shell.log_command_output("")

        assert capsys.readouterr().out == "\n"
        assert shell.console.export_text() == ""


class TestIsInteractiveTty:
    def test_env_none(self, monkeypatch):
        monkeypatch.setattr(XSH, "env", None)
        assert _MinimalShell()._is_interactive_tty() is False

    def test_var_missing(self, monkeypatch):
        _set_env(monkeypatch, False)
        assert _MinimalShell()._is_interactive_tty() is False

    def test_isatty_raises(self, monkeypatch):
        _set_env(monkeypatch, True)

        def _no_isatty():
            raise AttributeError("stream has no isatty")

        monkeypatch.setattr(sys.stdout, "isatty", _no_isatty)
        assert _MinimalShell()._is_interactive_tty() is False


class TestLogOutputFallback:
    def test_shell_without_method_prints_plain(self, capsys):
        class _BareShell:
            pass

        _log_output(_BareShell(), "hello")
        assert capsys.readouterr().out == "hello\n"
