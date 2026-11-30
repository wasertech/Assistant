"""System Directives for Assistant — public API.

Re-exports the protocol objects from :mod:`.interface` so callers can simply do::

    from assistant.natural_language.kernel.directives import (
        DIRECTIVE_PREFIX, Directive, SHELL_ABORT, context_compacted,
    )
"""

from assistant.natural_language.kernel.directives.interface import (
    AMENDABLE,
    COMPACTION_MARKER,
    CONTEXT_COMPACTED,
    DIRECTIVE_PREFIX,
    ERROR_TRACEBACK,
    NEW_PROMPT_EVENT_FENCE,
    NEW_PROMPT_EVENT_PREFIX,
    REASONING_LOOP,
    RESPONSE_TRUNCATED,
    SAY_MISSING,
    SAY_README_URL,
    SHELL_ABORT,
    Directive,
    context_compacted,
    context_summary,
    extract_new_prompt_input,
    is_new_prompt_event,
    shell_interpretation,
)

__all__ = [
    "DIRECTIVE_PREFIX",
    "Directive",
    "SHELL_ABORT",
    "RESPONSE_TRUNCATED",
    "REASONING_LOOP",
    "SAY_README_URL",
    "SAY_MISSING",
    "CONTEXT_COMPACTED",
    "COMPACTION_MARKER",
    "ERROR_TRACEBACK",
    "AMENDABLE",
    "NEW_PROMPT_EVENT_PREFIX",
    "NEW_PROMPT_EVENT_FENCE",
    "extract_new_prompt_input",
    "is_new_prompt_event",
    "context_compacted",
    "shell_interpretation",
    "context_summary",
]
