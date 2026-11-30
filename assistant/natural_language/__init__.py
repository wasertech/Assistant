"""Natural-language layer of Assistant.

Public entry points (re-exported here for convenience)::

    from assistant import natural_language
    natural_language.get_provider("ollama")   # resolve a chat provider by id
    natural_language.Directive                # directive protocol object
    natural_language.DIRECTIVE_PREFIX         # "Assistant: System: "
    natural_language.extract_new_prompt_input  # strip §5 "New Prompt" framing

Submodules:
- :mod:`.interface` — the direct NL interface with the model.
- :mod:`.providers` — concrete LLM clients (Ollama, OpenAI, llama.cpp, …).
- :mod:`.kernel.directives` — System Directives for Assistant (stable protocol).
"""

from assistant.natural_language.kernel.directives import (
    DIRECTIVE_PREFIX,
    Directive,
    extract_new_prompt_input,
    is_new_prompt_event,
)
from assistant.natural_language.providers import get_provider

__all__ = [
    "get_provider",
    "Directive",
    "DIRECTIVE_PREFIX",
    "extract_new_prompt_input",
    "is_new_prompt_event",
]
