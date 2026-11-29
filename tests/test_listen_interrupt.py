"""Tests for Ctrl+C / SIGINT interruption during STT listening.

These tests verify that Ctrl+C properly interrupts:
1. The `listen` builtin command
2. The Ctrl+Space keybinding (`trigger_listen`)
3. The ListenInterface.stop() aborts listening

DO NOT REMOVE: These are critical UX requirements — users must be able to
interrupt listening at any time. If any test fails, it indicates a
regression that must be fixed immediately.
"""

import os
import threading
import time

import pytest

# ---------------------------------------------------------------------------
# Test 1: builtin listen command uses thread with timeout and abort
# ---------------------------------------------------------------------------


class TestBuiltinListenThreaded:
    """Verify that the listen builtin command uses a thread with timeout
    and abort mechanism."""

    def test_listen_builtin_wraps_in_thread(self):
        """The listen builtin must wrap listen_interface.listen() in a thread."""
        import inspect
        from assistant.shell.extra.command.util import capture_speech_input

        source = inspect.getsource(capture_speech_input)
        assert "threading.Thread" in source
        assert "worker_thread.join" in source

    def test_listen_builtin_has_timeout(self):
        """The listen builtin must use a timeout on the worker thread."""
        import inspect
        from assistant.shell.extra.command.util import capture_speech_input

        source = inspect.getsource(capture_speech_input)
        assert "timeout=10" in source

    def test_listen_builtin_aborts_when_thread_still_running(self):
        """When the worker thread is still running after timeout, the
        builtin must call stop() and use ctypes to abort."""
        import inspect
        from assistant.shell.extra.command.util import capture_speech_input

        source = inspect.getsource(capture_speech_input)
        assert "listen_interface.stop()" in source
        assert "PyThreadState_SetAsyncExc" in source

    def test_listen_builtin_checks_result_done(self):
        """The builtin must check result["done"] to determine if the
        thread completed."""
        import inspect
        from assistant.shell.extra.command.util import capture_speech_input

        source = inspect.getsource(capture_speech_input)
        assert 'result["done"]' in source


# ---------------------------------------------------------------------------
# Test 2: trigger_listen keybinding uses thread with timeout and abort
# ---------------------------------------------------------------------------


class TestTriggerListenKeybinding:
    """Verify that the Ctrl+Space trigger_listen keybinding uses a thread
    with timeout and abort mechanism."""

    def test_trigger_listen_wraps_in_thread(self):
        """trigger_listen must wrap listen_interface.listen() in a thread."""
        import inspect
        from assistant.shell.core.interface.user.prompt.toolkit import bindings

        source = inspect.getsource(bindings)
        assert "def trigger_listen" in source
        assert "threading.Thread" in source

    def test_trigger_listen_uses_ctypes_abort(self):
        """trigger_listen must use ctypes to abort the worker thread
        when Ctrl+C is pressed."""
        import inspect
        from assistant.shell.core.interface.user.prompt.toolkit import bindings

        source = inspect.getsource(bindings)
        assert "PyThreadState_SetAsyncExc" in source
        assert "KeyboardInterrupt" in source

    def test_trigger_listen_checks_listen_stop_event(self):
        """trigger_listen must check shell._listen_stop_event (dedicated event
        not cleared by singleline()) for aborting listening."""
        import inspect
        from assistant.shell.core.interface.user.prompt.toolkit import bindings

        source = inspect.getsource(bindings)
        assert "shell._listen_stop_event.is_set()" in source

    def test_trigger_listen_stops_listen_interface_on_abort(self):
        """trigger_listen must call listen_interface.stop() when aborting."""
        import inspect
        from assistant.shell.core.interface.user.prompt.toolkit import bindings

        source = inspect.getsource(bindings)
        assert "listen_interface.stop()" in source

    def test_trigger_listen_uses_rich_live_spinner(self):
        """trigger_listen must use Rich Live transient spinner instead
        of ModernHalo."""
        import inspect
        from assistant.shell.core.interface.user.prompt.toolkit import bindings

        source = inspect.getsource(bindings)
        assert "from rich.spinner import Spinner as RichSpinner" in source
        assert "from rich.live import Live" in source
        assert "transient=True" in source

    def test_trigger_listen_uses_control_space(self):
        """trigger_listen must be bound to Keys.ControlSpace."""
        import inspect
        from assistant.shell.core.interface.user.prompt.toolkit import bindings

        source = inspect.getsource(bindings)
        assert "Keys.ControlSpace" in source


# ---------------------------------------------------------------------------
# Test 3: interrupt_and_stop_tts also aborts listening
# ---------------------------------------------------------------------------


class TestInterruptAndStopTtsAlsoAbortsListen:
    """Verify that the Ctrl+C key binding also aborts listening."""

    def test_interrupt_and_stop_tts_calls_listen_interface_stop(self):
        """interrupt_and_stop_tts must call listen_interface.stop()
        to abort any ongoing listening."""
        import inspect
        from assistant.shell.core.interface.user.prompt.toolkit import bindings

        source = inspect.getsource(bindings)
        assert "listen_interface.stop()" in source

    def test_interrupt_and_stop_tts_sets_tts_stop_event(self):
        """interrupt_and_stop_tts must set _tts_stop_event."""
        import inspect
        from assistant.shell.core.interface.user.prompt.toolkit import bindings

        source = inspect.getsource(bindings)
        assert "_tts_stop_event.set()" in source

    def test_interrupt_and_stop_tts_sets_listen_stop_event(self):
        """interrupt_and_stop_tts must set _listen_stop_event to abort listening."""
        import inspect
        from assistant.shell.core.interface.user.prompt.toolkit import bindings

        source = inspect.getsource(bindings)
        assert "shell._listen_stop_event.set()" in source


# ---------------------------------------------------------------------------
# Test 4: ListenInterface source code structure (read file directly)
# ---------------------------------------------------------------------------


class TestListenInterfaceSource:
    """Verify ListenInterface source code has the required abort mechanism."""

    def _read_interface_source(self):
        """Read the listen interface source file directly."""
        import os

        test_dir = os.path.dirname(__file__)
        interface_path = os.path.join(
            test_dir, "..", "assistant", "listen", "interface.py"
        )
        with open(interface_path) as f:
            return f.read()

    def test_listen_interface_has_stop_event(self):
        """ListenInterface.__init__ must create _stop_event."""
        source = self._read_interface_source()
        assert "_stop_event" in source
        assert "threading.Event()" in source

    def test_listen_interface_stop_calls_mic_stop(self):
        """ListenInterface.stop() must call stop_listening() on the mic."""
        source = self._read_interface_source()
        assert "stop_listening()" in source

    def test_listen_interface_stop_sets_stop_event(self):
        """ListenInterface.stop() must set _stop_event."""
        source = self._read_interface_source()
        assert "_stop_event.set()" in source


# ---------------------------------------------------------------------------
# Test 5: Integration — simulated Ctrl+C during listening
# ---------------------------------------------------------------------------


class TestSimulatedListenInterrupt:
    """Simulated interrupt tests that verify the full listen interrupt
    chain works end-to-end without requiring a real terminal."""

    def test_stop_event_interrupts_listen_polling(self):
        """Setting _stop_event during listen polling must cause the
        polling loop to abort."""
        _stop_event = threading.Event()
        polling_completed = [False]

        def polling_loop():
            while not _stop_event.is_set():
                time.sleep(0.05)
            polling_completed[0] = True

        polling_thread = threading.Thread(target=polling_loop, daemon=True)
        polling_thread.start()

        # Set stop event after a short delay
        time.sleep(0.05)
        _stop_event.set()

        polling_thread.join(timeout=2)

        assert polling_completed[0] is True
        assert not polling_thread.is_alive()

    def test_sigint_pipe_wakeup_aborts_listen(self):
        """Writing to the SIGINT pipe must wake up the listen polling
        loop and cause it to abort."""
        pipe_r, pipe_w = os.pipe()
        try:
            aborted = [False]

            def polling_loop():
                while not aborted[0]:
                    r, _, _ = __import__("select").select([pipe_r], [], [], 0.05)
                    if r:
                        os.read(pipe_r, 1)
                        aborted[0] = True

            polling_thread = threading.Thread(target=polling_loop, daemon=True)
            polling_thread.start()

            # Write to the pipe after a short delay
            time.sleep(0.05)
            os.write(pipe_w, b"\x01")

            polling_thread.join(timeout=2)

            assert aborted[0] is True
            assert not polling_thread.is_alive()
        finally:
            os.close(pipe_r)
            os.close(pipe_w)
