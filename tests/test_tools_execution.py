"""Tests for assistant/tools.py execution logic."""

import pytest
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from assistant.tools import (
    _get_first_command,
    _is_complex_bash,
    _get_known_tuis,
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

    def test_contains_expected_tuis(self):
        expected = {
            "vi",
            "vim",
            "nvim",
            "htop",
            "top",
            "gping",
            "less",
            "more",
            "man",
            "nano",
            "view",
            "edit",
        }
        assert _get_known_tuis() == expected

    def test_has_top(self):
        assert "top" in _get_known_tuis()

    def test_has_vim(self):
        assert "vim" in _get_known_tuis()

    def test_has_htop(self):
        assert "htop" in _get_known_tuis()
