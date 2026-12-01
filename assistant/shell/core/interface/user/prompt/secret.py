"""Secret handling: hidden input, OS keyring storage, and direct stdin feed.

Secrets are never persisted in plaintext to disk, config, or logs. At rest they
live in the OS keyring (encrypted by the OS); when in use they are piped
directly to the process that needs them (e.g. ``sudo -S``) and are not retained
in this process beyond that call.

The realistic contract for "never store a password in plain, even in RAM" is:
never write it to disk/config/logs, and hand it straight to the process stdin so
it only ever lives in the OS-managed keyring and the transient process that
consumes it. The OS keyring and the consuming process both hold the secret in
RAM by necessity; we avoid retaining it in *this* process.
"""

from __future__ import annotations

import subprocess
from typing import List, Optional, Sequence

KEYRING_SERVICE = "assistant"


def prompt_password(question: str, default: str = "") -> Optional[str]:
    """Prompt for a secret with hidden input (never echoes to the terminal).

    Args:
        question: The prompt shown to the user.
        default: Pre-filled value offered to the user.

    Returns:
        The entered secret, or ``None`` if the user cancels (Esc, or Enter on an
        empty field with no default).
    """
    import questionary

    return questionary.password(question, default=default).ask()


def store_secret(
key: str, secret: str, service: str = KEYRING_SERVICE
) -> bool:
    """Store ``secret`` in the OS keyring under ``service``/``key``.

    Returns:
        ``True`` on success, ``False`` if no keyring daemon is available (the
        caller should fall back to session-only use or direct stdin feeding).
    """
    try:
        import keyring

        keyring.set_password(service, key, secret)
        return True
    except Exception:
        return False


def get_secret(key: str, service: str = KEYRING_SERVICE) -> Optional[str]:
    """Retrieve a secret from the OS keyring, or ``None`` if unavailable."""
    try:
        import keyring

        return keyring.get_password(service, key)
    except Exception:
        return None


def run_with_secret(
    command: Sequence[str],
    secret: Optional[str],
    stdin_flag: Optional[str] = None,
) -> subprocess.CompletedProcess:
    """Run ``command`` piping ``secret`` to its stdin.

    Used for privileged helpers such as ``sudo -S`` / ``doas -S`` that read a
    password from stdin. The secret is passed via ``input=`` so it never appears
    on the command line or in the environment; it is only ever present in the
    child process's stdin.

    Args:
        command: The command and its arguments (e.g. ``["sudo", "apt", "update"]``).
        secret: The secret to feed, or ``None`` to run without one.
        stdin_flag: Flag inserted right after the program name that tells the
            program to read the secret from stdin (e.g. ``"-S"``).

    Returns:
        The :class:`subprocess.CompletedProcess`.
    """
    cmd: List[str] = list(command)
    if stdin_flag and secret:
        cmd = [cmd[0], stdin_flag, *cmd[1:]]

    return subprocess.run(cmd, input=secret or "", text=True, capture_output=True)
