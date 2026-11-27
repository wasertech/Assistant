"""Tests for the new cohesive built-ins: ``version``, ``which``, ``cd``,
``python`` and the rapid-response ``? <question>`` path.

Covers:
- ``version`` (default, ``--help``, unknown target)
- ``which`` (hybrid built-in resolution for ``version``, PATH delegation)
- ``echo``/``interpret`` composition (``echo which version`` expands like a
  command substitution without running a side-effectful built-in)
- ``cd`` same-directory "shame protocol" guardrail vs. real directory change
- ``python -c`` in-process execution
- the ``? <question>`` NLP routing, its empty-arg hint, and the guarantee that
  the native postfix help operator (``obj?``) is NOT swallowed by the builtin.
"""

import os
from types import SimpleNamespace

import pytest


@pytest.fixture()
def xsh_env(monkeypatch):
    """Ensure XSH is loaded with a usable execer/ctx for eval/exec built-ins."""
    from xonsh.built_ins import XSH

    if XSH.env is None:
        XSH.load()
    if XSH.execer is None:
        from xonsh.execer import Execer

        XSH.execer = Execer()
        XSH.ctx = XSH.env
    return XSH


@pytest.fixture()
def cwd_restore():
    """Restore the process CWD after a test that changes it."""
    orig = os.getcwd()
    yield
    os.chdir(orig)


class FakeNlpShell:
    """Records ``_route_to_nlp`` calls; swallows errors like the real shell."""

    def __init__(self):
        self.routed = []

    def _route_to_nlp(self, text, hist=None, **kwargs):
        self.routed.append(text)

    def log_error(self, exc):  # pragma: no cover - defensive path
        pass


@pytest.fixture()
def nlp_shell(monkeypatch):
    """Install a fake shell (with a routable NLP entry point) on XSH."""
    from xonsh.built_ins import XSH

    fake = FakeNlpShell()
    monkeypatch.setattr(XSH, "shell", SimpleNamespace(shell=fake))
    monkeypatch.setattr(XSH, "history", [])
    return fake


class TestVersionBuiltin:
    def test_default_shows_assistant_version(self, xsh_env, capsys):
        from assistant import __description__, __version__

        from assistant.shell.core.builtin.util import which_version

        assert which_version([]) == 0
        out = capsys.readouterr().out.strip()
        assert out.startswith(f"Assistant {__version__}\n")
        assert out.splitlines()[1] == __description__

    def test_help_lists_subcommands(self, xsh_env, capsys):
        from assistant.shell.core.builtin.util import which_version

        assert which_version(["--help"]) == 0
        out = capsys.readouterr().out
        assert "version <cmd>" in out
        assert "version <module>" in out

    def test_unknown_target_errors(self, xsh_env, capsys):
        from assistant.shell.core.builtin.util import which_version

        rc = which_version(["no_such_cmd_xyz_12345"])
        assert rc == 1
        out = capsys.readouterr().out
        assert "not a command on PATH" in out


class TestWhichBuiltin:
    def test_version_is_hybrid(self, xsh_env, capsys):
        from assistant import __version__

        from assistant.shell.core.builtin.util import which_builtin

        assert which_builtin(["version"]) == 0
        out = capsys.readouterr().out
        assert "built-in command (Assistant)" in out
        assert f"version {__version__}" in out

    def test_help(self, xsh_env, capsys):
        from assistant.shell.core.builtin.util import which_builtin

        assert which_builtin(["--help"]) == 0
        assert "which" in capsys.readouterr().out

    def test_nonbuiltin_delegates_to_path_which(self, xsh_env, capsys):
        from assistant.shell.core.builtin.util import which_builtin

        rc = which_builtin(["no_such_cmd_xyz_12345"])
        # Either the real `which` reports it missing, or no `which` exists —
        # both are a non-zero exit and must NOT be reported as a built-in.
        assert rc == 1
        out = capsys.readouterr().out
        assert "built-in command" not in out


class TestEchoExpansion:
    """``echo which version`` behaves like ``echo $(which version)``."""

    def test_echo_which_version(self, xsh_env, capsys):
        from assistant import __version__

        from assistant.shell.core.builtin.util import interpret

        assert interpret(["which", "version"]) == 0
        out = capsys.readouterr().out
        assert "built-in command (Assistant)" in out
        assert f"version {__version__}" in out

    def test_echo_version(self, xsh_env, capsys):
        from assistant import __description__, __version__

        from assistant.shell.core.builtin.util import interpret

        assert interpret(["version"]) == 0
        out = capsys.readouterr().out.strip()
        assert out.startswith(f"Assistant {__version__}\n")
        assert out.splitlines()[1] == __description__

    def test_echo_nonbuiltin_is_verbatim(self, xsh_env, capsys):
        # A leading token that is not a pure-output built-in must print
        # literally and never trigger a side-effectful built-in.
        from assistant.shell.core.builtin.util import interpret

        assert interpret(["clear", "now"]) == 0
        assert capsys.readouterr().out.strip() == "clear now"


class TestCdBuiltin:
    def test_same_directory_no_chdir(self, xsh_env, cwd_restore, capsys):
        from xonsh.built_ins import XSH

        from assistant.shell.core.builtin.util import SHAME_PROTOCOL_DIRECTIVE, cd_builtin

        target = "/tmp"
        os.chdir(target)
        XSH.env["PWD"] = target
        before = os.getcwd()

        assert cd_builtin(target) == 0
        out = capsys.readouterr().out
        assert SHAME_PROTOCOL_DIRECTIVE in out
        assert os.getcwd() == before  # must NOT change directory

    def test_different_directory_chdirs(self, xsh_env, cwd_restore):
        from xonsh.built_ins import XSH

        from assistant.shell.core.builtin.util import cd_builtin

        os.chdir("/tmp")
        XSH.env["PWD"] = "/tmp"

        cd_builtin("/usr")
        assert os.getcwd() == "/usr"  # must actually change directory


class TestPythonBuiltin:
    def test_dash_c_runs_in_process(self, xsh_env, capsys):
        from assistant.shell.core.builtin.util import python_builtin

        assert python_builtin("-c print(6*7)") == 0
        assert capsys.readouterr().out.strip() == "42"

    def test_help(self, xsh_env, capsys):
        from assistant.shell.core.builtin.util import python_builtin

        assert python_builtin("--help") == 0
        assert "python" in capsys.readouterr().out


class TestQuestionBuiltin:
    def test_registered_as_builtin(self):
        from assistant.shell.core.builtin.util import BUILTIN_COMMANDS, question

        assert "?" in BUILTIN_COMMANDS
        assert BUILTIN_COMMANDS["?"]["fn"] is question

    def test_routes_to_nlp_with_joined_text(self, nlp_shell):
        from assistant.shell.core.builtin.util import question

        rc = question(["What", "is", "the", "de-facto", "capital?",])
        assert rc == 0
        assert nlp_shell.routed == ["What is the de-facto capital?"]

    def test_empty_prints_hint_without_nlp(self, nlp_shell, capsys):
        from assistant.shell.core.builtin.util import question

        assert question([]) == 0
        out = capsys.readouterr().out
        assert "Ask me anything" in out
        assert nlp_shell.routed == []  # no NLP call for an empty question

    def test_native_help_operator_not_swallowed(self):
        # The builtin only fires when the FIRST token is exactly "?"; postfix
        # help operators (obj?) must fall through to xonsh's native handling.
        from assistant.shell.core.builtin.util import BUILTIN_COMMANDS

        for name in ("obj?", "dict?", "printenv?"):
            assert name not in BUILTIN_COMMANDS

    def test_dispatch_catches_question_but_not_obj_help(self, nlp_shell):
        import assistant.ptk_shell.shell as shell_mod

        # "? free text" -> our builtin (first token is exactly "?")
        assert shell_mod.AssistantShell._try_builtin(None, "? What is the capital?") is True
        assert nlp_shell.routed == ["What is the capital?"]

        # "obj?" -> NOT our builtin (first token is "obj?")
        assert shell_mod.AssistantShell._try_builtin(None, "obj?") is False
