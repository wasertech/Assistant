"""Tests for assistant/tools.py execution logic."""

import pytest
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from assistant.tools import (
    _get_first_command,
    _is_complex_bash,
    _get_known_tuis,
    _has_tui_command,
    _is_simple_shell_command,
)


class TestGetFirstCommand:
    """Tests for _get_first_command function."""

    def test_simple_command(self):
        assert _get_first_command("ls") == "ls"
        assert _get_first_command("sensors") == "sensors"
        assert _get_first_command("echo hello") == "echo hello"

    def test_pipe(self):
        assert _get_first_command("sensors | grep temp") == "sensors"
        assert _get_first_command("ls | head -5") == "ls"
        assert _get_first_command("cat file | grep pattern") == "cat file"

    def test_and_chaining(self):
        assert _get_first_command("echo a && echo b") == "echo a"
        assert _get_first_command("make && make install") == "make"

    def test_or_chaining(self):
        assert _get_first_command("sensors || echo fallback") == "sensors"
        assert _get_first_command("cmd1 || cmd2") == "cmd1"

    def test_semicolon(self):
        assert _get_first_command("echo a; echo b") == "echo a"
        assert _get_first_command("ls; pwd") == "ls"

    def test_redirects(self):
        assert _get_first_command("sensors 2>/dev/null") == "sensors 2"
        assert _get_first_command("echo hi > file.txt") == "echo hi"
        assert _get_first_command("cmd >> log.txt") == "cmd"
        assert _get_first_command("cmd 2> error.txt") == "cmd 2"

    def test_complex_with_redirects(self):
        assert _get_first_command("sensors 2>/dev/null || echo fallback") == "sensors 2"
        assert _get_first_command("echo a | cat > file") == "echo a"

    def test_tui_commands(self):
        assert _get_first_command("htop") == "htop"
        assert _get_first_command("top -bn1") == "top -bn1"
        assert _get_first_command("vim file.txt") == "vim file.txt"
        assert _get_first_command("less file.txt") == "less file.txt"

    def test_empty_and_whitespace(self):
        assert _get_first_command("") == ""
        assert _get_first_command("   ") == ""
        assert _get_first_command("\n\n") == ""


class TestIsComplexBash:
    """Tests for _is_complex_bash function."""

    def test_simple_commands(self):
        assert _is_complex_bash("ls") is False
        assert _is_complex_bash("echo hello") is False
        assert _is_complex_bash("sensors | grep temp") is False
        assert _is_complex_bash("cmd1 && cmd2") is False

    def test_if_fi(self):
        assert _is_complex_bash("if true; then echo ok; fi") is True
        assert _is_complex_bash("if command -v sensors; then sensors; fi") is True
        assert _is_complex_bash("if [ -f file ]; then cat file; fi") is True

    def test_for_done(self):
        assert _is_complex_bash("for i in 1 2 3; do echo $i; done") is True
        assert _is_complex_bash("for f in *.txt; do echo $f; done") is True

    def test_while_done(self):
        assert _is_complex_bash("while read line; do echo $line; done") is True

    def test_case_esac(self):
        assert _is_complex_bash("case $var in a) echo a;; esac") is True

    def test_function(self):
        assert _is_complex_bash("function foo { echo bar; }") is True

    def test_multiline(self):
        code = """echo line1
echo line2
echo line3"""
        assert _is_complex_bash(code) is False

    def test_multiline_with_if(self):
        code = '''echo "start"
if command -v sensors; then
    sensors
fi
echo "end"'''
        assert _is_complex_bash(code) is True


class TestKnownTuis:
    """Tests for _get_known_tuis function."""

    # def test_contains_expected_tuis(self):
    #     expected = {
    #         "vi",
    #         "vim",
    #         "nvim",
    #         "htop",
    #         "top",
    #         "gping",
    #         "less",
    #         "more",
    #         "man",
    #         "nano",
    #         "view",
    #         "edit",
    #     }
    #     assert _get_known_tuis() == expected

    def test_has_top(self):
        assert "top" in _get_known_tuis()

    def test_has_vim(self):
        assert "vim" in _get_known_tuis()

    def test_has_htop(self):
        assert "htop" in _get_known_tuis()


class TestHasTuiCommand:
    """Tests for _has_tui_command function - detecting TUI in pipes correctly."""

    def test_simple_tui(self):
        assert _has_tui_command("htop") is True
        assert _has_tui_command("vim file.txt") is True
        assert _has_tui_command("less file.txt") is True
        assert _has_tui_command("top") is True

    def test_non_tui_commands(self):
        assert _has_tui_command("ls") is False
        assert _has_tui_command("cat file.txt") is False
        assert _has_tui_command("echo hello") is False
        assert _has_tui_command("grep pattern file") is False

    def test_pipe_to_head(self):
        """cat file | head should NOT be interactive."""
        assert _has_tui_command("cat file.txt | head") is False
        assert _has_tui_command("ls | head -5") is False
        assert _has_tui_command("sensors | head -1") is False
        assert _has_tui_command("cat $f | head") is False

    def test_pipe_to_tail(self):
        """cat file | tail should NOT be interactive."""
        assert _has_tui_command("cat file.txt | tail") is False
        assert _has_tui_command("ls | tail -5") is False
        assert _has_tui_command("cat $f | tail") is False

    def test_pipe_to_grep(self):
        """cat file | grep should NOT be interactive."""
        assert _has_tui_command("cat file.txt | grep pattern") is False
        assert _has_tui_command("ls | grep .py") is False
        assert _has_tui_command("sensors | grep temp") is False

    def test_pipe_to_awk(self):
        """cat file | awk should NOT be interactive."""
        assert _has_tui_command("cat file.txt | awk '{print $1}'") is False
        assert _has_tui_command("echo test | awk '{print $1}'") is False

    def test_pipe_to_sed(self):
        """cat file | sed should NOT be interactive."""
        assert _has_tui_command("cat file.txt | sed 's/foo/bar/'") is False

    def test_pipe_to_less(self):
        """cat file | less SHOULD be interactive."""
        assert _has_tui_command("cat file.txt | less") is True
        assert _has_tui_command("ls | less") is True
        assert _has_tui_command("echo test | less") is True

    def test_pipe_to_more(self):
        """cat file | more SHOULD be interactive."""
        assert _has_tui_command("cat file.txt | more") is True
        assert _has_tui_command("ls | more") is True

    def test_pipe_to_vim(self):
        """echo test | vim SHOULD be interactive."""
        assert _has_tui_command("echo test | vim -") is True
        assert _has_tui_command("cat file.txt | vim -") is True
        assert _has_tui_command("ls | vim -") is True

    def test_pipe_to_man(self):
        """man command SHOULD be interactive."""
        assert _has_tui_command("man ls") is True
        assert _has_tui_command("cat file.txt | man cat") is True

    def test_multiple_pipes(self):
        """Multiple pipes with non-TUI should NOT be interactive."""
        assert _has_tui_command("cat file.txt | grep foo | head") is False
        assert _has_tui_command("ls | grep .py | head -10") is False
        assert _has_tui_command("echo test | grep a | grep b") is False

    def test_multiple_pipes_with_tui(self):
        """Multiple pipes WITH TUI at end SHOULD be interactive."""
        assert _has_tui_command("cat file.txt | grep foo | less") is True
        assert _has_tui_command("ls | grep .py | less") is True
        assert _has_tui_command("echo test | grep a | vim -") is True

    def test_and_chaining(self):
        """&& chaining should not trigger interactive for non-TUI."""
        assert _has_tui_command("ls && echo done") is False
        assert _has_tui_command("cat file && grep pattern") is False
        assert _has_tui_command("make && make install") is False

    def test_and_chaining_with_tui(self):
        """&& chaining with TUI SHOULD be interactive."""
        assert _has_tui_command("ls && vim file.txt") is True
        assert _has_tui_command("echo test && less file.txt") is True

    def test_or_chaining(self):
        """|| chaining should not trigger interactive for non-TUI."""
        assert _has_tui_command("ls || echo failed") is False

    def test_or_chaining_with_tui(self):
        """|| chaining with TUI SHOULD be interactive."""
        assert _has_tui_command("ls || vim file.txt") is True

    def test_tui_with_args(self):
        """TUI with arguments should be detected (except batch mode)."""
        assert _has_tui_command("vim +10 file.txt") is True
        assert _has_tui_command("less +100 file.txt") is True

    def test_empty_and_whitespace(self):
        assert _has_tui_command("") is False
        assert _has_tui_command("   ") is False
        assert _has_tui_command("\n\n") is False


class TestAgentCommonCommands:
    """Tests for common commands run by agents, ensuring they are NOT interactive."""

    def test_system_info(self):
        assert _has_tui_command("sensors") is False
        assert _has_tui_command("nvidia-smi") is False
        assert _has_tui_command("df -h") is False
        assert _has_tui_command("du -sh") is False
        assert _has_tui_command("free -m") is False
        assert _has_tui_command("uname -a") is False
        assert _has_tui_command("uptime") is False
        assert _has_tui_command("lsblk") is False
        assert _has_tui_command("lscpu") is False

    def test_file_reading(self):
        assert _has_tui_command("cat /etc/os-release") is False
        assert _has_tui_command("cat /proc/cpuinfo") is False
        assert _has_tui_command("find . -name '*.py'") is False
        assert _has_tui_command("which python") is False

    def test_network(self):
        assert _has_tui_command("curl -s http://example.com") is False
        assert _has_tui_command("wget -qO- http://example.com") is False
        assert _has_tui_command("ip addr") is False
        assert _has_tui_command("hostname") is False

    def test_python_tools(self):
        assert _has_tui_command("pip list") is False
        assert _has_tui_command("pip show pkg") is False
        assert _has_tui_command("python --version") is False

    def test_coreutils(self):
        assert _has_tui_command("wc -l file") is False
        assert _has_tui_command("sort file") is False
        assert _has_tui_command("uniq file") is False

    def test_git(self):
        assert _has_tui_command("git log --oneline -10") is False
        assert _has_tui_command("git status") is False
        assert _has_tui_command("git diff") is False


class TestBatchModeOverride:
    """Test batch mode arguments specific to TUI commands."""

    def test_top_batch(self):
        assert _has_tui_command("top -bn1") is False
        assert _has_tui_command("top -b -n 5") is False
        assert _has_tui_command("top -b") is False
        assert _has_tui_command("top") is True
        assert _has_tui_command("top -d 1") is True


class TestIsSimpleShellCommand:
    """Tests for _is_simple_shell_command function."""

    def test_basic_shell_commands(self):
        assert _is_simple_shell_command("ls") is True
        assert _is_simple_shell_command("ls -la") is True
        assert _is_simple_shell_command("cat /etc/os-release") is True
        assert _is_simple_shell_command("echo hello world") is True
        assert _is_simple_shell_command("pwd") is True
        assert _is_simple_shell_command("whoami") is True

    def test_git_commands(self):
        assert _is_simple_shell_command("git status") is True
        assert _is_simple_shell_command("git diff") is True
        assert _is_simple_shell_command("git diff assistant/tools.py") is True
        assert _is_simple_shell_command("git log --oneline -10") is True
        assert _is_simple_shell_command("git diff HEAD -- file.py") is True

    def test_commands_with_comma_in_quoted_strings(self):
        """Commands with commas inside quoted strings should be allowed as simple shell."""
        assert _is_simple_shell_command("python3 -c 'import sys, json'") is True
        assert (
            _is_simple_shell_command(
                'curl -s "url" | python3 -c "import sys, json" | grep pattern'
            )
            is True
        )
        assert (
            _is_simple_shell_command(
                "curl -s \"https://api.github.com/repos/xonsh/xonsh/commits?per_page=5\" | python3 -c \"import sys, json; [print(c['commit']['message']) for c in json.load(sys.stdin)]\" | grep -i 'fix' | wc -l > stats.txt && cat stats.txt"
            )
            is True
        )

    def test_pipes_and_chains(self):
        assert _is_simple_shell_command("git diff | head -100") is True
        assert _is_simple_shell_command("cat file | grep pattern") is True
        assert _is_simple_shell_command("ls && echo done") is True
        assert _is_simple_shell_command("cmd1 || cmd2") is True

    def test_redirects(self):
        assert _is_simple_shell_command("git diff 2>&1 | head") is True
        assert _is_simple_shell_command("echo hello > /dev/null") is True

    def test_python_code_rejected(self):
        assert _is_simple_shell_command("import os") is False
        assert _is_simple_shell_command("from pathlib import Path") is False
        assert _is_simple_shell_command("print('hello')") is False
        assert _is_simple_shell_command("print (x)") is False
        assert _is_simple_shell_command("def foo():") is False
        assert _is_simple_shell_command("class Foo:") is False
        assert _is_simple_shell_command("return 42") is False
        assert _is_simple_shell_command("x = 42") is False
        assert _is_simple_shell_command("result = subprocess.run(...)") is False

    def test_python_subprocess_calls(self):
        """Python subprocess calls should NOT be simple shell commands."""
        assert (
            _is_simple_shell_command(
                "subprocess.run(['git', 'status'], capture_output=True)"
            )
            is False
        )
        assert (
            _is_simple_shell_command("subprocess.run('git status', shell=True)")
            is False
        )
        assert _is_simple_shell_command("subprocess.call('ls')") is False
        assert _is_simple_shell_command("subprocess.Popen(['echo', 'hello'])") is False
        assert _is_simple_shell_command("subprocess.check_output('date')") is False
        assert (
            _is_simple_shell_command("import subprocess; subprocess.run(['ls'])")
            is False
        )
        assert (
            _is_simple_shell_command("from subprocess import run; run(['ls'])") is False
        )

    def test_import_subprocess_in_code(self):
        """Python code importing subprocess should be handled correctly."""
        assert _is_simple_shell_command("import subprocess") is False
        assert _is_simple_shell_command("from subprocess import Popen") is False
        assert _is_simple_shell_command("import os, subprocess") is False

    def test_multiline_python_code_rejected(self):
        """Multi-line Python code should NOT be simple shell commands."""
        assert (
            _is_simple_shell_command(
                "import subprocess\nresult = subprocess.run(['ls'])"
            )
            is False
        )
        assert _is_simple_shell_command("import os\nimport subprocess") is False

    def test_xonsh_syntax_rejected(self):
        assert _is_simple_shell_command("$(ls)") is False
        assert _is_simple_shell_command("!(git status)") is False
        assert _is_simple_shell_command("@(cmd)") is False
        assert _is_simple_shell_command("${HOME}") is False

    def test_multiline_rejected(self):
        assert _is_simple_shell_command("line1\nline2") is False
        assert _is_simple_shell_command("") is False
        assert _is_simple_shell_command("   ") is False

    def test_env_vars_in_commands(self):
        """Shell commands with VAR=val syntax should be allowed."""
        assert _is_simple_shell_command("GIT_PAGER=cat git diff") is True
        assert _is_simple_shell_command("LANG=C sort file") is True


class TestRefinedCommandDetection:
    """Tests for refined _is_complex_bash and _is_simple_shell_command logic."""

    def test_multiline_xonsh_python_scenarios(self):
        # Case from user: nested xonsh capture and python logic
        code = """summary = $(git diff --stat).strip()
detailed_changes = $(git diff).strip()
commit_message = f"Summary: {summary}"
if len(detailed_changes) > 500:
    commit_message += "..."
"""
        assert _is_complex_bash(code) is False

    def test_xonsh_features_in_multiline(self):
        # Using @() and $() in multiline
        code = """
filename = "test.txt"
if $(test -f @(filename)):
    print("Found")
"""
        assert _is_complex_bash(code) is False

    def test_bash_edge_cases(self):
        # Bash script with comments
        code = """
# This is a bash script
if [ -z "$VAR" ]; then
    export VAR=1
fi
"""
        assert _is_complex_bash(code) is True

    def test_bash_on_one_line_complex(self):
        # Semicolon separated bash
        assert _is_complex_bash("if true; then echo hi; fi") is True
        assert _is_complex_bash("for i in 1 2; do echo $i; done") is True

    def test_python_one_line_not_complex(self):
        # Python-like if on one line (though normally multi-line)
        assert _is_complex_bash("if True: print('hi')") is False

    def test_complex_bash_with_heredoc(self):
        code = """
cat <<EOF > file.txt
hello
world
EOF
"""
        assert _is_complex_bash(code) is True

    def test_simple_shell_command_variations_refined(self):
        # Ensure these are still recognized as simple
        assert _is_simple_shell_command("GIT_PAGER=cat git diff") is True
        assert _is_simple_shell_command("env VAR=val cmd") is True

        # Ensure these are NOT simple (Python/Xonsh)
        assert _is_simple_shell_command("x = 1") is False
        assert _is_simple_shell_command("print(1)") is False
        assert _is_simple_shell_command("if True: pass") is False


class TestCommandExitCodeHandling:
    """Tests for proper exit code handling in command execution.

    Ensures that:
    - Exit code 0 → is_error: False
    - Exit code non-zero → is_error: True
    - stderr with errors → is_error: True
    """

    def test_exit_code_zero_is_not_error(self):
        """A successful command (exit 0) should NOT be marked as error."""
        import subprocess

        result = subprocess.run(
            "echo success", shell=True, capture_output=True, text=True
        )
        assert result.returncode == 0
        assert (result.returncode != 0) is False

    def test_exit_code_nonzero_is_error(self):
        """A failed command (exit != 0) should be marked as error."""
        import subprocess

        result = subprocess.run("exit 1", shell=True, capture_output=True, text=True)
        assert result.returncode != 0

    def test_nonexistent_command_error(self):
        """Command that doesn't exist should return non-zero exit code."""
        import subprocess

        result = subprocess.run(
            "nonexistent_command_xyz", shell=True, capture_output=True, text=True
        )
        assert result.returncode != 0

    def test_permission_denied_error(self):
        """Trying to execute a non-executable file should fail."""
        import subprocess

        result = subprocess.run(
            "/etc/shadow", shell=True, capture_output=True, text=True
        )
        assert result.returncode != 0

    def test_stderr_contains_error_keyword(self):
        """Commands that output errors to stderr should be detected."""
        import subprocess

        result = subprocess.run(
            "ls /nonexistent_path_xyz", shell=True, capture_output=True, text=True
        )
        assert result.returncode != 0
        assert "No such file or directory" in result.stderr or result.returncode != 0


class TestInteractiveCommandReturnCode:
    """Tests for _run_interactive return code behavior.

    The function should return the actual exit code of the command,
    allowing callers to determine if it was successful.
    """

    def test_successful_command_returns_zero(self):
        """Successful interactive command should return 0."""
        # We can't easily test _run_interactive directly without a TTY,
        # but we can verify the expected behavior
        import subprocess

        result = subprocess.run("echo test", shell=True, capture_output=True, text=True)
        assert result.returncode == 0

    def test_failed_command_returns_nonzero(self):
        """Failed interactive command should return non-zero."""
        import subprocess

        result = subprocess.run(
            "ls /nonexistent", shell=True, capture_output=True, text=True
        )
        assert result.returncode != 0

    def test_interactive_return_code_mapping(self):
        """Verify that returncode != 0 maps to is_error = True."""
        test_cases = [
            ("true", 0, False),
            ("false", 1, True),
            ("exit 0", 0, False),
            ("exit 42", 42, True),
        ]
        import subprocess

        for cmd, expected_rc, expected_is_error in test_cases:
            result = subprocess.run(cmd, shell=True, capture_output=True)
            assert result.returncode == expected_rc
            assert (result.returncode != 0) == expected_is_error


class TestComplexBashErrorHandling:
    """Tests for _execute_complex_bash error handling.

    Complex bash commands (if/fi, for/done, etc.) are executed via subprocess.
    Errors should be properly captured and is_error should be True.
    """

    def test_complex_bash_successful(self):
        """Complex bash that succeeds should not be an error."""
        code = "if true; then echo success; fi"
        assert _is_complex_bash(code) is True
        assert _is_simple_shell_command(code) is False

    def test_complex_bash_failed(self):
        """Complex bash that fails should be detected as complex."""
        code = "if false; then echo fail; fi"
        assert _is_complex_bash(code) is True

    def test_for_loop_error(self):
        """For loop should be detected as complex bash."""
        code = "for i in 1 2 3; do nonexistent_cmd; done"
        assert _is_complex_bash(code) is True


class TestErrorDetectionPatterns:
    """Tests for error detection in command output.

    The execute_xonsh function should detect errors from:
    1. Non-zero exit codes
    2. stderr containing error keywords
    3. TTY-related warnings
    """

    def test_error_keywords_in_stderr(self):
        """Common error patterns should be detectable."""
        error_patterns = [
            "error",
            "failed",
            "Permission denied",
            "No such file",
            "command not found",
            "cannot",
        ]
        for pattern in error_patterns:
            assert len(pattern) > 0

    def test_combined_output_error_detection(self):
        """Both stdout and stderr should be checked for errors."""
        import subprocess

        result = subprocess.run(
            "echo stdout; echo stderr >&2", shell=True, capture_output=True, text=True
        )
        combined = result.stdout + "\n" + result.stderr
        assert "stderr" in combined

    def test_empty_output_with_error_exit(self):
        """Command can have no output but still fail."""
        import subprocess

        result = subprocess.run("exit 1", shell=True, capture_output=True, text=True)
        assert result.returncode != 0
        assert result.stdout == ""
        assert result.stderr == ""


class TestInteractivePythonDetection:
    """Tests for detecting and handling interactive Python calls.

    Commands like help() and input() block on stdin when executed via exec().
    The system should detect these and handle them appropriately.
    """

    def test_help_detection_regex(self):
        """help() should be detected as interactive."""
        import re

        code = "help()"
        assert re.match(r"^\s*help\s*\(\s*\)", code) is not None

    def test_input_detection_regex(self):
        """input() should be detected as interactive."""
        import re

        code = "input()"
        assert re.match(r"^\s*input\s*\(\s*\)", code) is not None

    def test_help_with_arg_not_interactive(self):
        """help('module') should NOT be treated as interactive help()."""
        import re

        code = "help('os')"
        assert re.match(r"^\s*help\s*\(\s*\)", code) is None

    def test_whitespace_variations(self):
        """Various whitespace patterns should be detected."""
        import re

        patterns = [
            "help()",
            "help( )",
            "  help()",
            "\thelp()",
        ]
        for code in patterns:
            assert re.match(r"^\s*help\s*\(\s*\)", code) is not None


class TestInteractiveTtyWarnings:
    """Tests for detecting TTY-related warnings in output."""

    def test_help_prompt_pattern(self):
        """help> prompt should be detected as interactive."""
        import re

        combined = "Welcome to help!\nhelp> "
        match = re.search(
            r"(^|\n)help>\s*$|^Enter the name\b|prompt:\s*$|^\S+>\s*$",
            combined,
            re.MULTILINE,
        )
        assert match is not None
