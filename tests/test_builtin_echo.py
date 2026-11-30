"""Regression tests: builtin dispatch must expand environment variables.

The ``_try_builtin`` fast path bypasses xonsh's parser, so ``$HOME`` and
friends used to reach builtins as literal strings (``echo $HOME`` printed
``$HOME``). Dispatch now expands POSIX-style env vars (``$VAR`` and
``${VAR}``) via ``assistant.shell.core.builtin.util.expand_envvars`` before splitting;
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
        from assistant.shell.core.builtin.util import expand_envvars

        assert expand_envvars("x $HOME y") == f"x {xsh_env['HOME']} y"

    def test_braced_var(self, xsh_env):
        from assistant.shell.core.builtin.util import expand_envvars

        assert expand_envvars("x ${HOME} y") == f"x {xsh_env['HOME']} y"

    def test_braced_var_with_suffix(self, xsh_env):
        from assistant.shell.core.builtin.util import expand_envvars

        assert expand_envvars("${HOME}/bin") == f"{xsh_env['HOME']}/bin"

    def test_bare_and_braced_together(self, xsh_env):
        from assistant.shell.core.builtin.util import expand_envvars

        assert expand_envvars("$HOME ${HOME}") == f"{xsh_env['HOME']} {xsh_env['HOME']}"

    def test_unknown_var_unchanged(self, xsh_env):
        from assistant.shell.core.builtin.util import expand_envvars

        assert expand_envvars("a $NO_SUCH_VAR_12345 b") == "a $NO_SUCH_VAR_12345 b"

    def test_braced_unknown_unchanged(self, xsh_env):
        from assistant.shell.core.builtin.util import expand_envvars

        assert expand_envvars("a ${NO_SUCH_VAR_12345} b") == "a ${NO_SUCH_VAR_12345} b"

    def test_dynamic_key_unchanged(self, xsh_env):
        from assistant.shell.core.builtin.util import expand_envvars

        assert expand_envvars("rc $?") == "rc $?"

    def test_no_dollar_passthrough(self, xsh_env):
        from assistant.shell.core.builtin.util import expand_envvars

        assert expand_envvars("plain text") == "plain text"

    def test_custom_env_entry_both_forms(self, xsh_env):
        from assistant.shell.core.builtin.util import expand_envvars

        assert expand_envvars("$ASSISTANT_ECHO_TEST") == "/tmp/expanded-value"
        assert expand_envvars("${ASSISTANT_ECHO_TEST}") == "/tmp/expanded-value"


class TestBuiltinDispatchExpansion:
    """The dispatch path must actually expand before splitting."""

    def test_echo_expands_home(self, xsh_env, capsys):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, "echo $HOME") is True
        out = capsys.readouterr().out
        # $HOME is evaluated as a xonsh expression → PosixPath → clean str
        assert out.strip() == xsh_env["HOME"]

    def test_echo_expands_braced_home(self, xsh_env, capsys):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, "echo ${HOME}") is True
        out = capsys.readouterr().out
        # ${HOME} is evaluated as a xonsh expression → PosixPath → clean str
        assert out.strip() == xsh_env["HOME"]

    def test_echo_unknown_var_unchanged(self, xsh_env, capsys):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, "echo $NO_SUCH_VAR_12345") is True
        out = capsys.readouterr().out
        # New behavior: eval fails → falls back to printing the raw string
        assert out.strip() == "$NO_SUCH_VAR_12345"

    def test_echo_n_flag_with_var(self, xsh_env, capsys):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        # -n is a flag that suppresses the trailing newline
        assert shell_mod.AssistantShell._try_builtin(None, "echo -n $HOME") is True
        out = capsys.readouterr().out
        assert str(xsh_env["HOME"]) in out
        assert not out.endswith("\n")

    def test_expansion_applies_to_any_builtin(self, xsh_env, monkeypatch):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        from assistant.shell.core.builtin.util import BUILTIN_COMMANDS

        calls = []
        monkeypatch.setitem(
            BUILTIN_COMMANDS,
            "probe",
            {"fn": lambda args: calls.append(args), "description": "p", "usage": ""},
        )
        assert shell_mod.AssistantShell._try_builtin(None, "probe ${ASSISTANT_ECHO_TEST}") is True
        assert calls == [["/tmp/expanded-value"]]


class TestEchoEscapeFlags:
    """-e/-E control backslash-escape interpretation (zsh echo semantics).

    Escapes are interpreted by default; -e re-affirms, -E disables.
    """

    def test_e_interprets_escapes(self, xsh_env, capsys):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, r"echo -e a\nb") is True
        assert capsys.readouterr().out == "a\nb\n"

    def test_E_disables_escapes(self, xsh_env, capsys):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, r"echo -E a\nb") is True
        assert capsys.readouterr().out == "a\\nb\n"

    def test_default_interprets_escapes(self, xsh_env, capsys):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, r"echo a\nb") is True
        assert capsys.readouterr().out == "a\nb\n"

    def test_last_escape_flag_wins(self, xsh_env, capsys):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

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
        from assistant.shell.core.builtin.util import interpret

        # 'hello' is not a context variable → must print literally, not run
        assert "hello" not in xsh_env
        assert interpret(["hello"]) == 0
        out = capsys.readouterr().out
        assert out == "hello\n"
        assert "command not found" not in out

    def test_bare_word_that_is_a_variable_resolves(self, xsh_env, capsys):
        from xonsh.built_ins import XSH

        from assistant.shell.core.builtin.util import interpret

        XSH.ctx["MYVAR"] = "my-value"
        orig_shell = XSH.shell
        XSH.shell = None
        try:
            assert interpret(["MYVAR"]) == 0
            out = capsys.readouterr().out
            assert out == "my-value\n"
        finally:
            XSH.shell = orig_shell
            XSH.ctx.pop("MYVAR", None)

    def test_expression_still_evaluates(self, xsh_env, capsys):
        from xonsh.built_ins import XSH

        from assistant.shell.core.builtin.util import interpret

        orig_shell = XSH.shell
        XSH.shell = None
        try:
            assert interpret(["1+1"]) == 0
            out = capsys.readouterr().out
            assert out == "2\n"
        finally:
            XSH.shell = orig_shell

    def test_quoted_bare_word_prints_literal(self, xsh_env, capsys):
        from assistant.shell.core.builtin.util import interpret

        # Quoted single word is still a bare identifier after tokenization
        assert interpret(["hello"]) == 0
        assert capsys.readouterr().out == "hello\n"


class TestEchoQuotedEscapes:
    """Quoted strings must honor escape flags (zsh echo semantics).

    Backslash escapes are interpreted by default (like -e); only -E prints
    them literally. xonsh's parser pre-expands \\n / \\t inside double quotes
    regardless of flags, so interpret intercepts a single fully-quoted literal
    and applies escapes manually.
    """

    def test_e_quoted_interprets_escapes(self, xsh_env, capsys):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, r'echo -e "a\tb"') is True
        assert capsys.readouterr().out == "a\tb\n"

    def test_E_quoted_prints_literal(self, xsh_env, capsys):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, r'echo -E "a\tb"') is True
        assert capsys.readouterr().out == "a\\tb\n"

    def test_default_quoted_interprets_escapes(self, xsh_env, capsys):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, r'echo "a\tb"') is True
        assert capsys.readouterr().out == "a\tb\n"

    def test_single_quoted_e_interprets(self, xsh_env, capsys):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, r"echo -e 'a\tb'") is True
        assert capsys.readouterr().out == "a\tb\n"

    def test_non_ascii_no_mojibake(self, xsh_env, capsys):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        # -e on non-ASCII text must NOT corrupt it (unicode_escape misdecoded
        # latin-1 → cafÃ©). Our scanner preserves non-ASCII verbatim.
        assert shell_mod.AssistantShell._try_builtin(None, "echo -e café") is True
        assert capsys.readouterr().out == "café\n"


class TestEchoContextObjects:
    """Bare identifiers must resolve to context objects, not print raw.

    Regression: XSH.ctx is xonsh.environ.Env — a MutableMapping, not a dict —
    so ``isinstance(XSH.ctx, dict)`` was False and even context variables fell
    back to printing literally. Now any MutableMapping context resolves.
    """

    def test_dict_variable_resolves(self, xsh_env, capsys, monkeypatch):
        from xonsh.built_ins import XSH

        from assistant.shell.core.builtin.util import interpret

        XSH.ctx["user_config"] = {"name": "assistant", "level": 3}
        orig_shell = XSH.shell
        XSH.shell = None
        try:
            assert interpret(["user_config"]) == 0
            out = capsys.readouterr().out
            assert "assistant" in out
            assert "user_config" not in out.splitlines()[0] if out else True
        finally:
            XSH.shell = orig_shell
            XSH.ctx.pop("user_config", None)

    def test_subprocess_capture_evaluates(self, xsh_env, capsys):
        from xonsh.built_ins import XSH

        from assistant.shell.core.builtin.util import interpret

        # $(...) is an explicit capture → safe to evaluate (returns the value).
        orig_shell = XSH.shell
        XSH.shell = None
        try:
            assert interpret([r'$(echo -e "a\nb").splitlines()']) == 0
            out = capsys.readouterr().out
            # Rendered list (plain-print form strips string quotes)
            assert out == "[a, b]\n"
        finally:
            XSH.shell = orig_shell

    def test_fstring_evaluates(self, xsh_env, capsys):
        from xonsh.built_ins import XSH

        from assistant.shell.core.builtin.util import interpret

        orig_shell = XSH.shell
        XSH.shell = None
        try:
            assert interpret([r'f"hello {1+1}"']) == 0
            assert capsys.readouterr().out == "hello 2\n"
        finally:
            XSH.shell = orig_shell


class TestEchoHelpName:
    """-h must show the invoked command name, not a hardcoded one.

    Bug 2: ``interpret`` defaulted cmd_name to "echo", so ``assistant
    interpret -h`` advertised "echo". The default is now "interpret" and the
    shell passes the real invoked name.
    """

    def test_interpret_help_shows_interpret(self, xsh_env, capsys):
        from assistant.shell.core.builtin.util import interpret

        assert interpret(["-h"]) == 0
        assert "interpret" in capsys.readouterr().out

    def test_echo_help_shows_echo(self, xsh_env, capsys):
        from assistant.shell.core.builtin.util import interpret

        assert interpret(["-h"], cmd_name="echo") == 0
        assert "echo" in capsys.readouterr().out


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

        from assistant.shell.core.builtin.util import interpret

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

        from assistant.shell.core.builtin.util import interpret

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


class TestExecuteXonshEscapeSemantics:
    """echo -e/-E escape handling must survive the execute_xonsh compiled path.

    Regression: execute_xonsh compiled statements through xonsh's tokenizer,
    which pre-expands \\n \\t inside double-quoted literals at parse time,
    before interpret() ever saw the args. ``-E`` (literal) could not restore
    the escapes, so ``echo -E "backslash \\n literal"`` returned a real
    newline instead of the literal backslash-n. execute_xonsh now routes
    simple builtin subprocess calls through raw dispatch (mirroring
    ``_try_builtin``), bypassing the tokenizer so -e/-E work end-to-end.
    """

    def test_echo_E_keeps_backslash_n_literal(self, xsh_env):
        from assistant.tools import execute_xonsh

        res = execute_xonsh({"code": 'echo -E "backslash \\n literal"'})
        assert res["content"] == "backslash \\n literal"
        assert res["is_error"] is False

    def test_echo_E_keeps_tab_literal(self, xsh_env):
        from assistant.tools import execute_xonsh

        res = execute_xonsh({"code": 'echo -E "a\\tb"'})
        assert res["content"] == "a\\tb"
        assert res["is_error"] is False

    def test_echo_default_interpret_tab(self, xsh_env):
        from assistant.tools import execute_xonsh

        res = execute_xonsh({"code": 'echo "a\\tb"'})
        assert res["content"] == "a\tb"
        assert res["is_error"] is False

    def test_echo_e_interpret_tab(self, xsh_env):
        from assistant.tools import execute_xonsh

        res = execute_xonsh({"code": 'echo -e "a\\tb"'})
        assert res["content"] == "a\tb"
        assert res["is_error"] is False

    def test_echo_E_multiline_quoted_command_intact(self, xsh_env):
        """Multi-line quoted commands must not regress from raw dispatch."""
        from assistant.tools import execute_xonsh

        res = execute_xonsh({"code": 'echo "line one\\nline two"'})
        assert res["content"] == "line one\nline two"
        assert res["is_error"] is False


class TestEchoPipesRedirection:
    """Shell operators must fall through to xonsh's parser, not be swallowed
    by the builtin. Regression: ``_try_builtin`` passed the whole ``rest`` to
    the builtin, so ``echo Hello | cat`` printed "Hello | cat" verbatim and
    ``echo "hello" > echo.txt; cat echo.txt`` echoed the literal text. The
    dispatch now declines any line that parses as a non-simple subprocess
    (pipes, redirects, chains, sequences, backgrounds, substitutions), so
    xonsh executes them for real.
    """

    @staticmethod
    def _register_aliases():
        from xonsh.built_ins import XSH

        from assistant.shell.core.builtin.util import BUILTIN_COMMANDS

        for name, cmd_info in BUILTIN_COMMANDS.items():
            fn = cmd_info.get("fn")
            if fn is not None:
                XSH.aliases[name] = fn

    def test_pipe_declines(self, xsh_env):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, "echo Hello | cat") is False

    def test_redirect_declines(self, xsh_env):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, 'echo "hello" > echo.txt') is False

    def test_chain_declines(self, xsh_env):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, "echo a && echo b") is False

    def test_sequence_declines(self, xsh_env):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, "echo a; echo b") is False

    def test_background_declines(self, xsh_env):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, "echo a &") is False

    def test_substitution_declines(self, xsh_env):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, "echo $(echo hi)") is False

    def test_quoted_pipe_stays_builtin(self, xsh_env, capsys):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        # A pipe inside quotes is literal text, not a shell operator.
        assert shell_mod.AssistantShell._try_builtin(None, 'echo "a | b"') is True
        assert capsys.readouterr().out == "a | b\n"

    def test_plain_stays_builtin(self, xsh_env, capsys):
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        assert shell_mod.AssistantShell._try_builtin(None, "echo plain") is True
        assert capsys.readouterr().out == "plain\n"

    def test_pipe_end_to_end(self, xsh_env, capsys):
        """The declined line must actually execute through xonsh with aliases."""
        import sys

        from xonsh.built_ins import XSH

        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        self._register_aliases()

        def cat_alias(args, stdin=None, spec=None, stacker=None):
            data = stdin.read() if stdin is not None else b""
            if isinstance(data, bytes):
                data = data.decode()
            sys.stdout.write(data)
            return None

        XSH.aliases["cat"] = cat_alias
        assert shell_mod.AssistantShell._try_builtin(None, "echo Hello | cat") is False
        # xonsh 0.25 runs alias workers in ProcProxyThread.run(), which globally
        # swaps sys.stdout to STDOUT_DISPATCHER for the worker's lifetime; if the
        # main thread's tee_stdout() resolves out_target = sys.stdout during that
        # window, output routes through the dispatcher and unregistered threads
        # fall back to its import-time-pinned `default` (the real terminal),
        # bypassing capsys. Registering this thread in the dispatcher makes every
        # resolution land on the current sys.stdout deterministically.
        from xonsh.procs.proxies import STDOUT_DISPATCHER

        XSH.ctx = XSH.env
        with STDOUT_DISPATCHER.register(sys.stdout):
            XSH.execer.exec("echo Hello | cat", glbs=dict(XSH.ctx), mode="exec")
        assert capsys.readouterr().out == "Hello\n"

    def test_redirect_end_to_end(self, xsh_env, tmp_path):
        """The declined line must actually write the file via xonsh."""
        from xonsh.built_ins import XSH

        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        self._register_aliases()
        target = str(tmp_path / "echo.txt")
        line = f'echo "hello" > {target}'
        assert shell_mod.AssistantShell._try_builtin(None, line) is False
        XSH.execer.exec(line, glbs=dict(XSH.ctx), mode="exec")
        with open(target) as f:
            assert f.read() == "hello\n"
