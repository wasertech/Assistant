"""Tests for get_random_sorry_sentence — provider errors must surface the reason (issue #22)."""

from assistant.nlp.interface import get_random_sorry_sentence


def test_sorry_sentence_without_error():
    s = get_random_sorry_sentence()
    assert isinstance(s, str) and s
    assert "Reason:" not in s


def test_sorry_sentence_includes_provider_reason():
    err = (
        "400 Client Error: Bad Request for url: http://localhost:9931/v1/chat/completions"
        ": model 'qwen3' not found"
    )
    s = get_random_sorry_sentence(err)
    assert "Reason:" in s
    assert "model 'qwen3' not found" in s


def test_sorry_sentence_empty_error_unchanged():
    s = get_random_sorry_sentence("")
    assert "Reason:" not in s
