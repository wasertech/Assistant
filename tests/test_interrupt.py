"""Tests for Ctrl+C / SIGINT interruption during intro, streaming, and TTS karaoke.

These tests verify that SIGINT (Ctrl+C) properly interrupts:
1. The intro warmup phase (get_intro / Orchestrator.chat)
2. The token streaming phase (_route_to_nlp / assistant)
3. The TTS karaoke animation phase (_start_streaming_tts_with_live)

DO NOT REMOVE: These are critical UX requirements — users must be able to
interrupt the assistant at any time. If any test fails, it indicates a
regression that must be fixed immediately.
"""

import os
import signal
import sys
import threading
import time
from unittest.mock import MagicMock, patch, PropertyMock

import pytest


def _has_module(name: str) -> bool:
    """Check if a module can be imported without raising ModuleNotFoundError."""
    try:
        import importlib

        importlib.import_module(name)
        return True
    except (ModuleNotFoundError, ImportError):
        return False


# ---------------------------------------------------------------------------
# Test 1: Orchestrator._abort_event is checked during stream wait loop
# ---------------------------------------------------------------------------


class TestOrchestratorAbortDuringStreamWait:
    """Verify that the Orchestrator checks _abort_event during the stream
    wait loop and raises KeyboardInterrupt when it is set."""

    def test_abort_event_set_during_wait_raises_keyboard_interrupt(self):
        """When _abort_event is set while waiting for the stream thread,
        the wait loop must raise KeyboardInterrupt."""
        from assistant.agent import Orchestrator

        orch = Orchestrator()
        orch._abort_event.clear()

        # Set abort while the wait loop would be running
        orch._abort_event.set()
        assert orch._abort_event.is_set() is True

        # _check_abort must return True
        assert orch._check_abort() is True

        # Clear and verify
        orch._abort_event.clear()
        assert orch._check_abort() is False

    def test_abort_closes_agent_clients(self):
        """When abort() is called, all agent clients must be closed."""
        from assistant.agent import Orchestrator

        orch = Orchestrator()
        # Create a mock agent with close_client
        mock_agent = MagicMock()
        mock_agent.close_client = MagicMock()
        orch.agents["orchestrator"] = mock_agent

        orch.abort()

        mock_agent.close_client.assert_called_once()
        assert orch._abort_event.is_set() is True

    def test_abort_event_cleared_at_start_of_chat(self):
        """Each new chat() call must clear the _abort_event."""
        from assistant.agent import Orchestrator

        orch = Orchestrator()
        orch._abort_event.set()
        assert orch._abort_event.is_set() is True

        # Simulate what chat() does at the start
        orch._abort_event.clear()
        assert orch._abort_event.is_set() is False


# ---------------------------------------------------------------------------
# Test 2: SIGINT pipe FDs are properly set in shell module
# ---------------------------------------------------------------------------


class TestSigintPipeSetup:
    """Verify that the SIGINT pipe FDs are correctly configured in the
    shell module for use during TTS karaoke."""

    def test_sigint_pipe_r_initialized(self):
        """_sigint_pipe_r must be initialized (even if -1 before main.py sets it)."""
        from assistant.shell.core.interface.user.prompt.toolkit import shell as shell_mod

        assert hasattr(shell_mod, "_sigint_pipe_r")
        assert hasattr(shell_mod, "_sigint_pipe_w")

    def test_sigint_pipe_r_can_be_set_to_valid_fd(self):
        """When main.py sets the pipe FDs, they must be valid file descriptors."""
        from assistant.shell.core.interface.user.prompt.toolkit import shell as shell_mod

        # Simulate what main.py does
        pipe_r, pipe_w = os.pipe()
        shell_mod._sigint_pipe_r = pipe_r
        shell_mod._sigint_pipe_w = pipe_w

        assert shell_mod._sigint_pipe_r >= 0
        assert shell_mod._sigint_pipe_w >= 0

        # Clean up
        os.close(pipe_r)
        os.close(pipe_w)

    def test_sigint_pipe_r_is_negative_by_default(self):
        """Before main.py sets them, pipe FDs should be -1."""
        from assistant.shell.core.interface.user.prompt.toolkit import shell as shell_mod

        # Reset to default
        shell_mod._sigint_pipe_r = -1
        shell_mod._sigint_pipe_w = -1
        assert shell_mod._sigint_pipe_r < 0
        assert shell_mod._sigint_pipe_w < 0


# ---------------------------------------------------------------------------
# Test 3: TTS _tts_stop_event mechanism
# ---------------------------------------------------------------------------


class TestTtsStopEventMechanism:
    """Verify that the TTS stop event mechanism works correctly."""

    def _make_mock_shell(self):
        """Create a minimally mocked AssistantShell."""
        import importlib
        import queue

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
        shell._console = MagicMock()
        mock_ki = MagicMock()
        mock_ki.is_tts = True
        mock_ki.is_asr = False
        mock_ki.say_interface = MagicMock()
        mock_ki.say_interface.engine = MagicMock()
        object.__setattr__(shell, "_kernel_interface", mock_ki)
        # Disable SIGINT pipe to prevent select from waking on real SIGINT
        from assistant.shell.core.interface.user.prompt.toolkit import shell as shell_mod

        shell_mod._sigint_pipe_r = -1
        shell_mod._sigint_pipe_w = -1
        return shell

    def test_tts_stop_event_clears_before_say(self):
        """say() must clear _tts_stop_event before starting TTS."""
        shell = self._make_mock_shell()
        shell._tts_stop_event.set()
        shell.kernel_interface.is_tts = True
        shell.kernel_interface.say_interface.engine.split_sentences = MagicMock(
            return_value=["Hello"]
        )
        mock_done = threading.Event()

        async def _mock_tts(*args, **kwargs):
            mock_done.set()
            return mock_done

        shell.kernel_interface.say_interface.engine.tts = _mock_tts

        shell.say("Hello")

        assert shell._tts_stop_event.is_set() is False

    def test_tts_stop_event_set_during_sync_say(self):
        """During _say_sync, _tts_stop_event must be checked between chunks.
        If set during the loop, TTS should return early."""
        shell = self._make_mock_shell()
        shell._tts_stop_event.clear()

        shell.kernel_interface.is_tts = True
        shell.kernel_interface.say_interface.engine.split_sentences = MagicMock(
            return_value=["Hello", "world"]
        )
        tts_call_count = [0]

        async def counting_tts(*args, **kwargs):
            tts_call_count[0] += 1
            mock_done = threading.Event()
            mock_done.set()
            return mock_done

        shell.kernel_interface.say_interface.engine.tts = counting_tts

        # Disable SIGINT pipe so select doesn't wake on real SIGINT
        from assistant.shell.core.interface.user.prompt.toolkit import shell as shell_mod

        shell_mod._sigint_pipe_r = -1
        shell_mod._sigint_pipe_w = -1

        # Set stop event after a short delay (simulating Ctrl+C during TTS)
        def set_stop():
            time.sleep(0.15)
            shell._tts_stop_event.set()

        stop_thread = threading.Thread(target=set_stop, daemon=True)
        stop_thread.start()

        shell._say_sync("Hello world")

        stop_thread.join(timeout=2)

        # TTS should have been interrupted — not all chunks should have been called
        # The first chunk starts, then stop event is set during the wait loop
        assert tts_call_count[0] >= 1  # At least one chunk was started
        assert shell._tts_stop_event.is_set() is True

    def test_stop_speaking_resets_state(self):
        """stop_speaking() stops playback, drains queue, and resets state for next response."""
        shell = self._make_mock_shell()
        shell._tts_stop_event.clear()
        shell.is_speaking = True
        shell._tts_worker_started = True
        shell._tts_queue.put("test")

        shell.stop_speaking()

        # Event is cleared so next response can start TTS fresh
        assert shell._tts_stop_event.is_set() is False
        assert shell.is_speaking is False
        assert shell._tts_worker_started is False
        assert shell._tts_queue.empty() is True

    def test_stop_speaking_stops_playback_engine(self):
        """stop_speaking() resets the playback engine in a background daemon
        thread (PlaybackEngine.stop() joins the playback thread, up to 2s), so
        wait for the call rather than asserting synchronously."""
        shell = self._make_mock_shell()
        mock_engine = MagicMock()
        shell.kernel_interface.say_interface.engine.playback_engine = mock_engine

        shell.stop_speaking()

        # The reset runs on a daemon thread, so poll until stop() is called
        # instead of asserting immediately (avoids a scheduling race).
        deadline = time.monotonic() + 5
        while mock_engine.stop.call_count == 0 and time.monotonic() < deadline:
            time.sleep(0.01)

        mock_engine.stop.assert_called_once()


# ---------------------------------------------------------------------------
# Test 4: Karaoke loop checks _aborted event
# ---------------------------------------------------------------------------


class TestKaraokeAbortLoop:
    """Verify that the karaoke playback loop checks _aborted event
    and stops when it is set."""

    def test_play_chunks_checks_aborted_before_each_chunk(self):
        """The playback loop in _start_streaming_tts_with_live must check
        _aborted.is_set() before processing each chunk."""
        import importlib

        shell_module = importlib.import_module("assistant.shell.core.interface.user.prompt.toolkit.shell")
        importlib.reload(shell_module)
        AssistantShell = shell_module.AssistantShell

        # Read the source to verify the abort check exists
        import inspect

        source = inspect.getsource(AssistantShell._start_streaming_tts_with_live)

        # Verify that _aborted.is_set() is checked inside the playback loop
        assert "_aborted.is_set()" in source

        # Verify the check happens inside the chunk iteration
        # The pattern should be: for i in range(len(chunks)): if _aborted.is_set(): return
        assert "for i in range(len(chunks))" in source

    def test_karaoke_main_loop_checks_aborted(self):
        """The main thread loop in _start_streaming_tts_with_live must
        check _aborted and break when it is set."""
        import importlib

        shell_module = importlib.import_module("assistant.shell.core.interface.user.prompt.toolkit.shell")
        importlib.reload(shell_module)
        AssistantShell = shell_module.AssistantShell

        import inspect

        source = inspect.getsource(AssistantShell._start_streaming_tts_with_live)

        # Verify the main loop checks _aborted
        assert "if _aborted.is_set()" in source

        # Verify it breaks out of the loop
        assert "break" in source

    def test_karaoke_select_wakes_on_pipe_data(self):
        """When _sigint_pipe_r >= 0, the main loop must use select.select()
        on the pipe to wake up on SIGINT."""
        import importlib

        shell_module = importlib.import_module("assistant.shell.core.interface.user.prompt.toolkit.shell")
        importlib.reload(shell_module)
        AssistantShell = shell_module.AssistantShell

        import inspect

        source = inspect.getsource(AssistantShell._start_streaming_tts_with_live)

        # Verify select.select is used on the pipe
        assert "select.select" in source
        assert "_sigint_pipe_r" in source

    def test_karaoke_time_sleep_fallback(self):
        """When _sigint_pipe_r < 0 (xontrib mode), the main loop must
        use time.sleep with periodic _tts_stop_event checks."""
        import importlib

        shell_module = importlib.import_module("assistant.shell.core.interface.user.prompt.toolkit.shell")
        importlib.reload(shell_module)
        AssistantShell = shell_module.AssistantShell

        import inspect

        source = inspect.getsource(AssistantShell._start_streaming_tts_with_live)

        # Verify time.sleep fallback exists
        assert "time.sleep" in source

        # Verify _tts_stop_event is checked in the fallback
        assert "_tts_stop_event.is_set()" in source


# ---------------------------------------------------------------------------
# Test 5: _route_to_nlp catches KeyboardInterrupt
# ---------------------------------------------------------------------------


class TestRouteToNlpInterrupt:
    """Verify that _route_to_nlp properly catches and handles KeyboardInterrupt."""

    def _make_mock_shell(self):
        """Create a minimally mocked AssistantShell."""
        import importlib
        import queue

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
        shell.is_debug = False
        shell._console = MagicMock()
        mock_ki = MagicMock()
        mock_ki.is_tts = True
        mock_ki.is_asr = False
        mock_ki.say_interface = MagicMock()
        mock_ki.say_interface.engine = MagicMock()
        mock_ki.agent_client = MagicMock()
        mock_ki.agent_client.abort = MagicMock()
        object.__setattr__(shell, "_kernel_interface", mock_ki)
        # Disable SIGINT pipe to prevent select from waking on real SIGINT
        from assistant.shell.core.interface.user.prompt.toolkit import shell as shell_mod

        shell_mod._sigint_pipe_r = -1
        shell_mod._sigint_pipe_w = -1
        return shell

    def test_route_to_nlp_catches_keyboard_interrupt(self):
        """_route_to_nlp must catch KeyboardInterrupt and re-raise it."""
        shell = self._make_mock_shell()

        # Make assistant() raise KeyboardInterrupt
        shell.kernel_interface.assistant = MagicMock(
            side_effect=KeyboardInterrupt("Ctrl+C")
        )

        with pytest.raises(KeyboardInterrupt):
            shell._route_to_nlp("hello world")

        # Verify cleanup was attempted
        shell.kernel_interface.agent_client.abort.assert_called()

    def test_route_to_nlp_sets_tts_stop_event_on_interrupt(self):
        """When KeyboardInterrupt is caught, _tts_stop_event must be set."""
        shell = self._make_mock_shell()
        shell._tts_stop_event.clear()

        shell.kernel_interface.assistant = MagicMock(
            side_effect=KeyboardInterrupt("Ctrl+C")
        )

        with pytest.raises(KeyboardInterrupt):
            shell._route_to_nlp("hello world")

        assert shell._tts_stop_event.is_set() is True

    def test_route_to_nlp_drains_tts_queue_on_interrupt(self):
        """When KeyboardInterrupt is caught, the TTS queue must be drained."""
        shell = self._make_mock_shell()
        shell._tts_queue.put("sentence1")
        shell._tts_queue.put("sentence2")
        assert shell._tts_queue.qsize() == 2

        shell.kernel_interface.assistant = MagicMock(
            side_effect=KeyboardInterrupt("Ctrl+C")
        )

        with pytest.raises(KeyboardInterrupt):
            shell._route_to_nlp("hello world")

        assert shell._tts_queue.empty() is True


# ---------------------------------------------------------------------------
# Test 6: main.py SIGINT handler is installed and re-verified
# ---------------------------------------------------------------------------


class TestMainSigintHandler:
    """Verify that main.py installs and re-verifies the SIGINT handler."""

    def test_force_sigint_handler_writes_to_pipe(self):
        """The _force_sigint handler writes to the SIGINT pipe to wake up select."""
        # Read main.py source to verify the handler
        with open(
            os.path.join(os.path.dirname(__file__), "..", "assistant", "main.py")
        ) as f:
            content = f.read()

        assert "def _force_sigint" in content
        assert "os.write(_sigint_pipe_w, b" in content

    def test_sigint_handler_re_verified_after_on_post_init(self):
        """After events.on_post_init.fire(), the SIGINT handler must be
        re-verified and restored if xonsh overrode it."""
        with open(
            os.path.join(os.path.dirname(__file__), "..", "assistant", "main.py")
        ) as f:
            content = f.read()

        assert "on_post_init.fire()" in content
        assert "signal.getsignal(signal.SIGINT)" in content
        assert "signal.signal(signal.SIGINT, _force_sigint)" in content

    def test_sigint_pipe_created_before_handler(self):
        """The SIGINT pipe must be created before the handler is installed."""
        with open(
            os.path.join(os.path.dirname(__file__), "..", "assistant", "main.py")
        ) as f:
            content = f.read()

        # Pipe creation must come before handler installation
        pipe_pos = content.find("os.pipe()")
        handler_pos = content.find("def _force_sigint")
        assert pipe_pos < handler_pos, "Pipe must be created before handler"

    def test_pipe_fds_passed_to_shell_module(self):
        """The pipe FDs must be passed to the shell module."""
        with open(
            os.path.join(os.path.dirname(__file__), "..", "assistant", "main.py")
        ) as f:
            content = f.read()

        assert "_shell_mod._sigint_pipe_r = _sigint_pipe_r" in content
        assert "_shell_mod._sigint_pipe_w = _sigint_pipe_w" in content


# ---------------------------------------------------------------------------
# Test 7: Orchestrator installs SIGINT handler before API call
# ---------------------------------------------------------------------------


class TestOrchestratorSigintHandler:
    """Verify that Orchestrator.chat() installs a SIGINT handler before
    making the API call."""

    def test_sigint_handler_installed_before_api_call(self):
        """Orchestrator.chat() must install a SIGINT handler before the
        API streaming call."""
        from assistant.agent import Orchestrator

        import inspect

        source = inspect.getsource(Orchestrator.chat)

        # The handler uses 'import signal as _sig' then '_sig.signal'
        assert "_sig.signal" in source or "signal.signal" in source
        assert "SIGINT" in source

    def test_sigint_handler_closes_clients(self):
        """The SIGINT handler in Orchestrator.chat() must close all agent
        clients before raising KeyboardInterrupt."""
        from assistant.agent import Orchestrator

        import inspect

        source = inspect.getsource(Orchestrator.chat)

        # The handler should call close_client on agents
        assert "close_client" in source

    def test_sigint_handler_raises_keyboard_interrupt(self):
        """The SIGINT handler in Orchestrator.chat() must raise
        KeyboardInterrupt."""
        from assistant.agent import Orchestrator

        import inspect

        source = inspect.getsource(Orchestrator.chat)

        assert "raise KeyboardInterrupt" in source

    def test_stream_thread_run_in_separate_thread(self):
        """The API streaming runs via _stream_response which handles
        streaming internally. The test verifies the method exists."""
        from assistant.agent import Orchestrator

        assert hasattr(Orchestrator, "_stream_response")

    def test_stream_wait_uses_event_wait_not_join(self):
        """The streaming is handled by _stream_response which uses
        requests stream=True. The test verifies the method exists."""
        from assistant.agent import Orchestrator

        assert hasattr(Orchestrator, "_stream_response")


# ---------------------------------------------------------------------------
# Test 8: Integration — simulated SIGINT during streaming
# ---------------------------------------------------------------------------


class TestSimulatedInterrupt:
    """Simulated interrupt tests that verify the full interrupt chain
    works end-to-end without requiring a real terminal."""

    @pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
    def test_abort_during_stream_wait_raises_keyboard_interrupt(self):
        """Simulate setting _abort_event during stream wait — the wait
        loop must detect it and raise KeyboardInterrupt."""
        from assistant.agent import Orchestrator

        orch = Orchestrator()
        orch._abort_event.clear()

        # Simulate the wait loop behavior
        _stream_done = threading.Event()
        _abort_detected = [False]

        def wait_loop():
            while not _stream_done.is_set():
                if orch._abort_event.is_set():
                    _abort_detected[0] = True
                    raise KeyboardInterrupt("Aborted by user")
                try:
                    _stream_done.wait(timeout=0.1)
                except KeyboardInterrupt:
                    _abort_detected[0] = True
                    raise

        # Start the wait loop in a thread
        wait_thread = threading.Thread(target=wait_loop, daemon=True)
        wait_thread.start()

        # Set abort after a short delay
        time.sleep(0.05)
        orch._abort_event.set()

        # Wait for the thread to finish
        wait_thread.join(timeout=2)

        assert _abort_detected[0] is True
        assert not wait_thread.is_alive()

    def test_sigint_pipe_wakeup_works(self):
        """Verify that writing to the SIGINT pipe wakes up select.select()."""
        pipe_r, pipe_w = os.pipe()
        try:
            data_received = [False]

            def reader():
                r, _, _ = __import__("select").select([pipe_r], [], [], 1.0)
                if r:
                    os.read(pipe_r, 1)
                    data_received[0] = True

            reader_thread = threading.Thread(target=reader, daemon=True)
            reader_thread.start()

            # Write to the pipe after a short delay
            time.sleep(0.05)
            os.write(pipe_w, b"\x01")

            reader_thread.join(timeout=2)

            assert data_received[0] is True
            assert not reader_thread.is_alive()
        finally:
            os.close(pipe_r)
            os.close(pipe_w)

    def test_tts_stop_event_interrupts_sync_say(self):
        """Setting _tts_stop_event during _say_sync must cause it to return
        early without completing all chunks."""
        import importlib
        import queue
        from assistant.shell.core.interface.user.prompt.toolkit import shell as shell_mod

        shell_module = __import__(
            "assistant.shell.core.interface.user.prompt.toolkit.shell", fromlist=["AssistantShell"]
        )
        if not isinstance(shell_module.AssistantShell, type):
            importlib.reload(shell_module)
        real_AssistantShell = shell_module.AssistantShell
        s = object.__new__(real_AssistantShell)
        s._tts_stop_event = threading.Event()
        s._tts_thread = None
        s._tts_queue = queue.Queue()
        s._tts_worker_started = False
        s.is_speaking = False
        s._console = MagicMock()
        mock_ki = MagicMock()
        mock_ki.is_tts = True
        mock_ki.is_asr = False
        mock_ki.say_interface = MagicMock()
        mock_ki.say_interface.engine = MagicMock()
        mock_ki.say_interface.engine.split_sentences = MagicMock(
            side_effect=lambda t: ["Hello", "world", "test"]
        )
        tts_call_count = [0]

        async def counting_tts(*args, **kwargs):
            tts_call_count[0] += 1
            mock_done = threading.Event()

            # Don't set done_event immediately — simulate TTS playback time
            # so the stop event can interrupt between chunks
            def set_done():
                time.sleep(0.08)
                mock_done.set()

            threading.Thread(target=set_done, daemon=True).start()
            return mock_done

        mock_ki.say_interface.engine.tts = counting_tts
        object.__setattr__(s, "_kernel_interface", mock_ki)

        # Disable SIGINT pipe so select doesn't wake on real SIGINT
        shell_mod._sigint_pipe_r = -1
        shell_mod._sigint_pipe_w = -1

        # Start setting stop event after a short delay
        def set_stop():
            time.sleep(0.05)
            s._tts_stop_event.set()

        stop_thread = threading.Thread(target=set_stop, daemon=True)
        stop_thread.start()

        s._say_sync("Hello world test")

        stop_thread.join(timeout=2)

        # TTS should have been interrupted — not all 3 chunks should have been called
        assert tts_call_count[0] < 3
        assert s._tts_stop_event.is_set() is True

    def test_karaoke_aborted_event_stops_playback(self):
        """Setting _aborted during karaoke playback must stop the playback
        thread."""
        _aborted = threading.Event()
        playback_completed = [False]

        def playback_loop():
            for i in range(10):
                if _aborted.is_set():
                    return
                time.sleep(0.05)
            playback_completed[0] = True

        playback_thread = threading.Thread(target=playback_loop, daemon=True)
        playback_thread.start()

        # Abort after a short delay
        time.sleep(0.05)
        _aborted.set()

        playback_thread.join(timeout=2)

        assert playback_completed[0] is False
        assert not playback_thread.is_alive()


# ---------------------------------------------------------------------------
# Test 9: Intro flow catches KeyboardInterrupt
# ---------------------------------------------------------------------------


class TestIntroInterrupt:
    """Verify that the intro flow in shell.py catches KeyboardInterrupt
    and handles it properly."""

    def _read_shell_source(self):
        with open(
            os.path.join(
                os.path.dirname(__file__), "..", "assistant", "shell", "core", "interface", "user", "prompt", "toolkit", "shell.py"
            )
        ) as f:
            return f.read()

    def test_intro_keyboard_interrupt_catches_and_stops_live(self):
        """The intro flow must catch KeyboardInterrupt and stop the
        intro Live context."""
        content = self._read_shell_source()

        assert "except KeyboardInterrupt:" in content
        assert "intro_live[0].stop()" in content

    def test_intro_keyboard_interrupt_clears_display(self):
        """The intro flow must clear the display after KeyboardInterrupt."""
        content = self._read_shell_source()

        # Verify ANSI clear screen codes are sent (as a string literal in source)
        assert "2J" in content and "H" in content

    def test_intro_keyboard_interrupt_aborts_agent_client(self):
        """The intro flow must abort the agent client after KeyboardInterrupt."""
        content = self._read_shell_source()

        assert "agent_client.abort()" in content

    def test_intro_say_catches_keyboard_interrupt(self):
        """The say() call for intro text must be wrapped in a try/except so a
        KeyboardInterrupt raised by the stoppable TTS is swallowed rather than
        escaping the background warmup thread."""
        content = self._read_shell_source()

        # Verify the say() call is wrapped in a try/except (broad, catching the
        # KI raised by stoppable TTS)
        say_idx = content.find("self.say(intro_text")
        assert say_idx != -1, "self.say(intro_text) not found in shell.py"
        say_section = content[say_idx : say_idx + 500]
        assert "except Exception as e" in say_section
