from typing import Any, Optional
from assistant.natural_language.providers.openai import OpenAIProvider


class OpenRouterProvider(OpenAIProvider):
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
        if reasoning_effort is not None:
            # reasoning_effort takes precedence over think; "none" disables reasoning entirely.
            if reasoning_effort != "none":
                kwargs.setdefault("extra_body", {})["reasoning_effort"] = reasoning_effort
        elif think:
            # Legacy path: OpenRouter requires 'reasoning' in extra_body
            kwargs.setdefault("extra_body", {})["reasoning"] = {
                "enabled": True,
                "effort": "high",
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
