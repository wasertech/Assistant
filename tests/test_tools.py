"""Tests for assistant.tools module."""

import os
from unittest.mock import MagicMock, patch

import pytest

from assistant.tools import (
    TOOL_REGISTRY,
    XONSH_TOOL,
    MEMORY_SEARCH_TOOL,
    MEMORY_ADD_TOOL,
    WEB_SEARCH_TOOL,
    READ_WEBPAGE_TOOL,
    READ_FILE_TOOL,
    EDIT_FILE_TOOL,
    WRITE_FILE_TOOL,
    execute_xonsh,
    execute_memory_search,
    execute_memory_add,
    execute_web_search,
    execute_read_webpage,
    execute_read_file,
    execute_edit_file,
    execute_write_file,
)


class TestToolSpecs:
    """Tests for tool specification dictionaries."""

    def test_xonsh_tool_spec_structure(self):
        """Test XONSH_TOOL has correct structure."""
        assert "type" in XONSH_TOOL
        assert XONSH_TOOL["type"] == "function"
        assert "function" in XONSH_TOOL
        assert XONSH_TOOL["function"]["name"] == "xonsh"
        assert "parameters" in XONSH_TOOL["function"]
        assert "code" in XONSH_TOOL["function"]["parameters"]["properties"]
        assert "code" in XONSH_TOOL["function"]["parameters"]["required"]

    def test_memory_search_tool_spec_structure(self):
        """Test MEMORY_SEARCH_TOOL has correct structure."""
        assert MEMORY_SEARCH_TOOL["function"]["name"] == "memory_search"
        assert "query" in MEMORY_SEARCH_TOOL["function"]["parameters"]["properties"]
        assert "query" in MEMORY_SEARCH_TOOL["function"]["parameters"]["required"]

    def test_memory_add_tool_spec_structure(self):
        """Test MEMORY_ADD_TOOL has correct structure."""
        assert MEMORY_ADD_TOOL["function"]["name"] == "memory_add"
        assert "text" in MEMORY_ADD_TOOL["function"]["parameters"]["properties"]
        assert "text" in MEMORY_ADD_TOOL["function"]["parameters"]["required"]

    def test_web_search_tool_spec_structure(self):
        """Test WEB_SEARCH_TOOL has correct structure."""
        assert WEB_SEARCH_TOOL["function"]["name"] == "web_search"
        assert "query" in WEB_SEARCH_TOOL["function"]["parameters"]["properties"]
        assert "num_results" in WEB_SEARCH_TOOL["function"]["parameters"]["properties"]

    def test_read_webpage_tool_spec_structure(self):
        """Test READ_WEBPAGE_TOOL has correct structure."""
        assert READ_WEBPAGE_TOOL["function"]["name"] == "read_webpage"
        assert "url" in READ_WEBPAGE_TOOL["function"]["parameters"]["required"]
        assert "max_length" in READ_WEBPAGE_TOOL["function"]["parameters"]["properties"]

    def test_read_file_tool_spec_structure(self):
        """Test READ_FILE_TOOL has correct structure."""
        assert READ_FILE_TOOL["function"]["name"] == "read_file"
        assert "path" in READ_FILE_TOOL["function"]["parameters"]["required"]
        assert "start_line" in READ_FILE_TOOL["function"]["parameters"]["properties"]
        assert "end_line" in READ_FILE_TOOL["function"]["parameters"]["properties"]

    def test_edit_file_tool_spec_structure(self):
        """Test EDIT_FILE_TOOL has correct structure."""
        assert EDIT_FILE_TOOL["function"]["name"] == "edit_file"
        required = EDIT_FILE_TOOL["function"]["parameters"]["required"]
        assert "path" in required
        assert "old_text" in required
        assert "new_text" in required

    def test_write_file_tool_spec_structure(self):
        """Test WRITE_FILE_TOOL has correct structure."""
        assert WRITE_FILE_TOOL["function"]["name"] == "write_file"
        assert "path" in WRITE_FILE_TOOL["function"]["parameters"]["required"]
        assert "content" in WRITE_FILE_TOOL["function"]["parameters"]["required"]


class TestToolRegistry:
    """Tests for TOOL_REGISTRY."""

    def test_registry_contains_all_tools(self):
        """Test that all tool specs are registered."""
        expected_tools = {
            "xonsh",
            "memory_search",
            "memory_add",
            "web_search",
            "read_webpage",
            "read_file",
            "edit_file",
            "write_file",
        }
        assert set(TOOL_REGISTRY.keys()) == expected_tools

    def test_registry_entry_structure(self):
        """Test each registry entry has spec and fn."""
        for tool_name, entry in TOOL_REGISTRY.items():
            assert "spec" in entry, f"{tool_name} missing 'spec'"
            assert "fn" in entry, f"{tool_name} missing 'fn'"
            assert callable(entry["fn"]), f"{tool_name} fn is not callable"

    def test_registry_spec_matches_constant(self):
        """Test that registry specs match the module-level constants."""
        from assistant import tools as tools_module

        spec_map = {
            "xonsh": XONSH_TOOL,
            "memory_search": MEMORY_SEARCH_TOOL,
            "memory_add": MEMORY_ADD_TOOL,
            "web_search": WEB_SEARCH_TOOL,
            "read_webpage": READ_WEBPAGE_TOOL,
            "read_file": READ_FILE_TOOL,
            "edit_file": EDIT_FILE_TOOL,
            "write_file": WRITE_FILE_TOOL,
        }
        for tool_name, expected_spec in spec_map.items():
            assert TOOL_REGISTRY[tool_name]["spec"] == expected_spec


class TestExecuteXonsh:
    """Tests for execute_xonsh function."""

    def test_execute_xonsh_empty_code(self):
        """Test execute_xonsh with empty code returns empty content."""
        result = execute_xonsh({"code": ""})
        assert result["content"] == ""
        assert result["is_error"] is False

    def test_execute_xonsh_none_code(self):
        """Test execute_xonsh with missing code key."""
        result = execute_xonsh({})
        assert result["content"] == ""
        assert result["is_error"] is False

    def test_execute_xonsh_success_real_execution(self):
        """INTEGRATION TEST: execute_xonsh must actually capture stdout from real code execution.

        This test does NOT mock run_compiled_code — it exercises the real code path.
        If this test fails, the xonsh tool is broken and will return (no output) in the UI.
        """
        result = execute_xonsh({"code": "print('hello world')"})
        assert result["is_error"] is False
        assert "hello world" in result["content"], \
            f"Expected 'hello world' in output, got: {result['content']!r}"

    def test_execute_xonsh_multiline_output_real_execution(self):
        """INTEGRATION TEST: execute_xonsh must capture output from multi-line code.

        This test does NOT mock run_compiled_code — it exercises the real code path.
        The LLM generates multi-line code; if output capture is broken, the assistant
        will see (no output) and loop endlessly trying the same code.
        """
        code = """
x = 1 + 2
print(f"result is {x}")
"""
        result = execute_xonsh({"code": code})
        assert result["is_error"] is False
        assert "result is 3" in result["content"], \
            f"Expected 'result is 3' in output, got: {result['content']!r}"

    def test_execute_xonsh_exception_real_execution(self):
        """INTEGRATION TEST: execute_xonsh must return error content for failing code.

        This test does NOT mock run_compiled_code — it exercises the real code path.
        """
        result = execute_xonsh({"code": "import nonexistent_module_12345_xyz"})
        assert result["is_error"] is True
        assert "no such" in result["content"].lower() or "ModuleNotFoundError" in result["content"] or "ImportError" in result["content"], \
            f"Expected import error in output, got: {result['content']!r}"

    def test_execute_xonsh_stderr_capture_real_execution(self):
        """INTEGRATION TEST: execute_xonsh must capture stderr output.

        This test does NOT mock run_compiled_code — it exercises the real code path.
        """
        import sys
        code = """
import sys
print("error message", file=sys.stderr)
"""
        result = execute_xonsh({"code": code})
        assert result["is_error"] is False
        assert "error message" in result["content"], \
            f"Expected 'error message' in output, got: {result['content']!r}"


class TestExecuteReadFile:
    """Tests for execute_read_file function."""

    def test_execute_read_file_no_path(self):
        """Test execute_read_file with no path returns error."""
        result = execute_read_file({})
        assert result["is_error"] is True
        assert "No file path provided" in result["content"]

    def test_execute_read_file_nonexistent(self, temp_config_file):
        """Test execute_read_file with nonexistent file."""
        result = execute_read_file({"path": "/nonexistent/file.txt"})
        assert result["is_error"] is True
        assert "File not found" in result["content"]

    def test_execute_read_file_directory(self, temp_config_file):
        """Test execute_read_file with directory path returns error."""
        dir_path = os.path.dirname(temp_config_file)
        result = execute_read_file({"path": dir_path})
        assert result["is_error"] is True
        assert "directory" in result["content"].lower()

    def test_execute_read_file_success(self, temp_config_file):
        """Test execute_read_file reads file successfully."""
        with open(temp_config_file, "w") as f:
            f.write("line1\nline2\nline3\n")

        result = execute_read_file({"path": temp_config_file})
        assert result["is_error"] is False
        assert "line1" in result["content"]
        assert "line2" in result["content"]

    def test_execute_read_file_with_line_range(self, temp_config_file):
        """Test execute_read_file with start_line and end_line."""
        with open(temp_config_file, "w") as f:
            f.write("line1\nline2\nline3\nline4\nline5\n")

        result = execute_read_file(
            {
                "path": temp_config_file,
                "start_line": 2,
                "end_line": 4,
            }
        )
        assert result["is_error"] is False
        assert "line2" in result["content"]
        assert "line3" in result["content"]
        assert "line4" in result["content"]
        assert "line1" not in result["content"]
        assert "line5" not in result["content"]

    def test_execute_read_file_start_exceeds_total(self, temp_config_file):
        """Test execute_read_file with start_line exceeding total lines."""
        with open(temp_config_file, "w") as f:
            f.write("only one line\n")

        result = execute_read_file({"path": temp_config_file, "start_line": 10})
        assert result["is_error"] is True


class TestExecuteWriteFile:
    """Tests for execute_write_file function."""

    def test_execute_write_file_no_path(self):
        """Test execute_write_file with no path returns error."""
        result = execute_write_file({})
        assert result["is_error"] is True

    def test_execute_write_file_creates_new_file(self, temp_config_file):
        """Test execute_write_file creates a new file."""
        os.unlink(temp_config_file)

        result = execute_write_file(
            {
                "path": temp_config_file,
                "content": "new content",
            }
        )
        assert result["is_error"] is False
        assert "Created" in result["content"]
        with open(temp_config_file) as f:
            assert f.read() == "new content"

    def test_execute_write_file_overwrites_existing(self, temp_config_file):
        """Test execute_write_file overwrites existing file."""
        with open(temp_config_file, "w") as f:
            f.write("old content\n")

        result = execute_write_file(
            {
                "path": temp_config_file,
                "content": "new content",
            }
        )
        assert result["is_error"] is False
        assert "Overwrote" in result["content"]
        with open(temp_config_file) as f:
            assert f.read() == "new content"

    def test_execute_write_file_creates_parent_dirs(self, temp_config_file):
        """Test execute_write_file creates parent directories."""
        new_path = os.path.join(
            os.path.dirname(temp_config_file),
            "subdir1",
            "subdir2",
            "newfile.txt",
        )

        result = execute_write_file(
            {
                "path": new_path,
                "content": "nested content",
                "create_dirs": True,
            }
        )
        assert result["is_error"] is False
        with open(new_path) as f:
            assert f.read() == "nested content"

    def test_execute_write_file_directory_path(self, temp_config_file):
        """Test execute_write_file with directory path returns error."""
        dir_path = os.path.dirname(temp_config_file)
        result = execute_write_file(
            {
                "path": dir_path,
                "content": "content",
            }
        )
        assert result["is_error"] is True


class TestExecuteEditFile:
    """Tests for execute_edit_file function."""

    def test_execute_edit_file_no_path(self):
        """Test execute_edit_file with no path returns error."""
        result = execute_edit_file({})
        assert result["is_error"] is True

    def test_execute_edit_file_empty_old_text(self, temp_config_file):
        """Test execute_edit_file with empty old_text returns error."""
        result = execute_edit_file(
            {"path": temp_config_file, "old_text": "", "new_text": "new"}
        )
        assert result["is_error"] is True

    def test_execute_edit_file_old_text_not_found(self, temp_config_file):
        """Test execute_edit_file with old_text not in file."""
        result = execute_edit_file(
            {
                "path": temp_config_file,
                "old_text": "nonexistent text",
                "new_text": "replacement",
            }
        )
        assert result["is_error"] is True

    def test_execute_edit_file_success(self, temp_config_file):
        """Test execute_edit_file replaces text successfully."""
        with open(temp_config_file, "w") as f:
            f.write("hello world\nhello again\n")

        result = execute_edit_file(
            {
                "path": temp_config_file,
                "old_text": "world",
                "new_text": "universe",
            }
        )
        assert result["is_error"] is False
        with open(temp_config_file) as f:
            content = f.read()
            assert "hello universe" in content
            assert "hello again" in content

    def test_execute_edit_file_replace_all(self, temp_config_file):
        """Test execute_edit_file with replace_all replaces all occurrences."""
        with open(temp_config_file, "w") as f:
            f.write("foo bar foo qux foo\n")

        result = execute_edit_file(
            {
                "path": temp_config_file,
                "old_text": "foo",
                "new_text": "baz",
                "replace_all": True,
            }
        )
        assert result["is_error"] is False
        with open(temp_config_file) as f:
            content = f.read()
            assert content.count("baz") == 3
            assert content.count("foo") == 0

    def test_execute_edit_file_default_single_replace(self, temp_config_file):
        """Test execute_edit_file replaces only first occurrence by default."""
        with open(temp_config_file, "w") as f:
            f.write("foo bar foo\n")

        result = execute_edit_file(
            {
                "path": temp_config_file,
                "old_text": "foo",
                "new_text": "baz",
            }
        )
        assert result["is_error"] is False
        with open(temp_config_file) as f:
            content = f.read()
            assert content.count("baz") == 1
            assert content.count("foo") == 1


class TestExecuteMemorySearch:
    """Tests for execute_memory_search function."""

    def test_execute_memory_search_no_results(self):
        """Test execute_memory_search with no results returns friendly message."""
        result = execute_memory_search({"query": "nonexistent query xyz"})
        assert result["is_error"] is False
        # Memory returns recent entries, so content may or may not match
        assert "content" in result

    def test_execute_memory_search_with_results(self):
        """Test execute_memory_search returns results when available."""
        result = execute_memory_search({"query": "test"})
        assert isinstance(result["content"], str)
        assert result["is_error"] is False

    def test_execute_memory_search_empty_query(self):
        """Test execute_memory_search with empty query."""
        result = execute_memory_search({"query": ""})
        assert result["is_error"] is False


class TestExecuteMemoryAdd:
    """Tests for execute_memory_add function."""

    def test_execute_memory_add_success(self):
        """Test execute_memory_add succeeds with valid text."""
        result = execute_memory_add({"text": "test memory entry"})
        assert result["is_error"] is False

    def test_execute_memory_add_empty_text(self):
        """Test execute_memory_add with empty text still works (memory handles it)."""
        result = execute_memory_add({"text": ""})
        # Should not error, just won't add anything meaningful
        assert isinstance(result["content"], str)


class TestExecuteWebSearch:
    """Tests for execute_web_search function."""

    def test_execute_web_search_empty_query(self, mock_xsh_env):
        """Test execute_web_search with empty query."""
        result = execute_web_search({"query": ""})
        assert result["is_error"] is True
        assert "Empty search query" in result["content"]

    def test_execute_web_search_num_results_clamped(self, mock_xsh_env):
        """Test execute_web_search clamps num_results to valid range."""
        with patch("assistant.tools.urllib.request.urlopen") as mock_urlopen:
            mock_response = MagicMock()
            mock_response.read.return_value = b'{"results": []}'
            mock_urlopen.return_value.__enter__ = MagicMock(return_value=mock_response)
            mock_urlopen.return_value.__exit__ = MagicMock(return_value=False)

            # Test min clamp (0 -> 1) - should return no results, not error
            result_min = execute_web_search({"query": "test", "num_results": 0})
            assert result_min["is_error"] is False

            # Test max clamp (100 -> 10) - should return no results, not error
            result_max = execute_web_search({"query": "test", "num_results": 100})
            assert result_max["is_error"] is False


class TestExecuteReadWebpage:
    """Tests for execute_read_webpage function."""

    def test_execute_read_webpage_no_url(self):
        """Test execute_read_webpage with no URL returns error."""
        result = execute_read_webpage({})
        assert result["is_error"] is True
        assert "No URL provided" in result["content"]

    def test_execute_read_webpage_adds_https_scheme(self):
        """Test execute_read_webpage adds https:// scheme if missing."""
        with patch("urllib.request.urlopen") as mock_urlopen:
            mock_response = MagicMock()
            mock_response.headers.get.return_value = "text/html; charset=utf-8"
            mock_response.read.return_value = b"<html><body>test</body></html>"
            mock_urlopen.return_value.__enter__ = MagicMock(return_value=mock_response)
            mock_urlopen.return_value.__exit__ = MagicMock(return_value=False)

            result = execute_read_webpage({"url": "example.com/page"})
            call_request = mock_urlopen.call_args[0][0]
            assert call_request.full_url.startswith("https://")

    def test_execute_read_webpage_http_scheme_preserved(self):
        """Test execute_read_webpage preserves http:// scheme."""
        with patch("urllib.request.urlopen") as mock_urlopen:
            mock_response = MagicMock()
            mock_response.headers.get.return_value = "text/html; charset=utf-8"
            mock_response.read.return_value = b"<html><body>test</body></html>"
            mock_urlopen.return_value.__enter__ = MagicMock(return_value=mock_response)
            mock_urlopen.return_value.__exit__ = MagicMock(return_value=False)

            result = execute_read_webpage({"url": "http://example.com/page"})
            call_request = mock_urlopen.call_args[0][0]
            assert call_request.full_url.startswith("http://")

    def test_execute_read_webpage_truncates_long_content(self):
        """Test execute_read_webpage truncates content at max_length."""
        with patch("urllib.request.urlopen") as mock_urlopen:
            mock_response = MagicMock()
            mock_response.headers.get.return_value = "text/html; charset=utf-8"
            long_content = "<html><body>" + "x" * 10000 + "</body></html>"
            mock_response.read.return_value = long_content.encode("utf-8")
            mock_urlopen.return_value.__enter__ = MagicMock(return_value=mock_response)
            mock_urlopen.return_value.__exit__ = MagicMock(return_value=False)

            result = execute_read_webpage(
                {"url": "http://example.com", "max_length": 100}
            )
            assert len(result["content"]) <= 150  # 100 + title + overhead
