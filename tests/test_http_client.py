"""Tests for HTTPChatClient stream parsing of tool-call deltas.

Regression: omniroute-style servers emit one tool_call delta per chunk with the
real slot in the entry's ``index`` field. The parser must keep that server
index instead of the chunk-relative list position (always 0 for single-entry
chunks), otherwise distinct tool calls collapse into one.
"""

from assistant.nlp.http_client import (
    ChatCompletion,
    HTTPChatClient,
    Message,
    ChoiceDelta,
    MockToolCall,
)


def test_delta_tool_call_keeps_server_index():
    # Second tool call arrives as a new chunk entry carrying index 1.
    delta = ChoiceDelta(
        {
            "tool_calls": [
                {
                    "index": 1,
                    "id": "call_01",
                    "type": "function",
                    "function": {
                        "name": "memory_search",
                        "arguments": '{"query": "x"}',
                    },
                }
            ]
        }
    )
    assert delta.tool_calls is not None
    assert len(delta.tool_calls) == 1
    assert delta.tool_calls[0].index == 1
    assert delta.tool_calls[0].id == "call_01"
    assert delta.tool_calls[0].function.name == "memory_search"


def test_mock_tool_call_defaults_index_from_data():
    tc = MockToolCall({"index": 2, "function": {"name": "cmd_search"}})
    assert tc.index == 2
    nearest = MockToolCall({"function": {"name": "xonsh"}})
    assert nearest.index == 0


def test_delta_reasoning_field_fallback():
    """OpenRouter-style providers use ``reasoning`` instead of ``reasoning_content``."""
    delta = ChoiceDelta({"reasoning": "thinking...", "content": "answer"})
    assert delta.reasoning_content == "thinking..."
    assert delta.content == "answer"


def test_delta_reasoning_content_takes_precedence():
    """When both fields exist, ``reasoning_content`` wins."""
    delta = ChoiceDelta(
        {"reasoning_content": "rc text", "reasoning": "r text", "content": "x"}
    )
    assert delta.reasoning_content == "rc text"


def test_message_parses_reasoning_content():
    """Non-streaming llama.cpp responses carry reasoning in ``reasoning_content``."""
    msg = Message(
        {"role": "assistant", "content": "answer", "reasoning_content": "think"}
    )
    assert msg.content == "answer"
    assert msg.reasoning_content == "think"


def test_message_reasoning_fallback():
    """OpenRouter-style non-streaming responses use ``reasoning``."""
    msg = Message({"role": "assistant", "content": "answer", "reasoning": "think"})
    assert msg.reasoning_content == "think"


def test_chat_completion_non_streaming_exposes_reasoning():
    completion = ChatCompletion(
        {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "ok",
                        "reasoning_content": "rc",
                    },
                    "finish_reason": "stop",
                }
            ]
        }
    )
    assert completion.choices[0].message.reasoning_content == "rc"


def test_finalize_payload_merges_extra_body():
    """extra_body must be merged into the payload like the OpenAI SDK does."""
    payload = HTTPChatClient._finalize_payload(
        {"model": "m", "messages": [], "extra_body": {"think": True}}
    )
    assert payload == {"model": "m", "messages": [], "think": True}


def test_finalize_payload_without_extra_body():
    payload = HTTPChatClient._finalize_payload({"model": "m"})
    assert payload == {"model": "m"}


def _install_fake_post(client):
    """Replace ``client._session.post`` with a capture stub returning a canned
    non-streaming response; return the dict of captured call kwargs."""
    captured = {}

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"role": "assistant", "content": "ok"}}]}

    def post(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return _Resp()

    client._session.post = post
    return captured


def test_create_honors_per_request_timeout_and_keeps_it_out_of_body():
    """A per-request ``timeout`` must reach ``Session.post`` and NOT leak into the JSON body."""
    import json

    client = HTTPChatClient(base_url="http://x")
    captured = _install_fake_post(client)
    client.chat.completions.create(model="m", messages=[], stream=False, timeout=5)
    assert captured["timeout"] == 5
    body = json.loads(captured["data"])
    assert "timeout" not in body


def test_create_uses_default_timeout_when_not_given():
    """Without a per-request timeout the client's default (10.0, 300.0) applies."""
    client = HTTPChatClient(base_url="http://x")
    captured = _install_fake_post(client)
    client.chat.completions.create(model="m", messages=[], stream=False)
    assert captured["timeout"] == (10.0, 300.0)
