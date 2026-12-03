"""Random "readiness" messages shown while the shell waits for the user.

Two lists, two contexts — mirroring ``assistant.natural_language.apology``:

- ``readiness`` — gentle one-liners shown while the shell is simply *ready*
  and listening for input (the warm-up / idle state at the start of a session).
- ``intro_readiness`` — shown while the *warm-up intro* is still generating in
  the background; these both reassure the user and hint that they may start
  typing (or skip) without waiting.

These lists are pure data. The spinner status text in
``assistant.shell.core...shell.AssistantShell`` picks from them.
"""

import random

readiness = [
    "Yes, I am listening...",
    "Ready when you are.",
    "Just say the word.",
    "I'm here — what would you like to do?",
    "Tell me what you need.",
]

intro_readiness = [
    "Starting warmup intro... (press [CTRL] + [C] to skip)",
    "Warming up the language model... (press [CTRL] + [C] to skip)",
    "Getting things ready... (press [CTRL] + [C] to skip)",
    "You can also start typing anything — I'll pick up where I left off.",
]


def get_random_readiness():
    """Return a random readiness sentence (shell ready, waiting for input)."""
    return random.choice(readiness)


def get_random_intro_readiness():
    """Return a random readiness sentence while the warm-up intro generates."""
    return random.choice(intro_readiness)
