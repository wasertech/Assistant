"""Tests for ``assistant.agent._merge_consecutive_same_role``.

Some inference engines (llama.cpp) reject a request whose tail holds two or
more messages with the same role — HTTP 400 "Cannot have 2 or more assistant
messages at the end of the list". Before every provider call the orchestrator
must fold consecutive same-role messages into one, joining their content with
``"\\n"``.
"""

from assistant.agent import _merge_consecutive_same_role


def test_empty_list_returns_empty():
    assert _merge_consecutive_same_role([]) == []


def test_no_consecutive_same_role_is_unchanged_in_content():
    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
        {"role": "user", "content": "bye"},
    ]
    out = _merge_consecutive_same_role(msgs)
    assert [m["role"] for m in out] == ["system", "user", "assistant", "user"]
    assert [m["content"] for m in out] == ["sys", "hi", "hello", "bye"]


def test_consecutive_assistant_messages_merged():
    msgs = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "first"},
        {"role": "assistant", "content": "second"},
    ]
    out = _merge_consecutive_same_role(msgs)
    assert len(out) == 2
    assert out[0] == {"role": "user", "content": "hi"}
    assert out[1]["role"] == "assistant"
    assert out[1]["content"] == "first\nsecond"


def test_consecutive_user_messages_merged():
    msgs = [
        {"role": "user", "content": "a"},
        {"role": "user", "content": "b"},
        {"role": "assistant", "content": "c"},
    ]
    out = _merge_consecutive_same_role(msgs)
    assert len(out) == 2
    assert out[0] == {"role": "user", "content": "a\nb"}
    assert out[1] == {"role": "assistant", "content": "c"}


def test_run_of_three_same_role_collapses_to_one():
    msgs = [
        {"role": "assistant", "content": "1"},
        {"role": "assistant", "content": "2"},
        {"role": "assistant", "content": "3"},
        {"role": "user", "content": "u"},
    ]
    out = _merge_consecutive_same_role(msgs)
    assert len(out) == 2
    assert out[0]["content"] == "1\n2\n3"


def test_empty_content_is_skipped_when_joining():
    msgs = [
        {"role": "assistant", "content": ""},
        {"role": "assistant", "content": "real"},
    ]
    out = _merge_consecutive_same_role(msgs)
    assert len(out) == 1
    assert out[0]["content"] == "real"


def test_none_content_treated_as_empty():
    msgs = [
        {"role": "user", "content": None},
        {"role": "user", "content": "text"},
    ]
    out = _merge_consecutive_same_role(msgs)
    assert len(out) == 1
    assert out[0]["content"] == "text"


def test_input_list_is_not_mutated():
    msgs = [
        {"role": "assistant", "content": "a"},
        {"role": "assistant", "content": "b"},
    ]
    snapshot = [dict(m) for m in msgs]
    _merge_consecutive_same_role(msgs)
    assert msgs == snapshot


def test_extra_fields_preserved_on_non_merged_message():
    msgs = [
        {"role": "user", "content": "q", "name": "bob"},
        {"role": "assistant", "content": "r"},
    ]
    out = _merge_consecutive_same_role(msgs)
    assert out[0] == {"role": "user", "content": "q", "name": "bob"}
