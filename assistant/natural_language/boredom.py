"""Idle "boredom" phrases — what the assistant says after a period of inactivity.

Experimental (P4): once the shell has been idle long enough for the end-of-
conversation timer to fire, the assistant breaks the silence with a short,
playful line in the same vein as :mod:`.apology` / :mod:`.readiness`. The phrase
changes on every idle period so it stays interesting rather than repeating.

Display is owned by ``AssistantShell._display_boredom``; this module is pure
data plus a random getter (no I/O, no LM call — kept deterministic and cheap).
"""

import random

boredom_phrases = [
    "I was bored so I made a clean new session. Ready when you are, Chef.",
    "Still here. I counted the prompt characters while I waited — they never change.",
    "The cursor blinked a lot in my absence. I think it misses me.",
    "I re-read our history and found nothing new. A classic.",
    "Quiet in here. I dusted the spinner; it's ready to spin again.",
    "I was about to start tidying the workspace, but I'll wait for your call.",
    "Long silence. I ran a few no-op commands just to feel productive.",
    "I'm not going anywhere — the prompt is always lit and waiting for you.",
    "Boredom is just idle cycles with good intentions. Shall we put them to work?",
]


def get_random_boredom():
    """Return a random boredom phrase for an idle period (changes each call)."""
    return random.choice(boredom_phrases)
