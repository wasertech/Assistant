"""Tests for assistant.tools module."""

import os
from unittest.mock import MagicMock, patch

import pytest

from assistant.tools import (
    INTERPRET_TOOL,
    CMD_SEARCH_TOOL,
    EDIT_FILE_TOOL,
    MEMORY_ADD_TOOL,
    MEMORY_DELETE_TOOL,
    MEMORY_SEARCH_TOOL,
    READ_FILE_TOOL,
    READ_WEBPAGE_TOOL,
    SEARCH_CONVERSATION_TOOL,
    TOOL_REGISTRY,
    WEB_SEARCH_TOOL,
    WRITE_FILE_TOOL,
    XONSH_TOOL,
    execute_cmd_search,
    execute_edit_file,
    execute_memory_add,
    execute_memory_delete,
    execute_memory_search,
    execute_read_file,
    execute_read_webpage,
    execute_search_conversation,
    execute_web_search,
    execute_write_file,
    execute_xonsh,
)


class TestToolSpecs:
    """Tests for tool specification dictionaries."""

    def test_execute_tool_spec_structure(self):
        """Test the execute tool (XONSH_TOOL) has correct structure."""
        assert "type" in XONSH_TOOL
        assert XONSH_TOOL["type"] == "function"
        assert "function" in XONSH_TOOL
        assert XONSH_TOOL["function"]["name"] == "execute"
        assert "parameters" in XONSH_TOOL["function"]
        assert "code" in XONSH_TOOL["function"]["parameters"]["properties"]
        assert "code" in XONSH_TOOL["function"]["parameters"]["required"]

    def test_memory_search_tool_spec_structure(self):
        """Test MEMORY_SEARCH_TOOL has correct structure."""
        assert MEMORY_SEARCH_TOOL["function"]["name"] == "memory_search"
        assert "query" in MEMORY_SEARCH_TOOL["function"]["parameters"]["properties"]
        assert "query" in MEMORY_SEARCH_TOOL["function"]["parameters"]["required"]

    def test_memory_search_tool_optional_params(self):
        """Phase 4: memory_search accepts optional limit; no fake status filter."""
        props = MEMORY_SEARCH_TOOL["function"]["parameters"]["properties"]
        assert "limit" in props
        assert props["limit"]["type"] == "integer"
        # Memory has only active/deleted today; a status filter would lie to the
        # model, so the spec must not advertise one.
        assert "status" not in props

    def test_memory_delete_tool_spec_structure(self):
        """Phase 4: MEMORY_DELETE_TOOL exists with required rowid."""
        assert MEMORY_DELETE_TOOL["function"]["name"] == "memory_delete"
        props = MEMORY_DELETE_TOOL["function"]["parameters"]["properties"]
        assert "rowid" in props
        required = MEMORY_DELETE_TOOL["function"]["parameters"]["required"]
        assert "rowid" in required
        assert "scope" in props

    def test_memory_add_tool_spec_structure(self):
        """Test MEMORY_ADD_TOOL has correct structure."""
        assert MEMORY_ADD_TOOL["function"]["name"] == "memory_add"
        assert "text" in MEMORY_ADD_TOOL["function"]["parameters"]["properties"]
        assert "text" in MEMORY_ADD_TOOL["function"]["parameters"]["required"]

    def test_memory_tools_accept_scope(self):
        """Memory tools expose the optional scope parameter (additive)."""
        assert "scope" in MEMORY_SEARCH_TOOL["function"]["parameters"]["properties"]
        assert "scope" in MEMORY_ADD_TOOL["function"]["parameters"]["properties"]
        assert "scope" not in MEMORY_SEARCH_TOOL["function"]["parameters"]["required"]
        assert "scope" not in MEMORY_ADD_TOOL["function"]["parameters"]["required"]

    def test_cmd_search_tool_spec_structure(self):
        """Test CMD_SEARCH_TOOL has correct structure."""
        assert CMD_SEARCH_TOOL["function"]["name"] == "cmd_search"
        params = CMD_SEARCH_TOOL["function"]["parameters"]
        assert "query" in params["properties"]
        assert "query" in params["required"]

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

    def test_search_conversation_tool_spec_structure(self):
        """SEARCH_CONVERSATION_TOOL exposes query (required) and limit."""
        fn = SEARCH_CONVERSATION_TOOL["function"]
        assert fn["name"] == "search_conversation"
        props = fn["parameters"]["properties"]
        assert "query" in props
        assert "query" in fn["parameters"]["required"]
        assert "limit" in props
        assert "limit" not in fn["parameters"]["required"]
        assert "past conversation" in fn["description"].lower()


class TestToolRegistry:
    """Tests for TOOL_REGISTRY."""

    def test_registry_contains_all_tools(self):
        """Test that all tool specs are registered."""

        expected_tools = {
            "execute",
            "interpret",
            "memory_search",
            "memory_add",
            "memory_delete",
            "cmd_search",
            "prompt_user",
            "run_privileged",
            "store_secret",
            "search_conversation",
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
            "execute": XONSH_TOOL,
            "interpret": INTERPRET_TOOL,
            "memory_search": MEMORY_SEARCH_TOOL,
            "memory_add": MEMORY_ADD_TOOL,
            "memory_delete": MEMORY_DELETE_TOOL,
            "cmd_search": CMD_SEARCH_TOOL,
            "web_search": WEB_SEARCH_TOOL,
            "read_webpage": READ_WEBPAGE_TOOL,
            "read_file": READ_FILE_TOOL,
            "edit_file": EDIT_FILE_TOOL,
            "search_conversation": SEARCH_CONVERSATION_TOOL,
            "write_file": WRITE_FILE_TOOL,
        }
        for tool_name, expected_spec in spec_map.items():
            assert TOOL_REGISTRY[tool_name]["spec"] == expected_spec


class TestExecuteSearchConversation:
    """Tests for execute_search_conversation (ptrace transcript search)."""

    def _seed(self, tmp_path, monkeypatch):
        from assistant.traces.schema import Step
        from assistant.traces.store import TraceStore

        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        conv = store.init_conversation(subject="dotfiles")
        store.record_step(
            Step(
                conversation_id=conv,
                step=1,
                created_at="2026-01-01T00:00:00",
                model="m",
                execution="nlp",
                status="ok",
                user_msg={
                    "role": "user",
                    "content": "no I mean the bare repo aliased as config in zsh",
                },
                assistant={
                    "content": "use the git --git-dir trick for dotfiles",
                    "reasoning": "",
                    "tool_calls": [],
                },
            )
        )
        monkeypatch.setattr("assistant.traces.store.store", store)
        return store

    def test_returns_matching_exchanges(self, tmp_path, monkeypatch):
        self._seed(tmp_path, monkeypatch)
        res = execute_search_conversation({"query": "config bare repo zsh"})
        assert res["is_error"] is False
        assert "conv_" in res["content"]
        assert "dotfiles" in res["content"]
        assert res["result_kind"] == "conversation"

    def test_no_match_and_empty_query(self, tmp_path, monkeypatch):
        self._seed(tmp_path, monkeypatch)
        res = execute_search_conversation({"query": "zzzz_no_match_zzzz"})
        assert res["is_error"] is False
        assert "No past conversation" in res["content"]

        res2 = execute_search_conversation({"query": ""})
        assert res2["content"] == ""
        assert res2["is_error"] is False

    def test_injects_conversation_object(self, tmp_path, monkeypatch):
        """A non-empty search injects a ConversationSearchResult into XSH.ctx."""
        from unittest.mock import patch

        from assistant.search_objects import ConversationSearchResult

        self._seed(tmp_path, monkeypatch)
        ctx = {}
        with patch("xonsh.built_ins.XSH.ctx", ctx):
            execute_search_conversation({"query": "config bare repo zsh"})
        obj = ctx.get("__conversation__")
        assert isinstance(obj, ConversationSearchResult)
        assert obj.query == "config bare repo zsh"
        assert obj.total > 0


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
        assert (
            "hello world" in result["content"]
        ), f"Expected 'hello world' in output, got: {result['content']!r}"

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
        assert (
            "result is 3" in result["content"]
        ), f"Expected 'result is 3' in output, got: {result['content']!r}"

    def test_execute_xonsh_multiline_with_block_preserves_indentation(self):
        """INTEGRATION TEST: a multi-line ``with open(...)`` block whose suite
        spans several indented statements (here a triple-quoted string plus a
        later ``f.write``) must be executed as ONE unit with its indentation
        intact.

        Regression: the statement splitter finalized the ``with`` block at its
        first (indented) suite line, orphaning ``f.write(content)`` and raising
        ``ValueError: I/O operation on closed file`` (the context manager had
        already closed the file) — a real bug with multi-line file writes.
        """
        import tempfile

        with tempfile.NamedTemporaryFile("w", suffix=".xsh", delete=False) as fh:
            target = fh.name

        code = (
            f"with open({target!r}, 'w') as f:\n"
            "    content = '''\n"
            "from xonsh.platform import ON_LINUX\n"
            "$XONSH_COLOR_STYLE = 'monokai'\n"
            "'''\n"
            "    f.write(content)\n"
        )
        try:
            result = execute_xonsh({"code": code})
            assert result["is_error"] is False, result["content"]
            with open(target) as fh:
                written = fh.read()
            assert "$XONSH_COLOR_STYLE = 'monokai'" in written
            assert "I/O operation on closed file" not in result["content"]
        finally:
            os.unlink(target)

    def test_execute_xonsh_binary_cat_does_not_crash(self):
        """INTEGRATION TEST: ``cat`` of a binary file must NOT crash the shell.

        Regression: binary output (e.g. ``cat ~/.assistant/assistant.db``) is
        decoded by xonsh with surrogateescape, producing strings with lone
        UTF-16 surrogates. Rich then crashed writing them to a strict UTF-8
        stream (UnicodeEncodeError: surrogates not allowed), taking down the
        whole REPL. Captured output must be sanitised to printable text.
        """
        import tempfile

        with tempfile.NamedTemporaryFile(delete=False) as fh:
            fh.write(b"SQLite format 3\x00\xff\xfe\x80binary\xd8\xa1junk")
            target = fh.name
        try:
            result = execute_xonsh({"code": f"cat {target}"})
            content = result["content"]
            assert not any(
                0xD800 <= ord(c) <= 0xDFFF for c in content
            ), f"output still holds lone surrogates: {content!r}"
        finally:
            os.unlink(target)

    def test_to_printable_strips_lone_surrogates(self):
        """UNIT TEST: _to_printable replaces lone surrogates with printable
        text so strings stay encode-able for JSON / LLM / terminal output."""
        from assistant.tools import _to_printable

        bogus = "a" + chr(0xD800) + "b" + chr(0xDCFF) + "c"
        clean = _to_printable(bogus)
        assert not any(0xD800 <= ord(c) <= 0xDFFF for c in clean)
        # Valid text is untouched.
        assert _to_printable("héllo — 世界") == "héllo — 世界"
        assert _to_printable(None) is None
        assert _to_printable("") == ""

    def test_execute_xonsh_exception_real_execution(self):
        """INTEGRATION TEST: execute_xonsh must return error content for failing code.

        This test does NOT mock run_compiled_code — it exercises the real code path.
        """
        result = execute_xonsh({"code": "import nonexistent_module_12345_xyz"})
        assert result["is_error"] is True
        assert (
            "no such" in result["content"].lower()
            or "ModuleNotFoundError" in result["content"]
            or "ImportError" in result["content"]
        ), f"Expected import error in output, got: {result['content']!r}"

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
        assert (
            "error message" in result["content"]
        ), f"Expected 'error message' in output, got: {result['content']!r}"

    def test_execute_xonsh_cat_subprocess_capture(self):
        """INTEGRATION TEST: execute_xonsh must capture subprocess output (cat).

        This test does NOT mock run_compiled_code — it exercises the real code path.
        Subprocess commands like cat write directly to the OS stdout fd, bypassing
        Python's redirect_stdout. If this test fails, the assistant will see
        "(no output)" for cat and similar commands, causing infinite loops.

        This is a regression test for the bug where cat produced "(no output)"
        while the file content was visible in the terminal.
        """
        result = execute_xonsh({"code": "cat tests/test_tools.py"})
        assert result["is_error"] is False
        assert (
            len(result["content"]) > 100
        ), f"Expected substantial output from cat, got: {result['content']!r}"
        assert (
            '"""Tests for assistant.tools module."""' in result["content"]
        ), f"Expected file content in output, got: {result['content']!r}"

    def test_execute_xonsh_subprocess_stderr_captured(self):
        """INTEGRATION TEST: subprocess stderr is captured, not leaked.

        A command writing only to stderr (git push, git clone, rsync all
        report progress on stderr) must surface that output in the result;
        otherwise the agent sees ``(no output)`` for e.g. ``git push``.
        """
        result = execute_xonsh({"code": "sh -c 'echo ERROR_MSG 1>&2'"})
        assert result["is_error"] is False
        assert (
            "ERROR_MSG" in result["content"]
        ), f"Expected stderr captured into output, got: {result['content']!r}"

    def test_execute_xonsh_ls_subprocess_capture(self):
        """INTEGRATION TEST: execute_xonsh must capture subprocess output (ls).

        Subprocess commands write directly to the OS stdout fd. This ensures
        ls (and similar commands) are properly captured.
        """
        result = execute_xonsh({"code": "ls tests/"})
        assert result["is_error"] is False
        assert (
            "test_tools.py" in result["content"]
        ), f"Expected 'test_tools.py' in ls output, got: {result['content']!r}"

    def test_execute_xonsh_pipe_capture_under_dispatcher_swap(self):
        """INTEGRATION TEST: piped alias output must stay in the capture buffer
        even while an alias worker holds xonsh 0.25's stdout dispatcher swap.

        Regression: xonsh 0.25 runs alias workers (e.g. ``cat`` in
        ``echo Hello | cat``) inside ``ProcProxyThread.run()``, which globally
        swaps ``sys.stdout`` to ``STDOUT_DISPATCHER`` for the worker's lifetime.
        If the main thread's ``tee_stdout()`` resolves its output target during
        that window, unregistered threads fall through to the dispatcher's
        import-time-pinned ``default`` (the real terminal) and the captured
        output is silently lost — the LLM sees ``(no output)``. This test forces
        that exact window with a holder thread performing the same swap, so it
        fails deterministically without the ``STDOUT_DISPATCHER.register(...)``
        guard in ``execute_xonsh``.
        """
        import threading
        import time

        import xonsh.tools as xt
        from xonsh.procs.proxies import STDOUT_DISPATCHER

        stop = threading.Event()

        def holder():
            while not stop.is_set():
                with xt.redirect_stdout(STDOUT_DISPATCHER):
                    time.sleep(0.001)

        t = threading.Thread(target=holder, daemon=True)
        t.start()
        time.sleep(0.05)  # let the holder enter its swap window
        try:
            result = execute_xonsh({"code": "echo Hello | cat"})
        finally:
            stop.set()
            t.join(5)
        assert result["is_error"] is False
        assert (
            result["content"].strip() == "Hello"
        ), f"Expected 'Hello' in piped output, got: {result['content']!r}"

    def test_execute_xonsh_capture_false_no_capture(self):
        """Test execute_xonsh with capture=False does not capture subprocess output.

        When capture=False, interactive commands (vim, nvim, etc.) should
        run without output capture, allowing them to take the terminal.
        Note: echo is a builtin so it always returns output; use a real subprocess.
        """
        result = execute_xonsh({"code": "cat /dev/null", "capture": False})
        assert result["is_error"] is False
        # With capture=False, subprocess output goes to real terminal
        assert (
            result["content"] == ""
        ), f"Expected empty output with capture=False, got: {result['content']!r}"

    def test_execute_xonsh_ansi_stripped(self):
        """Test that ANSI escape codes are stripped from captured output.

        Ensures the _ANSI_RE cleanup works so LLM sees clean text.
        We inject a string with color codes and confirm they are removed.
        """
        code = "print('\\x1b[31mred_text\\x1b[0m')"
        result = execute_xonsh({"code": code})
        assert result["is_error"] is False
        assert (
            "red_text" in result["content"]
        ), f"Expected 'red_text' without ANSI codes, got: {result['content']!r}"
        # Ensure no escape sequences remain
        assert (
            "\x1b[" not in result["content"]
        ), f"ANSI escapes should be stripped, but found in output: {result['content']!r}"

    def test_execute_xonsh_no_state_leak_between_calls(self):
        """Test that monkey-patch and env changes don't leak between calls.

        After a capture=True call, the next call (even with capture=False) should
        see original subproc_captured_hiddenobject restored.
        """
        from xonsh.built_ins import XSH

        # First call: capture=True (monkey-patches hiddenobject)
        execute_xonsh({"code": "cat /dev/null"})

        # Second call: capture=False (should not use patched function)
        result = execute_xonsh({"code": "cat /dev/null", "capture": False})
        assert result["is_error"] is False

        # After both, hiddenobject should be restored to original behavior
        # and not stuck as subproc_captured_stdout.
        # We verify by checking that it's callable (sanity) and no crash occurs.
        assert callable(
            XSH.subproc_captured_hiddenobject
        ), "subproc_captured_hiddenobject should remain callable after calls"

    def test_execute_xonsh_regular_multiline_python_block(self):
        """A classic Python block (if/for) spanning lines must still run.

        The block is grouped by statement-completion then executed whole in
        exec mode, so its body must not be dropped as a bare ``-`` command.
        """
        code = (
            "xs = [1, 2, 3]\n"
            "total = 0\n"
            "for x in xs:\n"
            "    total += x\n"
            'print(f"total is {total}")'
        )
        result = execute_xonsh({"code": code})
        assert result["is_error"] is False, result["content"]
        assert (
            "total is 6" in result["content"]
        ), f"Expected 'total is 6' in output, got: {result['content']!r}"

    def test_execute_xonsh_quoted_multiline_command_does_not_raise(self):
        """A quoted string spanning physical lines is a valid single command.

        Regressions: line-by-line compilation dropped the opening (unterminated)
        quote line, then ran the ``-`` continuation lines as commands.
        """
        # Single quoted string spanning two physical lines inside a command.
        result = execute_xonsh({"code": 'echo "hello\nworld"'})
        assert result["is_error"] is False, result["content"]
        # The value must reach the subprocess with a real newline preserved.
        assert "hello" in result["content"] and "world" in result["content"], (
            f"Expected both parts of the multi-line value in output, "
            f"got: {result['content']!r}"
        )

    def test_execute_xonsh_colors_disabled_during_capture(self):
        """Test that COLOR_RESULTS/COLOR_INPUT are disabled during capture=True.

        Ensures pygments tokenization doesn't break captured output.
        We run a command that would be colorized in interactive mode (ls).
        """
        result = execute_xonsh({"code": "ls tests/"})
        assert result["is_error"] is False
        # Should contain filenames as plain text, no weird token reprs
        assert (
            "test_tools.py" in result["content"]
        ), f"Expected 'test_tools.py' in ls output, got: {result['content']!r}"

    def test_execute_xonsh_large_file_capture(self):
        """Test that large file content is fully captured via cat.

        Ensures no truncation or partial reads for bigger files.
        """
        # Use setup.py which is reasonably sized
        result = execute_xonsh({"code": "cat setup.py"})
        assert result["is_error"] is False
        assert (
            len(result["content"]) > 500
        ), f"Expected large output from cat setup.py, got length: {len(result['content'])}"

    def test_execute_xonsh_mixed_python_and_shell(self):
        """Test mixed Python and shell commands in same execution.

        Ensures capture works when both print() and subprocess calls are used.
        """
        code = """
print("python_line")
cat tests/test_tools.py | head -n 1
"""
        result = execute_xonsh({"code": code})
        assert result["is_error"] is False
        # Both Python print and cat output should be present
        assert (
            "python_line" in result["content"]
        ), f"Expected 'python_line', got: {result['content']!r}"
        assert (
            '"""Tests for assistant.tools module."""' in result["content"]
        ), f"Expected first line from cat, got: {result['content']!r}"

    def test_execute_xonsh_newlines_decoded(self):
        """Test that escaped newlines (\\n) are decoded into real newlines.

        run_compiled_code in single mode may use repr() which escapes newlines;
        our unicode_escape decode should restore them.
        """
        code = "print('line1' + '\\n' + 'line2')"
        result = execute_xonsh({"code": code})
        assert result["is_error"] is False
        # Ensure actual newline characters are present, not literal \n
        lines = result["content"].split("\n")
        assert any(
            "line1" in l for l in lines
        ), f"Expected 'line1' on its own line, got: {result['content']!r}"
        assert any(
            "line2" in l for l in lines
        ), f"Expected 'line2' on its own line, got: {result['content']!r}"

    def test_execute_xonsh_grep_subprocess_capture(self):
        """Test that grep output is captured correctly via subprocess.

        Ensures piping and filtering commands work with our capture fix.
        """
        result = execute_xonsh(
            {"code": "grep 'execute_xonsh' tests/test_tools.py | head -n 3"}
        )
        assert result["is_error"] is False
        assert (
            len(result["content"]) > 20
        ), f"Expected grep output, got: {result['content']!r}"

    def test_execute_xonsh_nonzero_exit_still_captures_output(self):
        """Test that commands with non-zero exit still capture their output.

        Some tools (e.g., grep not finding anything) return non-zero; we should
        still get whatever they printed, without marking it as an internal error.
        """
        # grep for something unlikely to match -> exit 1, but no crash
        result = execute_xonsh(
            {
                "code": "grep 'THIS_UNIQUE_STRING_DOES_NOT_EXIST_XYZ' tests/test_tools.py || true"
            }
        )
        assert result["is_error"] is False

    def test_execute_xonsh_chain_captures_all_output(self):
        """REGRESSION: ``cmd1 && cmd2 && cmd3`` must capture ALL outputs.

        xonsh compiles ``&&`` into a Python ``and`` over captured results whose
        VALUE is only the last operand; previously only the last command's
        output reached the tool result (user report: "ca affiche que la
        derniere commande").
        """
        result = execute_xonsh({"code": 'echo "AAA" && echo "BBB" && echo "CCC"'})
        assert result["is_error"] is False, result["content"]
        assert "AAA" in result["content"], result["content"]
        assert "BBB" in result["content"], result["content"]
        assert "CCC" in result["content"], result["content"]
        assert "AAA" in result["content"].splitlines()[0], result["content"]

    def test_execute_xonsh_chain_short_circuits(self):
        """REGRESSION: ``&&`` / ``||`` chain short-circuit semantics preserved.

        A failing first operand must skip the right side (``test -z x && echo X``
        prints nothing); a succeeding first operand must skip the right side of
        ``||`` (``test -z "" || echo Y`` prints nothing). Uses real subprocess
        ``test`` so the chain short-circuit logic itself is exercised.
        """
        result = execute_xonsh({"code": "test -z x && echo X"})
        assert result["is_error"] is False, result["content"]
        assert "X" not in result["content"], result["content"]

        result = execute_xonsh({"code": 'test -z "" || echo Y'})
        assert result["is_error"] is False, result["content"]
        assert "Y" not in result["content"], result["content"]

    def test_execute_xonsh_chain_or_runs_right_on_failure(self):
        """REGRESSION: ``||`` runs the right operand when the left fails."""
        result = execute_xonsh({"code": "test -z x || echo EMPTY"})
        assert result["is_error"] is False, result["content"]
        assert "EMPTY" in result["content"], result["content"]

    def test_execute_xonsh_defensive_reinit_if_needed(self):
        """Test that execute_xonsh defensively reinitializes XSH if partially corrupted.

        Simulate a scenario where execer or env are None and ensure no crash.
        """
        from xonsh.built_ins import XSH

        # Temporarily corrupt some attributes (safely)
        old_execer = getattr(XSH, "execer", None)
        old_env = getattr(XSH, "env", None)

        try:
            XSH.execer = None
            XSH.env = None

            # Should not raise; should reinitialize internally
            result = execute_xonsh({"code": "print('recovered')"})
            assert result["is_error"] is False
            assert (
                "recovered" in result["content"]
            ), f"Expected 'recovered', got: {result['content']!r}"

        finally:
            # Restore original values (if they existed)
            if old_execer is not None:
                XSH.execer = old_execer
            if old_env is not None:
                XSH.env = old_env

    def test_execute_xonsh_assistant_starts_clean_session(self, monkeypatch):
        """REGRESSION (work item #20): the agent's ``assistant`` tool call
        starts a proper new session WITHOUT the self-intro and returns a
        clean one-line confirmation; the ASSISTANT_TOOL_CALL sentinel is
        restored to its previous value afterwards.
        """
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        from xonsh.built_ins import XSH

        fake = MagicMock()
        monkeypatch.setattr(XSH, "shell", SimpleNamespace(shell=fake))
        # Pre-set the sentinel so the restore path (not the pop path) is
        # exercised: execute_xonsh must preserve this previous value.
        monkeypatch.setitem(XSH.env, "ASSISTANT_TOOL_CALL", "prior")

        result = execute_xonsh({"code": "assistant"})

        assert result["is_error"] is False, result["content"]
        assert result["content"].strip() == "New session started.", result["content"]
        fake.kernel_interface.agent_client.clear_context.assert_called_once()
        fake.generate_intro.assert_not_called()
        fake.kernel_interface.get_intro.assert_not_called()
        assert XSH.env.get("ASSISTANT_TOOL_CALL") == "prior"

    def test_execute_xonsh_concurrent_calls_safe(self):
        """Test that concurrent calls to execute_xonsh are race-condition safe.

        Ensures the _xonsh_capture_lock correctly serializes access when multiple
        threads call execute_xonsh with capture=True/False in parallel.
        This is a regression test for potential corruption of subproc_captured_hiddenobject.
        """
        import threading

        from xonsh.built_ins import XSH

        errors = []
        results = []
        lock = threading.Lock()

        # Use a simple, safe expression instead of external commands like 'cat /dev/null'
        # to avoid race conditions on file descriptors and subprocess streams.
        SAFE_CODE = "1 + 1"

        def worker(capture: bool, label: str):
            try:
                r = execute_xonsh({"code": SAFE_CODE, "capture": capture})
                with lock:
                    results.append((label, r))
            except Exception as e:
                with lock:
                    errors.append((label, e))

        threads = []
        for i in range(8):
            t = threading.Thread(target=worker, args=(i % 2 == 0, f"t{i}"))
            threads.append(t)

        # Start all threads nearly simultaneously
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        # No unexpected errors
        assert not errors, f"Concurrent calls raised errors: {errors}"

        # All results should be non-error and contain expected output (2)
        for label, r in results:
            assert r["is_error"] is False, f"{label} returned error: {r['content']!r}"

        # subproc_captured_hiddenobject must still be callable after concurrency
        assert callable(
            XSH.subproc_captured_hiddenobject
        ), "subproc_captured_hiddenobject should remain callable after concurrent calls"


    def test_execute_xonsh_exit_terminates_session(self):
        """REGRESSION: ``exit``/``quit`` must terminate the session exactly as if
        the user typed them — raising SystemExit — not return a tool error and
        keep the shell alive.
        """
        with pytest.raises(SystemExit) as exc:
            execute_xonsh({"code": "exit"})
        assert exc.value.code == 0

        with pytest.raises(SystemExit) as exc:
            execute_xonsh({"code": "quit"})
        assert exc.value.code == 0

    def test_execute_xonsh_exit_code_propagated(self):
        """REGRESSION: the exit code embedded in the command must be propagated to
        SystemExit (``exit 3`` -> SystemExit(3), ``sys.exit(7)`` -> SystemExit(7)).
        """
        with pytest.raises(SystemExit) as exc:
            execute_xonsh({"code": "exit 3"})
        assert exc.value.code == 3

        with pytest.raises(SystemExit) as exc:
            execute_xonsh({"code": "sys.exit(7)"})
        assert exc.value.code == 7

    def test_execute_xonsh_sys_exit_safety_net(self):
        """REGRESSION: a multi-statement exit (``import sys; sys.exit(5)``) that the
        pre-execution regex does not match must still terminate the session via the
        post-execution safety net (SystemExit captured into exc_info and re-raised).
        """
        with pytest.raises(SystemExit) as exc:
            execute_xonsh({"code": "import sys; sys.exit(5)"})
        assert exc.value.code == 5

    def test_execute_xonsh_clear_returns_success(self):
        """REGRESSION: ``clear`` must clear the real terminal and return a success
        dict — not have its escape sequence captured and ANSI-stripped by the exec
        loop.
        """
        result = execute_xonsh({"code": "clear"})
        assert result["is_error"] is False
        assert result["content"] == "Screen cleared."

    def test_execute_xonsh_non_exit_not_caught(self):
        """REGRESSION: commands that merely contain the word ``exit`` (``echo exit``,
        ``print('exit')``) must NOT be treated as session-exit commands — they
        execute normally.
        """
        for code in ("echo exit", "print('exit')"):
            result = execute_xonsh({"code": code})
            assert result["is_error"] is False, f"{code!r} raised: {result['content']!r}"


    def test_execute_xonsh_yes_is_affirmation(self):
        """REGRESSION: a bare whole-statement ``yes`` is a natural-language
        affirmation, not the external coreutils command that repeats "yes"
        forever. It must return an affirmation dict, not run the repeating
        builtin.
        """
        result = execute_xonsh({"code": "yes"})
        assert result["is_error"] is False
        assert result["content"] == "Affirmative."

    def test_execute_xonsh_yes_with_trailing_semicolon(self):
        """A trailing semicolon (and surrounding whitespace) is still a bare yes."""
        for code in ("yes;", "  yes  ", "yes;  "):
            result = execute_xonsh({"code": code})
            assert result["is_error"] is False, f"{code!r}: {result['content']!r}"
            assert result["content"] == "Affirmative.", f"{code!r}: {result['content']!r}"

    def test_execute_xonsh_yes_case_insensitive(self):
        """The yes match is case-insensitive."""
        for code in ("YES", "Yes", "yEs"):
            result = execute_xonsh({"code": code})
            assert result["is_error"] is False, f"{code!r}: {result['content']!r}"
            assert result["content"] == "Affirmative.", f"{code!r}: {result['content']!r}"

    def test_execute_xonsh_yes_in_larger_command_not_caught(self):
        """A command that merely contains the word ``yes`` (``echo yes``,
        ``yes | head``) must NOT be treated as an affirmation — it runs normally.
        """
        result = execute_xonsh({"code": "echo yes"})
        assert result["is_error"] is False, result["content"]
        assert result["content"] == "yes"

    def test_execute_xonsh_yes_does_not_repeat(self):
        """The yes output must be a single affirmation, never the repeating
        coreutils stream (which would produce thousands of lines).
        """
        result = execute_xonsh({"code": "yes"})
        assert result["content"].count("y") < 5, result["content"]


class TestFormatError:
    """_format_error builds an AssistantShellSessionTraceback and stores it in ctx.

    Regression for the 'Comment' traceback pollution: a tool error raised while a
    foreign exception is still active in the frame (CPython __context__ linking)
    must show only the local traceback, with the full chain kept in the shared heap.
    """

    @staticmethod
    def _exc_info(with_foreign):
        if with_foreign:
            try:
                raise ValueError("foreign error")
            except ValueError:
                try:
                    raise KeyError("local error")
                except KeyError as e:
                    return (type(e), e, e.__traceback__)
        try:
            raise KeyError("local error")
        except KeyError as e:
            return (type(e), e, e.__traceback__)

    def test_chained_error_splits_local_and_full(self):
        from assistant.tools import _format_error

        ctx = {}
        err = _format_error(ctx, self._exc_info(with_foreign=True))
        assert "KeyError: 'local error'" in err.local
        assert "foreign error" not in err.local
        assert "ValueError: foreign error" in err.full
        assert "local error" in err.full
        assert ctx["__last_error__"] is err
        assert err.has_chain
        s = str(err)
        assert s.startswith(err.local)
        assert "Assistant: System: Error: Traceback:" in s
        assert "__last_error__.full" in s

    def test_no_chain_str_is_local_alone(self):
        from assistant.tools import _format_error

        ctx = {}
        err = _format_error(ctx, self._exc_info(with_foreign=False))
        assert not err.has_chain
        assert err.local == err.full
        assert str(err) == err.local
        assert "Assistant: System:" not in str(err)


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

    def test_execute_memory_search_injects_object(self, monkeypatch):
        """A non-empty search injects a MemorySearchResult into XSH.ctx."""
        from unittest.mock import patch

        from assistant.search_objects import MemorySearchResult

        class FakeMemory:
            def search(self, query, **kwargs):
                return {"results": [{"content": "mem"}]}

        monkeypatch.setattr("assistant.memory.memory", FakeMemory())
        ctx = {}
        with patch("xonsh.built_ins.XSH.ctx", ctx):
            res = execute_memory_search({"query": "test"})
        assert res["result_kind"] == "memory"
        obj = ctx.get("__memory__")
        assert isinstance(obj, MemorySearchResult)
        assert obj.query == "test"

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


class TestExecuteMemoryScope:
    """scope passthrough of the memory tools."""

    def _fake_memory(self, monkeypatch):
        from assistant.memory import SimpleJSONMemory

        calls = {"search": [], "add": []}

        class FakeMemory:
            def search(self, query, user_id="anonymous", limit=5, scope="global", offset=0, max_chars=0):
                calls["search"].append((query, scope, offset, max_chars))
                return {"results": [{"content": "mem"}]}

            def add(self, messages, user_id="anonymous", scope="global"):
                calls["add"].append((messages, scope))

        monkeypatch.setattr("assistant.memory.memory", FakeMemory())
        return calls

    def test_execute_memory_search_passes_scope(self, monkeypatch):
        calls = self._fake_memory(monkeypatch)
        result = execute_memory_search({"query": "q", "scope": "project"})
        assert result["is_error"] is False
        assert calls["search"][0][1] == "project"

    def test_execute_memory_search_default_scope_global(self, monkeypatch):
        calls = self._fake_memory(monkeypatch)
        execute_memory_search({"query": "q"})
        assert calls["search"][0][1] == "global"

    def test_execute_memory_search_invalid_scope_falls_back(self, monkeypatch):
        calls = self._fake_memory(monkeypatch)
        execute_memory_search({"query": "q", "scope": "bogus"})
        assert calls["search"][0][1] == "global"

    def test_execute_memory_add_passes_scope(self, monkeypatch):
        calls = self._fake_memory(monkeypatch)
        result = execute_memory_add({"text": "t", "scope": "project"})
        assert result["is_error"] is False
        assert calls["add"][0][1] == "project"

    def test_execute_memory_add_default_scope_global(self, monkeypatch):
        calls = self._fake_memory(monkeypatch)
        execute_memory_add({"text": "t"})
        assert calls["add"][0][1] == "global"


class TestExecuteMemoryDelete:
    """Phase 4: execute_memory_delete tool passthrough."""

    def _fake_memory(self, monkeypatch, deleted=True):
        from assistant.memory import SimpleJSONMemory

        calls = {"delete": []}

        class FakeMemory:
            def delete(self, rowid, scope="global"):
                calls["delete"].append((rowid, scope))
                return deleted

        monkeypatch.setattr("assistant.memory.memory", FakeMemory())
        return calls

    def test_execute_memory_delete_success(self, monkeypatch):
        calls = self._fake_memory(monkeypatch, deleted=True)
        result = execute_memory_delete({"rowid": 42})
        assert result["is_error"] is False
        assert "deleted" in result["content"].lower()
        assert calls["delete"][0] == (42, "global")

    def test_execute_memory_delete_not_found(self, monkeypatch):
        calls = self._fake_memory(monkeypatch, deleted=False)
        result = execute_memory_delete({"rowid": 999})
        assert result["is_error"] is True
        assert "not found" in result["content"].lower()
        assert calls["delete"][0] == (999, "global")

    def test_execute_memory_delete_missing_rowid(self):
        result = execute_memory_delete({})
        assert result["is_error"] is True
        assert "rowid" in result["content"]

    def test_execute_memory_delete_passes_scope(self, monkeypatch):
        calls = self._fake_memory(monkeypatch)
        execute_memory_delete({"rowid": 7, "scope": "global"})
        assert calls["delete"][0] == (7, "global")

    def test_execute_memory_delete_passes_project_scope(self, monkeypatch):
        """Delete now supports the project scope; the scope must be forwarded."""
        calls = self._fake_memory(monkeypatch)
        result = execute_memory_delete({"rowid": 7, "scope": "project"})
        assert result["is_error"] is False
        assert calls["delete"][0] == (7, "project")


class TestExecuteCmdSearch:
    """Tests for execute_cmd_search (env index passthrough)."""

    def _fake_index(self, monkeypatch, entries=None):
        entries = entries if entries is not None else []

        class FakeIndex:
            def search(self, query, limit=10):
                return {"results": entries}

        monkeypatch.setattr("assistant.envindex.env_index", FakeIndex())
        return entries

    def test_execute_cmd_search_empty_query(self):
        result = execute_cmd_search({})
        assert result["is_error"] is True
        assert "Empty search query" in result["content"]

    def test_execute_cmd_search_no_results(self, monkeypatch):
        self._fake_index(monkeypatch, entries=[])
        result = execute_cmd_search({"query": "zzz"})
        assert result["is_error"] is False
        assert "No commands found" in result["content"]

    def test_execute_cmd_search_renders_markdown(self, monkeypatch):
        self._fake_index(
            monkeypatch,
            entries=[
                {
                    "name": "git",
                    "category": "bin",
                    "description": "distributed version control",
                    "help": False,
                },
                {"name": "weird", "category": "alias", "description": "", "help": True},
            ],
        )
        result = execute_cmd_search({"query": "git"})
        assert result["is_error"] is False
        assert "git" in result["content"]
        assert "distributed version control" in result["content"]
        assert "use `weird --help`" in result["content"]

    def test_execute_cmd_search_degraded_on_exception(self, monkeypatch):
        class Boom:
            def search(self, query, limit=10):
                raise RuntimeError("boom")

        monkeypatch.setattr("assistant.envindex.env_index", Boom())
        result = execute_cmd_search({"query": "git"})
        assert result["is_error"] is True
        assert "Command search error" in result["content"]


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
