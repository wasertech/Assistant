from typing import Any, Optional
from assistant.nlp.providers.openai import OpenAIProvider


class NIMProvider(OpenAIProvider):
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
            # Nvidia NIM requires chat_template_kwargs -> thinking
            kwargs.setdefault("extra_body", {})["chat_template_kwargs"] = {
                "thinking": True
            }
        return kwargs
