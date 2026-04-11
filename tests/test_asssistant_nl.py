"""Tests for assistant language detection."""

import pytest
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from assistant.tools import _is_simple_shell_command, _get_first_command


class TestXonshSubprocessCapture:
    """Tests for xonsh subprocess capture syntax $() and !()."""

    def test_nl_detection(self):
        """Natural language should not be detected as a simple shell commands"""
        assert _is_simple_shell_command("alors?") is False
        assert _is_simple_shell_command("Assistant?") is False
        assert _is_simple_shell_command("Qu'est-ce que tu fais?") is False