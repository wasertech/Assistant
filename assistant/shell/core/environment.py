"""Centralized initialization of Assistant's shared ``ASSISTANT_*`` state.

This module is the single canonical home for the environment variables that
describe *how* the current process was launched and what kind of intent is being
run. Importing it has **no side effects** — the environment is only mutated by
:func:`init_assistant_env`, which is called once at shell startup. That keeps
the module safe to import from anywhere (the builtins package, the test suite,
child processes, …) while giving every consumer a single source of truth for
the canonical key names.

The three ``ASSISTANT_*`` keys are written into both :data:`XSH.env` and
``os.environ`` (so child processes inherit them); the short interactivity
aliases live in ``XSH.env`` only, plus as module-level attributes for direct
Python import.
"""

import os

# Canonical key names (single source of truth). ``ASSISTANT_IS_INTENT_FROM_XONSH_TOOL``
# is the renamed key (formerly the tool-call flag); ``ASSISTANT_IS_NATIVE_INTENT`` and
ASSISTANT_IS_INTENT_FROM_XONSH_TOOL = "ASSISTANT_IS_INTENT_FROM_XONSH_TOOL"
ASSISTANT_IS_NATIVE_INTENT = "ASSISTANT_IS_NATIVE_INTENT"
ASSISTANT_IS_SESSION_INTERACTIVE = "ASSISTANT_IS_SESSION_INTERACTIVE"

# Short aliases for interactivity, exposed as module-level attributes so they
# can be imported directly (``from assistant.shell.core.environment import
# __is_interactive__``). Reassigned by :func:`init_assistant_env`.
__is_interactive_session__ = False
__is_interactive__ = False


def init_assistant_env(xsh=None):
    """Populate the shared Assistant env state, once, at shell startup.

    Sets the three ``ASSISTANT_*`` keys into ``XSH.env`` *and* ``os.environ``
    (so any child process inherits them), and the two short interactivity
    aliases into ``XSH.env`` (plus the module-level attributes).

    ``ASSISTANT_IS_INTENT_FROM_XONSH_TOOL`` starts as ``"False"``:
    ``assistant.tools.execute_xonsh`` flips it to ``True`` while a model native
    tool call runs and restores/pops the previous value afterwards (renamed key,
    identical behaviour, same key).

    ``ASSISTANT_IS_NATIVE_INTENT`` starts as ``"True"`` — we are, by
    construction, inside an Assistant session when this runs.

    ``ASSISTANT_IS_SESSION_INTERACTIVE`` is derived from
    ``XSH.env["XONSH_INTERACTIVE"]`` and is ``"True"``/``"False"``.

    Idempotent: every value is re-derived from the current state on each call.
    """
    from xonsh.built_ins import XSH

    global __is_interactive_session__, __is_interactive__

    env = xsh.env if xsh is not None else XSH.env
    if env is None:
        return None

    interactive = bool(env.get("XONSH_INTERACTIVE", False))

    # The three ASSISTANT_* keys are exported to the real environment too.
    for key in (ASSISTANT_IS_INTENT_FROM_XONSH_TOOL, ASSISTANT_IS_NATIVE_INTENT):
        env[key] = "False"
        os.environ[key] = "False"
    env[ASSISTANT_IS_NATIVE_INTENT] = "True"
    os.environ[ASSISTANT_IS_NATIVE_INTENT] = "True"

    env[ASSISTANT_IS_SESSION_INTERACTIVE] = "True" if interactive else "False"

    env["__is_interactive_session__"] = "True" if interactive else "False"
    __is_interactive_session__ = __is_interactive__ = interactive
    return env
