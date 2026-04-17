from typing import Any, Optional
from assistant.nlp.providers.openai import OpenAIProvider


class VLLMProvider(OpenAIProvider):
    def build_chat_kwargs(
        self,
        model: str,
        messages: list,
        temperature: float,
        think: bool,
        max_tokens: Optional[int] = None,
        tools: Optional[list] = None,
        n: int = 1,
    ) -> dict:
        kwargs = super().build_chat_kwargs(
            model, messages, temperature, think, max_tokens, tools, n
        )
        if think:
            # vLLM requires thinking_token_budget to enable reasoning
            kwargs.setdefault("extra_body", {})["thinking_token_budget"] = 4096
        return kwargs
