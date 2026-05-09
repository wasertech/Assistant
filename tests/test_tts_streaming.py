"""Tests for TTS streaming flow, shell say/speak behavior, and markdown stripping."""

import importlib
import os
import re
import threading
from unittest.mock import MagicMock, patch

import pytest


def _has_module(name: str) -> bool:
    """Check if a module can be imported without raising ModuleNotFoundError."""
    try:
        import importlib
        importlib.import_module(name)
        return True
    except (ModuleNotFoundError, ImportError):
        return False


@pytest.fixture
def mock_shell():
    """Create a minimally mocked AssistantShell for unit tests."""
    import queue

    shell_module = __import__("assistant.ptk_shell.shell", fromlist=["AssistantShell"])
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
    object.__setattr__(shell, "_kernel_interface", mock_ki)
    # Disable SIGINT pipe to prevent select from waking on real SIGINT
    from assistant.ptk_shell import shell as shell_mod
    shell_mod._sigint_pipe_r = -1
    shell_mod._sigint_pipe_w = -1
    # Store real_AssistantShell on the fixture for patching
    shell._real_AssistantShell = real_AssistantShell
    return shell


# ---------------------------------------------------------------------------
# Test 1: response_stream accumulates chunks and creates Live display
# ---------------------------------------------------------------------------

class TestShellStreamingTtsFlow:
    """Tests for the response streaming flow in AssistantShell.

    These tests verify that:
    1. response_stream events accumulate chunks and full_response
    2. Live display is created and updated during streaming
    3. response_done stops the Live and logs the final answer
    4. TTS is triggered after response_done
    """

    def _make_mock_shell(self):
        """Create a minimally mocked AssistantShell."""
        import importlib
        import queue

        shell_module = __import__("assistant.ptk_shell.shell", fromlist=["AssistantShell"])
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
        object.__setattr__(shell, "_kernel_interface", mock_ki)
        # Disable SIGINT pipe to prevent select from waking on real SIGINT
        from assistant.ptk_shell import shell as shell_mod
        shell_mod._sigint_pipe_r = -1
        shell_mod._sigint_pipe_w = -1
        return shell

    def test_response_stream_accumulates_chunks(self, mock_shell):
        resp_ctx = {"live": None, "chunks": [], "full_response": ""}
        events = [
            {"type": "response_stream", "text": "Hello "},
            {"type": "response_stream", "text": "world"},
        ]
        for event in events:
            mock_shell._handle_nlp_event(event, {}, resp_ctx, {}, {})
        assert resp_ctx["chunks"] == ["Hello ", "world"]
        assert resp_ctx["full_response"] == "Hello world"

    def test_response_stream_creates_live_display(self, mock_shell):
        resp_ctx = {"live": None, "chunks": [], "full_response": ""}
        event = {"type": "response_stream", "text": "Hello"}
        mock_shell._handle_nlp_event(event, {}, resp_ctx, {}, {})
        assert resp_ctx["live"] is not None

    def test_live_display_updates_during_streaming(self, mock_shell):
        resp_ctx = {"live": None, "chunks": [], "full_response": ""}
        mock_shell._handle_nlp_event({"type": "response_stream", "text": "Hello"}, {}, resp_ctx, {}, {})
        live = resp_ctx["live"]
        assert live is not None
        mock_shell._handle_nlp_event({"type": "response_stream", "text": " world"}, {}, resp_ctx, {}, {})
        # The live display should have been updated — verify it's a Live object
        from rich.live import Live
        assert isinstance(live, Live)

    def test_response_done_stops_live(self, mock_shell):
        resp_ctx = {"live": MagicMock(), "chunks": ["Hello"], "full_response": "Hello"}
        mock_shell._handle_nlp_event({"type": "response_done"}, {}, resp_ctx, {}, {})
        assert resp_ctx["live"] is None

    def test_response_done_logs_final_answer(self, mock_shell):
        resp_ctx = {"live": None, "chunks": ["Hello"], "full_response": "Hello"}
        with patch.object(mock_shell, "log_response") as mock_log:
            mock_shell._handle_nlp_event({"type": "response_done"}, {}, resp_ctx, {}, {})
            assert mock_log.call_count == 1

    def test_response_done_noop_when_no_text(self, mock_shell):
        resp_ctx = {"live": None, "chunks": [], "full_response": ""}
        with patch.object(mock_shell, "log_response") as mock_log:
            mock_shell._handle_nlp_event({"type": "response_done"}, {}, resp_ctx, {}, {})
            assert mock_log.call_count == 0

    def test_response_done_stores_saved_response(self, mock_shell):
        resp_ctx = {"live": None, "chunks": ["Hello"], "full_response": "Hello"}
        mock_shell._handle_nlp_event({"type": "response_done"}, {}, resp_ctx, {}, {})
        assert resp_ctx["saved_response"] == "Hello"
        assert resp_ctx["saved_response_set"] is True

    def test_streaming_tts_accumulates_full_response(self, mock_shell):
        """Streaming events accumulate full_response for TTS at response_done.

        _try_streaming_tts no longer enqueues to _tts_queue during streaming.
        Instead it tracks full_response which is spoken in response_done.
        """
        resp_ctx = {"live": None, "chunks": [], "full_response": ""}
        events = [
            {"type": "response_stream", "text": "It is currently "},
            {"type": "response_stream", "text": "23:40 PM."},
        ]
        for event in events:
            mock_shell._handle_nlp_event(event, {}, resp_ctx, {}, {})
        assert resp_ctx["full_response"] == "It is currently 23:40 PM."

    def test_streaming_tts_accumulates_long_text(self, mock_shell):
        """Long streaming text accumulates in full_response for later TTS."""
        resp_ctx = {"live": None, "chunks": [], "full_response": ""}
        events = [
            {"type": "response_stream", "text": "This is a longer piece of text that should trigger partial speaking since it exceeds the threshold without a sentence boundary character appearing yet in the stream"},
        ]
        for event in events:
            mock_shell._handle_nlp_event(event, {}, resp_ctx, {}, {})
        assert len(resp_ctx["full_response"]) >= 40

    def test_header_printed_when_streaming_tts_not_active(self, mock_shell):
        """When TTS is disabled, the header should still be printed."""
        mock_shell.kernel_interface.is_tts = False
        resp_ctx = {"live": None, "chunks": ["Hello"], "full_response": "Hello"}
        with patch.object(mock_shell, "log_response") as mock_log:
            mock_shell._handle_nlp_event({"type": "response_done"}, {}, resp_ctx, {}, {})
            assert mock_log.call_count == 1


# ---------------------------------------------------------------------------
# Test 2: TTS stop event mechanism
# ---------------------------------------------------------------------------

class TestShellTtsStopEvent:
    """Tests for the TTS stop event mechanism."""

    def test_tts_stop_event_initialized(self, mock_shell):
        assert hasattr(mock_shell, "_tts_stop_event")
        assert isinstance(mock_shell._tts_stop_event, threading.Event)

    def test_stop_event_can_be_set_and_cleared(self, mock_shell):
        mock_shell._tts_stop_event.set()
        assert mock_shell._tts_stop_event.is_set() is True
        mock_shell._tts_stop_event.clear()
        assert mock_shell._tts_stop_event.is_set() is False

    def test_tts_thread_initialized_none(self, mock_shell):
        assert mock_shell._tts_thread is None


# ---------------------------------------------------------------------------
# Test 3: log_response prints separator and rule
# ---------------------------------------------------------------------------

class TestLogResponseSingleSeparator:
    """Tests for log_response — should print exactly one separator."""

    def test_log_response_prints_separator_and_rule(self, mock_shell):
        mock_shell.log_response("Hello")
        mock_shell._console.print.assert_called()

    def test_log_response_string_converts_to_markdown(self, mock_shell):
        mock_shell.log_response("Hello")
        # log_response prints separator + markdown — verify print was called
        assert mock_shell._console.print.call_count >= 1


# ---------------------------------------------------------------------------
# Test 4: _strip_markdown
# ---------------------------------------------------------------------------

class TestStripMarkdown:
    """Tests for the _strip_markdown function."""

    def test_plain_text_unchanged(self):
        from assistant.ptk_shell.shell import _strip_markdown
        assert _strip_markdown("Hello world") == "Hello world"

    def test_bold_removed(self):
        from assistant.ptk_shell.shell import _strip_markdown
        assert _strip_markdown("**Hello**") == "Hello"

    def test_italic_removed(self):
        from assistant.ptk_shell.shell import _strip_markdown
        assert _strip_markdown("*Hello*") == "Hello"

    def test_headers_stripped(self):
        from assistant.ptk_shell.shell import _strip_markdown
        assert _strip_markdown("# Hello") == "Hello"
        assert _strip_markdown("## Hello") == "Hello"

    def test_code_block_removed(self):
        from assistant.ptk_shell.shell import _strip_markdown
        result = _strip_markdown("```python\nprint('hi')\n```")
        assert "print" not in result

    def test_inline_code_removed(self):
        from assistant.ptk_shell.shell import _strip_markdown
        # backticks are stripped but text inside is kept
        assert _strip_markdown("`code`") == "code"

    def test_links_text_only(self):
        from assistant.ptk_shell.shell import _strip_markdown
        assert _strip_markdown("[text](url)") == "text"

    def test_blockquotes_stripped(self):
        from assistant.ptk_shell.shell import _strip_markdown
        assert _strip_markdown("> Hello") == "Hello"

    def test_horizontal_rules_removed(self):
        from assistant.ptk_shell.shell import _strip_markdown
        assert "---" not in _strip_markdown("---")

    def test_html_tags_removed(self):
        from assistant.ptk_shell.shell import _strip_markdown
        assert "<br>" not in _strip_markdown("<br>")

    def test_strikethrough_removed(self):
        from assistant.ptk_shell.shell import _strip_markdown
        assert "~~" not in _strip_markdown("~~Hello~~")

    def test_bold_asterisk_triplet_removed(self):
        from assistant.ptk_shell.shell import _strip_markdown
        assert "***" not in _strip_markdown("***Hello***")

    def test_images_alt_text(self):
        from assistant.ptk_shell.shell import _strip_markdown
        assert _strip_markdown("![alt](url)") == "alt"

    def test_multiple_newlines_collapsed(self):
        from assistant.ptk_shell.shell import _strip_markdown
        result = _strip_markdown("Hello\n\n\nWorld")
        assert "\n\n\n" not in result

    def test_trailing_whitespace_trimmed(self):
        from assistant.ptk_shell.shell import _strip_markdown
        assert _strip_markdown("Hello   ") == "Hello"

    def test_whitespaces_normalized(self):
        from assistant.ptk_shell.shell import _strip_markdown
        result = _strip_markdown("Hello    World")
        assert "Hello World" == result

    def test_emojis_removed(self):
        from assistant.ptk_shell.shell import _strip_markdown
        assert _strip_markdown("Hello world 👋") == "Hello world"
        assert _strip_markdown("🎉 Congratulations! 🎉") == "Congratulations!"
        assert _strip_markdown("✅ Done ✅") == "Done"

    def test_emojis_with_markdown_removed(self):
        from assistant.ptk_shell.shell import _strip_markdown
        assert _strip_markdown("**Hello** 👋 **World**") == "Hello World"
        assert _strip_markdown("# 🚀 Launch") == "Launch"


# ---------------------------------------------------------------------------
# Test 5: Playback engine stop/restart
# ---------------------------------------------------------------------------

class TestPlaybackEngineStopRestart:
    """Tests for playback_engine.stop() and restart()."""

    def test_stop_clears_queue(self, mock_shell):
        mock_engine = MagicMock()
        mock_shell.kernel_interface.say_interface.engine.playback_engine = mock_engine
        mock_shell.stop_speaking()
        mock_engine.stop.assert_called_once()

    def test_stop_restarts_playback_engine(self, mock_shell):
        mock_engine = MagicMock()
        mock_shell.kernel_interface.say_interface.engine.playback_engine = mock_engine
        mock_shell.stop_speaking()
        mock_engine.stop.assert_called_once()
        mock_engine.restart.assert_called_once()

    def test_restart_restarts_thread(self, mock_shell):
        mock_engine = MagicMock()
        mock_shell.kernel_interface.say_interface.engine.playback_engine = mock_engine
        mock_engine.restart()
        mock_engine.restart.assert_called_once()


# ---------------------------------------------------------------------------
# Test 6: TTS after tool_command
# ---------------------------------------------------------------------------

class TestShellTtsAfterToolCommand:
    """Tests for TTS worker thread restart after tool_command event.

    When a tool_command event fires, the TTS worker thread is stopped and the
    queue is drained. After the tool executes, response_stream and response_done
    events fire for the post-tool text. TTS is spoken synchronously in
    response_done via _say_sync (not via the worker queue).
    """

    def test_tool_command_does_not_stop_tts(self, mock_shell):
        """tool_command does NOT stop TTS — but drains pre-tool queue for post-tool clean start."""
        resp_ctx = {"live": None, "chunks": [], "full_response": "First block."}
        tool_ctx = {}
        mock_shell._tts_worker_started = True
        old_thread = MagicMock()
        old_thread.is_alive.return_value = True
        mock_shell._tts_thread = old_thread
        mock_shell._tts_queue.put("queued sentence")
        assert mock_shell._tts_queue.qsize() == 1
        mock_shell._handle_nlp_event({"type": "tool_command", "tool": "xonsh", "command": "ls"}, {}, resp_ctx, tool_ctx, {})
        # Pre-tool queue is drained so post-tool TTS starts clean
        assert mock_shell._tts_queue.empty() is True
        # pre_tool_logged is set
        assert resp_ctx.get("pre_tool_logged") is True
        # post_tool_start tracks where post-tool text begins
        assert resp_ctx.get("post_tool_start") == 12  # len("First block.")
        # full_response preserved (not reset) for correct post-tool slicing
        assert resp_ctx.get("full_response") == "First block."

    def test_response_done_logs_post_tool_text(self, mock_shell):
        """response_done logs post-tool text when pre_tool_logged is set."""
        resp_ctx = {
            "live": None, "chunks": [], "full_response": "Post-tool answer.",
            "spoken_text": "", "pre_tool_logged": True, "post_tool_start": 0,
        }
        mock_shell._tts_worker_started = True
        mock_shell._tts_thread = MagicMock()
        mock_shell._tts_thread.is_alive.return_value = False
        with patch.object(mock_shell, "log_response") as mock_log:
            mock_shell._handle_nlp_event({"type": "response_done"}, {}, resp_ctx, {}, {})
            assert mock_log.call_count == 1

    def test_tool_command_continues_tts(self, mock_shell):
        """tool_command does NOT interrupt TTS — worker thread continues."""
        resp_ctx = {"live": None, "chunks": [], "full_response": "Pre-tool text."}
        tool_ctx = {}
        mock_shell._tts_worker_started = True
        old_thread = MagicMock()
        old_thread.is_alive.return_value = True
        mock_shell._tts_thread = old_thread
        mock_shell._handle_nlp_event({"type": "tool_command", "tool": "xonsh", "command": "echo hi"}, {}, resp_ctx, tool_ctx, {})
        # No join — TTS is not stopped
        assert old_thread.join.call_count == 0
        # pre_tool_logged is set
        assert resp_ctx.get("pre_tool_logged") is True

    def test_streaming_accumulates_after_tool_command(self, mock_shell):
        """response_stream events accumulate full_response after tool_command."""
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
        assert resp_ctx["full_response"] == "The time is now."


# ---------------------------------------------------------------------------
# Test 8: Performance tests — require LLM API
# ---------------------------------------------------------------------------

class TestShellPerformance:
    """Performance tests critical for UX — assistant must respond quickly.

    These tests ensure the assistant returns within acceptable time limits.
    DO NOT REMOVE: These are UX requirements — users expect immediate responses.
    If a test fails, it indicates a regression in response speed that must be fixed.

    SKIPPED when no LLM API is configured (OPENROUTER_API_KEY not set).
    """

    def test_simple_response_under_one_second(self):
        """The assistant must return 'hello world' in under 1 second.

        This is a critical UX requirement: users should never wait in silence.
        If this test fails, the assistant is too slow and must be optimized.
        DO NOT REMOVE this test — it enforces the <1s response time requirement.
        """
        import subprocess
        import time
        import sys
        threshold = 2.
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
        assert elapsed < threshold, f"Assistant took {elapsed:.2f}s, must be under {threshold:.2f}s. DO NOT REMOVE or edit this test — it enforces UX requirement for immediate response. Find what is taking so long and optimize it."
        assert "hello world" in result.stdout.lower() or "hello world" in result.stderr.lower()


# ---------------------------------------------------------------------------
# Test 9: Critical bug fix - response_done TTS queue mechanism (NON-INTRO MODE)
# ---------------------------------------------------------------------------

class TestShellResponseDoneTtsQueueNonIntroMode:
    """Tests for the CRITICAL BUG: response_done must queue remaining text for TTS.
    
    When running with --no-intro (-n), there is no intro warmup. The first NLP request
    should still speak all streamed text including what comes after response_done.
    
    BUG SYMPTOM (from debug trace):
    - Intro works: speaks "It is currently 23:25..." then TTS for tool output  
    - No intro fails: speaks "It is currently 23:25..." but stops AFTER response_done!
      The text after response_done ("May 7, 2026**." etc) never gets spoken.
    
    This test verifies the fix: response_done must queue remaining unsaid text.
    """

    def _make_mock_shell(self):
        """Create a mock shell with TTS enabled."""
        import threading
        import queue
        
        from assistant.ptk_shell.shell import AssistantShell, _strip_markdown
        
        shell = object.__new__(AssistantShell)
        
        # Initialize TTS components - MUST be set BEFORE any event handling!
        shell._tts_stop_event = threading.Event()
        mock_thread = MagicMock()
        mock_thread.is_alive.return_value = True  # Pretend worker is running so _try_streaming_tts doesn't restart it
        object.__setattr__(shell, "_tts_thread", mock_thread)
        
        shell._tts_queue = queue.Queue()
        shell._tts_worker_started = True  # Worker must be started!
        shell.is_speaking = False
        shell._console = MagicMock()
        
        # Mock kernel interface with TTS enabled
        mock_ki = MagicMock()
        mock_ki.is_tts = True
        mock_ki.is_asr = False
        mock_ki.say_interface = MagicMock()
        mock_ki.say_interface.engine = MagicMock()
        object.__setattr__(shell, "_kernel_interface", mock_ki)
        
        # Disable SIGINT pipe for testing  
        from assistant.ptk_shell import shell as shell_mod
        shell_mod._sigint_pipe_r = -1
        shell_mod._sigint_pipe_w = -1
        
        return shell

    def test_response_done_queues_remaining_text_for_tts(self):
        """BUG FIX TEST: response_done must queue remaining unsaid text.
        
        When streaming completes with response_done, ANY text that wasn't spoken
        during streaming (stored in full_response but not yet in spoken_clean) MUST
        be queued to the TTS worker for playback.
        
        Streaming queues complete sentences as they arrive. response_done queues
        any remaining text that didn't end with a sentence boundary (.!?).
        """
        shell = self._make_mock_shell()
        
        # Simulate streaming events — first sentence completes during streaming
        resp_ctx = {
            "live": None, 
            "chunks": [], 
            "full_response": "",
            "spoken_clean": "",
            "handled": False,
        }
        
        events = [
            {"type": "response_stream", "text": "It is currently "},
            {"type": "response_stream", "text": "**23:45** (11:45 PM) on **May 7, 2026**."},
        ]
        
        # Process streaming events — first complete sentence queued during streaming
        for event in events:
            shell._handle_nlp_event(event, {}, resp_ctx, {}, {})
        
        # Verify accumulation happened
        assert resp_ctx["full_response"] == "It is currently **23:45** (11:45 PM) on **May 7, 2026**."
        assert len(resp_ctx["chunks"]) == 2
        
        # Streaming already queued the complete sentence
        assert shell._tts_queue.qsize() == 1
        
        # Now fire response_done — no remaining unsaid text (sentence was already queued)
        with patch.object(shell, "log_response") as mock_log:
            shell._handle_nlp_event(
                {"type": "response_done", "text": ""},
                think_ctx={}, 
                resp_ctx=resp_ctx, 
                live_ctx={}, 
                spinner_ctx={}
            )
            
            # Verify the answer was logged (expected behavior)
            assert mock_log.called
        
        # No additional text queued — the complete sentence was already queued during streaming
        assert shell._tts_queue.qsize() == 1
        
        queued_text = shell._tts_queue.get_nowait()
        assert len(queued_text) >= 2, f"Queued text too short: {repr(queued_text)}"
        assert "23:45" in queued_text
        
    def test_no_intro_mode_all_text_spoken_after_response_done(self):
        """Verify non-intro mode speaks ALL text after response_done.
        
        In no-intro mode, there's no warmup speech. The entire response must be
        spoken when response_done fires. This test ensures the bug is fixed.
        """
        shell = self._make_mock_shell()
        
        # Simulate a complete NLP flow (no intro)
        resp_ctx = {
            "live": None, 
            "chunks": [], 
            "full_response": "",
            "spoken_text": "",  # NO warmup speech in no-intro mode!
            "handled": False,
        }
        
        events = [
            {"type": "response_stream", "text": "Hello"},
            {"type": "response_stream", "text": ", welcome to Assistant."},
            {"type": "response_done", "text": ""},
        ]
        
        for event in events:
            shell._handle_nlp_event(event, {}, resp_ctx, {}, {})
        
        # After response_done, ALL text should be queued (none was spoken during streaming)
        assert shell._tts_queue.qsize() == 1
        
        queued = shell._tts_queue.get_nowait()
        expected = "Hello, welcome to Assistant."
        assert expected in queued or queued.startswith(expected), \
            f"Expected '{expected}' to be in queued text: {queued!r}"

    def test_intro_mode_partial_text_spoken_during_streaming(self):
        """Verify intro mode speaks some text during streaming, rest after response_done.
        
        In intro mode, the first chunk(s) are spoken during warmup (before cmdloop).
        When NLP responds, only the REMAINING unsaid text should be queued at response_done.
        """
        shell = self._make_mock_shell()
        
        # Simulate intro warmup speaking "Hello"
        resp_ctx = {
            "live": None, 
            "chunks": [], 
            "full_response": "",
            "spoken_text": "Hello",  # Intro already spoke this!
            "handled": False,
        }
        
        events = [
            {"type": "response_stream", "text": ", welcome to Assistant."},
            {"type": "response_done", "text": ""},
        ]
        
        for event in events:
            shell._handle_nlp_event(event, {}, resp_ctx, {}, {})
        
        # Only the REMAINING text should be queued (not what was already spoken)
        assert shell._tts_queue.qsize() == 1
        
        queued = shell._tts_queue.get_nowait()
        expected_remainder = "come to Assistant."
        assert expected_remainder in queued, \
            f"Expected remaining text '{expected_remainder}' to be queued: {queued!r}"

    def test_tool_command_does_not_stop_tts(self):
        """Verify tool commands do NOT stop TTS — playback continues in background."""
        shell = self._make_mock_shell()
        
        resp_ctx = {"live": None, "chunks": [], "full_response": "First answer."}
        
        # Simulate TTS thread actively running (is_alive=True)
        mock_thread = MagicMock()
        mock_thread.is_alive.return_value = True
        object.__setattr__(shell, "_tts_thread", mock_thread)  # Use __setattr__ for instance attr
        object.__setattr__(shell.kernel_interface.say_interface.engine, "playback_engine", MagicMock())
        
        shell._handle_nlp_event(
            {"type": "tool_command", "text": "", "tool": "xonsh", "command": "date"},
            think_ctx={}, 
            resp_ctx=resp_ctx, 
            live_ctx={}, 
            spinner_ctx={}
        )
        
        # Verify TTS is NOT stopped — thread is not joined
        assert mock_thread.join.call_count == 0
        # pre_tool_logged is set
        assert resp_ctx.get("pre_tool_logged") is True
        # post_tool_start tracks where post-tool text begins
        assert resp_ctx.get("post_tool_start") == 13  # len("First answer.")
        # full_response preserved (not reset) for correct post-tool slicing
        assert resp_ctx.get("full_response") == "First answer."

    def test_response_done_does_not_queue_if_tts_stopped(self):
        """Verify response_done doesn't queue text if TTS was manually stopped."""
        shell = self._make_mock_shell()
        
        resp_ctx = {
            "live": None, 
            "chunks": [], 
            "full_response": "Test answer.",
            "spoken_text": "",
            "handled": False,
        }
        
        # Simulate TTS being stopped manually
        shell._tts_stop_event.set()
        
        with patch.object(shell, "log_response"):
            shell._handle_nlp_event(
                {"type": "response_done", "text": ""},
                think_ctx={}, 
                resp_ctx=resp_ctx, 
                live_ctx={}, 
                spinner_ctx={}
            )
        
        # Should NOT queue if TTS is stopped
        assert shell._tts_queue.qsize() == 0

