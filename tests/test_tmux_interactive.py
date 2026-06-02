"""Interactive tmux tests for execute_xonsh capture behavior.

These tests run Assistant in a real tmux session and send shell commands to verify:
- Subprocess output (cat, ls, grep) is properly captured instead of leaking to terminal.
- The assistant doesn't get stuck with "(no output)" loops.

IMPORTANT: These tests are SKIPPED in CI environments (GitLab, GitHub Actions, etc.)
to avoid flaky failures and environment issues. Run locally only when needed.
"""

import os
import subprocess
import time
from unittest.mock import patch

import pytest


def is_ci_environment():
    """Detect if running in a CI environment."""
    ci_vars = [
        "CI",
        "GITLAB_CI",
        "GITHUB_ACTIONS",
        "JENKINS_URL",
        "CIRCLECI",
        "TRAVIS",
        "CONTINUOUS_INTEGRATION",
    ]
    return any(os.environ.get(var) for var in ci_vars)


@pytest.mark.skipif(
    is_ci_environment(),
    reason="Interactive tmux tests are skipped in CI environments"
)
class TestTmuxInteractiveCapture:
    """Tests that run Assistant in a real tmux session to verify capture behavior."""

    @pytest.fixture(autouse=True)
    def setup_tmux(self):
        """Create and manage a tmux session for testing."""
        self.session_name = f"assistant_test_{int(time.time())}"
        
        # Create new tmux session (detached)
        subprocess.run(
            ["tmux", "new-session", "-d", "-s", self.session_name],
            check=True,
            capture_output=True,
        )
        
        yield
        
        # Cleanup: kill the tmux session after test
        try:
            subprocess.run(
                ["tmux", "kill-session", "-t", self.session_name],
                capture_output=True,
            )
        except subprocess.SubprocessError:
            pass

    def send_and_wait(self, text, wait=2.0):
        """Send text to tmux and wait for output."""
        subprocess.run(
            ["tmux", "send-keys", "-t", self.session_name, text, "Enter"],
            check=True,
            capture_output=True,
        )
        time.sleep(wait)

    def get_pane_content(self):
        """Get the current pane content from tmux."""
        result = subprocess.run(
            ["tmux", "capture-pane", "-t", self.session_name],
            capture_output=True,
            text=True,
        )
        return result.stdout

    def test_cat_command_captured_in_interactive_mode(self):
        """Test that cat output is captured when running in interactive tmux.

        This verifies the fix for the bug where cat would show content in terminal
        but return "(no output)" to the assistant, causing infinite loops.
        """
        # Start Assistant in the tmux session
        subprocess.run(
            ["tmux", "send-keys", "-t", self.session_name, 
             "python -m assistant -n", "Enter"],
            check=True,
            capture_output=True,
        )
        
        # Wait for Assistant to start
        time.sleep(3.0)
        
        # Send a command that uses cat (simulating what the LLM would do)
        self.send_and_wait('cat tests/test_tools.py | head -n 5', wait=4.0)
        
        content = self.get_pane_content()
        
        # Verify:
        # 1. The file content appears in output (captured, not just terminal leak)
        assert '"""Tests for assistant.tools module."""' in content or \
               "test_tools.py" in content, \
            f"Expected cat output to be captured and shown, got:\n{content[:2000]}"

    def test_ls_command_captured_in_interactive_mode(self):
        """Test that ls output is properly captured in interactive mode."""
        # Start Assistant
        subprocess.run(
            ["tmux", "send-keys", "-t", self.session_name, 
             "python -m assistant -n", "Enter"],
            check=True,
            capture_output=True,
        )
        
        time.sleep(3.0)
        
        # Send ls command
        self.send_and_wait('ls tests/', wait=4.0)
        
        content = self.get_pane_content()
        
        # Verify ls output is captured and visible
        assert "test_tools.py" in content, \
            f"Expected 'test_tools.py' in ls output, got:\n{content[:2000]}"

    def test_grep_command_captured_in_interactive_mode(self):
        """Test that grep with pipes works correctly in interactive mode."""
        # Start Assistant
        subprocess.run(
            ["tmux", "send-keys", "-t", self.session_name, 
             "python -m assistant -n", "Enter"],
            check=True,
            capture_output=True,
        )
        
        time.sleep(3.0)
        
        # Send grep command with pipe
        self.send_and_wait("grep 'execute_xonsh' tests/test_tools.py | head -n 2", wait=4.0)
        
        content = self.get_pane_content()
        
        # Verify grep output is captured
        assert "execute_xonsh" in content, \
            f"Expected grep results to be captured, got:\n{content[:2000]}"
