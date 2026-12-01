"""Regression tests: builtin command output (including ``say``) always ends with exactly one trailing newline.

The ``say`` builtin must render its output ending with a single trailing newline so the
user never needs to append ``\\n`` manually. Manual trailing whitespace is stripped before
rendering (``synthesize_speech``), so a user-supplied ``\\n`` is harmless and never produces a
double newline.
"""

from io import StringIO

import pytest


def _single_trailing_newline(output):
    """True when *output* ends with exactly one ``\\n`` (no missing, no doubled)."""
    return output.endswith("\n") and not output.endswith("\n\n")


class TestLogCommandOutputSingleNewline:
    """``AssistantShell.log_command_output`` guarantees a single trailing newline."""

    def _shell(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import (
            AssistantShell,
        )

        # Construct without __init__ (no xonsh bootstrap); attach a buffered console.
        shell = object.__new__(AssistantShell)
        from rich.console import Console

        shell._console = Console(file=StringIO(), width=80)
        return shell

    def test_interactive_path_ends_with_single_newline(self):
        shell = self._shell()
        shell._is_interactive_tty = lambda: True  # force the Rich render branch
        shell.log_command_output("hello world")
        # Capture what the buffered console rendered.
        out = shell.console.file.getvalue()
        assert _single_trailing_newline(out)

    def test_noninteractive_path_ends_with_single_newline(self):
        shell = self._shell()
        shell._is_interactive_tty = lambda: False  # force the plain print branch
        import sys

        captured = StringIO()
        old_stdout = sys.stdout
        sys.stdout = captured
        try:
            shell.log_command_output("hello world")
        finally:
            sys.stdout = old_stdout
        assert _single_trailing_newline(captured.getvalue())


class TestSynthesizeSpeechStripsTrailingWhitespace:
    """``synthesize_speech`` rstrips the utterance so a manual trailing newline is harmless."""

    def test_trailing_newline_stripped_before_render(self, monkeypatch):
        from types import SimpleNamespace

        from xonsh.built_ins import XSH

        captured = {}

        class Shell:
            kernel_interface = SimpleNamespace(is_tts=True)

            def say(self, text):
                captured["text"] = text

            def log_command_output(self, content):
                captured["content"] = content

        monkeypatch.setattr(XSH, "shell", SimpleNamespace(shell=Shell()))
        from assistant.shell.extra.command.util import synthesize_speech

        # User appends a trailing newline manually; it must be stripped before render.
        assert synthesize_speech(["hello", "world", "\n"]) == 0
        assert captured["text"] == "hello world"
        assert captured["content"] == "hello world"
