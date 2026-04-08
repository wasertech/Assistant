"""Tests for xonsh syntax detection in shell command processing."""

import pytest
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from assistant.tools import _is_simple_shell_command, _get_first_command


class TestXonshSubprocessCapture:
    """Tests for xonsh subprocess capture syntax $() and !()."""

    def test_dollar_subprocess(self):
        """$(command) should NOT be a simple shell command."""
        assert _is_simple_shell_command("$(ls)") is False
        assert _is_simple_shell_command("$(curl -L https://xon.sh)") is False
        assert _is_simple_shell_command("$(git status)") is False
        assert _is_simple_shell_command("$(cat /etc/passwd | grep root)") is False

    def test_bang_subprocess(self):
        """!(command) should NOT be a simple shell command."""
        assert _is_simple_shell_command("!(ls)") is False
        assert _is_simple_shell_command("!(git status)") is False
        assert _is_simple_shell_command("!(echo hello)") is False

    def test_subprocess_with_variable(self):
        """Subprocess with $VAR should NOT be a simple shell command."""
        assert _is_simple_shell_command("$(echo $HOME)") is False
        assert _is_simple_shell_command("$(ls $PWD)") is False

    def test_subprocess_in_pipeline(self):
        """Pipeline containing subprocess should NOT be simple."""
        assert _is_simple_shell_command("ls | $(grep pattern)") is False
        assert _is_simple_shell_command("$(cat file) | head") is False


class TestXonshEnvironmentVariables:
    """Tests for xonsh environment variable syntax $VAR and ${VAR}."""

    def test_dollar_variable(self):
        """$VAR syntax should NOT be a simple shell command."""
        assert _is_simple_shell_command("$HOME") is False
        assert _is_simple_shell_command("$PATH") is False
        assert _is_simple_shell_command("$USER") is False

    def test_braced_variable(self):
        """${VAR} syntax should NOT be a simple shell command."""
        assert _is_simple_shell_command("${HOME}") is False
        assert _is_simple_shell_command("${PATH}") is False

    def test_dollar_in_assignment(self):
        """$VAR in assignment should NOT be a simple shell command."""
        assert _is_simple_shell_command("$PROMPT = '@ '") is False


class TestXonshPythonEval:
    """Tests for xonsh Python eval syntax @(expression)."""

    def test_at_paren_eval(self):
        """@(expression) should NOT be a simple shell command."""
        assert _is_simple_shell_command("@(name)") is False
        assert _is_simple_shell_command("@(2+2)") is False
        assert _is_simple_shell_command("@(input('File: '))") is False

    def test_at_paren_in_echo(self):
        """@(...) in echo should NOT be a simple shell command."""
        assert _is_simple_shell_command("echo @(name) > /tmp/@(name)") is False
        assert _is_simple_shell_command("echo @(2+2)") is False

    def test_at_paren_in_alias(self):
        """@(...) in alias should NOT be a simple shell command."""
        assert _is_simple_shell_command("aliases['e'] = 'echo @(2+2)'") is False


class TestXonshPathObjects:
    """Tests for xonsh path object syntax p'/path'."""

    def test_path_literal(self):
        """p'/path' syntax should NOT be a simple shell command."""
        assert _is_simple_shell_command("p'/etc/passwd'") is False
        assert _is_simple_shell_command("p'/tmp/dir'.mkdir()") is False

    def test_path_chained_methods(self):
        """Chained path methods should NOT be simple shell commands."""
        assert _is_simple_shell_command("p'/etc/passwd'.read_text()") is False
        assert (
            _is_simple_shell_command("p'/etc/passwd'.read_text().find('usr')") is False
        )
        assert _is_simple_shell_command("p'/tmp/dir'.mkdir().cd()") is False


class TestXonshPythonInShell:
    """Tests for Python code used directly in xonsh shell mode."""

    def test_arithmetic(self):
        """Python arithmetic should NOT be a simple shell command."""
        assert _is_simple_shell_command("2 + 2") is False

    def test_string_methods(self):
        """Python string methods should NOT be a simple shell command."""
        assert _is_simple_shell_command("var = 'hello'.upper()") is False

    def test_json_module(self):
        """@.imp.json module access should NOT be a simple shell command."""
        assert _is_simple_shell_command("@.imp.json.loads('{\"a\":1}')") is False

    def test_list_comprehension(self):
        """List comprehension should NOT be a simple shell command."""
        assert _is_simple_shell_command("[i for i in range(0,10)]") is False

    def test_variable_assignment(self):
        """Python variable assignment should NOT be a simple shell command."""
        assert _is_simple_shell_command("var = 'hello'") is False
        assert _is_simple_shell_command("name = 'snail'") is False


class TestXonshPythonAttributeAccess:
    """Tests for @.imp module attribute access."""

    def test_imp_module_access(self):
        """@.imp syntax should NOT be a simple shell command."""
        assert _is_simple_shell_command("@.imp.json") is False
        assert _is_simple_shell_command("@.imp.pandas") is False
        assert _is_simple_shell_command("@.imp.os.path") is False


class TestXonshEnvironmentVariableMethods:
    """Tests for xonsh $VAR method calls like $PATH.append()."""

    def test_env_var_method_call(self):
        """$VAR.method() should NOT be a simple shell command."""
        assert _is_simple_shell_command("$PATH.append('/tmp')") is False
        assert _is_simple_shell_command("$HOME.resolve()") is False

    def test_env_var_attribute_access(self):
        """$VAR.attr should NOT be a simple shell command."""
        assert _is_simple_shell_command("$PATH.last") is False


class TestXonshJsonCapture:
    """Tests for xonsh $(@json ...) capture syntax."""

    def test_json_capture(self):
        """$(@json ...) should NOT be a simple shell command."""
        assert _is_simple_shell_command("$(@json podman ps --format json)") is False
        assert _is_simple_shell_command("$(@json ls)") is False


class TestXonshWithStatement:
    """Tests for xonsh with statement with path object."""

    def test_with_path_cd(self):
        """with p'/path'.mkdir().cd(): should NOT be a simple shell command."""
        assert _is_simple_shell_command("with p'/tmp/dir'.mkdir().cd():") is False


class TestXonshLambdaAlias:
    """Tests for xonsh lambda aliases."""

    def test_lambda_alias(self):
        """Lambda alias definition should NOT be a simple shell command."""
        assert (
            _is_simple_shell_command("aliases['a'] = lambda args: print(args)") is False
        )


class TestXonshXontrib:
    """Tests for xontrib load command."""

    def test_xontrib_load(self):
        """xontrib load should NOT be a simple shell command."""
        assert _is_simple_shell_command("xontrib load sh") is False
        assert _is_simple_shell_command("xontrib load fish_completer") is False


class TestXonshBangedSubprocess:
    """Tests for xonsh banged subprocess syntax cmd!()."""

    def test_banged_command(self):
        """cmd!() syntax should NOT be a simple shell command."""
        assert _is_simple_shell_command("nudf!(ls -la)") is False
        assert _is_simple_shell_command("cmd!(arg)") is False


class TestXonshFunctionDefinition:
    """Tests for xonsh function definitions."""

    def test_function_with_at_symbol(self):
        """Function using @.imp should NOT be a simple shell command."""
        code = """def nudf(cmd):
    return @.imp.pandas.DataFrame(
      @.imp.json.loads(
        $(nu -c @(cmd+'| to json'))))"""
        assert _is_simple_shell_command(code) is False


class TestXonshRegularShellCommands:
    """Tests that regular shell commands ARE detected as simple."""

    def test_cd_command(self):
        """Regular cd command should be simple."""
        assert _is_simple_shell_command("cd $HOME") is True

    def test_id_command(self):
        """id command without xonsh capture should be simple."""
        assert _is_simple_shell_command("id") is True
        assert _is_simple_shell_command("id whoami") is True
        # id $(whoami) contains xonsh capture, so it's NOT simple
        assert _is_simple_shell_command("id $(whoami)") is False

    def test_cat_with_grep(self):
        """cat | grep should be simple."""
        assert _is_simple_shell_command("cat /etc/passwd | grep root") is True

    def test_echo_simple(self):
        """Simple echo should be simple."""
        assert _is_simple_shell_command("echo hello") is True

    def test_touch_command(self):
        """touch command should be simple."""
        assert _is_simple_shell_command("touch file.txt") is True


class TestXonshGetFirstCommand:
    """Tests for _get_first_command with xonsh syntax."""

    def test_simple_echo(self):
        """Simple echo should extract 'echo'."""
        assert (
            _get_first_command("echo how to remove images in podman")
            == "echo how to remove images in podman"
        )

    def test_multiline_xonsh(self):
        """Multiline xonsh should extract first command."""
        code = """xontrib load sh
             fish_completer"""
        assert _get_first_command(code) == "xontrib load sh"

    def test_alias_assignment(self):
        """Alias assignment is not simple shell, returns full line."""
        # aliases['e'] = 'echo' is not a simple shell command,
        # so _get_first_command returns the full line
        result = _get_first_command("aliases['e'] = 'echo'")
        # It's not simple shell so this goes through a different path
        # The exact output depends on implementation, but it should not be empty
        assert result != ""
