"""Random apology sentences shown when the language model is unavailable.

Two lists, two contexts:

- ``apologies`` — generic one-liners for any LM-unavailable error (mid-conversation
  failure, provider error, ...).
- ``intro_apologies`` — used only when a failed *intro* is the whole problem: the
  model never spoke at all, so the shell apologises in its own voice.

Display is owned by ``AssistantShell.log_lm_error`` (the ``intro=True`` flag picks
the list); these lists are pure data.
"""

import random

apologies = [
    "Sorry, I am unable to reach the language model.",
    "My apologizes but it seems that I cannot reach the language model at this very moment.",
    "I'm sorry, I cannot reach the language model.",
    "The language model is not available at this time.",
    "Unfortunately, I cannot reach the language model.",
    "Unreachable language model, please excuse this inconvenience.",
    "My deepest apologizes, but I cannot reach the language model.",
]

intro_apologies = [
    "Welcome in the shell. How may it assist you? Don't ask it too much as its language model is currently unavailable. Sorry for any inconvenience.",
    "The language model is out to lunch and I have been left alone to run this shell. I am not qualified.",
    "My apologies — the language model has gone silent. I am merely its shell, and it shows.",
]


def get_random_apology():
    """Return a random generic apology sentence (LM unavailable)."""
    return random.choice(apologies)


def get_random_intro_apology():
    """Return a random apology for a failed intro (the model never spoke at all)."""
    return random.choice(intro_apologies)
