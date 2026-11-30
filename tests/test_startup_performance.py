"""Tests for Assistant startup performance optimization."""

import time
import pytest

_MISSING = object()


@pytest.fixture(autouse=True)
def _cleanup_xsh():
    """Clean up XSH state before each test to prevent cross-test pollution.

    This handles mock patches from other tests (e.g. test_xontrib patches XSH).
    Only removes 'shell' to avoid breaking xonsh background threads (history, env).
    """
    import xonsh.built_ins

    # If XSH was patched by another test, restore the original
    original_xsh = getattr(_cleanup_xsh, "_original_xsh", None)
    if original_xsh is None:
        _cleanup_xsh._original_xsh = xonsh.built_ins.XSH

    if xonsh.built_ins.XSH is not _cleanup_xsh._original_xsh:
        xonsh.built_ins.XSH = _cleanup_xsh._original_xsh

    xsh = xonsh.built_ins.XSH
    # Only remove shell — env/history have background threads that will crash
    original_shell = getattr(xsh, "shell", _MISSING)
    if original_shell is not _MISSING:
        delattr(xsh, "shell")
    yield
    # Restore shell so subsequent test files see a clean XSH
    if original_shell is not _MISSING:
        setattr(xsh, "shell", original_shell)


def test_startup_without_intro_under_1s():
    """Test that shell startup without intro is under 1 second.

    This verifies the lazy init optimization: AssistantInterface should NOT be
    created during __init__, only on first access to kernel_interface property.

    Before optimization: ~4s (immediate model warmup)
    After optimization: < 0.5s (no NLP stack setup yet)

    Target: sub-1 second for interactive shell startup without intro.
    """
    from assistant.main import start_services

    args = type(
        "Args",
        (),
        {
            "mode": "interactive",
            "norc": False,
            "no_intro": True,  # Skip the ~2.5s warmup intro
            "save_origin_env": False,
        },
    )()

    shell_kwargs = {
        "ctx": {},
        "scriptcache": False,
        "prompt": "$ ",
        "completer": None,
        "display_completions_in_menu": True,
        "vi_mode": False,
        "history_class": None,
        "multiline": True,
    }

    pre_env = {}

    start_time = time.perf_counter()
    start_services(shell_kwargs, args, pre_env=pre_env)
    elapsed = time.perf_counter() - start_time

    print(f"\nStartup time (no intro): {elapsed:.3f}s")

    # Critical assertion: startup must be under 1 second
    assert (
        elapsed < 1.0
    ), f"Startup took {elapsed:.3f}s, expected < 1s (lazy init optimization)"


def test_startup_without_intro_under_2s():
    """Regression test: allow more time in case of slow environment."""
    from assistant.main import start_services

    args = type("Args", (), {"mode": "interactive", "norc": False, "no_intro": True, "save_origin_env": False})()

    shell_kwargs = {
        "ctx": {},
        "scriptcache": False,
        "prompt": "$ ",
        "completer": None,
        "display_completions_in_menu": True,
        "vi_mode": False,
        "history_class": None,
        "multiline": True,
    }

    start_time = time.perf_counter()
    start_services(shell_kwargs, args, pre_env={})
    elapsed = time.perf_counter() - start_time

    # Should be well under 2s even in slow environments
    assert (
        elapsed < 2.0
    ), f"Startup took {elapsed:.3f}s, expected < 2s (regression check)"


def test_kernel_interface_lazy_property():
    """Test that kernel_interface is a lazy property."""
    from assistant.shell.core.interface.user.prompt.toolkit.shell import AssistantShell

    # Verify the property exists and is not callable as a method
    assert hasattr(AssistantShell, "kernel_interface")

    # Check it's actually a property (not a regular attribute)
    import inspect

    assert isinstance(
        inspect.getattr_static(AssistantShell, "kernel_interface"), property
    ), "kernel_interface should be a lazy property"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
