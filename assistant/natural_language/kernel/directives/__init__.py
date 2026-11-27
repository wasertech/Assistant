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
    NON_EOS_EXIT,
    REASONING_LOOP,
    RESPONSE_TRUNCATED,
    SAY_MISSING,
    SAY_README_URL,
    SHELL_ABORT,
    Directive,
    context_compacted,
    context_summary,
    shell_interpretation,
)
from assistant.natural_language.kernel.directives.tip import system_tip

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
    "NON_EOS_EXIT",
    "AMENDABLE",
    "context_compacted",
    "shell_interpretation",
    "context_summary",
    "system_tip",
]
