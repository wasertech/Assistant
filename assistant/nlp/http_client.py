import json
from typing import Generator, Optional

import requests


class StreamChunk:
    """Mimics openai.ChatCompletionChunk for streaming responses."""

    def __init__(self, data: dict):
        self._data = data
        choices = data.get("choices", [{}])
        self.choices = [Choice(choice) for choice in choices]


class Choice:
    """Mimics openai.types.choices.chat_choice.ChatChoice."""

    def __init__(self, data: dict):
        self._data = data
        self.delta = ChoiceDelta(data.get("delta", {}))
        self.finish_reason = data.get("finish_reason")


class ChoiceDelta:
    """Mimics openai.types.choices.chat_choice_delta.ChatChoiceDelta."""

    def __init__(self, delta: dict):
        self._delta = delta
        self.content = delta.get("content")
        self.reasoning_content = delta.get("reasoning_content")
        self.tool_calls = self._parse_tool_calls(delta.get("tool_calls"))

        model_extra = delta.get("model_extra")
        if model_extra and not self.reasoning_content:
            self.reasoning_content = model_extra.get("reasoning_content")

    def _parse_tool_calls(self, tool_calls: Optional[list]) -> Optional[list]:
        if not tool_calls:
            return None
        result = []
        for i, tc in enumerate(tool_calls):
            if isinstance(tc, dict):
                result.append(MockToolCall(tc, i))
            else:
                result.append(tc)
        return result


class MockFunction:
    """Mimics openai.types.choices.chat_choice_delta.ToolCall.function."""

    def __init__(self, data: dict):
        self.name = data.get("name", "")
        self.arguments = data.get("arguments", "")


class MockToolCall:
    """Mimics openai.types.choices.chat_choice_delta.ToolCall."""

    def __init__(self, data: dict, index: int = 0):
        self.id = data.get("id", "")
        self.type = data.get("type", "function")
        self.index = index
        self.function = MockFunction(data.get("function", {}))


class ChatCompletions:
    """Provides .create() method mimicking openai.ChatCompletions."""

    def __init__(self, client: "HTTPChatClient"):
        self._client = client

    @property
    def completions(self) -> "ChatCompletions":
        return self

    def create(self, **kwargs) -> Generator[StreamChunk, None, None]:
        return self._client._make_request(kwargs)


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

    @property
    def chat(self) -> ChatCompletions:
        return ChatCompletions(self)

    @property
    def completions(self) -> ChatCompletions:
        return ChatCompletions(self)

    def _make_request(self, kwargs: dict) -> Generator[StreamChunk, None, None]:
        base = self.base_url.rstrip("/")
        if not base.endswith("/chat/completions"):
            base = f"{base}/chat/completions"
        url = base
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        data = json.dumps(kwargs)

        with self._session.post(
            url, data=data, headers=headers, timeout=self.timeout, stream=True
        ) as resp:
            resp.raise_for_status()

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
