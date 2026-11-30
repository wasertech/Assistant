"""Regression tests for _join_live — the zombie Rich Live spinner fix.

BUG2: ``Live.stop()`` only runs the full teardown (stopping the
``_refresh_thread``, unloading the render hook) when the live owns the
console's ``_live_stack``.  A nested live returns early, leaving the owner's
daemon refresh thread running — the zombie spinner.

``_join_live`` must stop the thread regardless of the live's stack
position.
"""

import os
from rich.console import Console
from rich.live import Live
from rich.text import Text

from assistant.shell.core.interface.user.prompt.toolkit.shell import _join_live, _StatusTicker


def _make_console():
    """A non-terminal Console (writes to devnull) so no ANSI noise leaks."""
    f = open(os.devnull, "w")
    console = Console(file=f, force_terminal=False, legacy_windows=False)
    f.close()
    return console


def test_join_live_stops_owner_thread_with_stale_live_above():
    """Owner live (has refresh thread) + a stale live pushed above it on the
    stack.  _join_live must stop the thread and leave the stack empty."""
    console = _make_console()

    # 1. Start the first live — it becomes the owner and gets a refresh thread.
    live = Live(Text("owner"), console=console, auto_refresh=True, refresh_per_second=30)
    live.start()
    thread = live._refresh_thread
    assert thread is not None, "owner live must have a refresh thread"
    assert thread.is_alive()

    # 2. Push a second (stale) live above it on the stack without starting it.
    stale = Live(Text("stale"), console=console, auto_refresh=True, refresh_per_second=30)
    console._live_stack.append(stale)
    assert console._live_stack == [live, stale]

    # 3. Force-stop the owner live.
    _join_live(live)

    # 4. The refresh thread must be signalled and no longer running.
    #    join() to let the daemon thread observe done.set() and exit.
    thread.join(timeout=1)
    assert thread.done.is_set(), "refresh thread's done Event must be set"
    assert not thread.is_alive(), "refresh thread must be dead"
    assert live._refresh_thread is None, "_refresh_thread must be cleared"
    # 5. The console's live stack must be empty (no zombie live left).
    assert console._live_stack == [], f"live stack must be empty, got {console._live_stack}"


def test_join_live_nested_live_no_thread():
    """A nested live (started while the stack was non-empty) has no refresh
    thread.  _join_live must not raise and must leave the stack consistent."""
    console = _make_console()

    owner = Live(Text("owner"), console=console, auto_refresh=True, refresh_per_second=30)
    owner.start()

    # Start a second live while the first is active → nested, no thread.
    nested = Live(Text("nested"), console=console, auto_refresh=True, refresh_per_second=30)
    nested.start()
    assert nested._nested is True
    assert nested._refresh_thread is None, "nested live must not get a refresh thread"

    _join_live(nested)
    assert nested._refresh_thread is None
    # The owner must be untouched: still owns the stack, its render hook is
    # still installed, and its refresh thread is still running.  (With the
    # old _nested-forcing bug, nested.stop() would pop the owner's hook.)
    assert console._live_stack == [owner], f"owner must still own the stack, got {console._live_stack}"
    assert owner in console._render_hooks, "owner's render hook must still be installed"
    assert owner._refresh_thread is not None and owner._refresh_thread.is_alive(), "owner's refresh thread must still be running"


def test_join_live_is_idempotent():
    """Calling _join_live twice must not raise."""
    console = _make_console()
    live = Live(Text("x"), console=console, auto_refresh=True, refresh_per_second=30)
    live.start()
    _join_live(live)
    _join_live(live)  # second call: _refresh_thread is already None


def test_status_ticker_counts_up_elapsed_and_reuses_spinner():
    """The label gains an elapsed clock after >=1s, and one persistent Spinner is
    reused across renders so its dot frame keeps animating (a fresh Spinner each
    render would always show frame 0 and look frozen)."""
    console = _make_console()
    options = console.options

    ticker = _StatusTicker("Compacting…")
    first_id = id(ticker._spinner)

    # Fresh: elapsed < 1s → plain text, no clock suffix.
    first = list(ticker.__rich_console__(console, options))
    assert len(first) == 1
    assert "·" not in str(first[0].text)

    # Simulate 2s elapsed → label must now carry the clock.
    ticker._start -= 2
    second = list(ticker.__rich_console__(console, options))
    assert len(second) == 1
    assert "· 2s" in str(second[0].text)

    # Same Spinner instance reused (frame keeps advancing), not a fresh one.
    assert id(ticker._spinner) == first_id
