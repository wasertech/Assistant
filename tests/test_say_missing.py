"""Tests for the ``say``-missing warning and ``Say: Missing`` directive (D).

When the user runs the ``say`` builtin but the external ``say`` (tts-say)
module is unavailable, a thought-style warning is rendered and a system
directive is injected into the context so the model can help with
installation on the next turn.
"""

from types import SimpleNamespace

import pytest


class _Injector:
    """Records ``inject_say_missing`` calls; optionally raises."""

    def __init__(self, raise_exc=False):
        self.calls = []
        self.raise_exc = raise_exc

    def inject_say_missing(self):
        if self.raise_exc:
            raise RuntimeError("no orchestrator")
        self.calls.append(1)


class TestInjectSayMissing:
    """Orchestrator.inject_say_missing appends the canonical directive."""

    def _orch(self):
        from assistant.agent import Orchestrator

        return object.__new__(Orchestrator)

    def test_appends_user_role_directive(self):
        orch = self._orch()
        msgs = []
        orch.inject_say_missing(msgs)
        assert len(msgs) == 1
        assert msgs[0]["role"] == "user"
        assert msgs[0]["content"].startswith("Assistant: System: Say: Missing:\n")

    def test_directive_mentions_readme_url(self):
        orch = self._orch()
        msgs = []
        orch.inject_say_missing(msgs)
        url = (
            "https://gitlab.com/waser-technologies/technologies/say/blob/main/README.md"
        )
        assert url in msgs[0]["content"]

    def test_tokens_cached(self):
        orch = self._orch()
        msgs = []
        orch.inject_say_missing(msgs)
        assert msgs[0]["_tokens"] > 0


class TestLogSayMissing:
    """AssistantShell.log_say_missing renders the thought and injects."""

    def _shell(self, raise_exc=False):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import AssistantShell

        shell = object.__new__(AssistantShell)
        printed = []
        shell._console = SimpleNamespace(print=printed.append)
        injector = _Injector(raise_exc=raise_exc)
        shell._kernel_interface = SimpleNamespace(
            agent_client=SimpleNamespace(inject_say_missing=injector.inject_say_missing)
        )
        return shell, printed, injector

    def test_renders_thought_and_visible_hint(self):
        shell, printed, injector = self._shell()
        shell.log_say_missing("hello world")
        # The utterance is rendered in thought style (Markdown), reserved for
        # the "you asked me to say something without giving me the tools" part.
        from rich.markdown import Markdown

        thought = next(
            (
                p.renderable
                for p in printed
                if getattr(p, "renderable", None)
                and isinstance(getattr(p, "renderable", None), Markdown)
            ),
            None,
        )
        assert thought is not None
        assert "hello world" in thought.markup
        # The install hint is rendered in normal style so it is always visible,
        # even when TTS cannot be spoken — a separate, non-Markdown element.
        visible = " ".join(
            str(p)
            for p in printed
            if not (
                getattr(p, "renderable", None)
                and isinstance(getattr(p, "renderable", None), Markdown)
            )
        )
        assert "tts-say" in visible
        assert injector.calls == [1]

    def test_injection_failure_still_visible(self):
        from rich.markdown import Markdown

        shell, printed, _injector = self._shell(raise_exc=True)
        shell.log_say_missing("hello")  # must not raise
        # The install hint stays visible even when injection fails.
        visible = " ".join(
            str(p)
            for p in printed
            if not (
                getattr(p, "renderable", None)
                and isinstance(getattr(p, "renderable", None), Markdown)
            )
        )
        assert "tts-say" in visible


class TestSynthesizeSpeechRouting:
    """The ``say`` builtin routes to the warning only when TTS is unavailable."""

    @pytest.fixture()
    def fake_shell(self, monkeypatch):
        from xonsh.built_ins import XSH

        calls = []

        class FakeShell:
            kernel_interface = SimpleNamespace(is_tts=False)

            def log_say_missing(self, utterances):
                calls.append(("warn", utterances))

            def say(self, text):
                calls.append(("say", text))

            def stop_speaking(self):
                calls.append(("stop",))

            def log_response(self, md):
                calls.append(("log", str(md)))

        shell = FakeShell()
        monkeypatch.setattr(XSH, "shell", SimpleNamespace(shell=shell))
        return shell, calls

    def test_missing_module_warns_instead_of_saying(self, fake_shell):
        from assistant.shell.extra.command.util import synthesize_speech

        _shell, calls = fake_shell
        assert synthesize_speech(["hello", "world"]) == 0
        assert calls == [("warn", "hello world")]

    def test_tts_available_says(self, fake_shell):
        from assistant.shell.extra.command.util import synthesize_speech

        shell, calls = fake_shell
        shell.kernel_interface = SimpleNamespace(is_tts=True)
        assert synthesize_speech(["hello", "world"]) == 0
        assert calls == [("say", "hello world")]

    def test_stop_path_untouched(self, fake_shell):
        from assistant.shell.extra.command.util import synthesize_speech

        _shell, calls = fake_shell
        assert synthesize_speech(["stop"]) == 0
        assert calls[0] == ("stop",)
        assert ("warn", "stop") not in calls
