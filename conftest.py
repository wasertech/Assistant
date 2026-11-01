"""Pytest configuration for the Assistant test suite."""

import threading
import warnings

import pytest

# Suppress the rich "install ipywidgets" warning at import time as a first line
# of defense (it is also cleared by pytest's per-test simplefilter, so the
# teardown fixture below is the real fix).
warnings.filterwarnings("ignore", message='install "ipywidgets" for Jupyter support')


def _stop_leaked_live_displays() -> None:
    """Stop any ``rich.live.Live`` display a test started but never stopped.

    Tests that point a shell's console at a ``MagicMock`` leave a real
    ``Live`` object running: its daemon ``_RefreshThread`` keeps calling
    ``refresh()``, and because the mock console's ``is_jupyter`` attribute
    is truthy, each refresh hits the Jupyter branch and fires
    ``UserWarning: install "ipywidgets" for Jupyter support``. The warning
    escapes pytest's per-test warning capture (it is emitted from the daemon
    thread after the test's ``catch_warnings`` context has closed), so a
    plain warning filter cannot reliably suppress it. Stopping the leaked
    displays in teardown removes the source of the warning.
    """
    for thread in threading.enumerate():
        if type(thread).__name__ != "_RefreshThread":
            continue
        if not thread.is_alive():
            continue
        live = getattr(thread, "live", None)
        if live is None:
            continue
        try:
            live.stop()
        except Exception:
            # A broken/mocked console may raise during stop(); the goal is only
            # to retire the refresh thread, so fall back to stopping the thread
            # directly.
            try:
                thread.stop()
            except Exception:
                pass


@pytest.fixture(autouse=True)
def _stop_leaked_live_displays_fixture():
    """Autouse teardown that retires leaked ``rich.live.Live`` displays."""
    yield
    _stop_leaked_live_displays()
