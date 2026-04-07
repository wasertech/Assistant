from typing import Any, Optional
from openai import OpenAI
from assistant.nlp.providers.openai import OpenAIProvider

class VLLMProvider(OpenAIProvider):
    def build_chat_kwargs(
        self,
        model: str,
        messages: list,
        temperature: float,
        think: bool,
        tools: Optional[list] = None,
    ) -> dict:
        kwargs = super().build_chat_kwargs(model, messages, temperature, think, tools)
        if think:
            # vLLM requires thinking_token_budget to enable reasoning
            kwargs.setdefault("extra_body", {})["thinking_token_budget"] = 4096
        return kwargs
