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
# Non-EOS exit reason: the final response of a turn ended without an end-of-sentence
# token (e.g. finish_reason == "length" after in-loop relaunches were exhausted). The
# shell recalls the model in the background and drops the user back to a prompt; this
# directive is injected as the follow-up user message so the model can finish cleanly.
NON_EOS_EXIT = Directive(
    "Exit: Reason:",
    "Bad (or missing) end of sentence token.\n"
    "The system considers it rude; the user has been notified and dropped back into a prompt "
    "while the current inference call is a follow up of the previous one while waiting for the "
    "next user input. If you are finished with your task, simply end this call with the "
    "appropriate end of sentence token.",
)

#: Model is looping in reasoning without answering.
REASONING_LOOP = Directive("Reasoning: Loop:", "Please stop reasoning and answer directly.")

#: Project README for the external ``say`` (TTS) package, installation steps.
SAY_README_URL = "https://gitlab.com/waser-technologies/technologies/say/blob/main/README.md"

# TODO(directives): SAY_MISSING is a first example of a reusable "missing capability" directive pattern - once refined, generalize it everywhere it is useful (e.g. a ``Listen: Missing`` counterpart for the STT builtin, and any other optional-module gap) so the model gets consistent install-help guidance.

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
# TODO(intent-buffer): add an '__intent_consiliation__' temporary buffer (shared heap) plus a system directive explaining how to use it - a scratch space where the user can frantically explore in all directions before finally settling on something simple; the directive tells the model when and how to read and consolidate it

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


# TODO(directives): design a new "Shell: Environment:" (or similar) directive that reflects the live code/environment context to guide the LM toward the right decision when it is triggered by a shell failure (SyntaxError, NameError, ...) - e.g. surface the relevant snippet, the shared-heap state and the likely intent so the model diagnoses instead of guessing.
def shell_interpretation(user_input: str, interpreted: str, trigger: str) -> Directive:
    """Shell-failure routing: surface WHY the model is being called.

    Args:
        user_input: Exactly what the user typed.
        interpreted: What the shell actually executed (omitted when identical).
        trigger: The shell error that routed this turn to the model.
    """
    parts = [f"**You typed:**\n{user_input}"]
    if interpreted and interpreted != user_input:
        parts.append(f"**Shell interpreted as:**\n{interpreted}")
    parts.append(f"**Trigger (shell error):**\n{trigger}")
    parts.append("Diagnose the failure and help the user fix it.")
    return Directive("Shell: Interpretation:", "```md\n" + "\n\n".join(parts) + "\n```")


def context_summary(summary_text: str) -> Directive:
    """Couche-3 rolling summary, re-injected after the lead system prompt."""
    return Directive("Context: Summary:", summary_text)
