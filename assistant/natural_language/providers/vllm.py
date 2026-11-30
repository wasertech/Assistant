from typing import Any, Optional
from assistant.natural_language.providers.openai import OpenAIProvider


# Effort level -> thinking token budget. Unverified — confirm against vLLM docs.
_REASONING_EFFORT_BUDGETS = {
    "low": 1024,
    "medium": 2048,
    "high": 4096,
    "xhigh": 8192,
    "max": 16384,
}


class VLLMProvider(OpenAIProvider):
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
                budget = _REASONING_EFFORT_BUDGETS.get(reasoning_effort, 4096)
                kwargs.setdefault("extra_body", {})["thinking_token_budget"] = budget
        elif think:
            # vLLM requires thinking_token_budget to enable reasoning
            kwargs.setdefault("extra_body", {})["thinking_token_budget"] = 4096
        return kwargs
