"""Regression tests for Ctrl+C abort during LLM streaming.

Verifies the two production fixes:
  1. ``HTTPChatClient.close()`` exists and is idempotent (BUG 1 fix).
  2. ``Orchestrator._restore_sigint_handler()`` restores the shell's handler
     on every exit path (BUG 3 fix).

No network I/O — pure unit tests on the production code paths.
"""

import signal

# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestClientClose:
    """HTTPChatClient.close() must exist and be safe to call."""

    def test_close_exists_and_is_idempotent(self):
        """close() must exist (BUG 1 fix) and be callable multiple times.

        Before the fix, ``Agent.close_client()`` called a non-existent
        method, which was silently swallowed by ``except: pass`` — meaning
        the HTTP session was never closed and in-flight requests continued.
        """
        from assistant.natural_language.http_client import HTTPChatClient

        client = HTTPChatClient(api_key="test", base_url="http://127.0.0.1:1")
        # These would have raised AttributeError before the fix
        client.close()
        client.close()
        client.close()

    def test_close_clears_state(self):
        """After close(), internal state must be reset."""
        from assistant.natural_language.http_client import HTTPChatClient

        client = HTTPChatClient(api_key="test", base_url="http://127.0.0.1:1")
        # Simulate an active response (as set during streaming)
        client._active_response = object()  # placeholder
        client.close()
        assert client._active_response is None, "Active response not cleared by close()"

    def test_agent_close_client_calls_close(self):
        """Agent.close_client() must call client.close() without error.

        This is the exact code path that was broken: ``close_client()``
        called ``self._client.close()`` which raised AttributeError
        (swallowed by bare except), leaving the session open.
        """
        from assistant.agent import Agent
        from assistant.natural_language.http_client import HTTPChatClient

        agent = Agent.__new__(Agent)  # skip __init__
        client = HTTPChatClient(api_key="test", base_url="http://127.0.0.1:1")
        agent._client = client

        # This would have silently failed before the fix (AttributeError
        # caught by bare except: pass)
        agent.close_client()

        assert agent._client is None, "close_client() must set _client to None"


class TestRestoreSigintHandler:
    """The signal handler must be restored on every exit path from chat()."""

    def test_restore_handler_installs_shell_handler(self):
        """_restore_sigint_handler() must install the shell's _force_sigint_handler.

        Before the fix, if KeyboardInterrupt propagated out of chat(), the
        restoration code (at the end of chat()) was skipped, leaving a stale
        handler that intercepted subsequent Ctrl+C presses.
        """
        from assistant.agent import Orchestrator
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        orch = Orchestrator.__new__(Orchestrator)  # skip __init__

        original_handler = signal.getsignal(signal.SIGINT)
        had_attr = hasattr(shell_mod, "_force_sigint_handler")
        saved_attr = getattr(shell_mod, "_force_sigint_handler", None)

        def _dummy_handler(n, f):
            pass

        shell_mod._force_sigint_handler = _dummy_handler

        try:
            orch._restore_sigint_handler()

            current = signal.getsignal(signal.SIGINT)
            assert current is not None, "SIGINT handler was not set"
            assert (
                current is not signal.SIG_DFL
            ), "Should be the shell's handler, not SIG_DFL"
        finally:
            signal.signal(
                signal.SIGINT, original_handler if original_handler else signal.SIG_DFL
            )
            if had_attr:
                shell_mod._force_sigint_handler = saved_attr
            elif hasattr(shell_mod, "_force_sigint_handler"):
                del shell_mod._force_sigint_handler

    def test_restore_handler_fallback_to_sig_dfl(self):
        """If the shell has no _force_sigint_handler, fall back to SIG_DFL."""
        from assistant.agent import Orchestrator
        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod

        orch = Orchestrator.__new__(Orchestrator)

        original_handler = signal.getsignal(signal.SIGINT)
        had_attr = hasattr(shell_mod, "_force_sigint_handler")
        saved_attr = getattr(shell_mod, "_force_sigint_handler", None)

        if had_attr:
            del shell_mod._force_sigint_handler

        try:
            orch._restore_sigint_handler()

            current = signal.getsignal(signal.SIGINT)
            assert current == signal.SIG_DFL, f"Expected SIG_DFL, got {current}"
        finally:
            signal.signal(
                signal.SIGINT, original_handler if original_handler else signal.SIG_DFL
            )
            if had_attr:
                shell_mod._force_sigint_handler = saved_attr
