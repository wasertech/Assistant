from typing import Any, Optional
from assistant.natural_language.providers.openai import OpenAIProvider


class GoogleProvider(OpenAIProvider):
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
        kwargs = super().build_chat_kwargs(
            model, messages, temperature, think, reasoning_effort, max_tokens, tools, n
        )
        if think:
            # Google's Gemini 2.0 Thinking models typically do not support temperature parameters
            kwargs.pop("temperature", None)

            # Google Gemini thinking might come directly as message text rather than an explicit reasoning field depending on API bridge
            # or it requires omitting tools at times, but we leave the defaults from OpenAIProvider unless it causes error.
        return kwargs
