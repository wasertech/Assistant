from typing import Any, Optional
from openai import OpenAI
from assistant.nlp.providers.openai import OpenAIProvider

class NIMProvider(OpenAIProvider):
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
            # Nvidia NIM requires chat_template_kwargs -> thinking
            kwargs.setdefault("extra_body", {})["chat_template_kwargs"] = {"thinking": True}
        return kwargs
