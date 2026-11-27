"""System: Tip directive — builtin-availability tip injected on error-triggered LLM calls."""

from .interface import Directive


def system_tip() -> Directive:
    """Build a ``System: Tip:`` directive listing available builtins with their friendly descriptions."""
    from assistant.shell.core.builtin.util import BUILTIN_COMMANDS

    lines = [
        f"  {name:12s} {info['description']}"
        for name, info in BUILTIN_COMMANDS.items()
    ]
    return Directive(
        "System: Tip:",
        "Here are the built-in commands I understand — just type ``help <command>`` to learn more about any of them:\n"
        + "\n".join(lines),
    )
