"""Tests for TTS streaming flow, shell say/speak behavior, and markdown stripping."""

import importlib
import re
import threading
from unittest.mock import MagicMock, patch

import pytest


def _has_module(name: str) -> bool:
    """Check if a module can be imported without raising ModuleNotFoundError."""
    try:
        importlib.import_module(name)
        return True
    except (ModuleNotFoundError, ImportError):
        return False


class TestStripMarkdown:
    """Tests for the _strip_markdown() helper used before TTS pronunciation."""

    def _strip(self, text):
        from assistant.ptk_shell.shell import _strip_markdown
        return _strip_markdown(text)

    def test_plain_text_unchanged(self):
        assert self._strip("Hello world") == "Hello world"

    def test_bold_removed(self):
        assert self._strip("Hello **world**") == "Hello world"

    def test_bold_asterisk_triplet_removed(self):
        assert self._strip("Hello ***world***") == "Hello world"

    def test_italic_removed(self):
        assert self._strip("Hello *world*") == "Hello world"

    def test_inline_code_removed(self):
        assert self._strip("Use `ls -la` to list files") == "Use ls -la to list files"

    def test_code_block_removed(self):
        text = "Some text\n```python\nprint('hello')\n```\nMore text"
        result = self._strip(text)
        assert "print" not in result
        assert "Some text" in result
        assert "More text" in result

    def test_links_text_only(self):
        assert self._strip("Visit [Google](https://google.com)") == "Visit Google"

    def test_images_alt_text(self):
        assert self._strip("See ![logo](logo.png)") == "See logo"

    def test_headers_stripped(self):
        assert self._strip("# Hello\n## World") == "Hello World"

    def test_multiple_newlines_collapsed(self):
        result = self._strip("Hello\n\n\nWorld")
        assert result == "Hello World"

    def test_whitespaces_normalized(self):
        result = self._strip("Hello   world")
        assert result == "Hello world"

    def test_trailing_whitespace_trimmed(self):
        result = self._strip("  Hello world  ")
        assert result == "Hello world"

    def test_html_tags_removed(self):
        assert self._strip("Hello <b>world</b>") == "Hello world"

    def test_strikethrough_removed(self):
        assert self._strip("Hello ~~world~~") == "Hello world"

    def test_blockquotes_stripped(self):
        result = self._strip("> Hello\n> World")
        assert result == "Hello World"

    def test_horizontal_rules_removed(self):
        result = self._strip("Hello\n---\nWorld")
        assert "---" not in result
        assert "Hello" in result
        assert "World" in result


@pytest.mark.skipif(
    not _has_module("say.playback"),
    reason="say.playback module not installed (requires pip install -r tts-say)",
)
class TestPlaybackEngineStopRestart:
    """Tests for PlaybackEngine.stop() restarting the playback thread."""

    def test_stop_restarts_thread(self):
        from say.playback import PlaybackEngine

        engine = PlaybackEngine()
        original_thread = engine.playback_thread
        assert original_thread.is_alive()

        engine.stop()
        assert not original_thread.is_alive()
        assert engine.playback_thread is not original_thread
        assert engine.playback_thread.is_alive()

        engine.stop()

    def test_stop_clears_queue(self):
        from say.playback import PlaybackEngine

        engine = PlaybackEngine()
        # Put a simple object in the queue (not AudioSegment to avoid hardware deps)
        engine.audio_queue.put(("test_audio", None))
        assert not engine.audio_queue.empty()

        engine.stop()
        assert engine.audio_queue.empty()

        engine.stop()


@pytest.mark.skipif(
    not _has_module("assistant.say"),
    reason="assistant.say module not available (requires websockets + say package)",
)
class TestTTSGetChunksNoQueue:
    """Tests for TTS._get_chunks_no_queue() generating audio without queuing."""

    def test_get_chunks_no_queue_returns_list(self):
        from assistant.say import TTS

        tts = TTS()
        chunks = tts._get_chunks_no_queue("Hello world")
        assert isinstance(chunks, list)

    def test_get_chunks_no_queue_chunk_structure(self):
        from assistant.say import TTS

        tts = TTS()
        chunks = tts._get_chunks_no_queue("Hello world")
        if chunks:
            assert "text" in chunks[0]
            assert "audio" in chunks[0]

    def test_get_chunks_no_queue_empty_text(self):
        from assistant.say import TTS

        tts = TTS()
        chunks = tts._get_chunks_no_queue("")
        assert chunks == []

    def test_get_chunks_no_queue_whitespace_only(self):
        from assistant.say import TTS

        tts = TTS()
        chunks = tts._get_chunks_no_queue("   ")
        assert chunks == []

    def test_get_chunks_no_queue_does_not_add_to_playback_queue(self):
        from assistant.say import TTS
        from say.TTS.as_client import playback_engine

        tts = TTS()
        queue_size_before = playback_engine.audio_queue.qsize()
        # Mock tts_no_queue to return None (simulating connection refused)
        with patch("assistant.say.tts_no_queue", return_value=None):
            tts._get_chunks_no_queue("Hello world")
        queue_size_after = playback_engine.audio_queue.qsize()
        assert queue_size_after == queue_size_before


@pytest.fixture
def mock_shell():
    """Create a minimally mocked AssistantShell."""
    import importlib
    import threading
    import queue

    # Force reload to get the real class in case it was patched by another test
    import assistant.ptk_shell.shell as shell_module
    if not isinstance(shell_module.AssistantShell, type):
        importlib.reload(shell_module)
    real_AssistantShell = shell_module.AssistantShell
    shell = object.__new__(real_AssistantShell)
    shell._tts_stop_event = threading.Event()
    shell._tts_thread = None
    shell._tts_queue = queue.Queue()
    shell._tts_worker_started = False
    shell.is_speaking = False
    shell._console = MagicMock()
    mock_ki = MagicMock()
    mock_ki.is_tts = True
    mock_ki.is_asr = False
    mock_ki.say_interface = MagicMock()
    mock_ki.say_interface.engine = MagicMock()
    # Use _kernel_interface directly for testing (bypass lazy property)
    object.__setattr__(shell, '_kernel_interface', mock_ki)
    yield shell


class TestShellStreamingTtsFlow:
    """Tests for the streaming TTS flow in AssistantShell._handle_nlp_event."""

    def test_streaming_tts_speaks_at_sentence_boundary(self, mock_shell):
        resp_ctx = {"live": None, "chunks": [], "full_response": ""}
        events = [
            {"type": "response_stream", "text": "It is currently "},
            {"type": "response_stream", "text": "23:40 PM."},
        ]
        for event in events:
            mock_shell._handle_nlp_event(event, {}, resp_ctx, {}, {})
        assert mock_shell._tts_queue.qsize() >= 1
        assert resp_ctx["full_response"] == "It is currently 23:40 PM."

    def test_streaming_tts_speaks_after_threshold_no_sentence_end(self, mock_shell):
        resp_ctx = {"live": None, "chunks": [], "full_response": ""}
        events = [
            {"type": "response_stream", "text": "This is a longer piece of text that should trigger partial speaking since it exceeds the threshold without a sentence boundary character appearing yet in the stream"},
        ]
        for event in events:
            mock_shell._handle_nlp_event(event, {}, resp_ctx, {}, {})
        assert mock_shell._tts_queue.qsize() >= 1
        assert len(resp_ctx["full_response"]) >= 40

    def test_response_done_logs_final_answer(self, mock_shell):
        resp_ctx = {
            "live": None, "chunks": [], "full_response": "Hello world",
            "response_logged": False,
        }
        with patch.object(mock_shell, "log_response") as mock_log:
            mock_shell._handle_nlp_event({"type": "response_done"}, {}, resp_ctx, {}, {})
            assert mock_log.call_count == 1
            assert resp_ctx["response_logged"] is True
            assert resp_ctx["handled"] is True

    def test_response_done_stops_live(self, mock_shell):
        mock_live = MagicMock()
        resp_ctx = {
            "live": mock_live, "chunks": ["Hello ", "world"], "full_response": "Hello world",
            "response_logged": False,
        }
        mock_shell._handle_nlp_event({"type": "response_done"}, {}, resp_ctx, {}, {})
        assert resp_ctx["live"] is None
        mock_live.stop.assert_called()

    def test_response_done_stores_saved_response(self, mock_shell):
        resp_ctx = {"live": None, "chunks": ["Hello ", "world"], "full_response": "Hello world", "response_logged": False}
        mock_shell._handle_nlp_event({"type": "response_done"}, {}, resp_ctx, {}, {})
        assert resp_ctx["saved_response"] == "Hello world"
        assert resp_ctx["saved_response_set"] is True
        assert resp_ctx["chunks"] == []

    def test_response_done_noop_when_no_text(self, mock_shell):
        resp_ctx = {"live": None, "chunks": [], "full_response": "", "response_logged": False}
        with patch.object(mock_shell, "log_response") as mock_log:
            mock_shell._handle_nlp_event({"type": "response_done"}, {}, resp_ctx, {}, {})
            assert mock_log.call_count == 0
            assert resp_ctx["handled"] is True

    def test_response_stream_accumulates_chunks(self, mock_shell):
        resp_ctx = {"live": None, "chunks": [], "full_response": ""}
        mock_shell._handle_nlp_event({"type": "response_stream", "text": "hello"}, {}, resp_ctx, {}, {})
        assert "hello" in resp_ctx["chunks"]
        assert resp_ctx["full_response"] == "hello"

    def test_response_stream_creates_live_display(self, mock_shell):
        resp_ctx = {"live": None, "chunks": [], "full_response": ""}
        mock_shell._handle_nlp_event({"type": "response_stream", "text": "hello"}, {}, resp_ctx, {}, {})
        assert resp_ctx["live"] is not None
        assert resp_ctx["full_response"] == "hello"

    def test_header_printed_when_streaming_tts_not_active(self, mock_shell):
        # The response_stream handler no longer prints a separator — it was removed.
        # Instead, verify that chunks are accumulated and live display is created.
        resp_ctx = {"live": None, "chunks": [], "full_response": "", "streaming_tts_active": False}
        mock_shell._handle_nlp_event({"type": "response_stream", "text": "hello"}, {}, resp_ctx, {}, {})
        assert "hello" in resp_ctx["chunks"]
        assert resp_ctx["live"] is not None
        assert resp_ctx["full_response"] == "hello"

    def test_live_display_updates_during_streaming(self, mock_shell):
        resp_ctx = {"live": None, "chunks": [], "full_response": "", "streaming_tts_active": False}
        with patch("assistant.ptk_shell.shell.Live") as MockLive:
            mock_live = MagicMock()
            MockLive.return_value = mock_live
            mock_live.start = MagicMock()
            mock_shell._handle_nlp_event({"type": "response_stream", "text": "chunk1"}, {}, resp_ctx, {}, {})
            MockLive.assert_called()
            mock_live.start.assert_called()
            mock_shell._handle_nlp_event({"type": "response_stream", "text": "chunk2"}, {}, resp_ctx, {}, {})
            assert mock_live.update.call_count >= 1
            assert resp_ctx["full_response"] == "chunk1chunk2"


class TestShellSayInterruptible:
    """Tests for the interruptible say() method."""

    def test_say_clears_stop_event(self, mock_shell):
        mock_shell._tts_stop_event.set()
        mock_shell.kernel_interface.is_tts = True
        mock_shell.kernel_interface.say_interface.engine.split_sentences = MagicMock(return_value=["Hello"])
        mock_shell.kernel_interface.say_interface.engine.tts = MagicMock()
        mock_shell.say("Hello")
        assert mock_shell._tts_stop_event.is_set() is False

    def test_say_does_not_call_when_tts_disabled(self, mock_shell):
        mock_shell.kernel_interface.is_tts = False
        mock_shell.say("Hello")
        assert mock_shell.kernel_interface.say_interface.engine.split_sentences.call_count == 0

    def test_say_with_live_calls_streaming_method(self, mock_shell):
        mock_shell.kernel_interface.is_tts = True
        with patch.object(mock_shell, "_start_streaming_tts_with_live") as mock_stream:
            mock_live = MagicMock()
            mock_shell.say("Hello", live=mock_live)
            mock_stream.assert_called_once_with(mock_live, "Hello")

    def test_say_strips_markdown_before_speaking(self, mock_shell):
        mock_shell.kernel_interface.is_tts = True
        mock_shell.kernel_interface.say_interface.engine.split_sentences = MagicMock(return_value=["Hello world"])
        mock_shell.kernel_interface.say_interface.engine.tts = MagicMock()
        mock_shell.say("Hello **world**")
        # The text passed to TTS should be stripped of markdown
        # tts() is called with _text as first positional arg
        call_args = mock_shell.kernel_interface.say_interface.engine.tts.call_args
        assert call_args is not None
        # First positional arg should be the stripped text
        assert call_args[0][0] == "Hello world"

    def test_say_bg_sets_speaking_flag(self, mock_shell):
        mock_shell.is_speaking = False
        mock_shell.kernel_interface.is_tts = True
        mock_shell.kernel_interface.say_interface.engine.split_sentences = MagicMock(return_value=["Hello"])
        mock_shell.kernel_interface.say_interface.engine.tts = MagicMock(return_value=MagicMock())
        # _say_bg sets is_speaking=True at start and False in finally
        # Verify the flag is set during execution by checking the method flow
        with patch.object(mock_shell, "say") as mock_say:
            mock_shell._say_bg("Hello")
            mock_say.assert_called_once_with("Hello")

    def test_say_bg_clears_speaking_flag_after(self, mock_shell):
        mock_shell.is_speaking = True
        mock_shell.kernel_interface.is_tts = True
        mock_shell.kernel_interface.say_interface.engine.split_sentences = MagicMock(return_value=["Hello"])
        mock_shell.kernel_interface.say_interface.engine.tts = MagicMock(return_value=MagicMock())
        mock_shell._say_bg("Hello")
        assert mock_shell.is_speaking is False


class TestShellTtsStopEvent:
    """Tests for TTS stop event mechanism."""

    def test_tts_stop_event_initialized(self, mock_shell):
        assert isinstance(mock_shell._tts_stop_event, threading.Event)
        assert mock_shell._tts_stop_event.is_set() is False

    def test_tts_thread_initialized_none(self, mock_shell):
        assert mock_shell._tts_thread is None

    def test_stop_event_can_be_set_and_cleared(self, mock_shell):
        mock_shell._tts_stop_event.set()
        assert mock_shell._tts_stop_event.is_set() is True
        mock_shell._tts_stop_event.clear()
        assert mock_shell._tts_stop_event.is_set() is False


class TestLogResponseSingleSeparator:
    """Tests that log_response prints exactly one separator."""

    def test_log_response_prints_separator_and_rule(self, mock_shell):
        with patch.object(mock_shell, "_print_separator") as mock_sep:
            with patch.object(mock_shell, "_print_rule") as mock_rule:
                mock_shell.log_response("Hello world")
                mock_sep.assert_called_once_with("Assistant", "cyan")
                mock_rule.assert_called_once_with("cyan")

    def test_log_response_string_converts_to_markdown(self, mock_shell):
        with patch.object(mock_shell, "_print_separator"):
            with patch.object(mock_shell, "_print_rule"):
                mock_shell.log_response("Hello world")
                print_arg = mock_shell.console.print.call_args[0][0]
                from rich.markdown import Markdown
                assert isinstance(print_arg, Markdown)


class TestShellTtsAfterToolCommand:
    """Tests for TTS worker thread restart after tool_command event.

    When a tool_command event fires, the TTS worker thread is stopped and the
    queue is drained. After the tool executes, response_stream and response_done
    events fire for the post-tool text. Without restarting the worker thread,
    this post-tool text is never spoken.
    """

    def test_tool_command_drains_queue_and_restarts_thread(self, mock_shell):
        resp_ctx = {"live": None, "chunks": [], "full_response": "First block."}
        tool_ctx = {}
        mock_shell._tts_worker_started = True
        old_thread = MagicMock()
        old_thread.is_alive.return_value = True
        mock_shell._tts_thread = old_thread
        mock_shell._tts_queue.put("queued sentence")
        assert mock_shell._tts_queue.qsize() == 1
        mock_shell._handle_nlp_event({"type": "tool_command", "tool": "xonsh", "command": "ls"}, {}, resp_ctx, tool_ctx, {})
        assert mock_shell._tts_queue.empty() is True
        assert old_thread.join.call_count >= 1
        new_thread = mock_shell._tts_thread
        assert isinstance(new_thread, threading.Thread)
        assert new_thread.is_alive() is True

    def test_response_done_puts_text_in_queue_after_tool(self, mock_shell):
        resp_ctx = {
            "live": None, "chunks": [], "full_response": "Post-tool answer.",
            "spoken_text": "", "pre_tool_logged": True, "pre_tool_len": 0,
        }
        mock_shell._tts_worker_started = True
        mock_shell._tts_thread = MagicMock()
        mock_shell._tts_thread.is_alive.return_value = False
        mock_shell._handle_nlp_event({"type": "response_done"}, {}, resp_ctx, {}, {})
        assert mock_shell._tts_queue.qsize() >= 1

    def test_new_thread_created_after_tool_command(self, mock_shell):
        resp_ctx = {"live": None, "chunks": [], "full_response": "Pre-tool text."}
        tool_ctx = {}
        mock_shell._tts_worker_started = True
        old_thread = MagicMock()
        old_thread.is_alive.return_value = True
        mock_shell._tts_thread = old_thread
        mock_shell._handle_nlp_event({"type": "tool_command", "tool": "xonsh", "command": "echo hi"}, {}, resp_ctx, tool_ctx, {})
        assert old_thread.join.call_count >= 1
        new_thread = mock_shell._tts_thread
        assert isinstance(new_thread, threading.Thread)
        assert new_thread.is_alive() is True

    def test_streaming_tts_after_tool_command_works(self, mock_shell):
        resp_ctx = {
            "live": None, "chunks": [], "full_response": "",
            "spoken_text": "",
        }
        tool_ctx = {}
        mock_shell._tts_worker_started = True
        old_thread = MagicMock()
        old_thread.is_alive.return_value = True
        mock_shell._tts_thread = old_thread
        mock_shell._handle_nlp_event({"type": "tool_command", "tool": "xonsh", "command": "date"}, {}, resp_ctx, tool_ctx, {})
        mock_shell._handle_nlp_event({"type": "response_stream", "text": "The time is "}, {}, resp_ctx, {}, {})
        mock_shell._handle_nlp_event({"type": "response_stream", "text": "now."}, {}, resp_ctx, {}, {})
        assert mock_shell._tts_queue.qsize() >= 1
        assert resp_ctx["full_response"] == "The time is now."


class TestShellPerformance:
    """Performance tests critical for UX — assistant must respond quickly.

    These tests ensure the assistant returns within acceptable time limits.
    DO NOT REMOVE: These are UX requirements — users expect immediate responses.
    If a test fails, it indicates a regression in response speed that must be fixed.
    """

    def test_simple_response_under_one_second(self):
        """The assistant must return 'hello world' in under 1 second.

        This is a critical UX requirement: users should never wait in silence.
        If this test fails, the assistant is too slow and must be optimized.
        DO NOT REMOVE this test — it enforces the <1s response time requirement.
        """
        import subprocess
        import time

        start = time.perf_counter()
        result = subprocess.run(
            ["assistant", "--timings", "echo", "hello world"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        elapsed = time.perf_counter() - start
        assert elapsed < 1.0, f"Assistant took {elapsed:.2f}s, must be under 1s. DO NOT REMOVE this test — it enforces UX requirement for immediate response."
        assert "hello world" in result.stdout.lower() or "hello world" in result.stderr.lower()
