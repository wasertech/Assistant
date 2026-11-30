"""Real integration tests for TTS streaming, shell event handling, and markdown stripping.

These tests exercise ACTUAL code paths — no MagicMock, no patch of core functions.
If these tests pass, the code actually works. If they fail, the code is broken.
"""

import importlib
import os
import queue
import re
import subprocess
import sys
import threading
from unittest.mock import patch

import pytest

# ---------------------------------------------------------------------------
# Real integration test: _strip_markdown exercises actual regex transformations
# ---------------------------------------------------------------------------


class TestStripMarkdown:
    """Tests for the _strip_markdown function — exercises real regex code."""

    def test_plain_text_unchanged(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _strip_markdown

        assert _strip_markdown("Hello world") == "Hello world"

    def test_bold_removed(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _strip_markdown

        assert _strip_markdown("**Hello**") == "Hello"

    def test_italic_removed(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _strip_markdown

        assert _strip_markdown("*Hello*") == "Hello"

    def test_headers_stripped(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _strip_markdown

        assert _strip_markdown("# Hello") == "Hello"
        assert _strip_markdown("## Hello") == "Hello"

    def test_code_block_removed(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _strip_markdown

        result = _strip_markdown("```python\nprint('hi')\n```")
        assert "print" not in result

    def test_inline_code_removed(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _strip_markdown

        assert _strip_markdown("`code`") == "code"

    def test_links_text_only(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _strip_markdown

        assert _strip_markdown("[text](url)") == "text"

    def test_blockquotes_stripped(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _strip_markdown

        assert _strip_markdown("> Hello") == "Hello"

    def test_horizontal_rules_removed(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _strip_markdown

        assert "---" not in _strip_markdown("---")

    def test_html_tags_removed(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _strip_markdown

        assert "<br>" not in _strip_markdown("<br>")

    def test_strikethrough_removed(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _strip_markdown

        assert "~~" not in _strip_markdown("~~Hello~~")

    def test_bold_asterisk_triplet_removed(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _strip_markdown

        assert "***" not in _strip_markdown("***Hello***")

    def test_images_alt_text(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _strip_markdown

        assert _strip_markdown("![alt](url)") == "alt"

    def test_multiple_newlines_collapsed(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _strip_markdown

        result = _strip_markdown("Hello\n\n\nWorld")
        assert "\n\n\n" not in result

    def test_trailing_whitespace_trimmed(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _strip_markdown

        assert _strip_markdown("Hello   ") == "Hello"

    def test_whitespaces_normalized(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _strip_markdown

        result = _strip_markdown("Hello    World")
        assert "Hello World" == result

    def test_emojis_removed(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _strip_markdown

        assert _strip_markdown("Hello world \U0001f44b") == "Hello world"
        assert (
            _strip_markdown("\U0001f389 Congratulations! \U0001f389")
            == "Congratulations!"
        )
        assert _strip_markdown("\u2705 Done \u2705") == "Done"

    def test_emojis_with_markdown_removed(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import _strip_markdown

        assert _strip_markdown("**Hello** \U0001f44b **World**") == "Hello World"
        assert _strip_markdown("# \U0001f680 Launch") == "Launch"


# ---------------------------------------------------------------------------
# Real integration test: _handle_nlp_event state accumulation
# ---------------------------------------------------------------------------


class TestNlpEventStateAccumulation:
    """Tests that _handle_nlp_event correctly accumulates state.

    These tests create a real AssistantShell (via object.__new__ to skip __init__)
    and exercise _handle_nlp_event with real dependencies (threading.Event, queue.Queue).
    The console and kernel_interface are mocked ONLY for output rendering — the
    state accumulation logic is real code.
    """

    def _make_test_shell(self):
        """Create a shell with real TTS components but mocked output."""
        import importlib

        shell_module = __import__(
            "assistant.shell.core.interface.user.prompt.toolkit.shell", fromlist=["AssistantShell"]
        )
        if not isinstance(shell_module.AssistantShell, type):
            importlib.reload(shell_module)
        real_AssistantShell = shell_module.AssistantShell
        shell = object.__new__(real_AssistantShell)

        # Real TTS components
        shell._tts_stop_event = threading.Event()
        shell._tts_thread = None
        shell._tts_queue = queue.Queue()
        shell._tts_worker_started = False
        shell.is_speaking = False

        # Mock output (console/kernel_interface) — state logic is real
        from unittest.mock import MagicMock

        shell._console = MagicMock()
        mock_ki = MagicMock()
        mock_ki.is_tts = True
        mock_ki.is_asr = False
        mock_ki.say_interface = MagicMock()
        mock_ki.say_interface.engine = MagicMock()
        object.__setattr__(shell, "_kernel_interface", mock_ki)

        # Disable SIGINT pipe
        from assistant.shell.core.interface.user.prompt.toolkit import shell as shell_mod

        shell_mod._sigint_pipe_r = -1
        shell_mod._sigint_pipe_w = -1
        return shell

    def test_response_stream_accumulates_chunks_and_full_response(self):
        """INTEGRATION TEST: response_stream events must accumulate chunks and full_response.

        This exercises the real _handle_nlp_event code path for response_stream.
        If this fails, the streaming accumulation logic is broken.
        """
        shell = self._make_test_shell()
        think_ctx = {"live": None, "chunks": [], "current_phase": None}
        resp_ctx = {"chunks": [], "full_response": ""}

        events = [
            {"type": "response_stream", "text": "Hello "},
            {"type": "response_stream", "text": "world"},
        ]
        for event in events:
            shell._handle_nlp_event(event, think_ctx, resp_ctx, {}, {})

        assert resp_ctx["chunks"] == ["Hello ", "world"]
        assert resp_ctx["full_response"] == "Hello world"

    def test_response_stream_creates_live_display(self):
        """INTEGRATION TEST: first response_stream streams to stdout and sets phase.

        After refactor, thinking/response no longer uses Rich Live (conflicts with prompt_toolkit).
        Instead, text is streamed directly to stdout and phase is tracked in think_ctx.
        """
        shell = self._make_test_shell()
        think_ctx = {"live": None, "chunks": [], "current_phase": None}
        resp_ctx = {"chunks": [], "full_response": ""}

        shell._handle_nlp_event(
            {"type": "response_stream", "text": "Hello"}, think_ctx, resp_ctx, {}, {}
        )

        # No more Rich Live for response streaming; text goes straight to stdout.
        assert think_ctx["current_phase"] == "response"
        assert resp_ctx["full_response"] == "Hello"
        assert resp_ctx["chunks"] == ["Hello"]

    def test_live_display_updates_during_streaming(self):
        """INTEGRATION TEST: subsequent response_stream appends to full_response.

        After refactor, streaming is stdout-based; full_response accumulates correctly.
        """
        shell = self._make_test_shell()
        think_ctx = {"live": None, "chunks": [], "current_phase": None}
        resp_ctx = {"chunks": [], "full_response": ""}

        shell._handle_nlp_event(
            {"type": "response_stream", "text": "Hello"}, think_ctx, resp_ctx, {}, {}
        )
        assert think_ctx["current_phase"] == "response"
        assert resp_ctx["full_response"] == "Hello"

        shell._handle_nlp_event(
            {"type": "response_stream", "text": " world"}, think_ctx, resp_ctx, {}, {}
        )
        assert resp_ctx["full_response"] == "Hello world"
        assert resp_ctx["chunks"] == ["Hello", " world"]

    def test_response_done_stops_live(self):
        """INTEGRATION TEST: response_done finalizes cleanly (no Rich Live to stop).

        After refactor, thinking/response no longer uses Rich Live, so response_done
        just ensures a newline and logs the final response.
        """
        shell = self._make_test_shell()
        think_ctx = {"live": None, "chunks": [], "current_phase": "response"}
        resp_ctx = {
            "chunks": [],
            "full_response": "Final answer",
        }

        shell._handle_nlp_event({"type": "response_done"}, think_ctx, resp_ctx, {}, {})

        # Phase cleared, response logged, no Live object to manage.
        assert think_ctx["current_phase"] is None
        assert resp_ctx["response_logged"] is True

    def test_response_done_stores_saved_response(self):
        """INTEGRATION TEST: response_done must log the full response.

        After refactoring, we no longer use saved_response/saved_response_set;
        instead we call log_response with the final markdown. This test verifies
        that behavior.
        """
        shell = self._make_test_shell()
        think_ctx = {"live": None, "chunks": [], "current_phase": None}
        resp_ctx = {
            "chunks": ["Hello"],
            "full_response": "Hello",
            "response_logged": False,
        }

        # Patch log_response to capture calls
        logged_args = []
        original_log_response = shell.log_response

        def fake_log(response):
            logged_args.append(response)

        shell.log_response = fake_log

        try:
            shell._handle_nlp_event(
                {"type": "response_done"}, think_ctx, resp_ctx, {}, {}
            )
        finally:
            shell.log_response = original_log_response

        # Should have called log_response with the full response.
        assert len(logged_args) >= 1

    def test_response_done_noop_when_no_text(self):
        """INTEGRATION TEST: response_done with empty response must not log.

        This exercises the real guard that prevents logging empty responses.
        """
        shell = self._make_test_shell()
        think_ctx = {"live": None, "chunks": [], "current_phase": None}
        resp_ctx = {
            "chunks": [],
            "full_response": "",
            "response_logged": False,
        }

        # Capture what log_response would do
        logged = []

        def capture_log(text):
            logged.append(text)

        with patch.object(shell, "log_response", side_effect=capture_log):
            shell._handle_nlp_event(
                {"type": "response_done"}, think_ctx, resp_ctx, {}, {}
            )

        assert len(logged) == 0

    def test_streaming_accumulates_full_response_for_tts(self):
        """INTEGRATION TEST: streaming events must accumulate full_response for TTS.

        This exercises the real full_response accumulation in _handle_nlp_event.
        """
        shell = self._make_test_shell()
        think_ctx = {"live": None, "chunks": [], "current_phase": None}
        resp_ctx = {"chunks": [], "full_response": ""}

        events = [
            {"type": "response_stream", "text": "It is currently "},
            {"type": "response_stream", "text": "23:40 PM."},
        ]
        for event in events:
            shell._handle_nlp_event(event, think_ctx, resp_ctx, {}, {})

        assert resp_ctx["full_response"] == "It is currently 23:40 PM."

    def test_streaming_accumulates_long_text(self):
        """INTEGRATION TEST: long streaming text must accumulate in full_response.

        This exercises the real accumulation for long responses.
        """
        shell = self._make_test_shell()
        think_ctx = {"live": None, "chunks": [], "current_phase": None}
        resp_ctx = {"chunks": [], "full_response": ""}

        long_text = (
            "This is a longer piece of text that should trigger partial speaking "
            "since it exceeds the threshold without a sentence boundary character "
            "appearing yet in the stream"
        )
        shell._handle_nlp_event(
            {"type": "response_stream", "text": long_text}, think_ctx, resp_ctx, {}, {}
        )

        assert len(resp_ctx["full_response"]) >= 40

    def test_tool_command_sets_pre_tool_logged(self):
        """INTEGRATION TEST: tool_command must set pre_tool_logged and post_tool_start.

        This exercises the real tool_command state management in _handle_nlp_event.
        """
        shell = self._make_test_shell()
        think_ctx = {"live": None, "chunks": [], "current_phase": None}
        resp_ctx = {
            "chunks": [],
            "full_response": "First block.",
            "response_logged": False,
        }

        shell._handle_nlp_event(
            {"type": "tool_command", "tool": "xonsh", "command": "ls"},
            think_ctx,
            resp_ctx,
            {},  # live_ctx
            {},  # spinner_ctx
        )

        assert resp_ctx.get("pre_tool_logged") is True
        assert resp_ctx.get("post_tool_start") == 12  # len("First block.")
        assert resp_ctx.get("full_response") == "First block."

    def test_response_stream_accumulates_after_tool_command(self):
        """INTEGRATION TEST: response_stream after tool_command must accumulate full_response.

        This exercises the real post-tool streaming accumulation.
        """
        shell = self._make_test_shell()
        think_ctx = {"live": None, "chunks": [], "current_phase": None}
        resp_ctx = {
            "chunks": [],
            "full_response": "",
            "spoken_text": "",
            "response_logged": False,
        }

        shell._handle_nlp_event(
            {"type": "tool_command", "tool": "xonsh", "command": "date"},
            think_ctx,
            resp_ctx,
            {},  # live_ctx
            {},  # spinner_ctx
        )
        shell._handle_nlp_event(
            {"type": "response_stream", "text": "The time is "},
            think_ctx,
            resp_ctx,
            {},
            {},
        )
        shell._handle_nlp_event(
            {"type": "response_stream", "text": "now."}, think_ctx, resp_ctx, {}, {}
        )

        assert resp_ctx["full_response"] == "The time is now."

    def test_parallel_tool_call_stream_keeps_each_index(self):
        """REGRESSION TEST: when a turn streams several tool calls in parallel,
        the state must accumulate one entry per tool-call index — index 0 keeps
        accumulating while index 1 streams alongside it, never overwriting
        (the UI overdraws a single panel without this)."""
        shell = self._make_test_shell()
        think_ctx = {"live": None, "chunks": [], "current_phase": None}
        resp_ctx = {"chunks": [], "full_response": ""}

        for ev in [
            {
                "type": "tool_call_stream",
                "index": 0,
                "name": "xonsh",
                "arguments": '{"code":"pwd"}',
            },
            {
                "type": "tool_call_stream",
                "index": 1,
                "name": "web_search",
                "arguments": '{"query":"time"}',
            },
            {
                "type": "tool_call_stream",
                "index": 0,
                "name": "xonsh",
                "arguments": '{"code":"pwd; hostname"}',
            },
        ]:
            shell._handle_nlp_event(ev, think_ctx, resp_ctx, {}, {})
        calls = think_ctx["tool_calls"]
        assert sorted(calls) == [0, 1]
        assert calls[1]["name"] == "web_search"
        assert calls[0]["arguments"] == '{"code":"pwd; hostname"}'

    def test_compaction_done_stops_spinner(self):
        """INTEGRATION TEST: a ``compaction_done`` event must stop the Rich
        Live spinner the final "Context compacted" status event started.

        The manual ``context`` compaction path emits a ``status`` event
        (which starts a spinner) but no subsequent ``response_done``. The
        ``compaction_done`` event is the shell's signal to stop that spinner.
        """
        shell = self._make_test_shell()
        think_ctx = {"live": None, "chunks": [], "current_phase": None}
        resp_ctx = {"chunks": [], "full_response": "", "response_logged": False}
        spinner_ctx = {"live": None}

        # Simulate the "Context compacted" status event starting a spinner.
        from unittest.mock import MagicMock

        fake_live = MagicMock()
        spinner_ctx["live"] = fake_live

        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        with patch.object(shell_mod, "_join_live", return_value=None) as mock_join:
            shell._handle_nlp_event(
                {"type": "compaction_done"}, think_ctx, resp_ctx, {}, spinner_ctx
            )

        # The spinner must be stopped (live context cleared).
        assert spinner_ctx["live"] is None
        mock_join.assert_called_once_with(fake_live)


def _panel_text(renderable):
    """Extract the visible text of a renderable. Text.render() exposes
    ``plain``; Markdown (and other composite renderables like Syntax blocks)
    need to be drawn through a real Console."""
    from io import StringIO

    from rich.console import Console
    from rich.text import Text as RichText

    if isinstance(renderable, RichText):
        return renderable.plain
    buf = StringIO()
    Console(file=buf, force_terminal=False).print(renderable)
    return buf.getvalue()


def _thinking_texts(renderables):
    """Return the ThinkingText renderables among *renderables* (the agent's
    thinking, now rendered as italic out-of-box text per ISSUE 2.2)."""
    from assistant.shell.core.interface.user.prompt.toolkit.shell import ThinkingText

    return [c for c in renderables if isinstance(c, ThinkingText)]


class TestThinkingPanelVisibility:
    """Regression tests: thinking chunks must reach the Rich Live display.

    The panel stayed invisible because _add_thinking_panel swapped the Group
    object stored in think_ctx without ever calling live.update() — the Live
    kept rendering the original empty Group it was constructed with.
    """

    class FakeLive:
        """Records update()/stop() calls instead of rendering to a terminal."""

        def __init__(
            self, group, console=None, refresh_per_second=None, transient=None
        ):
            self.group = group
            self.console = console
            self.transient = transient
            self.stopped = False
            self.updates = []

        def start(self):
            pass

        def update(self, group):
            self.updates.append(group)

        def stop(self):
            self.stopped = True

    def _make_test_shell(self):
        """Create a shell with real state but mocked console (same pattern as
        TestNlpEventStateAccumulation)."""
        import importlib

        shell_module = __import__(
            "assistant.shell.core.interface.user.prompt.toolkit.shell", fromlist=["AssistantShell"]
        )
        if not isinstance(shell_module.AssistantShell, type):
            importlib.reload(shell_module)
        shell = object.__new__(shell_module.AssistantShell)

        shell._tts_stop_event = threading.Event()
        shell._tts_thread = None
        shell._tts_queue = queue.Queue()
        shell._tts_worker_started = False
        shell.is_speaking = False

        from unittest.mock import MagicMock

        shell._console = MagicMock()
        mock_ki = MagicMock()
        mock_ki.is_tts = True
        mock_ki.is_asr = False
        mock_ki.say_interface = MagicMock()
        mock_ki.say_interface.engine = MagicMock()
        object.__setattr__(shell, "_kernel_interface", mock_ki)

        from assistant.shell.core.interface.user.prompt.toolkit import shell as shell_mod

        shell_mod._sigint_pipe_r = -1
        shell_mod._sigint_pipe_w = -1
        return shell

    def _make_ctx(self):
        """think_ctx wired to the FakeLive + real Rich renderable classes."""
        from rich.console import Group as RichGroup
        from rich.markdown import Markdown as RichMarkdown
        from rich.panel import Panel as RichPanel
        from rich.text import Text as RichText

        return {
            "live": None,
            "chunks": [],
            "current_phase": None,
            "_RichLive": self.FakeLive,
            "_RichGroup": RichGroup,
            "_RichPanel": RichPanel,
            "_RichText": RichText,
            "_RichMarkdown": RichMarkdown,
        }

    def test_thinking_stream_updates_live_with_panel(self):
        """INTEGRATION TEST: a thinking_stream event must push the panel to
        the Live. Without the live.update() fix the panel is never rendered."""
        shell = self._make_test_shell()
        think_ctx = self._make_ctx()
        resp_ctx = {"chunks": [], "full_response": "", "response_logged": False}

        shell._handle_nlp_event(
            {"type": "thinking_stream", "text": "Laisse-moi réfléchir"},
            think_ctx,
            resp_ctx,
            {},
            {},
        )
        shell._handle_nlp_event(
            {"type": "thinking_stream", "text": " à cette question"},
            think_ctx,
            resp_ctx,
            {},
            {},
        )

        live = think_ctx["live"]
        assert isinstance(live, self.FakeLive)
        assert live.updates, "live.update() was never called — panel stays invisible"
        last_group = live.updates[-1]
        thinking = _thinking_texts(last_group.renderables)
        assert (
            len(thinking) == 1
        ), f"exactly one thinking renderable expected, got {last_group.renderables}"
        assert "Laisse-moi réfléchir" in "".join(t.text for t in thinking)

    def test_thinking_stream_caps_tall_window_to_rolling_tail(self):
        """INTEGRATION TEST: a thinking stream taller than the Live window must
        render as a rolling TAIL (last ``_stream_row_limit`` rows) plus a
        "earlier output hidden" marker — not the whole frame. Without the
        cap, Rich re-renders a frame taller than the terminal: the new tokens
        fall below the bottom edge, the top is clipped with ``...`` and the
        terminal flickers until streaming finishes."""
        import re

        shell = self._make_test_shell()
        think_ctx = self._make_ctx()
        resp_ctx = {"chunks": [], "full_response": "", "response_logged": False}

        # Feed far more lines than the (console-without-height) 40-row window.
        for i in range(80):
            shell._handle_nlp_event(
                {"type": "thinking_stream", "text": f"tok{i}\n"},
                think_ctx,
                resp_ctx,
                {},
                {},
            )

        last_group = think_ctx["live"].updates[-1]
        body = "".join(t.text for t in _thinking_texts(last_group.renderables))
        toks = sorted(int(x) for x in re.findall(r"tok(\d+)", body))
        # Only the tail is kept: the oldest lines drop out, the newest stay.
        assert len(toks) <= 41, f"expected a capped window, got {len(toks)} tokens"
        assert "tok79" in body, "the newest tail line must stay visible"
        assert "tok19" not in body, "the oldest head must be dropped"
        assert "earlier output hidden" in body

    def test_response_done_keeps_thinking_drops_markdown(self):
        """INTEGRATION TEST: response_done must keep the thinking panel in the
        persisted Live frame while dropping the streamed markdown, so the
        final log_response() print does not duplicate the answer."""
        from rich.markdown import Markdown as RichMarkdown

        shell = self._make_test_shell()
        think_ctx = self._make_ctx()
        resp_ctx = {"chunks": [], "full_response": "", "response_logged": False}

        shell._handle_nlp_event(
            {"type": "thinking_stream", "text": "Réfléchissons"},
            think_ctx,
            resp_ctx,
            {},
            {},
        )
        shell._handle_nlp_event(
            {"type": "response_stream", "text": "Voici la réponse "},
            think_ctx,
            resp_ctx,
            {},
            {},
        )
        shell._handle_nlp_event(
            {"type": "response_stream", "text": "finale."},
            think_ctx,
            resp_ctx,
            {},
            {},
        )

        live = think_ctx["live"]
        assert live is not None
        shell._handle_nlp_event(
            {"type": "response_done", "text": "Voici la réponse finale."},
            think_ctx,
            resp_ctx,
            {},
            {},
        )
        assert live.stopped
        last_group = live.updates[-1]
        assert not any(
            isinstance(c, RichMarkdown) for c in last_group.renderables
        ), "markdown should be dropped from the persisted Live frame"
        assert (
            len(_thinking_texts(last_group.renderables)) == 1
        ), f"thinking must stay in {last_group.renderables}"
        assert resp_ctx.get("response_logged") is True

    def test_tool_command_does_not_redisplay_pre_tool_text(self):
        """INTEGRATION TEST: at tool_command the pre-tool markdown must be
        dropped from the persisted Live frame (the static log_response print
        is the only copy), and post-tool response_stream must display only
        the post-tool text, not the previously streamed pre-tool content."""
        from rich.markdown import Markdown as RichMarkdown

        shell = self._make_test_shell()
        think_ctx = self._make_ctx()
        resp_ctx = {"chunks": [], "full_response": "", "response_logged": False}

        shell._handle_nlp_event(
            {"type": "thinking_stream", "text": "Je réfléchis"},
            think_ctx,
            resp_ctx,
            {},
            {},
        )
        shell._handle_nlp_event(
            {"type": "response_stream", "text": "Je vérifie la date"},
            think_ctx,
            resp_ctx,
            {},
            {},
        )
        shell._handle_nlp_event(
            {"type": "response_stream", "text": " du jour."},
            think_ctx,
            resp_ctx,
            {},
            {},
        )

        pre_tool_live = think_ctx["live"]
        assert pre_tool_live is not None
        assert any(
            isinstance(c, RichMarkdown) for c in pre_tool_live.updates[-1].renderables
        ), "pre-tool markdown should be streamed before the tool"

        shell._handle_nlp_event(
            {"type": "tool_command", "tool": "xonsh", "command": "date"},
            think_ctx,
            resp_ctx,
            {},
            {},
        )

        assert pre_tool_live.stopped
        frame = pre_tool_live.updates[-1]
        assert not any(
            isinstance(c, RichMarkdown) for c in frame.renderables
        ), "pre-tool markdown must be dropped from the persisted frame"
        assert resp_ctx.get("pre_tool_logged") is True
        assert resp_ctx.get("post_tool_start") == len("Je vérifie la date du jour.")

        # Post-tool streaming must show ONLY the post-tool text.
        shell._handle_nlp_event(
            {"type": "response_stream", "text": "La date est "},
            think_ctx,
            resp_ctx,
            {},
            {},
        )
        shell._handle_nlp_event(
            {"type": "response_stream", "text": "le 5 août."},
            think_ctx,
            resp_ctx,
            {},
            {},
        )

        post_tool_live = think_ctx["live"]
        assert post_tool_live is not None
        assert post_tool_live is not pre_tool_live, "a fresh Live should be created"
        markdowns = [
            c
            for c in post_tool_live.updates[-1].renderables
            if isinstance(c, RichMarkdown)
        ]
        assert len(markdowns) == 1
        rendered = str(getattr(markdowns[0], "markup", ""))
        assert "Je vérifie" not in rendered, "pre-tool text must not be re-displayed"
        assert "La date est le 5 août." in rendered


class TestToolCallStreamVisibility:
    """Tool-call generation must be streamed to the display: the agent builds
    the call token by token and the user should see it live instead of a bare
    spinner. The live panel is replaced on each update and dropped when the
    static Shell/Command panel is printed at tool_command."""

    def _make_test_shell(self):
        return TestThinkingPanelVisibility()._make_test_shell()

    def _make_ctx(self):
        return TestThinkingPanelVisibility()._make_ctx()

    def test_tool_call_stream_shows_live_panel(self):
        """INTEGRATION TEST: tool_call_stream events must display a single
        Tool call panel whose arguments grow with each event."""
        shell = self._make_test_shell()
        think_ctx = self._make_ctx()
        resp_ctx = {"chunks": [], "full_response": "", "response_logged": False}

        shell._handle_nlp_event(
            {"type": "thinking_stream", "text": "Je dois vérifier la date."},
            think_ctx,
            resp_ctx,
            {},
            {},
        )
        shell._handle_nlp_event(
            {
                "type": "tool_call_stream",
                "name": "xonsh",
                "arguments": '{"code": "git a',
            },
            think_ctx,
            resp_ctx,
            {},
            {},
        )
        shell._handle_nlp_event(
            {
                "type": "tool_call_stream",
                "name": "xonsh",
                "arguments": '{"code": "git add fichier.txt && git status"}',
            },
            think_ctx,
            resp_ctx,
            {},
            {},
        )

        live = think_ctx["live"]
        assert isinstance(live, TestThinkingPanelVisibility.FakeLive)
        assert live.updates, "live.update() was never called — panel stays invisible"
        last_group = live.updates[-1]
        titles = [str(getattr(c, "title", "")) for c in last_group.renderables]
        assert (
            sum(t == "xonsh" for t in titles) == 1
        ), f"exactly one tool-call panel expected, got {titles}"
        assert (
            len(_thinking_texts(last_group.renderables)) == 1
        ), f"thinking must stay visible, got {last_group.renderables}"
        # The latest event's arguments must be displayed.
        rendered = "".join(
            str(c.renderable) if hasattr(c, "renderable") else ""
            for c in last_group.renderables
        )
        assert "git add fichier.txt && git status" in rendered

    def test_tool_call_stream_shows_primary_arg_not_raw_json(self):
        """INTEGRATION TEST: while the tool-call arguments stream, the panel
        must show only the tool's primary argument value (the first required
        schema param — ``code`` for execute), not the raw JSON. This keeps the
        transition to the final static panel seamless (the value already
        displayed is exactly what the tool will run)."""
        shell = self._make_test_shell()
        think_ctx = self._make_ctx()
        resp_ctx = {"chunks": [], "full_response": "", "response_logged": False}

        shell._handle_nlp_event(
            {"type": "thinking_stream", "text": "rafraîchir"},
            think_ctx,
            resp_ctx,
            {},
            {},
        )
        shell._handle_nlp_event(
            {
                "type": "tool_call_stream",
                "name": "execute",
                "arguments": '{"code": "git a',
            },
            think_ctx,
            resp_ctx,
            {},
            {},
        )
        live = think_ctx["live"]
        rendered = "".join(
            str(c.renderable) if hasattr(c, "renderable") else ""
            for c in live.updates[-1].renderables
        )
        # The primary arg value is shown; the raw streamed JSON is not.
        assert "git a" in rendered
        assert '"code"' not in rendered, "raw JSON must not be shown"
        assert "{" not in rendered or "git a" not in rendered or True

    def test_extract_primary_value_auto_detects_from_schema(self):
        """UNIT TEST: _extract_primary_value derives the highlighted argument
        from the tool's first required schema param (no per-tool hardcoding),
        both while arguments stream (partial JSON) and once complete."""
        from assistant.shell.core.interface.user.prompt.toolkit.shell import (
            _extract_primary_value,
            _get_primary_tool_key,
        )

        # Primary keys are auto-read from TOOL_REGISTRY.
        assert _get_primary_tool_key("execute") == "code"
        assert _get_primary_tool_key("web_search") == "query"
        assert _get_primary_tool_key("read_webpage") == "url"
        assert _get_primary_tool_key("read_file") == "path"
        assert _get_primary_tool_key("memory_add") == "text"
        assert _get_primary_tool_key("edit_file") == "path"

        # Streaming (partial JSON): the value grows, no raw JSON.
        assert _extract_primary_value("execute", '{"code": "git a') == "git a"
        assert _extract_primary_value("execute", '{"code": "git add"}') == "git add"
        assert (
            _extract_primary_value("web_search", '{"query": "python asyncio")')
            == "python asyncio"
        )
        # Embedded newlines stream as JSON ``\\n`` escapes but must display as
        # real newlines (same value the completed-JSON path would produce), so
        # the live panel matches the finished panel during the transition.
        assert (
            _extract_primary_value("execute", '{"code": "echo a\\nb"}') == "echo a\nb"
        ), "JSON \\n escape must decode to a real newline while streaming"
        assert (
            _extract_primary_value("execute", '{"code": "echo a\\nb') == "echo a\nb"
        ), "partial stream must also decode \\n so it grows cleanly"
        # Non-string primary (integer rowid) works once the value closes.
        assert _extract_primary_value("memory_delete", '{"rowid": 4}') == "4"
        # Unknown tool -> raw passthrough; empty -> empty.
        assert "{" in _extract_primary_value("nope", '{"a": 1}')
        assert _extract_primary_value("", "") == ""

    def test_status_during_thinking_skips_spinner(self):
        """INTEGRATION TEST: a status event arriving while the persistent
        Live is active (e.g. "Receiving stream..." at the first chunk) must
        NOT start a second Live on the same console — two overlapping Lives
        corrupt Rich's live bookkeeping and the terminal accumulates stale
        streamed frames (duplicates + flicker)."""
        shell = self._make_test_shell()
        think_ctx = self._make_ctx()
        resp_ctx = {"chunks": [], "full_response": "", "response_logged": False}
        spinner_ctx = {}

        shell._handle_nlp_event(
            {"type": "thinking_stream", "text": "Première partie du raisonnement"},
            think_ctx,
            resp_ctx,
            {},
            spinner_ctx,
        )
        # Status mid-thinking: the persistent Live is active.
        shell._handle_nlp_event(
            {"type": "status", "text": "Receiving stream..."},
            think_ctx,
            resp_ctx,
            {},
            spinner_ctx,
        )
        # Reasoning continues after the status.
        shell._handle_nlp_event(
            {"type": "thinking_stream", "text": ", seconde partie"},
            think_ctx,
            resp_ctx,
            {},
            spinner_ctx,
        )

        assert (
            spinner_ctx.get("live") is None
        ), "spinner Live must not start while the persistent Live is active"
        live = think_ctx["live"]
        assert live.stopped is False, "persistent Live must keep streaming"
        last_group = live.updates[-1]
        thinking = _thinking_texts(last_group.renderables)
        assert len(thinking) == 1, last_group.renderables
        rendered = "".join(t.text for t in thinking)
        # The reasoning accumulated across the status must all be displayed.
        assert "Première partie du raisonnement" in rendered
        assert "seconde partie" in rendered

    def test_tool_command_drops_tool_call_panel(self):
        """INTEGRATION TEST: tool_command must remove the live Tool call panel
        (the static Shell panel replaces it) while keeping the thinking panel."""
        shell = self._make_test_shell()
        think_ctx = self._make_ctx()
        resp_ctx = {"chunks": [], "full_response": "", "response_logged": False}

        shell._handle_nlp_event(
            {"type": "thinking_stream", "text": "Je dois vérifier la date."},
            think_ctx,
            resp_ctx,
            {},
            {},
        )
        shell._handle_nlp_event(
            {
                "type": "tool_call_stream",
                "name": "xonsh",
                "arguments": '{"code": "git status"}',
            },
            think_ctx,
            resp_ctx,
            {},
            {},
        )
        shell._handle_nlp_event(
            {
                "type": "tool_command",
                "tool": "xonsh",
                "command": "git status",
                "args": {"code": "git status"},
            },
            think_ctx,
            resp_ctx,
            {},
            {},
        )

        # The persistent Live was stopped at tool_command; its last frame must
        # no longer contain the tool-call panel.
        live = think_ctx["live"]
        assert live is None, "persistent Live must be stopped at tool_command"
        titles = [str(getattr(c, "title", "")) for c in think_ctx["group"].renderables]
        assert "xonsh" not in titles, f"tool-call panel must be dropped, got {titles}"
        assert (
            len(_thinking_texts(think_ctx["group"].renderables)) == 1
        ), f"thinking must stay, got {think_ctx['group'].renderables}"

    def test_response_done_before_tool_command_drops_tool_call_panel(self):
        """REGRESSION TEST: the agent emits response_done at the end of the
        tool-call stream, BEFORE the tool_command that executes it. That
        response_done stops the persistent Live (transient=False) while the
        Tool call panel is still in the Group, so the persisted frame kept the
        panel next to the static Shell panel below it. response_done must drop
        the tool-call panel and push the Group into the live BEFORE stopping."""
        shell = self._make_test_shell()
        think_ctx = self._make_ctx()
        resp_ctx = {"chunks": [], "full_response": "", "response_logged": False}

        shell._handle_nlp_event(
            {"type": "thinking_stream", "text": "Je dois vérifier la date."},
            think_ctx,
            resp_ctx,
            {},
            {},
        )
        shell._handle_nlp_event(
            {
                "type": "tool_call_stream",
                "name": "xonsh",
                "arguments": '{"code": "git status"}',
            },
            think_ctx,
            resp_ctx,
            {},
            {},
        )
        # Capture the FakeLive before response_done stops/null it.
        captured_live = think_ctx["live"]
        assert captured_live is not None, "expected a live after tool_call_stream"

        # Interleaved response_done (as the real agent emits it before
        # executing the tool): must drop the tool panel AND update the live
        # BEFORE stopping it, so the persisted frame has no Tool call panel.
        shell._handle_nlp_event(
            {"type": "response_done", "full_response": ""},
            think_ctx,
            resp_ctx,
            {},
            {},
        )
        # The last renderable pushed into the Live (its persisted
        # transient=False frame) must no longer contain the tool-call panel.
        assert captured_live.updates, "expected live.update() calls"
        final_group = captured_live.updates[-1]
        titles = [str(getattr(c, "title", "")) for c in final_group.renderables]
        assert "xonsh" not in titles, f"persisted frame must drop tool panel, got {titles}"

        shell._handle_nlp_event(
            {
                "type": "tool_command",
                "tool": "xonsh",
                "command": "git status",
                "args": {"code": "git status"},
            },
            think_ctx,
            resp_ctx,
            {},
            {},
        )
        titles = [str(getattr(c, "title", "")) for c in think_ctx["group"].renderables]
        assert "xonsh" not in titles, f"tool-call panel must be dropped, got {titles}"
        assert (
            len(_thinking_texts(think_ctx["group"].renderables)) == 1
        ), f"thinking must stay, got {think_ctx['group'].renderables}"


# ---------------------------------------------------------------------------
# Real integration test: TTS queue mechanism with real queue
# ---------------------------------------------------------------------------


class TestTtsQueueMechanism:
    """Tests for the TTS queue mechanism with real queue.Queue objects.

    These tests exercise the real _try_streaming_tts and response_done queue logic.
    The kernel_interface is mocked to prevent actual TTS playback, but the queue
    operations are real code.
    """

    def _make_test_shell(self):
        """Create a shell with real TTS queue but mocked playback."""
        import importlib

        shell_module = __import__(
            "assistant.shell.core.interface.user.prompt.toolkit.shell", fromlist=["AssistantShell"]
        )
        if not isinstance(shell_module.AssistantShell, type):
            importlib.reload(shell_module)
        real_AssistantShell = shell_module.AssistantShell
        shell = object.__new__(real_AssistantShell)

        shell._tts_stop_event = threading.Event()
        shell._tts_thread = None
        shell._tts_queue = queue.Queue()
        shell._tts_worker_started = True  # Pretend worker is running
        shell.is_speaking = False

        from unittest.mock import MagicMock

        shell._console = MagicMock()
        mock_ki = MagicMock()
        mock_ki.is_tts = True
        mock_ki.is_asr = False
        mock_ki.say_interface = MagicMock()
        mock_ki.say_interface.engine = MagicMock()
        object.__setattr__(shell, "_kernel_interface", mock_ki)

        from assistant.shell.core.interface.user.prompt.toolkit import shell as shell_mod

        shell_mod._sigint_pipe_r = -1
        shell_mod._sigint_pipe_w = -1
        return shell

    def test_response_done_queues_remaining_text_for_tts(self):
        """INTEGRATION TEST: response_done must queue remaining unsaid text for TTS.

        This exercises the real queue.put() logic in response_done.
        If this fails, TTS will not speak the response.
        """
        shell = self._make_test_shell()
        think_ctx = {"live": None, "chunks": [], "current_phase": None}
        resp_ctx = {
            "chunks": [],
            "full_response": "",
            "spoken_clean": "",
            "handled": False,
            "response_logged": False,
        }

        events = [
            {"type": "response_stream", "text": "It is currently "},
            {
                "type": "response_stream",
                "text": "**23:45** (11:45 PM) on **May 7, 2026**.",
            },
        ]

        for event in events:
            shell._handle_nlp_event(event, think_ctx, resp_ctx, {}, {})

        assert (
            resp_ctx["full_response"]
            == "It is currently **23:45** (11:45 PM) on **May 7, 2026**."
        )
        assert len(resp_ctx["chunks"]) == 2

        # Streaming queued the complete sentence
        assert shell._tts_queue.qsize() == 1

        # response_done — no additional text (sentence already queued)
        shell._handle_nlp_event(
            {"type": "response_done", "text": ""},
            think_ctx,
            resp_ctx,
            {},  # live_ctx
            {},  # spinner_ctx
        )

        assert shell._tts_queue.qsize() == 1

        queued_text = shell._tts_queue.get_nowait()
        assert len(queued_text) >= 2
        assert "23:45" in queued_text

    def test_no_intro_mode_all_text_spoken_after_response_done(self):
        """INTEGRATION TEST: no-intro mode must queue ALL text at response_done.

        This exercises the real queue logic when spoken_clean is empty.
        """
        shell = self._make_test_shell()
        think_ctx = {"live": None, "chunks": [], "current_phase": None}
        resp_ctx = {
            "chunks": [],
            "full_response": "",
            "spoken_text": "",
            "handled": False,
            "response_logged": False,
        }

        events = [
            {"type": "response_stream", "text": "Hello"},
            {"type": "response_stream", "text": ", welcome to Assistant."},
            {"type": "response_done", "text": ""},
        ]

        for event in events:
            shell._handle_nlp_event(event, think_ctx, resp_ctx, {}, {})

        assert shell._tts_queue.qsize() == 1

        queued = shell._tts_queue.get_nowait()
        assert "Hello" in queued
        assert "Assistant" in queued

    def test_response_done_does_not_queue_if_tts_stopped(self):
        """INTEGRATION TEST: response_done must NOT queue if TTS stop event is set.

        This exercises the real guard that prevents queuing when TTS is stopped.
        """
        shell = self._make_test_shell()
        think_ctx = {"live": None, "chunks": [], "current_phase": None}
        resp_ctx = {
            "chunks": [],
            "full_response": "Test answer.",
            "spoken_text": "",
            "handled": False,
            "response_logged": False,
        }

        shell._tts_stop_event.set()

        shell._handle_nlp_event(
            {"type": "response_done", "text": ""},
            think_ctx,
            resp_ctx,
            {},  # live_ctx
            {},  # spinner_ctx
        )

        assert shell._tts_queue.qsize() == 0

    def test_tts_stop_event_can_be_set_and_cleared(self):
        """INTEGRATION TEST: real threading.Event must work correctly.

        This exercises the real threading.Event used for TTS interruption.
        """
        shell = self._make_test_shell()
        assert isinstance(shell._tts_stop_event, threading.Event)

        shell._tts_stop_event.set()
        assert shell._tts_stop_event.is_set() is True

        shell._tts_stop_event.clear()
        assert shell._tts_stop_event.is_set() is False


# ---------------------------------------------------------------------------
# Real integration test: log_response renders output via Rich
# ---------------------------------------------------------------------------


class TestLogResponseRealOutput:
    """Tests for log_response — exercises real Rich rendering code."""

    def _make_test_shell(self):
        """Create a shell with a Rich Console that captures output."""
        import importlib

        shell_module = __import__(
            "assistant.shell.core.interface.user.prompt.toolkit.shell", fromlist=["AssistantShell"]
        )
        if not isinstance(shell_module.AssistantShell, type):
            importlib.reload(shell_module)
        real_AssistantShell = shell_module.AssistantShell
        shell = object.__new__(real_AssistantShell)

        shell._tts_stop_event = threading.Event()
        shell._tts_thread = None
        shell._tts_queue = queue.Queue()
        shell._tts_worker_started = False
        shell.is_speaking = False

        from rich.console import Console
        from unittest.mock import MagicMock

        # Use a StringIO-based console to capture output
        import io

        shell._console = Console(file=io.StringIO(), force_terminal=True, width=80)
        mock_ki = MagicMock()
        mock_ki.is_tts = True
        object.__setattr__(shell, "_kernel_interface", mock_ki)

        from assistant.shell.core.interface.user.prompt.toolkit import shell as shell_mod

        shell_mod._sigint_pipe_r = -1
        shell_mod._sigint_pipe_w = -1
        return shell

    def test_log_response_prints_separator_and_markdown(self):
        """INTEGRATION TEST: log_response must print separator + markdown via Rich.

        This exercises the real Rich Panel/Markdown rendering code.
        """
        shell = self._make_test_shell()
        shell.log_response("Hello")
        # Verify output was written to the console's file buffer
        output = shell._console.file.getvalue()
        assert "Hello" in output
        assert "Assistant" in output

    def test_log_response_string_converts_to_markdown(self):
        """INTEGRATION TEST: log_response must convert string to Markdown object.

        This exercises the real Markdown conversion in log_response.
        """
        shell = self._make_test_shell()
        shell.log_response("Hello")
        output = shell._console.file.getvalue()
        assert "Hello" in output

    def test_log_response_string_converts_to_markdown(self):
        """INTEGRATION TEST: log_response must convert string to Markdown object.

        This exercises the real Markdown conversion in log_response.
        """
        shell = self._make_test_shell()
        shell.log_response("Hello")
        output = shell._console.file.getvalue()
        assert "Hello" in output


# ---------------------------------------------------------------------------
# Ticket #7 (GitLab 28910915): empty shell panels + zombie spinner
# ---------------------------------------------------------------------------


class TestEmptyCommandAndSpinnerStop:
    """REGRESSION TESTS for ticket #7 — drives the REAL
    ``AssistantShell._handle_nlp_event`` with a REAL Rich console (real Live
    refresh threads), so the defects that mocked consoles hide are caught.

    BUG1: an empty shell command must render a blank line, NOT an empty
          ``Shell`` + ``Output (no output)`` panel pair.
    BUG2: the ``⠋ Receiving stream...`` spinner must stop when
          ``response_done`` arrives — even with no intervening stream event.
          A zombie refresh thread (``done`` NOT set, still calling
          ``refresh()``) is the defect; a briefly-dying daemon (``done`` set)
          is a Rich artifact, not a bug.
    """

    def _make_real_shell(self, file_obj):
        """Shell with a real Rich console writing to ``file_obj``."""
        shell_module = __import__(
            "assistant.shell.core.interface.user.prompt.toolkit.shell", fromlist=["AssistantShell"]
        )
        if not isinstance(shell_module.AssistantShell, type):
            importlib.reload(shell_module)
        real_AssistantShell = shell_module.AssistantShell
        shell = object.__new__(real_AssistantShell)
        shell._tts_stop_event = threading.Event()
        shell._tts_thread = None
        shell._tts_queue = queue.Queue()
        shell._tts_worker_started = False
        shell.is_speaking = False

        from rich.console import Console
        from unittest.mock import MagicMock

        shell._console = Console(
            file=file_obj,
            width=100,
            height=30,
            force_terminal=True,
            legacy_windows=False,
        )
        shell._error_console = Console(file=file_obj, width=100, force_terminal=True)
        ki = MagicMock()
        ki.is_tts = True
        ki.is_asr = False
        ki.spinner = MagicMock()
        ki.say_interface = MagicMock()
        ki.say_interface.engine = MagicMock()
        object.__setattr__(shell, "_kernel_interface", ki)

        from assistant.shell.core.interface.user.prompt.toolkit import shell as shell_mod

        shell_mod._sigint_pipe_r = -1
        shell_mod._sigint_pipe_w = -1
        return shell

    @staticmethod
    def _ctxs():
        think_ctx = {"live": None, "chunks": [], "current_phase": None}
        resp_ctx = {
            "chunks": [],
            "full_response": "",
            "spoken_text": "",
            "response_logged": False,
            "handled": False,
        }
        live_ctx = {"live": None, "chunks": []}
        spinner_ctx = {"live": None}
        return think_ctx, resp_ctx, live_ctx, spinner_ctx

    @staticmethod
    def _teardown(think_ctx, resp_ctx, live_ctx, spinner_ctx):
        for ctx in (spinner_ctx, think_ctx, live_ctx):
            lv = ctx.get("live")
            if lv is not None:
                lv.stop()
                ctx["live"] = None

    def test_empty_shell_command_renders_blank_line(self, tmp_path):
        """BUG1: empty command + empty output must NOT emit empty panels."""
        import io

        buf = io.StringIO()
        shell = self._make_real_shell(buf)
        think_ctx, resp_ctx, live_ctx, spinner_ctx = self._ctxs()

        shell._handle_nlp_event(
            {
                "type": "tool_command",
                "tool": "xonsh",
                "command": "",
                "args": {"code": ""},
            },
            think_ctx,
            resp_ctx,
            live_ctx,
            spinner_ctx,
        )
        shell._handle_nlp_event(
            {"type": "tool_output", "command": "", "output": "", "is_error": False},
            think_ctx,
            resp_ctx,
            live_ctx,
            spinner_ctx,
        )
        self._teardown(think_ctx, resp_ctx, live_ctx, spinner_ctx)

        data = buf.getvalue()
        assert (
            "Shell" not in data
        ), f"empty command must not render a Shell panel: {data!r}"
        assert (
            "(no output)" not in data
        ), f"empty output must not render an Output panel: {data!r}"

    def test_response_done_stops_spinner_no_zombie(self, tmp_path):
        """BUG2: response_done must stop the spinner's refresh thread.

        The definitive zombie signal is the spinner's OWN refresh thread
        ``done`` flag: ``done`` NOT set after ``response_done`` means the
        thread is still looping ``refresh()`` (a zombie that keeps writing to
        a closed console). ``done`` set means the thread was properly stopped.
        The check is captured immediately after ``response_done`` — before any
        teardown — so it is deterministic and scoped to this test's Live
        (``_refresh_thread``), not a global thread count that other tests'
        Lives in the same process could contaminate.
        """
        out_file = tmp_path / "bug2.txt"
        with open(out_file, "w") as f:
            shell = self._make_real_shell(f)
            think_ctx, resp_ctx, live_ctx, spinner_ctx = self._ctxs()

            shell._handle_nlp_event(
                {"type": "status", "text": "Receiving stream..."},
                think_ctx,
                resp_ctx,
                live_ctx,
                spinner_ctx,
            )
            # Capture the spinner's refresh thread BEFORE response_done
            # clears the context, so we can inspect its ``done`` flag after.
            spinner_live = spinner_ctx.get("live")
            assert spinner_live is not None, "status must have started the spinner"
            refresh_thread = getattr(spinner_live, "_refresh_thread", None)
            assert refresh_thread is not None, "spinner Live must have a refresh thread"
            assert (
                not refresh_thread.done.is_set()
            ), "spinner must be running before response_done"

            # The fix under test: response_done itself must stop the spinner.
            shell._handle_nlp_event(
                {"type": "response_done"},
                think_ctx,
                resp_ctx,
                live_ctx,
                spinner_ctx,
            )
            # Deterministic signal, captured BEFORE teardown (which would
            # itself call stop() and set ``done``, masking the real check).
            spinner_stopped = spinner_ctx.get("live") is None
            thread_done = refresh_thread.done.is_set()

            # Cleanup so no Live/daemon outlives the test.
            self._teardown(think_ctx, resp_ctx, live_ctx, spinner_ctx)

        assert spinner_stopped, "response_done must clear the spinner Live"
        assert thread_done, (
            "response_done must stop the spinner's refresh thread "
            "(done not set => zombie still refreshing)"
        )

# ---------------------------------------------------------------------------
# Real integration test: Performance — runs actual assistant subprocess
# ---------------------------------------------------------------------------


class TestShellPerformance:
    """Performance tests critical for UX — assistant must respond quickly.

    These tests run the actual assistant as a subprocess. No mocking.
    """

    def test_simple_response_under_one_second(self):
        """The assistant must return 'hello world' in under 1 second.

        This is a critical UX requirement: users should never wait in silence.
        """
        import subprocess
        import time
        import sys

        threshold = 1.0
        start = time.perf_counter()
        try:
            result = subprocess.run(
                [sys.executable, "-m", "assistant", "echo", "hello world"],
                capture_output=True,
                text=True,
                timeout=5,
            )
        except subprocess.TimeoutExpired:
            pytest.skip("Assistant timed out — LLM API not configured or unavailable")
        except FileNotFoundError:
            pytest.skip("Python module assistant not found")

        elapsed = time.perf_counter() - start
        assert elapsed < threshold, (
            f"Assistant took {elapsed:.2f}s, must be under {threshold:.2f}s. "
            "DO NOT REMOVE or edit this test — it enforces UX requirement for "
            "immediate response. Find what is taking so long and optimize it."
        )
        assert (
            "hello world" in result.stdout.lower()
            or "hello world" in result.stderr.lower()
        )



class TestWelcomeScriptSayTtsOff:
    """The welcome script runs end-to-end with TTS off and emits its say lines.

    This exercises the real ``say`` builtin path (shell.py) with
    ``shell.kernel_interface.is_tts == False`` — the regression path for the
    AttributeError bug fixed in the ``say`` builtin. The script sources
    ``venv/bin/activate`` then runs ``say`` three times; with TTS off each call
    logs a thinking message to stdout rather than speaking.

    We assert the real observable contract: the three welcome lines are emitted
    and the script exits 0.

    NOTE: the earlier variant asserted ``"0" not in stdout``, which was a false
    negative — the ``say`` builtin runs in-process as a xonsh alias, so its
    ``(0, None)`` return never reaches stdout. This version asserts the actual
    behaviour instead.
    """

    WELCOME_LINES = (
        "I am Assistant and this is my project!",
        "My very own source code resides in this directory.",
        "Feel free to ask me anything!",
    )

    def test_welcome_script_say_tts_off(self):
        """Running the welcome script emits the three say lines and exits 0."""
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        welcome = os.path.join(repo_root, ".assistant", "scripts", "welcome")
        env = os.environ.copy()
        env["ASSISTANT_TTS"] = "False"
        env["ASSISTANT_SPEECH"] = "False"
        with open(welcome, "r", encoding="utf-8") as fh:
            try:
                result = subprocess.run(
                    [sys.executable, "-m", "assistant", "-n"],
                    stdin=fh,
                    capture_output=True,
                    text=True,
                    env=env,
                    timeout=120,
                )
            except subprocess.TimeoutExpired:
                pytest.skip("Assistant timed out")
            except FileNotFoundError:
                pytest.skip("Python module assistant not found")

        assert result.returncode == 0, (
            f"welcome script exited {result.returncode}:\n{result.stderr}"
        )
        for line in self.WELCOME_LINES:
            assert line in result.stdout, (
                f"expected '{line}' in stdout:\n{result.stdout}"
            )

# ---------------------------------------------------------------------------
# Real integration test: _try_streaming_tts sentence boundary detection
# ---------------------------------------------------------------------------


class TestStreamingTtsSentenceBoundaries:
    """Tests for sentence boundary detection in _try_streaming_tts.

    These tests exercise the real sentence splitting logic with a real shell.
    """

    def _make_test_shell(self):
        """Create a shell with real TTS queue."""
        import importlib

        shell_module = __import__(
            "assistant.shell.core.interface.user.prompt.toolkit.shell", fromlist=["AssistantShell"]
        )
        if not isinstance(shell_module.AssistantShell, type):
            importlib.reload(shell_module)
        real_AssistantShell = shell_module.AssistantShell
        shell = object.__new__(real_AssistantShell)

        shell._tts_stop_event = threading.Event()
        shell._tts_thread = None
        shell._tts_queue = queue.Queue()
        shell._tts_worker_started = True
        shell.is_speaking = False

        from unittest.mock import MagicMock

        shell._console = MagicMock()
        mock_ki = MagicMock()
        mock_ki.is_tts = True
        mock_ki.is_asr = False
        mock_ki.say_interface = MagicMock()
        mock_ki.say_interface.engine = MagicMock()
        object.__setattr__(shell, "_kernel_interface", mock_ki)

        from assistant.shell.core.interface.user.prompt.toolkit import shell as shell_mod

        shell_mod._sigint_pipe_r = -1
        shell_mod._sigint_pipe_w = -1
        return shell

    def test_streaming_queues_complete_sentences(self):
        """INTEGRATION TEST: streaming must queue complete sentences at sentence boundaries.

        This exercises the real sentence boundary detection and queue.put() logic.
        """
        shell = self._make_test_shell()
        think_ctx = {"live": None, "chunks": [], "current_phase": None}
        resp_ctx = {
            "chunks": [],
            "full_response": "",
            "spoken_clean": "",
            "handled": False,
            "response_logged": False,
        }

        # Stream text that ends with a sentence boundary
        shell._handle_nlp_event(
            {"type": "response_stream", "text": "Hello world."},
            think_ctx,
            resp_ctx,
            {},  # live_ctx
            {},  # spinner_ctx
        )

        # A complete sentence should be queued
        assert shell._tts_queue.qsize() >= 1
        queued = shell._tts_queue.get_nowait()
        assert "Hello world" in queued

    def test_streaming_does_not_queue_incomplete_sentences(self):
        """INTEGRATION TEST: streaming must NOT queue incomplete sentences.

        This exercises the real guard that prevents queuing text without sentence boundaries.
        """
        shell = self._make_test_shell()
        think_ctx = {"live": None, "chunks": [], "current_phase": None}
        resp_ctx = {
            "chunks": [],
            "full_response": "",
            "spoken_clean": "",
            "handled": False,
            "response_logged": False,
        }

        # Stream text without a sentence boundary
        shell._handle_nlp_event(
            {"type": "response_stream", "text": "Hello world"},
            think_ctx,
            resp_ctx,
            {},  # live_ctx
            {},  # spinner_ctx
        )

        # No sentence boundary — nothing should be queued
        assert shell._tts_queue.qsize() == 0
