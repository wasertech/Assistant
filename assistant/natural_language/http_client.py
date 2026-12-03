import json
from typing import Any, Generator, Optional

import requests


class StreamChunk:
    """Mimics openai.ChatCompletionChunk for streaming responses."""

    def __init__(self, data: dict):
        self._data = data
        # Metadata is captured by the trace recorder: id/model usually arrive on
        # the first chunk, finish_reason and usage on the last one.
        self.id = data.get("id")
        self.model = data.get("model")
        usage_data = data.get("usage")
        self.usage = Usage(usage_data) if usage_data else None
        choices = data.get("choices", [{}])
        self.choices = [Choice(choice) for choice in choices]


class ChoiceDelta:
    """Mimics openai.types.choices.chat_choice_delta.ChatChoiceDelta."""

    def __init__(self, delta: dict):
        self._delta = delta
        self.content = delta.get("content")
        # Some providers use ``reasoning_content`` (OpenAI-compatible), others
        # use ``reasoning`` (OpenRouter-style). Normalize to reasoning_content.
        self.reasoning_content = delta.get("reasoning_content") or delta.get(
            "reasoning"
        )
        self.tool_calls = self._parse_tool_calls(delta.get("tool_calls"))

        model_extra = delta.get("model_extra")
        if model_extra and not self.reasoning_content:
            self.reasoning_content = model_extra.get("reasoning_content")

    def _parse_tool_calls(self, tool_calls: Optional[list]) -> Optional[list]:
        if not tool_calls:
            return None
        result = []
        for tc in tool_calls:
            if isinstance(tc, dict):
                # Keep the server-provided ``index`` from the delta (real tool
                # call slot), NOT this chunk's position: a chunk may carry a
                # single delta for tool call #N while list position is always 0.
                result.append(MockToolCall(tc))
            else:
                result.append(tc)
        return result


class Message:
    """Mimics openai.types.chat.ChatCompletionMessage."""

    def __init__(self, data: dict):
        self._data = data
        self.role = data.get("role", "assistant")
        self.content = data.get("content")
        # Non-streaming mirror of ChoiceDelta: llama.cpp exposes reasoning via
        # ``reasoning_content``, OpenRouter-style servers via ``reasoning``.
        self.reasoning_content = data.get("reasoning_content") or data.get("reasoning")
        self.tool_calls = None
        tc_list = data.get("tool_calls")
        if tc_list:
            self.tool_calls = [MockToolCall(tc) for tc in tc_list]


class Choice:
    """Mimics openai.types.choices.chat_choice.ChatChoice."""

    def __init__(self, data: dict):
        self._data = data
        delta_data = data.get("delta", {})
        if delta_data:
            # Streaming response - use ChoiceDelta
            self.delta = ChoiceDelta(delta_data)
            self.finish_reason = data.get("finish_reason")
            self.message = None
        else:
            # Non-streaming response - use Message
            msg_data = data.get("message", {})
            self.delta = None
            self.message = Message(msg_data) if msg_data else Message({"content": ""})
            self.finish_reason = data.get("finish_reason")

    @property
    def index(self):
        return self._data.get("index", 0)


class ChatCompletion:
    """Mimics openai.types.chat.ChatCompletion for non-streaming responses."""

    def __init__(self, data: dict):
        self._data = data
        choices_data = data.get("choices", [])
        self.choices = [Choice(c) for c in choices_data]
        self.model = data.get("model", "")
        self.id = data.get("id", "")
        self.created = data.get("created")
        usage_data = data.get("usage")
        if usage_data:
            self.usage = Usage(usage_data)
        else:
            self.usage = None


class Usage:
    """Mimics openai.types.completion_usage.CompletionUsage."""

    def __init__(self, data: dict):
        self.prompt_tokens = data.get("prompt_tokens")
        self.completion_tokens = data.get("completion_tokens")
        self.total_tokens = data.get("total_tokens")


class MockFunction:
    """Mimics openai.types.choices.chat_choice_delta.ToolCall.function."""

    def __init__(self, data: dict):
        self.name = data.get("name", "")
        self.arguments = data.get("arguments", "")


class MockToolCall:
    """Mimics openai.types.choices.chat_choice_delta.ToolCall."""

    def __init__(self, data: Optional[dict] = None, index: Optional[int] = None):
        data = data or {}
        self.id = data.get("id", "")
        self.type = data.get("type", "function")
        self.index = index if index is not None else data.get("index", 0)
        self.function = MockFunction(data.get("function", {}))


class ChatCompletions:
    """Provides .create() method mimicking openai.ChatCompletions."""

    def __init__(self, client: "HTTPChatClient"):
        self._client = client

    @property
    def completions(self) -> "ChatCompletions":
        return self

    def create(self, **kwargs) -> Any:
        try:
            with open("/tmp/modelcall_probe.log", "a") as _pf:
                _pf.write(f"[MODEL-CALL] model={kwargs.get('model')} stream={kwargs.get('stream')} n={kwargs.get('n')}\n")
        except Exception:
            pass
        # A per-request ``timeout`` is a transport-level override (like the OpenAI
        # SDK's ``create(timeout=...)``), NOT a body field. Pop it before the JSON
        # payload is built so it never leaks into the request body where servers
        # would ignore or reject it; it is applied to the underlying HTTP request.
        timeout = kwargs.pop("timeout", None)
        stream = kwargs.get("stream", False)
        if stream:
            return self._client._make_request(kwargs, timeout=timeout)
        else:
            return self._client._make_non_streaming_request(kwargs, timeout=timeout)


class HTTPChatClient:
    """Minimal OpenAI-compatible HTTP client using only requests."""

    def __init__(
        self,
        base_url: str,
        api_key: str = "EMPTY",
        timeout: tuple = (10.0, 300.0),
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self._session = requests.Session()
        self._session.headers.update({"Authorization": f"Bearer {api_key}"})
        self._active_response = None

    @property
    def chat(self) -> ChatCompletions:
        return ChatCompletions(self)

    @property
    def completions(self) -> ChatCompletions:
        return ChatCompletions(self)

    def close(self):
        """Abort any in-flight request and release the underlying socket.

        Closing the active response closes its socket, which unblocks a
        ``recv`` that another thread (or this one via the signal handler)
        is waiting on — making Ctrl+C abort deterministic instead of
        relying solely on SIGINT interrupting the blocking read.
        Idempotent and exception-safe.
        """
        resp = self._active_response
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass
            self._active_response = None
        if getattr(self, "_session", None) is not None:
            try:
                self._session.close()
            except Exception:
                pass

    @staticmethod
    def _finalize_payload(kwargs: dict) -> dict:
        """Build the JSON payload: the OpenAI SDK merges ``extra_body`` into
        the request body instead of sending it as a top-level key. Providers
        (ollama ``think``, vllm ``thinking_token_budget``, openrouter
        ``reasoning``, nim ``chat_template_kwargs``) rely on that semantic;
        sending the literal key would make the server ignore it."""
        payload = dict(kwargs)
        extra = payload.pop("extra_body", None)
        if extra and isinstance(extra, dict):
            payload.update(extra)
        return payload

    @staticmethod
    def _raise_for_status(resp):
        """Raise an HTTPError that carries the provider's response body.

        ``resp.raise_for_status()`` alone only reports the status line
        (e.g. "400 Client Error: Bad Request for url: ..."); the actual
        reason lives in the response body, which we append so callers can
        see why the request failed.
        """
        try:
            resp.raise_for_status()
        except requests.HTTPError as e:
            detail = ""
            try:
                detail = (resp.text or "").strip()
            except Exception:
                pass
            if len(detail) > 500:
                detail = detail[:500] + "…"
            if detail:
                raise requests.HTTPError(f"{e}: {detail}") from e
            raise

    def _make_request(
        self, kwargs: dict, timeout=None
    ) -> Generator[StreamChunk, None, None]:
        base = self.base_url.rstrip("/")
        if not base.endswith("/chat/completions"):
            base = f"{base}/chat/completions"
        url = base
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        data = json.dumps(self._finalize_payload(kwargs))
        effective = timeout if timeout is not None else self.timeout

        try:
            with self._session.post(
                url, data=data, headers=headers, timeout=effective, stream=True
            ) as resp:
                self._active_response = resp
                HTTPChatClient._raise_for_status(resp)

                line_buffer = ""
                for line in resp.iter_lines():
                    if line:
                        line = line.decode("utf-8") if isinstance(line, bytes) else line
                        if line.startswith("data: "):
                            line_buffer = line[6:].strip()
                            if line_buffer == "[DONE]":
                                return
                            try:
                                chunk_data = json.loads(line_buffer)
                                yield StreamChunk(chunk_data)
                            except json.JSONDecodeError:
                                pass
        finally:
            self._active_response = None

    def _make_non_streaming_request(self, kwargs: dict, timeout=None) -> ChatCompletion:
        base = self.base_url.rstrip("/")
        if not base.endswith("/chat/completions"):
            base = f"{base}/chat/completions"
        url = base
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        data = json.dumps(self._finalize_payload(kwargs))
        effective = timeout if timeout is not None else self.timeout

        with self._session.post(
            url, data=data, headers=headers, timeout=effective, stream=False
        ) as resp:
            HTTPChatClient._raise_for_status(resp)
            response_data = resp.json()
            return ChatCompletion(response_data)
