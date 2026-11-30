"""Tests for the `interpret` tool (assistant.tools.interpret_tool).

The interpret tool mirrors typing an expression into the interactive xonsh
REPL: it evaluates a single expression and returns the displayed value, with
no side effects. Unlike `execute`, it does not run statements or commands.

These tests call `interpret_tool` directly; the tool's own setup guard boots
the xonsh session, mirroring the execute_xonsh integration tests in
test_tools.py.
"""

import re

from assistant.tools import INTERPRET_TOOL, interpret_tool

# ANSI escape regex (shared with test_tools.py) — output must be clean text.
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


class TestInterpretToolSpec:
    """Tests for the INTERPRET_TOOL specification dictionary."""

    def test_interpret_tool_spec_structure(self):
        """INTERPRET_TOOL has the correct function-spec structure."""
        assert "type" in INTERPRET_TOOL
        assert INTERPRET_TOOL["type"] == "function"
        assert "function" in INTERPRET_TOOL
        assert INTERPRET_TOOL["function"]["name"] == "interpret"
        assert "parameters" in INTERPRET_TOOL["function"]
        props = INTERPRET_TOOL["function"]["parameters"]["properties"]
        assert "code" in props
        assert "code" in INTERPRET_TOOL["function"]["parameters"]["required"]

    def test_interpret_tool_only_code_param(self):
        """interpret exposes only `code` (no capture flag — no subprocess)."""
        props = INTERPRET_TOOL["function"]["parameters"]["properties"]
        assert set(props.keys()) == {"code"}


class TestInterpretToolExecution:
    """Integration tests: interpret_tool exercises the real xonsh path."""

    def test_expression_result(self):
        """`40 + 2` evaluates to 42."""
        result = interpret_tool({"code": "40 + 2"})
        assert result["is_error"] is False
        assert result["content"] == "42", result["content"]

    def test_bare_variable_resolves_from_context(self):
        """A bare identifier resolves to its context variable's value."""
        from xonsh.built_ins import XSH

        XSH.ctx["my_test_var"] = 99
        result = interpret_tool({"code": "my_test_var"})
        assert result["is_error"] is False
        assert result["content"] == "99", result["content"]

    def test_bare_unknown_var_prints_literal(self):
        """An unknown bare identifier prints the literal word, not an error."""
        result = interpret_tool({"code": "not_defined_anywhere_xyz"})
        assert result["is_error"] is False
        assert result["content"] == "not_defined_anywhere_xyz", result["content"]

    def test_string_literal_strips_quotes(self):
        """A quoted string literal is displayed without its surrounding quotes."""
        result = interpret_tool({"code": '"hello world"'})
        assert result["is_error"] is False
        assert result["content"] == "hello world", result["content"]

    def test_container_expression(self):
        """A list-index expression returns its numeric value."""
        result = interpret_tool({"code": "[1, 2, 3].index(2)"})
        assert result["is_error"] is False
        assert result["content"] == "1", result["content"]

    def test_empty_code_returns_empty(self):
        """Empty or missing code yields empty content, not an error."""
        assert interpret_tool({"code": ""})["content"] == ""
        assert interpret_tool({})["content"] == ""

    def test_output_has_no_ansi(self):
        """Captured output is clean text — no ANSI color codes leaked."""
        result = interpret_tool({"code": "40 + 2"})
        assert result["is_error"] is False
        assert _ANSI_RE.search(result["content"]) is None, result["content"]

    def test_multiline_expression(self):
        """A multi-line expression (parenthesised) evaluates correctly."""
        result = interpret_tool({"code": "(1 + 2) * (3 + 4)"})
        assert result["is_error"] is False
        assert result["content"] == "21", result["content"]
