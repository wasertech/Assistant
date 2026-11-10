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
    # Set up the execer and context for eval-based builtins
    if XSH.execer is None:
        from xonsh.execer import Execer
        XSH.execer = Execer()
        XSH.ctx = XSH.env
    # Populate ctx with env vars so eval can resolve $HOME etc.
    for key in ("HOME", "USERNAME", "PATH"):
        if key in XSH.env and key not in XSH.ctx:
            XSH.ctx[key] = XSH.env[key]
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
        # $HOME is evaluated as a xonsh expression → PosixPath → clean str
        assert out.strip() == xsh_env["HOME"]

    def test_echo_expands_braced_home(self, xsh_env, capsys):
        import assistant.ptk_shell.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, "echo ${HOME}") is True
        out = capsys.readouterr().out
        # ${HOME} is evaluated as a xonsh expression → PosixPath → clean str
        assert out.strip() == xsh_env["HOME"]

    def test_echo_unknown_var_unchanged(self, xsh_env, capsys):
        import assistant.ptk_shell.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, "echo $NO_SUCH_VAR_12345") is True
        out = capsys.readouterr().out
        # New behavior: eval fails → falls back to printing the raw string
        assert out.strip() == "$NO_SUCH_VAR_12345"

    def test_echo_n_flag_with_var(self, xsh_env, capsys):
        import assistant.ptk_shell.shell as shell_mod

        # -n is a flag that suppresses the trailing newline
        assert shell_mod.AssistantShell._try_builtin(None, "echo -n $HOME") is True
        out = capsys.readouterr().out
        assert str(xsh_env["HOME"]) in out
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


class TestEchoEscapeFlags:
    """-e/-E control backslash-escape interpretation (GNU echo semantics)."""

    def test_e_interprets_escapes(self, xsh_env, capsys):
        import assistant.ptk_shell.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, r"echo -e a\nb") is True
        assert capsys.readouterr().out == "a\nb\n"

    def test_E_disables_escapes(self, xsh_env, capsys):
        import assistant.ptk_shell.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, r"echo -E a\nb") is True
        assert capsys.readouterr().out == "a\\nb\n"

    def test_default_is_no_interpretation(self, xsh_env, capsys):
        import assistant.ptk_shell.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, r"echo a\nb") is True
        assert capsys.readouterr().out == "a\\nb\n"

    def test_last_escape_flag_wins(self, xsh_env, capsys):
        import assistant.ptk_shell.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, r"echo -e -E a\nb") is True
        assert capsys.readouterr().out == "a\\nb\n"
        assert shell_mod.AssistantShell._try_builtin(None, r"echo -E -e a\nb") is True
        assert capsys.readouterr().out == "a\nb\n"


class TestEchoBareWord:
    """A single bare word must print literally, not run as a subprocess command.

    Regression: ``interpret`` used to ``eval`` a bare identifier (a valid
    Python name) as a xonsh expression. xonsh treats a bare name that is not
    a context variable as a subprocess command, so ``echo hello`` ran
    ``hello`` and raised ``command not found`` (which the shell then routed
    to the LLM). Now a bare word resolves from the context if it is a
    variable, otherwise it prints literally.
    """

    def test_bare_word_not_a_variable_prints_literal(self, xsh_env, capsys):
        from assistant.builtin_cmds import interpret

        # 'hello' is not a context variable → must print literally, not run
        assert "hello" not in xsh_env
        assert interpret(["hello"]) == 0
        out = capsys.readouterr().out
        assert out == "hello\n"
        assert "command not found" not in out

    def test_bare_word_that_is_a_variable_resolves(self, xsh_env, capsys):
        from xonsh.built_ins import XSH

        from assistant.builtin_cmds import interpret

        XSH.ctx["MYVAR"] = "my-value"
        try:
            assert interpret(["MYVAR"]) == 0
            out = capsys.readouterr().out
            assert out == "my-value\n"
        finally:
            XSH.ctx.pop("MYVAR", None)

    def test_expression_still_evaluates(self, xsh_env, capsys):
        from assistant.builtin_cmds import interpret

        assert interpret(["1+1"]) == 0
        out = capsys.readouterr().out
        assert out == "2\n"

    def test_quoted_bare_word_prints_literal(self, xsh_env, capsys):
        from assistant.builtin_cmds import interpret

        # Quoted single word is still a bare identifier after tokenization
        assert interpret(["hello"]) == 0
        assert capsys.readouterr().out == "hello\n"


class TestEchoXonshExpression:
    """xonsh expressions with $VAR must evaluate, not print raw.

    Regression: ``interpret`` used to gate on pure-Python ``ast.parse``,
    which rejects xonsh-specific syntax like ``$VAR`` inside a larger
    expression. ``echo list(($HOME, $USERNAME))`` therefore printed the raw
    string instead of evaluating to the list. Now xonsh's own parser/compiler
    handles it, and the result is displayed with type-aware rendering.
    """

    def test_list_of_env_vars_evaluates(self, xsh_env, capsys, monkeypatch):
        from xonsh.built_ins import XSH

        from assistant.builtin_cmds import interpret

        # Ensure USERNAME is set (may be absent in CI/root environments)
        monkeypatch.setitem(XSH.env, "USERNAME", "testuser")
        # Force the plain-print fallback so capsys can capture the output
        # (XSH.shell.print_color writes via prompt-toolkit, bypassing stdout).
        orig_shell = XSH.shell
        XSH.shell = None
        try:
            assert interpret(["list(($HOME, $USERNAME))"]) == 0
            out = capsys.readouterr().out
            # Must be a rendered list, not the raw string
            assert out.startswith("[")
            assert out.endswith("]\n")
            assert "list(" not in out  # not the raw string
        finally:
            XSH.shell = orig_shell

    def test_subprocess_command_not_executed(self, xsh_env, capsys, tmp_path):
        import os

        from assistant.builtin_cmds import interpret

        target = str(tmp_path / "echo_sideeffect")
        # Must print the command, NOT execute it (no file created)
        assert interpret([f"touch {target}"]) == 0
        out = capsys.readouterr().out
        assert out == f"touch {target}\n"
        assert not os.path.exists(target)


class TestExecuteXonshMultiline:
    """Multi-line echo must produce clean output without spurious quotes.

    Regression: single-mode execution calls ``repr()`` on the captured
    result, adding quotes around each line. ``execute_xonsh`` must strip
    them so the LLM sees clean text.
    """

    def test_multiline_echo_no_quotes(self, xsh_env):
        from assistant.tools import execute_xonsh

        res = execute_xonsh({"code": "echo a\necho b"})
        assert res["content"] == "a\nb"
        assert res["is_error"] is False
