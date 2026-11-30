from typing import Any, Optional
from assistant.natural_language.providers import BaseProvider


class OllamaProvider(BaseProvider):
    """
    Ollama server doesn't support request abortion,
    this can build up a backlog of requests in queue
    that can drastically undermine usability in Real-Time context.
    Use Ollama to test various models,
    prefer alternative provider for production.
    """

    def create_client(self, base_url: str, api_key: str) -> Any:
        from assistant.natural_language.http_client import HTTPChatClient

        return HTTPChatClient(base_url=base_url, api_key=api_key, timeout=(10.0, 300.0))

    def build_chat_kwargs(
        self,
        model: str,
        messages: list,
        temperature: float,
        think: bool,
        reasoning_effort: Optional[str] = None,
        max_tokens: Optional[int] = None,
        tools: Optional[list] = None,
        n: int = 1,
    ) -> dict:
        kwargs = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "n": n,
        }
        if max_tokens:
            kwargs["max_tokens"] = max_tokens
        if think:
            kwargs["extra_body"] = {"think": True}
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        return kwargs

    def extract_thinking(self, response: Any) -> str:
        msg = response.choices[0].message
        if hasattr(msg, "thinking") and msg.thinking:
            return msg.thinking.strip()
        if hasattr(msg, "model_extra") and msg.model_extra:
            reasoning = msg.model_extra.get("reasoning")
            if reasoning:
                return reasoning.strip()
        return ""
