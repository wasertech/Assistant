"""Tests for assistant.utils module."""

import warnings
from unittest.mock import MagicMock, patch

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
    """Tests for count_tokens function."""

    def test_count_tokens_empty_string(self):
        """Test count_tokens with empty string returns 0."""
        assert count_tokens("") == 0

    def test_count_tokens_none_text(self):
        """Test count_tokens with None returns 0."""
        assert count_tokens(None) == 0

    def test_count_tokens_no_tiktoken_uses_heuristic(self):
        """Test count_tokens falls back to heuristic when tiktoken unavailable."""
        with patch("assistant.utils.tiktoken", None):
            with warnings.catch_warnings(record=True) as w:
                warnings.simplefilter("always")
                result = count_tokens("hello world")
                assert len(w) == 1
                assert "tiktoken not available" in str(w[0].message)
                # Heuristic is len(text) // 4
                assert result == len("hello world") // 4

    def test_count_tokens_with_tiktoken(self):
        """Test count_tokens uses tiktoken when available."""
        mock_encoding = MagicMock()
        mock_encoding.encode.return_value = ["hello", "world"]

        with patch("assistant.utils.tiktoken") as mock_tik:
            mock_tik.get_encoding.return_value = mock_encoding
            result = count_tokens("hello world")
            assert result == 2

    def test_count_tokens_tiktoken_error_falls_back(self):
        """Test count_tokens falls back on tiktoken error."""
        from assistant.utils import _ENCODING_CACHE

        # Clear cache to ensure get_encoding is called during this test
        _ENCODING_CACHE.clear()

        with patch("assistant.utils.tiktoken") as mock_tik:
            mock_tik.get_encoding.side_effect = Exception("encoding error")
            with warnings.catch_warnings(record=True) as w:
                warnings.simplefilter("always")
                result = count_tokens("hello world", "cl100k_base")
                assert len(w) == 1
                assert "heuristic estimation" in str(w[0].message)

        # Clean up cache after test
        _ENCODING_CACHE.clear()

    def test_count_tokens_uses_cache(self):
        """Test count_tokens caches encodings."""
        from assistant.utils import _ENCODING_CACHE

        # Clear cache before test to ensure isolation
        _ENCODING_CACHE.clear()

        with patch("assistant.utils.tiktoken") as mock_tik:
            mock_tik.get_encoding.return_value = MagicMock()
            count_tokens("test", "cl100k_base")
            count_tokens("test2", "cl100k_base")

            # Should only call get_encoding once for same encoding
            assert mock_tik.get_encoding.call_count == 1

        # Clean up cache after test
        _ENCODING_CACHE.clear()


class TestCountMessageTokens:
    """Tests for count_message_tokens function."""

    def test_count_message_tokens_basic(self):
        """Test count_message_tokens with basic message."""
        msg = {"role": "user", "content": "hello"}

        with patch("assistant.utils.count_tokens") as mock_count:
            mock_count.return_value = 5
            result = count_message_tokens(msg)
            assert result == 5 + 4  # content tokens + overhead

    def test_count_message_tokens_empty_content(self):
        """Test count_message_tokens with empty content."""
        msg = {"role": "user", "content": ""}

        with patch("assistant.utils.count_tokens") as mock_count:
            mock_count.return_value = 0
            result = count_message_tokens(msg)
            assert result == 4  # just overhead

    def test_count_message_tokens_with_tool_calls(self):
        """Test count_message_tokens with tool_calls."""
        msg = {
            "role": "assistant",
            "content": "let me check",
            "tool_calls": [
                {"function": {"name": "xonsh", "arguments": '{"code": "ls"}'}},
            ],
        }

        with patch("assistant.utils.count_tokens") as mock_count:
            mock_count.side_effect = [5, 8]  # content + arguments
            result = count_message_tokens(msg)
            assert result == 5 + 8 + 4  # content + args + overhead

    def test_count_message_tokens_cached(self):
        """Test count_message_tokens uses cached token count."""
        msg = {"role": "user", "content": "hello", "_tokens": 10}
        assert count_message_tokens(msg) == 10


class TestCountMessagesTokens:
    """Tests for count_messages_tokens function."""

    def test_count_messages_tokens_empty_list(self):
        """Test count_messages_tokens with empty list returns 0."""
        assert count_messages_tokens([]) == 0

    def test_count_messages_tokens_single_message(self):
        """Test count_messages_tokens with single message."""
        msg = {"role": "user", "content": "hello"}

        with patch("assistant.utils.count_message_tokens") as mock_count:
            mock_count.return_value = 5
            result = count_messages_tokens([msg])
            assert result == 5 + 3

    def test_count_messages_tokens_multiple(self):
        """Test count_messages_tokens with multiple messages."""
        msgs = [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi there"},
        ]

        with patch("assistant.utils.count_message_tokens") as mock_count:
            mock_count.side_effect = [5, 8]
            result = count_messages_tokens(msgs)
            assert result == 5 + 8 + 3

    def test_count_messages_tokens_with_cached(self):
        """Test count_messages_tokens uses cached tokens when available."""
        msgs = [
            {"role": "user", "content": "hello", "_tokens": 5},
            {"role": "assistant", "content": "hi", "_tokens": 3},
        ]
        result = count_messages_tokens(msgs)
        assert result == 5 + 3 + 3


class TestGetKernelInterface:
    """Tests for get_kernel_interface function."""

    def test_get_kernel_interface_no_shell(self):
        """Test get_kernel_interface returns None when no shell."""
        with patch("assistant.utils.XSH") as mock_xsh:
            mock_xsh.shell = None
            assert get_kernel_interface() is None

    def test_get_kernel_interface_no_kernel_interface_attr(self):
        """Test get_kernel_interface returns None when no kernel_interface attr."""
        with patch("assistant.utils.XSH") as mock_xsh:
            mock_shell_inner = MagicMock()
            del mock_shell_inner.kernel_interface
            mock_shell_outer = MagicMock(shell=mock_shell_inner)
            mock_xsh.shell = mock_shell_outer
            assert get_kernel_interface() is None

    def test_get_kernel_interface_returns_kernel_interface(self):
        """Test get_kernel_interface returns kernel_interface when available."""
        with patch("assistant.utils.XSH") as mock_xsh:
            mock_kernel = MagicMock()
            mock_shell_inner = MagicMock(kernel_interface=mock_kernel)
            mock_shell_outer = MagicMock(shell=mock_shell_inner)
            mock_xsh.shell = mock_shell_outer
            assert get_kernel_interface() is mock_kernel


class TestGetSpinner:
    """Tests for get_spinner function."""

    def test_get_spinner_no_kernel_interface(self):
        """Test get_spinner returns None when no kernel interface."""
        with patch("assistant.utils.get_kernel_interface") as mock_gi:
            mock_gi.return_value = None
            assert get_spinner() is None

    def test_get_spinner_no_spinner_attr(self):
        """Test get_spinner returns None when no spinner attr."""
        with patch("assistant.utils.get_kernel_interface") as mock_gi:
            mock_gi.return_value = MagicMock()
            del mock_gi.return_value.spinner
            assert get_spinner() is None

    def test_get_spinner_returns_spinner(self):
        """Test get_spinner returns spinner when available."""
        mock_spinner = MagicMock()
        with patch("assistant.utils.get_kernel_interface") as mock_gi:
            mock_gi.return_value = MagicMock(spinner=mock_spinner)
            assert get_spinner() is mock_spinner


class TestSay:
    """Tests for say function."""

    def test_say_uses_spinner_info(self):
        """Test say uses spinner.info when spinner available."""
        mock_spinner = MagicMock()
        with patch("assistant.utils.get_spinner") as mock_gs:
            mock_gs.return_value = mock_spinner
            say("hello world")
            mock_spinner.info.assert_called_once_with("hello world")

    def test_say_uses_print_when_no_spinner(self):
        """Test say uses print when no spinner available."""
        with patch("assistant.utils.get_spinner") as mock_gs:
            mock_gs.return_value = None
            with patch("builtins.print") as mock_print:
                say("hello world")
                mock_print.assert_called_once_with("hello world")
