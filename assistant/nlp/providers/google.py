from typing import Any, Optional
from openai import OpenAI
from assistant.nlp.providers.openai import OpenAIProvider

class GoogleProvider(OpenAIProvider):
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
            # Google's Gemini 2.0 Thinking models typically do not support temperature parameters
            kwargs.pop("temperature", None)
            
            # Google Gemini thinking might come directly as message text rather than an explicit reasoning field depending on API bridge
            # or it requires omitting tools at times, but we leave the defaults from OpenAIProvider unless it causes error.
        return kwargs
