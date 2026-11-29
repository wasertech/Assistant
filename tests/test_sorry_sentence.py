"""Tests for _lm_error_message — provider errors must surface the server's reason (issue #22).

``HTTPChatClient._raise_for_status`` re-raises a new HTTPError whose
``__cause__`` carries the original response; ``_lm_error_message`` walks that
chain to extract the server's message instead of the URL boilerplate.
"""

from assistant.shell.core.interface.user.prompt.toolkit.shell import _lm_error_message


class FakeResponse:
    def __init__(self, status_code, text):
        self.status_code = status_code
        self.text = text


def _http_error(status, body, via_cause=False):
    original = Exception(f"{status} Client Error: Bad Request for url: http://localhost:9931/v1/chat/completions")
    original.response = FakeResponse(status, body)
    if not via_cause:
        return original
    wrapped = Exception(f"{original}: {body}")
    wrapped.__cause__ = original
    return wrapped


def test_http_json_error_string():
    m = _lm_error_message(_http_error(400, '{"error": "model \'qwen3\' not found"}'))
    assert m == "HTTP 400 — model 'qwen3' not found"


def test_http_json_error_dict_message():
    body = '{"error": {"message": "Invalid API key", "type": "auth"}}'
    m = _lm_error_message(_http_error(401, body))
    assert m == "HTTP 401 — Invalid API key"


def test_http_json_error_via_cause_chain():
    # Shape produced by HTTPChatClient._raise_for_status: the raised exception
    # has no .response; the original one (with .response) is in __cause__.
    m = _lm_error_message(_http_error(400, '{"error": "model \'qwen3\' not found"}', via_cause=True))
    assert m == "HTTP 400 — model 'qwen3' not found"


def test_http_plain_text_body():
    m = _lm_error_message(_http_error(503, "Server is overloaded, try again later"))
    assert m == "HTTP 503 — Server is overloaded, try again later"


def test_http_body_truncated():
    long_body = "x" * 400
    m = _lm_error_message(_http_error(500, long_body))
    assert len(m) < 380
    assert m.endswith("…")


def test_connection_refused_trimmed_to_host_port():
    err = Exception(
        "HTTPSConnectionPool(host='localhost', port=11434): Max retries exceeded with url: /api/generate "
        "(Caused by NewConnectionError: ... ConnectionRefusedError(111, 'Connection refused'))"
    )
    m = _lm_error_message(err)
    assert m == "Cannot reach localhost:11434"


def test_plain_exception_passthrough():
    err = ValueError("something broke")
    assert _lm_error_message(err) == "something broke"


def test_string_passthrough():
    assert _lm_error_message("already a string") == "already a string"
