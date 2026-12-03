"""Regression test for ticket #8: Ctrl+C must NOT quit the shell.

Only Ctrl+D (or an explicit quit) exits the shell. Ctrl+C during an in-flight
request aborts the request and the shell keeps running.

This test drives the REAL ``AssistantShell.cmdloop()`` end-to-end on the MAIN
thread with the REAL SIGINT mechanism: a ``_force_sigint`` handler writes to a
pipe, and the request path (a stand-in for the streaming/select loop in
``_route_to_nlp``) wakes on the pipe and raises ``KeyboardInterrupt``. The
exception must propagate up to ``cmdloop()`` and be swallowed there (flush
history, continue the loop) — never re-raised out of the loop or turned into
``SystemExit``.

Main-thread only: the signal machinery is exercised on the process main thread,
so ``cmdloop()`` runs on the main thread and a background thread delivers the
SIGINT.
"""

import os
import select
import signal
import threading
import unittest.mock

import pytest

from xonsh.built_ins import XSH


def test_ctrlc_during_request_does_not_quit():
    """Ctrl+C mid-request: cmdloop must CONTINUE, not exit."""
    from assistant.shell.core.interface.user.prompt.toolkit.shell import (
        AssistantShell,
    )

    # --- minimal XSH bootstrap -------------------------------------------------
    saved = {}
    for attr in ("exit", "env", "history"):
        saved[attr] = getattr(XSH, attr, None)
    XSH.exit = None
    XSH.env = {}
    XSH.history = unittest.mock.MagicMock()

    # --- a real pipe, mirroring main.py's _force_sigint mechanism --------------
    pipe_r, pipe_w = os.pipe()

    def _force_sigint(n, f):
        try:
            os.write(pipe_w, b"\x01")
        except OSError:
            pass

    old_handler = signal.signal(signal.SIGINT, _force_sigint)

    # --- minimal shell (no __init__, no full premain machinery) ----------------
    shell = object.__new__(AssistantShell)
    shell._pending_input_queue = unittest.mock.MagicMock()
    shell._pending_input_queue.empty.return_value = True
    shell._abort_event = threading.Event()
    shell._interrupted = False
    shell._input_reader_stop = threading.Event()
    shell._input_reader_active = threading.Event()

    def _noop(*a, **k):
        return None

    shell._start_input_reader = _noop
    shell._stop_input_reader = _noop
    shell._drain_input_queue = _noop
    shell.reset_buffer = _noop
    shell.emptyline = _noop
    shell.precmd = lambda line: line
    shell._try_builtin = lambda *a, **k: False
    shell.restore_tty_sanity = _noop

    # chat() blocks by polling the SIGINT pipe, exactly like the real streaming
    # loop; when the pipe gets data (SIGINT) it raises KeyboardInterrupt.
    chat_started = threading.Event()

    def _blocking_chat(query, history):
        chat_started.set()
        for _ in range(500):  # up to ~10s
            r, _, _ = select.select([pipe_r], [], [], 0.02)
            if r:
                try:
                    os.read(pipe_r, 1)
                except OSError:
                    pass
                raise KeyboardInterrupt()

    def _route_to_nlp(query, history):
        _blocking_chat(query, history)

    shell._route_to_nlp = _route_to_nlp

    # default() routes straight to the NLP path (bypasses xonsh execution).
    def _default(line, raw_line):
        shell._route_to_nlp(line, None)

    shell.default = _default

    # singleline: 1st call feeds a command that reaches chat(); 2nd call blanks
    # out and flips XSH.exit so the loop terminates cleanly (no SystemExit path).
    _state = {"n": 0}

    def _singleline(*a, **k):
        _state["n"] += 1
        if _state["n"] == 1:
            return "cmd"
        XSH.exit = 1
        return ""

    shell.singleline = _singleline

    loop_done = threading.Event()
    loop_error = {}

    def _run():
        try:
            shell.cmdloop()
        except SystemExit:
            loop_error["kind"] = "SystemExit"
        except KeyboardInterrupt:
            loop_error["kind"] = "KeyboardInterrupt"
        except Exception as e:  # noqa: BLE001
            loop_error["kind"] = type(e).__name__
            loop_error["exc"] = e
        finally:
            loop_done.set()

    t = threading.Thread(target=_run, daemon=True)
    t.start()

    assert chat_started.wait(timeout=5), "chat() never started"
    signal.raise_signal(signal.SIGINT)  # the "Ctrl+C"

    assert loop_done.wait(timeout=6), "cmdloop() never returned"
    assert not loop_error, (
        f"cmdloop() exited abnormally: {loop_error.get('kind')} "
        f"{loop_error.get('exc')!r}. Ctrl+C must NOT quit the shell."
    )
    # --- restore ---------------------------------------------------------------
    signal.signal(signal.SIGINT, old_handler)
    os.close(pipe_r)
    os.close(pipe_w)
    for attr, val in saved.items():
        if val is None:
            try:
                delattr(XSH, attr)
            except AttributeError:
                pass
        else:
            setattr(XSH, attr, val)


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_ctrlc_history_flushed_before_continue():
    """On Ctrl+C, cmdloop flushes history BEFORE continuing the loop."""
    from assistant.shell.core.interface.user.prompt.toolkit.shell import (
        AssistantShell,
    )

    saved = {}
    for attr in ("exit", "env", "history"):
        saved[attr] = getattr(XSH, attr, None)
    XSH.exit = None
    XSH.env = {}
    history = unittest.mock.MagicMock()
    XSH.history = history

    pipe_r, pipe_w = os.pipe()
    old_handler = signal.signal(signal.SIGINT, lambda n, f: _write(pipe_w))

    shell = object.__new__(AssistantShell)
    shell._pending_input_queue = unittest.mock.MagicMock()
    shell._pending_input_queue.empty.return_value = True
    shell._abort_event = threading.Event()
    shell._interrupted = False
    shell._input_reader_active = threading.Event()
    shell._start_input_reader = lambda *a, **k: None
    shell._stop_input_reader = lambda *a, **k: None
    shell._drain_input_queue = lambda *a, **k: None
    shell.reset_buffer = lambda *a, **k: None
    shell.emptyline = lambda *a, **k: None
    shell.precmd = lambda line: line
    shell._try_builtin = lambda *a, **k: False
    shell.restore_tty_sanity = lambda *a, **k: None

    chat_started = threading.Event()

    def _blocking_chat(query, history):
        chat_started.set()
        for _ in range(500):
            r, _, _ = select.select([pipe_r], [], [], 0.02)
            if r:
                try:
                    os.read(pipe_r, 1)
                except OSError:
                    pass
                raise KeyboardInterrupt()

    shell._route_to_nlp = lambda q, h: _blocking_chat(q, h)
    shell.default = lambda line, raw: shell._route_to_nlp(line, None)

    _state = {"n": 0}

    def _singleline(*a, **k):
        _state["n"] += 1
        if _state["n"] == 1:
            return "cmd"
        XSH.exit = 1
        return ""

    shell.singleline = _singleline

    loop_done = threading.Event()

    def _run():
        try:
            shell.cmdloop()
        finally:
            loop_done.set()

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    assert chat_started.wait(timeout=5)
    signal.raise_signal(signal.SIGINT)
    assert loop_done.wait(timeout=6)

    history.flush.assert_called_once()

    signal.signal(signal.SIGINT, old_handler)
    os.close(pipe_r)
    os.close(pipe_w)
    for attr, val in saved.items():
        if val is None:
            try:
                delattr(XSH, attr)
            except AttributeError:
                pass
        else:
            setattr(XSH, attr, val)


def _write(pipe_w):
    try:
        os.write(pipe_w, b"\x01")
    except OSError:
        pass


def test_ctrlc_aborts_llm_worker():
    """Ctrl+C mid-request must call ``agent_client.abort()`` to stop the LLM.

    SIGINT only raises KeyboardInterrupt in the MAIN thread (never the daemon
    worker), so the worker's own ``except KeyboardInterrupt`` never fires. The
    real ``_route_to_nlp`` must catch the main-thread interrupt and abort the
    agent explicitly — otherwise the LLM keeps generating after Ctrl+C.
    """
    import time

    from assistant.shell.core.interface.user.prompt.toolkit.shell import (
        AssistantShell,
    )

    shell = object.__new__(AssistantShell)
    shell._cancel_idle_timer = lambda: None
    shell._nl_start_spinner = lambda *a, **k: None
    shell._stop_all_lives = unittest.mock.MagicMock()
    shell._tts_stop_event = threading.Event()
    shell._tts_queue = None
    shell.is_debug = False

    ki = unittest.mock.MagicMock()

    def _blocking_assistant(query, on_event=None, trigger=None, interpreted=None):
        # Block until abort() is called (simulates a long LLM request).
        for _ in range(300):
            if ki.agent_client.abort.called:
                return "partial"
            time.sleep(0.01)
        return "full"

    ki.assistant = _blocking_assistant

    # Simulate SIGINT in the main thread: _nl_consume raises KeyboardInterrupt.
    shell._nl_consume = lambda handle: (_ for _ in ()).throw(KeyboardInterrupt())

    with unittest.mock.patch.object(
        AssistantShell, "kernel_interface", new=ki, create=True
    ):
        with pytest.raises(KeyboardInterrupt):
            shell._route_to_nlp("hello", None, None, None)

    assert ki.agent_client.abort.called, "agent_client.abort() was not called on Ctrl+C"
    shell._stop_all_lives.assert_called_once()
