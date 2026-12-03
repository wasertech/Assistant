"""Regression tests for A4 (broken-interupt): generate_intro must stop the
intro Live cleanly when the intro aborts (Ctrl+C) or fails.

The fix routes cleanup through ``_join_live`` (which force-stops the refresh
thread and removes the live from the stack by identity) instead of the bare
``.stop()`` that could leave a zombie ``_RefreshThread`` / leaked stack entry.
"""

from io import StringIO
from types import SimpleNamespace

from rich.console import Console
from rich.live import Live

from assistant.shell.core.interface.user.prompt.toolkit.shell import AssistantShell


def _shell_with_console(monkeypatch):
    """AssistantShell (no __init__) whose console renders into a StringIO buffer."""
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, legacy_windows=False)
    shell = object.__new__(AssistantShell)
    shell._console = console
    shell._kernel_interface = SimpleNamespace()
    shell.is_debug = False
    return shell, console


def _configure_ki(shell, get_intro, is_tts=False):
    ki = shell._kernel_interface
    ki.spinner = SimpleNamespace(
        text="",
        start=lambda: None,
        stop=lambda: None,
    )
    ki.agent_client = SimpleNamespace(abort=lambda: None)
    ki.is_tts = is_tts
    ki.get_intro = get_intro


def _get_intro_stream_then_raise(exc):
    """get_intro that fires one stream (which starts the intro Live) then raises."""

    def get_intro(on_event, abort_event=None):
        on_event({"type": "response_stream", "text": "intro chunk"})
        raise exc

    return get_intro


def _capture_lives(monkeypatch):
    """Record every Rich Live instantiated during generate_intro, remembering
    the refresh thread each live owns (owner lives start a thread; nested ones
    do not)."""
    created = []

    class _RecordingLive(Live):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            created.append(self)

        def start(self):
            super().start()
            self._thread_at_start = self._refresh_thread

    monkeypatch.setattr("rich.live.Live", _RecordingLive)
    return created


def _intro_live_with_thread(created):
    """The intro Live is the stack owner, so it is the one that started a thread."""
    for live in created:
        if getattr(live, "_thread_at_start", None) is not None:
            return live
    raise AssertionError("no intro Live with a refresh thread was created")


def test_generate_intro_exception_stops_intro_live(monkeypatch):
    """A failed intro must stop the intro Live's refresh thread and leave the
    console's live stack empty — no zombie spinner."""
    shell, console = _shell_with_console(monkeypatch)
    _configure_ki(shell, _get_intro_stream_then_raise(Exception("boom")))
    created = _capture_lives(monkeypatch)

    assert shell.generate_intro() is None

    intro_live = _intro_live_with_thread(created)
    thread = intro_live._thread_at_start
    assert thread is not None
    thread.join(timeout=1)
    assert not thread.is_alive(), "intro Live refresh thread must be stopped"
    assert intro_live._refresh_thread is None
    assert (
        console._live_stack == []
    ), f"live stack must be empty, got {console._live_stack}"


def test_generate_intro_ctrlc_stops_intro_live(monkeypatch):
    """Ctrl+C while the intro streams must clean up the intro Live the same way."""
    shell, console = _shell_with_console(monkeypatch)
    _configure_ki(shell, _get_intro_stream_then_raise(KeyboardInterrupt()))
    created = _capture_lives(monkeypatch)

    assert shell.generate_intro() is None

    intro_live = _intro_live_with_thread(created)
    thread = intro_live._thread_at_start
    thread.join(timeout=1)
    assert not thread.is_alive()
    assert console._live_stack == []


def test_generate_intro_no_tts_normal_path_joins_intro_live(monkeypatch):
    """When TTS is unavailable, say() returns early without joining the intro
    Live; the post-say cleanup must still join it (no leak on the happy path)."""
    shell, console = _shell_with_console(monkeypatch)

    def get_intro(on_event, abort_event=None):
        on_event({"type": "response_stream", "text": "intro chunk"})

    _configure_ki(shell, get_intro, is_tts=False)
    created = _capture_lives(monkeypatch)

    assert shell.generate_intro() is not None

    intro_live = _intro_live_with_thread(created)
    thread = intro_live._thread_at_start
    assert thread is not None
    thread.join(timeout=1)
    assert not thread.is_alive()
    assert console._live_stack == []

def test_generate_intro_preserves_text_on_tts_ctrlc(monkeypatch):
    """When TTS is interrupted (Ctrl+C) mid-speech, the intro that was already
    streamed must be preserved and logged, not dropped."""
    shell, console = _shell_with_console(monkeypatch)

    def get_intro(on_event, abort_event=None):
        on_event({"type": "response_stream", "text": "Welcome!"})

    _configure_ki(shell, get_intro, is_tts=True)
    created = _capture_lives(monkeypatch)

    def _raise_ki(text, live=None):
        raise KeyboardInterrupt()

    monkeypatch.setattr(shell, "say", _raise_ki)

    assert shell.generate_intro() == "Welcome!", "intro text must survive TTS interruption"
    assert console._live_stack == []


def test_generate_intro_hides_reasoning_inline(monkeypatch):
    """The intro is a warmup (layer 1): zero tools and no reflection, so a
    thinking model's reasoning (thinking_stream) must NOT be shown inline with
    the intro. Only the visible intro text is displayed."""
    shell, console = _shell_with_console(monkeypatch)

    def get_intro(on_event, abort_event=None):
        on_event({"type": "thinking_stream", "text": "reasoning"})
        on_event({"type": "response_stream", "text": "Welcome!"})

    _configure_ki(shell, get_intro, is_tts=False)
    created = _capture_lives(monkeypatch)

    assert shell.generate_intro() == "Welcome!"

    intro_live = _intro_live_with_thread(created)
    markup = str(intro_live.renderable.markup)
    assert "reasoning" not in markup, "reasoning must not be shown with the intro"
    assert "Welcome!" in markup, "visible intro text must be shown"
