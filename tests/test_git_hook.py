"""Test that git commands work correctly (pre-commit.sample hook not intercepting).

This ensures the bug where an executable pre-commit.sample hook intercepted all
git commands is fixed and cannot regress.
"""

import os
import subprocess
from pathlib import Path


def test_git_status_runs_without_hook_interference():
    """Ensure 'git status' runs normally without being hijacked by a hook."""
    repo_root = Path(__file__).resolve().parent.parent
    result = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=10,
    )

    # If the hook was intercepting commands, we'd see garbage or no output.
    # A real git status returns 0 and some recognizable output format.
    assert result.returncode == 0, (
        f"git status failed unexpectedly: {result.stderr.strip()}"
    )
    # Basic sanity: output should look like porcelain mode (lines starting with codes)
    lines = [l for l in result.stdout.splitlines() if l.strip()]
    if lines:
        assert any(
            len(line) >= 3 and line[2] == " "
            for line in lines
        ), f"git status output doesn't look like porcelain mode: {result.stdout[:200]}"


def test_git_log_runs_without_hook_interference():
    """Ensure 'git log -1' runs normally without being hijacked by a hook."""
    repo_root = Path(__file__).resolve().parent.parent
    result = subprocess.run(
        ["git", "log", "-1", "--oneline"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert result.returncode == 0, (
        f"git log failed unexpectedly: {result.stderr.strip()}"
    )
    # Should contain a commit hash followed by message.
    line = result.stdout.strip()
    assert len(line) > 8 and " " in line, (
        f"git log output doesn't look like a commit line: {line[:120]}"
    )


def test_pre_commit_sample_not_executable():
    """Ensure pre-commit.sample is not executable so it can't intercept git commands."""
    repo_root = Path(__file__).resolve().parent.parent
    hooks_dir = repo_root / ".git" / "hooks"
    hook_file = hooks_dir / "pre-commit.sample"

    if not hook_file.exists():
        # If missing, that's fine; nothing to block.
        return

    mode = hook_file.stat().st_mode
    # Check user execute bit (0o100) and group/other execute bits (0o010, 0o001)
    assert not (mode & 0o111), (
        "pre-commit.sample must NOT be executable; it can intercept git commands."
    )
