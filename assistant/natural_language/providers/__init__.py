from abc import ABC, abstractmethod
from typing import Any, Optional


class BaseProvider(ABC):
    @abstractmethod
    def create_client(self, base_url: str, api_key: str) -> Any:
        pass

    @abstractmethod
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
        pass

    @abstractmethod
    def extract_thinking(self, response: Any) -> str:
        pass


def get_provider(provider_type: str) -> BaseProvider:
    if provider_type == "ollama":
        from assistant.natural_language.providers.ollama import OllamaProvider

        return OllamaProvider()
    elif provider_type == "openai" or provider_type == "custom":
        from assistant.natural_language.providers.openai import OpenAIProvider

        return OpenAIProvider()
    elif provider_type == "vllm":
        from assistant.natural_language.providers.vllm import VLLMProvider

        return VLLMProvider()
    elif provider_type == "openrouter":
        from assistant.natural_language.providers.openrouter import OpenRouterProvider

        return OpenRouterProvider()
    elif provider_type == "nim":
        from assistant.natural_language.providers.nim import NIMProvider

        return NIMProvider()
    elif provider_type == "google":
        from assistant.natural_language.providers.google import GoogleProvider

        return GoogleProvider()
    elif provider_type in ("llama_cpp", "llama.cpp"):
        # setup_wizard writes "llama.cpp" (config.toml: [provider."llama.cpp"]);
        # keep the "llama_cpp" alias for older configs.
        from assistant.natural_language.providers.llama_cpp import LlamaCppProvider

        return LlamaCppProvider()
    elif provider_type == "lmstudio":
        from assistant.natural_language.providers.openai import OpenAIProvider

        return OpenAIProvider()
    else:
        from assistant.natural_language.providers.ollama import OllamaProvider

        return OllamaProvider()
