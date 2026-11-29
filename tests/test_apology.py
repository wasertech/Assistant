"""Tests for assistant.natural_language.apology and the think→reason rename.

The apology lists are pure data; display is owned by ``AssistantShell.log_lm_error``
(generic list by default, intro list with ``intro=True``). A failed intro —
``generate_intro`` or the xontrib path — must use the intro list.
"""

import importlib
import io
from types import SimpleNamespace

import pytest
from rich.console import Console


def _shell_with_capture():
    """AssistantShell instance (no __init__) whose console renders into a buffer."""
    from assistant.shell.core.interface.user.prompt.toolkit.shell import AssistantShell

    buf = io.StringIO()
    shell = object.__new__(AssistantShell)
    shell._console = Console(file=buf, force_terminal=False, width=200)
    shell._kernel_interface = SimpleNamespace(spinner=SimpleNamespace(text="", start=lambda: None, stop=lambda: None))
    return shell, buf


def test_generic_list_keeps_original_sentences():
    from assistant.natural_language.apology import apologies

    for sentence in (
        "Sorry, I am unable to reach the language model.",
        "My apologizes but it seems that I cannot reach the language model at this very moment.",
        "I'm sorry, I cannot reach the language model.",
        "The language model is not available at this time.",
        "Unfortunately, I cannot reach the language model.",
        "Unreachable language model, please excuse this inconvenience.",
        "My deepest apologizes, but I cannot reach the language model.",
    ):
        assert sentence in apologies


def test_intro_list_has_welcome_sentence():
    from assistant.natural_language.apology import intro_apologies

    assert (
        "Welcome in the shell. How may it assist you? Don't ask it too much as its language model is currently unavailable. Sorry for any inconvenience."
        in intro_apologies
    )


def test_random_pickers_return_list_members():
    from assistant.natural_language.apology import apologies, get_random_apology, get_random_intro_apology, intro_apologies

    for _ in range(25):
        assert get_random_apology() in apologies
        assert get_random_intro_apology() in intro_apologies


def test_think_module_renamed_to_reason():
    from assistant.natural_language.reason import let_me_think_about_it  # noqa: F401

    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("assistant.natural_language.think")


def test_interface_still_provides_thinking_sentences():
    from assistant.natural_language import interface
    from assistant.natural_language.reason import let_me_think_about_it

    for _ in range(10):
        assert interface.get_random_thinking_sentence() in let_me_think_about_it


def test_operators_sorry_sentence_uses_generic_list():
    from assistant.natural_language.apology import apologies
    from assistant.shell.core.interface.user.prompt.toolkit.operators import _get_sorry_sentence

    for _ in range(10):
        assert _get_sorry_sentence() in apologies


def test_log_lm_error_prints_generic_apology_by_default():
    from assistant.natural_language.apology import intro_apologies, apologies

    shell, buf = _shell_with_capture()
    from assistant.shell.core.interface.user.prompt.toolkit.shell import AssistantShell

    AssistantShell.log_lm_error(shell, Exception("boom"))
    out = buf.getvalue()
    assert "Model unavailable" in out
    assert any(sentence in out for sentence in apologies)
    assert not any(sentence in out for sentence in intro_apologies)


def test_log_lm_error_intro_flag_prints_intro_apology():
    from assistant.natural_language.apology import intro_apologies, apologies

    shell, buf = _shell_with_capture()
    from assistant.shell.core.interface.user.prompt.toolkit.shell import AssistantShell

    AssistantShell.log_lm_error(shell, Exception("boom"), intro=True)
    out = buf.getvalue()
    assert any(sentence in out for sentence in intro_apologies)

def test_log_lm_error_renders_local_traceback():
    from assistant.shell.core.interface.user.prompt.toolkit.shell import AssistantShell

    shell, buf = _shell_with_capture()

    exc = RuntimeError("local boom")
    try:
        raise exc
    except RuntimeError:
        pass

    AssistantShell.log_lm_error(shell, exc)
    out = buf.getvalue()
    # Typed header + at least one stack frame render before the apology.
    assert "RuntimeError" in out
    assert "local boom" in out
    assert "File " in out


def test_generate_intro_failure_uses_intro_apologies():
    from assistant.natural_language.apology import intro_apologies

    shell, buf = _shell_with_capture()
    from assistant.shell.core.interface.user.prompt.toolkit.shell import AssistantShell

    def get_intro(on_event=None):
        raise ConnectionError("no model server")

    shell._kernel_interface.get_intro = get_intro
    shell.is_debug = False
    assert AssistantShell.generate_intro(shell) is None
    out = buf.getvalue()
    assert "Model unavailable" in out
    assert any(sentence in out for sentence in intro_apologies)
