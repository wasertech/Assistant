from typing import Any, Optional
from openai import OpenAI
from assistant.nlp.providers.openai import OpenAIProvider

class OpenRouterProvider(OpenAIProvider):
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
            # OpenRouter requires 'reasoning' in extra_body
            kwargs.setdefault("extra_body", {})["reasoning"] = {
                "enabled": True,
                "effort": "high"
            }
        return kwargs


    def extract_thinking(self, response: Any) -> str:
        reasoning = getattr(response.choices[0].message, "reasoning_details", None)
        if reasoning:
            if isinstance(reasoning, str):
                return reasoning.strip()
            elif isinstance(reasoning, list):
                return "\n".join(getattr(reasoning, "text", "")).strip()
            else:
                return str(reasoning)
        return ""
    