"""Regression tests: input typed while the shell is busy is queued and executed
after the current command/NL finishes (THREAD B).

The real ``AssistantShell`` reader/drain methods are exercised against a minimal
fake ``self`` that exposes only the attributes and stubs they touch, so the tests
cover the actual implementation rather than a copy.
"""

import io
import queue
import sys
import threading
import time

import pytest

import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod
from assistant.shell.core.interface.user.prompt.toolkit.shell import AssistantShell



class FakeShell:
    """Minimal stand-in exposing the attributes/methods the reader and drain
    methods rely on."""

    # Bind the real reader loop so _start_input_reader can spawn it against the fake.
    _input_reader_loop = AssistantShell._input_reader_loop
    _stop_input_reader = AssistantShell._stop_input_reader

    def __init__(self):
        self._input_reader_stop = threading.Event()
        self._input_reader_active = threading.Event()
        self._input_reader_thread = None
        self._pending_input_queue = queue.Queue()
        self.default_calls = []
        self.precmd_calls = []
        self.builtin_calls = []
        self.emptyline_calls = 0

    def precmd(self, line):
        self.precmd_calls.append(line)
        return line

    def _try_builtin(self, raw_line):
        self.builtin_calls.append(raw_line)
        return False

    def emptyline(self):
        self.emptyline_calls += 1

    def default(self, line, raw_line):
        self.default_calls.append((line, raw_line))


@pytest.fixture
def stop_reader():
    """Yield a callable that stops and joins the reader thread."""

    def _stop(fake):
        fake._stop_input_reader()
        fake._input_reader_thread.join(timeout=2)

    yield _stop


def test_reader_starts_as_daemon(stop_reader):
    fake = FakeShell()
    AssistantShell._start_input_reader(fake)
    assert fake._input_reader_thread is not None
    assert fake._input_reader_thread.name == "assistant-input-reader"
    assert fake._input_reader_thread.daemon is True
    stop_reader(fake)
    assert not fake._input_reader_thread.is_alive()


def test_reader_reads_only_when_active(monkeypatch, stop_reader):
    fake = FakeShell()
    AssistantShell._start_input_reader(fake)
    # Active defaults to cleared: the reader must not touch stdin.

    class FlaggedStdin:
        def readline(self):
            raise AssertionError("reader must not read stdin while inactive")

    monkeypatch.setattr(sys, "stdin", FlaggedStdin())
    time.sleep(0.5)  # several loop iterations
    assert fake._pending_input_queue.empty()
    stop_reader(fake)


def test_reader_queues_active_input(monkeypatch, stop_reader):
    fake = FakeShell()
    AssistantShell._start_input_reader(fake)
    fake._input_reader_active.set()
    monkeypatch.setattr(sys, "stdin", io.StringIO("queued command\n"))
    # select must report stdin readable for the duration of the test.
    monkeypatch.setattr(
        shell_mod.select, "select", lambda r, w, e, t: (r, [], [])
    )
    try:
        assert fake._pending_input_queue.get(timeout=2) == "queued command"
    finally:
        stop_reader(fake)


def test_reader_ignores_blank_lines(monkeypatch, stop_reader):
    fake = FakeShell()
    AssistantShell._start_input_reader(fake)
    fake._input_reader_active.set()
    monkeypatch.setattr(sys, "stdin", io.StringIO("\n   \nreal line\n"))
    monkeypatch.setattr(
        shell_mod.select, "select", lambda r, w, e, t: (r, [], [])
    )
    try:
        assert fake._pending_input_queue.get(timeout=2) == "real line"
        with pytest.raises(queue.Empty):
            fake._pending_input_queue.get(timeout=0.5)
    finally:
        stop_reader(fake)


def test_drain_dispatches_in_order():
    fake = FakeShell()
    fake._pending_input_queue.put_nowait("echo one")
    fake._pending_input_queue.put_nowait("echo two")
    fake._pending_input_queue.put_nowait("   ")  # blank -> emptyline()
    AssistantShell._drain_input_queue(fake, None)
    assert fake.default_calls == [
        ("echo one", "echo one"),
        ("echo two", "echo two"),
    ]
    assert fake.precmd_calls == ["echo one", "echo two"]
    assert fake.emptyline_calls == 1
    assert fake._pending_input_queue.empty()


def test_drain_declines_builtin(monkeypatch):
    fake = FakeShell()
    def _fake_builtin(raw):
        fake.builtin_calls.append(raw)
        return True

    monkeypatch.setattr(fake, "_try_builtin", _fake_builtin)
    fake._pending_input_queue.put_nowait("clear")
    AssistantShell._drain_input_queue(fake, None)
    assert fake.default_calls == []
    assert fake.builtin_calls == ["clear"]
    assert fake._pending_input_queue.empty()


def test_drain_clears_active_flag_after_each_item():
    fake = FakeShell()
    fake._input_reader_active.set()
    fake._pending_input_queue.put_nowait("echo hi")
    AssistantShell._drain_input_queue(fake, None)
    assert not fake._input_reader_active.is_set()


def test_drain_surfaces_default_exception_without_crashing():
    fake = FakeShell()

    def boom(line, raw_line):
        raise RuntimeError("kaboom")

    fake.default = boom
    fake._pending_input_queue.put_nowait("bad")
    # Must not raise; the item is consumed.
    AssistantShell._drain_input_queue(fake, None)
    assert fake._pending_input_queue.empty()
