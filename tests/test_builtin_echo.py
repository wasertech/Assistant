"""Regression tests: builtin dispatch must expand environment variables.

The ``_try_builtin`` fast path bypasses xonsh's parser, so ``$HOME`` and
friends used to reach builtins as literal strings (``echo $HOME`` printed
``$HOME``). Dispatch now expands POSIX-style env vars (``$VAR`` and
``${VAR}``) via ``assistant.builtin_cmds.expand_envvars`` before splitting;
unknown vars and dynamic keys (``$?``) stay literal.
"""

import pytest


@pytest.fixture()
def xsh_env(monkeypatch):
    """Ensure XSH is loaded and give the test a controlled env entry."""
    from xonsh.built_ins import XSH

    if XSH.env is None:
        XSH.load()
    monkeypatch.setitem(XSH.env, "ASSISTANT_ECHO_TEST", "/tmp/expanded-value")
    return XSH.env


class TestExpandEnvvars:
    """Direct tests of the POSIX env-var expander."""

    def test_bare_var(self, xsh_env):
        from assistant.builtin_cmds import expand_envvars

        assert expand_envvars("x $HOME y") == f"x {xsh_env['HOME']} y"

    def test_braced_var(self, xsh_env):
        from assistant.builtin_cmds import expand_envvars

        assert expand_envvars("x ${HOME} y") == f"x {xsh_env['HOME']} y"

    def test_braced_var_with_suffix(self, xsh_env):
        from assistant.builtin_cmds import expand_envvars

        assert expand_envvars("${HOME}/bin") == f"{xsh_env['HOME']}/bin"

    def test_bare_and_braced_together(self, xsh_env):
        from assistant.builtin_cmds import expand_envvars

        assert expand_envvars("$HOME ${HOME}") == f"{xsh_env['HOME']} {xsh_env['HOME']}"

    def test_unknown_var_unchanged(self, xsh_env):
        from assistant.builtin_cmds import expand_envvars

        assert expand_envvars("a $NO_SUCH_VAR_12345 b") == "a $NO_SUCH_VAR_12345 b"

    def test_braced_unknown_unchanged(self, xsh_env):
        from assistant.builtin_cmds import expand_envvars

        assert expand_envvars("a ${NO_SUCH_VAR_12345} b") == "a ${NO_SUCH_VAR_12345} b"

    def test_dynamic_key_unchanged(self, xsh_env):
        from assistant.builtin_cmds import expand_envvars

        assert expand_envvars("rc $?") == "rc $?"

    def test_no_dollar_passthrough(self, xsh_env):
        from assistant.builtin_cmds import expand_envvars

        assert expand_envvars("plain text") == "plain text"

    def test_custom_env_entry_both_forms(self, xsh_env):
        from assistant.builtin_cmds import expand_envvars

        assert expand_envvars("$ASSISTANT_ECHO_TEST") == "/tmp/expanded-value"
        assert expand_envvars("${ASSISTANT_ECHO_TEST}") == "/tmp/expanded-value"


class TestBuiltinDispatchExpansion:
    """The dispatch path must actually expand before splitting."""

    def test_echo_expands_home(self, xsh_env, capsys):
        import assistant.ptk_shell.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, "echo $HOME") is True
        out = capsys.readouterr().out
        assert out.endswith(f"{xsh_env['HOME']}\n")

    def test_echo_expands_braced_home(self, xsh_env, capsys):
        import assistant.ptk_shell.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, "echo ${HOME}") is True
        out = capsys.readouterr().out
        assert out.endswith(f"{xsh_env['HOME']}\n")

    def test_echo_unknown_var_unchanged(self, xsh_env, capsys):
        import assistant.ptk_shell.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, "echo $NO_SUCH_VAR_12345") is True
        out = capsys.readouterr().out
        assert out.endswith("$NO_SUCH_VAR_12345\n")

    def test_echo_n_flag_with_var(self, xsh_env, capsys):
        import assistant.ptk_shell.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, "echo -n $HOME") is True
        out = capsys.readouterr().out
        assert out.endswith(xsh_env["HOME"])
        assert not out.endswith("\n")

    def test_expansion_applies_to_any_builtin(self, xsh_env, monkeypatch):
        import assistant.ptk_shell.shell as shell_mod

        from assistant.builtin_cmds import BUILTIN_COMMANDS

        calls = []
        monkeypatch.setitem(
            BUILTIN_COMMANDS,
            "probe",
            {"fn": lambda args: calls.append(args), "description": "p", "usage": ""},
        )
        assert shell_mod.AssistantShell._try_builtin(None, "probe ${ASSISTANT_ECHO_TEST}") is True
        assert calls == [["/tmp/expanded-value"]]
