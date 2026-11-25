from typing import Any, Optional
from assistant.natural_language.providers.openai import OpenAIProvider


class NIMProvider(OpenAIProvider):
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
            # Nvidia NIM requires chat_template_kwargs -> thinking
            kwargs.setdefault("extra_body", {})["chat_template_kwargs"] = {
                "thinking": True
            }
        return kwargs
