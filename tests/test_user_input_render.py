"""Conversational display: Markdown rendering + distinct, configurable colours.

Regression under test: ``log_user_input`` used to print a *literal* ``>`` prefix
as plain text (``Text(f"> {text}")``) instead of rendering the input as Markdown.
Both ``log_user_input`` and ``log_response`` must render their content as Markdown
and use distinct colours driven by ``ASSISTANT_USER_COLOR`` /
``ASSISTANT_ASSISTANT_COLOR``.

The real methods are bound onto a lightweight fake shell with a recording console,
so we can assert on the renderables and styles without booting prompt_toolkit /
xonsh or depending on terminal colour emission.
"""

import pytest

from assistant.display import DisplayConfig, get_display_config, reset_display_config
from assistant.shell.core.interface.user.prompt.toolkit.shell import AssistantShell


@pytest.fixture(autouse=True)
def _reset_config():
    reset_display_config()
    yield
    reset_display_config()


class _RecordingConsole:
    """Records every renderable handed to ``print`` (no terminal needed)."""

    def __init__(self):
        self.printed = []

    def print(self, *args, **kwargs):
        self.printed.append((args, kwargs))


class _FakeShell:
    """Minimal stand-in exposing only what the display methods touch."""

    def __init__(self):
        self.console = _RecordingConsole()

    # Bind the real implementations under test.
    _get_term_width = AssistantShell._get_term_width
    _print_separator = AssistantShell._print_separator
    _print_rule = AssistantShell._print_rule
    log_user_input = AssistantShell.log_user_input
    log_response = AssistantShell.log_response
    _erase_prompt_and_buffer = lambda self: None

    def renderables(self):
        return [a for args, _ in self.console.printed for a in args]

    def body_renderable(self):
        """The renderable carrying the spoken text (the box frame is plain Text)."""
        from rich.markdown import Markdown
        from rich.styled import Styled

        for r in self.renderables():
            if isinstance(r, (Markdown, Styled)):
                return r
        return None


class TestUserInputRendersMarkdown:
    def test_body_is_markdown_not_plain_text(self):
        shell = _FakeShell()
        shell.log_user_input("**bold** hello", username="Waser")
        body = shell.body_renderable()
        from rich.markdown import Markdown
        from rich.styled import Styled

        inner = body.renderable if isinstance(body, Styled) else body
        assert isinstance(inner, Markdown)  # rendered as Markdown, not Text("> ...")

    def test_no_literal_blockquote_prefix(self):
        shell = _FakeShell()
        shell.log_user_input("plain query text", username="Waser")
        from rich.text import Text

        for r in shell.renderables():
            if isinstance(r, Text):
                assert not r.plain.lstrip().startswith("> ")

    def test_empty_text_prints_nothing(self):
        shell = _FakeShell()
        shell.log_user_input("", username="Waser")
        assert shell.renderables() == []


class TestAssistantResponseRendersMarkdown:
    def test_body_is_markdown(self):
        shell = _FakeShell()
        shell.log_response("Here is **bold** text.")
        from rich.markdown import Markdown

        assert isinstance(shell.body_renderable(), Markdown)


class TestDistinctConfigurableColors:
    def test_defaults_are_distinct(self):
        dc = DisplayConfig()
        assert dc.user_color != dc.assistant_color

    def test_user_color_override(self, monkeypatch):
        monkeypatch.setenv("ASSISTANT_USER_COLOR", "magenta")
        reset_display_config()
        assert get_display_config().user_color == "magenta"

    def test_assistant_color_override(self, monkeypatch):
        monkeypatch.setenv("ASSISTANT_ASSISTANT_COLOR", "green")
        reset_display_config()
        assert get_display_config().assistant_color == "green"

    def _styles(self, shell):
        return [str(getattr(r, "style", "")) for r in shell.renderables()]

    def test_user_box_uses_user_color(self, monkeypatch):
        monkeypatch.setenv("ASSISTANT_USER_COLOR", "magenta")
        reset_display_config()
        shell = _FakeShell()
        shell.log_user_input("hello", username="Waser")
        assert any("magenta" in s for s in self._styles(shell))

    def test_assistant_box_uses_assistant_color(self, monkeypatch):
        monkeypatch.setenv("ASSISTANT_ASSISTANT_COLOR", "green")
        reset_display_config()
        shell = _FakeShell()
        shell.log_response("hello")
        assert any("green" in s for s in self._styles(shell))

    def test_as_dict_includes_new_colors(self):
        d = DisplayConfig().as_dict()
        assert "ASSISTANT_USER_COLOR" in d
        assert "ASSISTANT_ASSISTANT_COLOR" in d
        # Regression: query_style must not be dropped from as_dict.
        assert "ASSISTANT_QUERY_STYLE" in d
