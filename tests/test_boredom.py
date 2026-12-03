"""Tests for the idle boredom-phrase module (P4, experimental).

The module is pure data plus a random getter — no I/O, no LM call. These tests
pin the contract: a non-empty list of usable phrases, and a getter that returns
one of them and varies across calls (the "changes on each idle" requirement).
"""

from assistant.natural_language.boredom import boredom_phrases, get_random_boredom


def test_boredom_phrases_are_nonempty_strings():
    assert len(boredom_phrases) > 0
    for phrase in boredom_phrases:
        assert isinstance(phrase, str)
        assert phrase.strip()


def test_get_random_boredom_returns_a_known_phrase():
    assert get_random_boredom() in boredom_phrases


def test_boredom_phrase_varies_across_calls():
    # 50 draws over a multi-item list: an all-identical result is ~impossible,
    # so this reliably exercises the "changes on each idle" behaviour.
    seen = {get_random_boredom() for _ in range(50)}
    assert len(seen) > 1
