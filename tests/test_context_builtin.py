"""Tests for the ``context`` builtin: interactive-only guard + ``assistant context`` dispatch."""

from types import SimpleNamespace

import pytest


class FakeClient:
    """Records compact() calls; returns a success payload like the real agent client."""

    def __init__(self):
        self.calls = []

    def compact(self, **kwargs):
        self.calls.append(kwargs)
        return {
            "ok": True,
            "before_tokens": 1000,
            "after_tokens": 400,
            "pct_before": 80.0,
            "pct_after": 32.0,
            "tokens_freed": 600,
        }


@pytest.fixture()
def fake_shell():
    captured = []

    class FakeShell:
        def log_command_output(self, content):
            captured.append(str(content))

    return FakeShell(), captured


@pytest.fixture()
def shell(monkeypatch, fake_shell):
    """Install the fake shell on XSH and a controllable env."""
    from xonsh.built_ins import XSH

    fake_shell_obj, _captured = fake_shell
    monkeypatch.setattr(XSH, "shell", SimpleNamespace(shell=fake_shell_obj))
    return fake_shell


@pytest.fixture()
def interactive(monkeypatch):
    """XONSH_INTERACTIVE=true, as in a live Assistant session."""
    from xonsh.built_ins import XSH

    monkeypatch.setattr(XSH, "env", {"XONSH_INTERACTIVE": True})


@pytest.fixture()
def non_interactive(monkeypatch):
    """XONSH_INTERACTIVE absent, as in the ``assistant`` CLI single-command mode."""
    from xonsh.built_ins import XSH

    monkeypatch.setattr(XSH, "env", {})


class TestContextGuard:
    def test_guard_rejects_non_interactive(self, shell, non_interactive):
        from assistant.shell.core.builtin.util import manage_context

        rc = manage_context(["compact"])
        out = "\n".join(shell[1])
        assert rc == 1
        assert "only available inside an interactive Assistant session" in out
        assert "assistant.main" in out

    def test_guard_rejects_before_arg_parsing(self, shell, non_interactive):
        # Even a bad verb must hit the environment guard first.
        from assistant.shell.core.builtin.util import manage_context

        rc = manage_context(["bogus"])
        out = "\n".join(shell[1])
        assert rc == 1
        assert "only available inside an interactive Assistant session" in out
        assert "Unknown verb" not in out

    def test_guard_via_assist_dispatch(self, shell, non_interactive):
        from assistant.shell.core.builtin.util import assist

        rc = assist(["context", "compact"])
        out = "\n".join(shell[1])
        assert rc == 1
        assert "only available inside an interactive Assistant session" in out


class TestContextDispatch:
    def test_interactive_compact_succeeds(self, shell, interactive):
        from assistant.shell.core.builtin.util import manage_context

        client = FakeClient()
        shell[0].kernel_interface = SimpleNamespace(agent_client=client)

        rc = manage_context(["compact"])
        out = "\n".join(shell[1])
        assert rc == 0
        assert client.calls == [{"mode": "full", "layer": None}]
        assert "Context compacted (full): 1000 -> 400 tokens" in out

    def test_assist_routes_context_to_manage_context(self, shell, interactive):
        from assistant.shell.core.builtin.util import assist

        client = FakeClient()
        shell[0].kernel_interface = SimpleNamespace(agent_client=client)

        rc = assist(["context", "compact"])
        out = "\n".join(shell[1])
        assert rc == 0
        assert client.calls == [{"mode": "full", "layer": None}]
        assert "Context compacted (full)" in out

    def test_layer_scope_forwarded(self, shell, interactive):
        from assistant.shell.core.builtin.util import manage_context

        client = FakeClient()
        shell[0].kernel_interface = SimpleNamespace(agent_client=client)

        rc = manage_context(["compact", "layer", "2"])
        out = "\n".join(shell[1])
        assert rc == 0
        assert client.calls == [{"mode": "full", "layer": 2}]
        assert "Context compacted (layer 2)" in out

    def test_bad_verb_still_errors_when_interactive(self, shell, interactive):
        from assistant.shell.core.builtin.util import manage_context

        rc = manage_context(["bogus"])
        out = "\n".join(shell[1])
        assert rc == 1
        assert "Unknown verb" in out

    def test_assist_help_lists_context_subcommand(self, shell, non_interactive):
        from assistant.shell.core.builtin.util import assist

        rc = assist(["-h"])
        out = "\n".join(shell[1])
        assert rc == 0
        assert "context <verb>" in out
