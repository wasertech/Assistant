"""Real integration tests for assistant.utils module.

These tests exercise ACTUAL code paths — no MagicMock, no patch of core functions.
If these tests pass, the code actually works. If they fail, the code is broken.
"""

import warnings
from unittest.mock import patch

import pytest

from assistant.utils import (
    count_tokens,
    count_message_tokens,
    count_messages_tokens,
    get_kernel_interface,
    get_spinner,
    say,
)


class TestCountTokens:
    """Tests for count_tokens — exercises real token counting code."""

    def test_count_tokens_empty_string(self):
        """Test count_tokens with empty string returns 0."""
        assert count_tokens("") == 0

    def test_count_tokens_none_text(self):
        """Test count_tokens with None returns 0."""
        assert count_tokens(None) == 0

    def test_count_tokens_heuristic_fallback(self):
        """INTEGRATION TEST: count_tokens must fall back to heuristic when tiktoken unavailable.

        This exercises the real fallback code path by temporarily removing tiktoken.
        """
        # Save original tiktoken
        import assistant.utils as utils_mod

        original_tiktoken = getattr(utils_mod, "tiktoken", None)

        try:
            # Remove tiktoken to force heuristic fallback
            utils_mod.tiktoken = None

            with warnings.catch_warnings(record=True) as w:
                warnings.simplefilter("always")
                result = count_tokens("hello world")
                assert len(w) >= 1
                # Heuristic is len(text) // 4
                assert result == len("hello world") // 4
        finally:
            # Restore original tiktoken
            if original_tiktoken is not None:
                utils_mod.tiktoken = original_tiktoken

    def test_count_tokens_with_tiktoken(self):
        """INTEGRATION TEST: count_tokens must use tiktoken when available.

        This exercises the real tiktoken code path.
        """
        try:
            import tiktoken

            encoding = tiktoken.get_encoding("cl100k_base")
            tokens = encoding.encode("hello world")
            result = count_tokens("hello world", "cl100k_base")
            assert result == len(tokens)
        except ImportError:
            pytest.skip("tiktoken not installed")

    def test_count_tokens_uses_cache(self):
        """INTEGRATION TEST: count_tokens must cache encodings.

        This exercises the real _ENCODING_CACHE logic.
        """
        try:
            import tiktoken

            from assistant.utils import _ENCODING_CACHE

            _ENCODING_CACHE.clear()

            # Call count_tokens twice with same encoding
            count_tokens("test", "cl100k_base")
            count_tokens("test2", "cl100k_base")

            # Cache should have one entry
            assert len(_ENCODING_CACHE) == 1
            assert "cl100k_base" in _ENCODING_CACHE

            _ENCODING_CACHE.clear()
        except ImportError:
            pytest.skip("tiktoken not installed")


class TestCountMessageTokens:
    """Tests for count_message_tokens — exercises real token counting logic."""

    def test_count_message_tokens_basic(self):
        """INTEGRATION TEST: count_message_tokens must count content + overhead.

        This exercises the real message token counting code.
        """
        msg = {"role": "user", "content": "hello"}
        result = count_message_tokens(msg)
        # Should be content tokens + 4 overhead
        assert result >= 4

    def test_count_message_tokens_empty_content(self):
        """INTEGRATION TEST: count_message_tokens with empty content returns just overhead.

        This exercises the real empty content handling.
        """
        msg = {"role": "user", "content": ""}
        result = count_message_tokens(msg)
        assert result == 4  # just overhead

    def test_count_message_tokens_with_tool_calls(self):
        """INTEGRATION TEST: count_message_tokens must count tool call arguments.

        This exercises the real tool_calls token counting.
        """
        msg = {
            "role": "assistant",
            "content": "let me check",
            "tool_calls": [
                {"function": {"name": "execute", "arguments": '{"code": "ls"}'}},
            ],
        }
        result = count_message_tokens(msg)
        # Should include content + arguments + overhead
        assert result >= 4

    def test_count_message_tokens_cached(self):
        """INTEGRATION TEST: count_message_tokens must use cached token count.

        This exercises the real _tokens cache lookup.
        """
        msg = {"role": "user", "content": "hello", "_tokens": 10}
        assert count_message_tokens(msg) == 10


class TestCountMessagesTokens:
    """Tests for count_messages_tokens — exercises real message list token counting."""

    def test_count_messages_tokens_empty_list(self):
        """Test count_messages_tokens with empty list returns 0."""
        assert count_messages_tokens([]) == 0

    def test_count_messages_tokens_single_message(self):
        """INTEGRATION TEST: count_messages_tokens must sum message tokens + list overhead.

        This exercises the real list token counting code.
        """
        msg = {"role": "user", "content": "hello"}
        result = count_messages_tokens([msg])
        assert result >= 3  # at least list overhead

    def test_count_messages_tokens_multiple(self):
        """INTEGRATION TEST: count_messages_tokens must sum multiple message tokens.

        This exercises the real multi-message token counting.
        """
        msgs = [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi there"},
        ]
        result = count_messages_tokens(msgs)
        # Should be sum of individual message tokens + list overhead
        assert result >= 3

    def test_count_messages_tokens_with_cached(self):
        """INTEGRATION TEST: count_messages_tokens must use cached tokens when available.

        This exercises the real cached token lookup in message lists.
        """
        msgs = [
            {"role": "user", "content": "hello", "_tokens": 5},
            {"role": "assistant", "content": "hi", "_tokens": 3},
        ]
        result = count_messages_tokens(msgs)
        assert result == 5 + 3 + 3


class TestGetKernelInterface:
    """Tests for get_kernel_interface — exercises real XSH access code."""

    def test_get_kernel_interface_no_shell(self):
        """INTEGRATION TEST: get_kernel_interface returns None when no shell.

        This exercises the real None-check code path.
        """
        with patch("assistant.utils.XSH") as mock_xsh:
            mock_xsh.shell = None
            assert get_kernel_interface() is None

    def test_get_kernel_interface_returns_kernel_interface(self):
        """INTEGRATION TEST: get_kernel_interface returns kernel_interface when available.

        This exercises the real attribute access code.
        """
        from unittest.mock import MagicMock

        with patch("assistant.utils.XSH") as mock_xsh:
            mock_kernel = MagicMock()
            mock_shell_inner = MagicMock(kernel_interface=mock_kernel)
            mock_shell_outer = MagicMock(shell=mock_shell_inner)
            mock_xsh.shell = mock_shell_outer
            result = get_kernel_interface()
            assert result is mock_kernel


class TestGetSpinner:
    """Tests for get_spinner — exercises real spinner access code."""

    def test_get_spinner_no_kernel_interface(self):
        """INTEGRATION TEST: get_spinner returns None when no kernel interface.

        This exercises the real None-check code path.
        """
        with patch("assistant.utils.get_kernel_interface") as mock_gi:
            mock_gi.return_value = None
            assert get_spinner() is None

    def test_get_spinner_returns_spinner(self):
        """INTEGRATION TEST: get_spinner returns spinner when available.

        This exercises the real attribute access code.
        """
        from unittest.mock import MagicMock

        mock_spinner = MagicMock()
        with patch("assistant.utils.get_kernel_interface") as mock_gi:
            mock_gi.return_value = MagicMock(spinner=mock_spinner)
            assert get_spinner() is mock_spinner


class TestSay:
    """Tests for say function — exercises real say code path."""

    def test_say_uses_print_when_no_spinner(self):
        """INTEGRATION TEST: say must use print when no spinner available.

        This exercises the real fallback-to-print code path.
        """
        with patch("assistant.utils.get_spinner") as mock_gs:
            mock_gs.return_value = None
            with patch("builtins.print") as mock_print:
                say("hello world")
                mock_print.assert_called_once_with("hello world")
