from typing import Optional

"""System Directives for Assistant — the stable model-facing protocol.

A *directive* is a message fragment that carries protocol meaning (an abort
notification, a compaction notice, a truncated-response relaunch nudge, …)
rather than user content. The model must recognize them by their exact text,
and tests pin that text byte-for-byte, so every directive string in the code
base lives here — one definition, one rendering rule:

    render() == f"{DIRECTIVE_PREFIX}{header}\\n{body}"   (when body is set)

Callers (agent loop, tools, builtins) import these objects instead of
hand-building the strings.
"""

DIRECTIVE_PREFIX = "Assistant: System: "

# ── §5 "New Prompt" framing (user input) ──────────────────────────────────────
#
# The agent loop frames the user's raw input as a "New Prompt" event so the
# model distinguishes what was typed from system directives elsewhere in the
# message stream. This is protocol framing: the fenced block holds the exact
# user input. Persisted history (trace + memory) must carry that raw input,
# never the wrapper — hence the extractor below.
NEW_PROMPT_EVENT_PREFIX = "User: Event: New Prompt:\n```txt\n"
NEW_PROMPT_EVENT_FENCE = "```"


def is_new_prompt_event(content: str) -> bool:
    """True when ``content`` is the §5 "New Prompt" framing of a user input."""
    return isinstance(content, str) and content.startswith(NEW_PROMPT_EVENT_PREFIX)


def extract_new_prompt_input(content: str) -> Optional[str]:
    """Return the raw user input from a §5 "New Prompt" event, else ``None``.

    Strips the ``User: Event: New Prompt:\n```txt\n``` prefix and the trailing
    fence, leaving the exact user input so persisted history carries the query
    rather than the protocol wrapper.
    """
    if not is_new_prompt_event(content):
        return None
    rest = content[len(NEW_PROMPT_EVENT_PREFIX):]
    if rest.endswith(NEW_PROMPT_EVENT_FENCE):
        rest = rest[: -len(NEW_PROMPT_EVENT_FENCE)]
    return rest


class Directive:
    """A system directive: a stable ``header`` plus an optional ``body``.

    Attributes:
        header: The directive name after the prefix, e.g. ``"Shell: Abort:"``.
        body: The directive payload (empty for header-only anchors).
    """

    __slots__ = ("header", "body")

    def __init__(self, header: str, body: str = ""):
        self.header = header
        self.body = body

    @property
    def prefix(self) -> str:
        """``"Assistant: System: <header>"`` — the scan anchor (no trailing newline)."""
        return f"{DIRECTIVE_PREFIX}{self.header}"

    def render(self) -> str:
        """Canonical text: prefix + newline + body, or the bare prefix."""
        if self.body:
            return f"{self.prefix}\n{self.body}"
        return self.prefix

    def __repr__(self) -> str:
        return f"Directive({self.header!r})"


# ── Static directives (fixed text) ────────────────────────────────────────────

#: User interrupted the running task.
SHELL_ABORT = Directive("Shell: Abort:", "User aborted the task.")

#: Response hit the token limit; ask the model to finish where it stopped.
RESPONSE_TRUNCATED = Directive(
    "Response: Truncated:",
    "Your previous response was cut off by the token limit before it finished.\n"
    "Continue directly from where you stopped and deliver the complete answer now.",
)

#: Model is looping in reasoning without answering.
REASONING_LOOP = Directive("Reasoning: Loop:", "Please stop reasoning and answer directly.")

#: Project README for the external ``say`` (TTS) package, installation steps.
SAY_README_URL = "https://gitlab.com/waser-technologies/technologies/say/blob/main/README.md"

#: The ``say`` builtin ran but the external TTS module is unavailable.
SAY_MISSING = Directive(
    "Say: Missing:",
    "The user asked the system to say something but the required module is missing.\n"
    "If the user expresses need for help with installation or that an error arises because this module is improperly installed, "
    "please do your best to help them by following the steps outlined in the README file of the project. "
    f"You can find its current version at `{SAY_README_URL}`.",
)

#: Header-only anchor for the compaction notification (scans use ``.prefix``;
#: the full message is built by :func:`context_compacted`).
CONTEXT_COMPACTED = Directive("Context: Compacted:")

#: Marker appended to an amendable directive when a compaction happened since
#: it was injected.
COMPACTION_MARKER = "Context has been compacted"

#: Footer explaining the local/full traceback split (see ``__last_error__`` in
#: the shared heap — built by ``assistant.tools._format_error``).
ERROR_TRACEBACK = Directive(
    "Error: Traceback:",
    "Shown above is the LOCAL traceback only: your code raised while another exception was still active in the frame "
    "(e.g. inside an except block), and CPython linked the two via __context__. Printing the full chain would pollute "
    "the result with an error you did not cause, so it is kept separate.\n"
    "The complete object is stored in the shared heap as __last_error__:\n"
    "- __last_error__.local — the traceback of your own code (shown above).\n"
    "- __last_error__.full — the full exception chain, intact.\n"
    "- __last_error__.has_chain — True when a foreign exception was linked to yours.\n"
    "Inspect it from the xonsh tool or the REPL, e.g. print(__last_error__.full).",
)

#: Directives that may be amended in place (marker appended) by compaction.
AMENDABLE = (SHELL_ABORT, CONTEXT_COMPACTED, SAY_MISSING)


# ── Dynamic directive builders ────────────────────────────────────────────────


def context_compacted(effective_limit: int, pct_before: int, pct_after: int, freed: int) -> Directive:
    """Compaction notification with the actual token numbers."""
    return Directive(
        "Context: Compacted:",
        f"Hit context window limit (of {effective_limit} tokens).\n"
        f"Prior context was compacted (from {pct_before} to {pct_after} % of the context window - {freed} tokens freed).\n"
        "The user is still waiting for your answer.",
    )


def shell_interpretation(user_input: str, interpreted: str, trigger: str) -> Directive:
    """Shell-failure routing: surface WHY the model is being called.

    Args:
        user_input: Exactly what the user typed.
        interpreted: What the shell actually executed (omitted when identical).
        trigger: The shell error that routed this turn to the model.
    """
    parts = [f"**User typed:**\n{user_input}"]
    if interpreted and interpreted != user_input:
        parts.append(f"**Shell interpreted as:**\n{interpreted}")
    parts.append(f"**Trigger (shell error):**\n{trigger}")
    parts.append("Diagnose the failure and help the user fix it or ignore it and reply to their query directly.")
    return Directive("Shell: Interpretation:", "```md\n" + "\n\n".join(parts) + "\n```")


def context_summary(summary_text: str) -> Directive:
    """Couche-3 rolling summary, re-injected after the lead system prompt."""
    return Directive("Context: Summary:", summary_text)
