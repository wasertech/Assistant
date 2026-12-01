"""Tests for the ``memory`` builtin command (--scope global|project)."""

from types import SimpleNamespace

import pytest

from assistant.memory import SimpleJSONMemory


@pytest.fixture()
def fake_shell():
    captured = []

    from rich.markdown import Markdown

    class FakeShell:
        def log_response(self, md):
            # Real LLM responses arrive as Markdown(content); capture the markup.
            if isinstance(md, Markdown):
                captured.append(md.markup)
            else:
                captured.append(str(md))

        def log_command_output(self, content):
            # _log_output passes plain text (memory/search results): capture it.
            captured.append(str(content))

    return FakeShell(), captured


@pytest.fixture()
def shell(monkeypatch, fake_shell):
    """Install the fake shell on XSH so interact_memory can log output."""
    from xonsh.built_ins import XSH

    fake_shell_obj, _captured = fake_shell
    monkeypatch.setattr(XSH, "shell", SimpleNamespace(shell=fake_shell_obj))
    return fake_shell


@pytest.fixture()
def isolated_memory(monkeypatch, tmp_path):
    """Point the singleton at an isolated file (never ~/.assistant/memory.json)."""
    mem = SimpleJSONMemory(filepath=str(tmp_path / "global.json"))
    monkeypatch.setattr("assistant.memory.memory", mem)
    return mem


class TestScopeParsing:
    def test_invalid_scope_value_errors(self, shell, fake_shell):
        from assistant.shell.core.builtin.util import interact_memory

        _shell, captured = fake_shell
        assert interact_memory(["--scope", "bogus", "count"]) == 1
        assert "Usage: memory --scope" in "\n".join(captured)

    def test_equals_form_accepted(
        self, shell, fake_shell, isolated_memory, tmp_path, monkeypatch
    ):
        from assistant.shell.core.builtin.util import interact_memory

        monkeypatch.chdir(tmp_path)
        assert interact_memory(["--scope=project", "count"]) == 0
        assert "0" in "\n".join(fake_shell[1])

    def test_bare_scope_token_form(
        self, shell, fake_shell, isolated_memory, tmp_path, monkeypatch
    ):
        from assistant.shell.core.builtin.util import interact_memory

        monkeypatch.chdir(tmp_path)
        assert interact_memory(["scope", "project", "count"]) == 0
        assert "0" in "\n".join(fake_shell[1])


class TestProjectScope:
    def test_add_creates_toml_with_memories(
        self, tmp_path, monkeypatch, shell, fake_shell, isolated_memory
    ):
        from assistant.shell.core.builtin.util import interact_memory

        monkeypatch.chdir(tmp_path)
        assert interact_memory(["--scope", "project", "add", "remember this"]) == 0
        assert "remember this" in "\n".join(fake_shell[1])

        toml = tmp_path / ".Assistant.toml"
        assert toml.exists()
        import tomllib

        data = tomllib.loads(toml.read_text())
        # Single message: stored verbatim, no role prefix (same as the tool).
        assert data["memories"] == ["remember this"]
        assert "Total memories" in "\n".join(fake_shell[1])

    def test_search_and_count_with_scope(
        self, tmp_path, monkeypatch, shell, fake_shell, isolated_memory
    ):
        from assistant.shell.core.builtin.util import interact_memory

        monkeypatch.chdir(tmp_path)
        interact_memory(["--scope", "project", "add", "project fact"])
        captured = []

        assert interact_memory(["--scope", "project", "search", "fact"]) == 0
        text = "\n".join(fake_shell[1])
        assert "project fact" in text
        assert "[scope: project]" in text

        assert interact_memory(["--scope", "project", "count"]) == 0
        assert "1" in "\n".join(fake_shell[1])

    def test_clear_with_scope(
        self, tmp_path, monkeypatch, shell, fake_shell, isolated_memory
    ):
        from assistant.shell.core.builtin.util import interact_memory

        monkeypatch.chdir(tmp_path)
        interact_memory(["--scope", "project", "add", "to be cleared"])
        assert interact_memory(["--scope", "project", "clear"]) == 0
        assert interact_memory(["--scope", "project", "count"]) == 0
        assert "0" in "\n".join(fake_shell[1])

    def test_list_displays_scope_and_caps(
        self, tmp_path, monkeypatch, shell, fake_shell, isolated_memory
    ):
        from assistant.shell.core.builtin.util import interact_memory

        monkeypatch.chdir(tmp_path)
        for i in range(3):
            interact_memory(["--scope", "project", "add", f"entry {i}"])

        assert interact_memory(["--scope", "project"]) == 0
        text = "\n".join(fake_shell[1])
        assert "memories (of 3 total) [scope: project]" in text
        assert "entry 2" in text

    def test_global_scope_still_default(self, shell, fake_shell, isolated_memory):
        from assistant.shell.core.builtin.util import interact_memory

        assert interact_memory(["add", "global fact"]) == 0
        assert interact_memory(["count"]) == 0
        text = "\n".join(fake_shell[1])
        assert "1" in text
        assert any("global fact" in m for m in isolated_memory.get_all())


class TestMemoryDeleteBuiltin:
    """Phase 4: `memory delete <rowid>` subcommand."""

    def test_delete_missing_rowid_arg(self, shell, fake_shell, isolated_memory):
        from assistant.shell.core.builtin.util import interact_memory

        assert interact_memory(["delete"]) == 1
        assert "Usage: memory delete" in "\n".join(fake_shell[1])

    def test_delete_invalid_rowid(self, shell, fake_shell, isolated_memory):
        from assistant.shell.core.builtin.util import interact_memory

        assert interact_memory(["delete", "notanint"]) == 1
        assert "Invalid rowid" in "\n".join(fake_shell[1])

    def test_delete_calls_memory_delete(
        self, shell, fake_shell, isolated_memory, monkeypatch
    ):
        from assistant.shell.core.builtin.util import interact_memory

        calls = []

        def fake_delete(rowid, scope="global"):
            calls.append((rowid, scope))
            return True

        monkeypatch.setattr(isolated_memory, "delete", fake_delete)
        assert interact_memory(["delete", "5"]) == 0
        assert calls == [(5, "global")]
        assert "Deleted memory entry 5" in "\n".join(fake_shell[1])

    def test_delete_not_found(self, shell, fake_shell, isolated_memory, monkeypatch):
        from assistant.shell.core.builtin.util import interact_memory

        monkeypatch.setattr(isolated_memory, "delete", lambda *a, **k: False)
        assert interact_memory(["delete", "99"]) == 0
        assert "not found" in "\n".join(fake_shell[1])


class TestMemorySearchLimitBuiltin:
    """Phase 4: `memory search <q> --limit N` and `--status` flags."""

    def test_search_limit_flag(self, shell, fake_shell, isolated_memory):
        from assistant.shell.core.builtin.util import interact_memory

        # Add 5 memories, search with --limit 2.
        for i in range(5):
            interact_memory(["add", f"searchable fact {i}"])
        fake_shell[1].clear()
        assert interact_memory(["search", "searchable", "--limit", "2"]) == 0
        # The memory.search facade returns more recent entries; limit caps them.
        assert "Found 2 matching" in "\n".join(fake_shell[1])

    def test_search_status_all_includes_archived(
        self, shell, fake_shell, isolated_memory
    ):
        from assistant.shell.core.builtin.util import interact_memory

        interact_memory(["add", "visible fact"])
        fake_shell[1].clear()
        assert interact_memory(["search", "fact", "--status", "all"]) == 0
        assert "visible fact" in "\n".join(fake_shell[1])

    def test_search_invalid_status(self, shell, fake_shell, isolated_memory):
        from assistant.shell.core.builtin.util import interact_memory

        assert interact_memory(["search", "x", "--status", "bogus"]) == 1
        assert "Invalid status" in "\n".join(fake_shell[1])

    def test_search_invalid_limit(self, shell, fake_shell, isolated_memory):
        from assistant.shell.core.builtin.util import interact_memory

        assert interact_memory(["search", "x", "--limit", "notanint"]) == 1
        assert "Invalid limit" in "\n".join(fake_shell[1])


class TestClearBuiltin:
    """`clear` must be in-process: no fork/exec through xonsh's pipeline."""

    def test_registered_as_builtin(self):
        from assistant.shell.core.builtin.util import BUILTIN_COMMANDS
        from assistant.shell.extra.command.util import clear_screen

        assert BUILTIN_COMMANDS["clear"]["fn"] is clear_screen

    def test_writes_terminal_clear_sequence(self, capsys):
        from assistant.shell.extra.command.util import TERMINAL_CLEAR, clear_screen

        assert clear_screen([]) == 0
        assert capsys.readouterr().out == TERMINAL_CLEAR

    def test_no_help_does_not_clear(self, capsys):
        from assistant.shell.extra.command.util import TERMINAL_CLEAR, clear_screen

        assert clear_screen(["-h"]) == 0
        out = capsys.readouterr().out
        assert "Usage: clear" in out
        assert TERMINAL_CLEAR not in out

    def test_spawns_no_subprocess(self, monkeypatch):
        import subprocess

        from assistant.shell.extra.command.util import clear_screen

        def boom(*args, **kwargs):
            raise AssertionError("clear must not spawn a subprocess")

        monkeypatch.setattr(subprocess, "run", boom)
        monkeypatch.setattr(subprocess, "Popen", boom)
        monkeypatch.setattr(subprocess, "call", boom)
        assert clear_screen([]) == 0


class TestTryBuiltinTerminalReset:
    """`_try_builtin` must actually put the tty back into cooked mode."""

    def test_restores_cooked_mode_and_dispatches(self, monkeypatch):
        """Regression: `tty.setcooked` does not exist, so the reset was a no-op.

        The old code called a non-existent attribute inside a bare `except`,
        silently swallowing the AttributeError: ICANON/ECHO/ISIG stayed off and
        nested prompt_toolkit apps (e.g. the wizard) mis-rendered.
        """
        import os
        import pty
        import termios

        import assistant.shell.core.interface.user.prompt.toolkit.shell as shell_mod
        from assistant.shell.core.builtin.util import BUILTIN_COMMANDS

        master, slave = pty.openpty()
        try:
            # Start from raw-ish mode: canonical input, echo and ISIG off,
            # exactly the state prompt_toolkit leaves behind.
            attrs = termios.tcgetattr(slave)
            attrs[3] &= ~(termios.ICANON | termios.ECHO | termios.ISIG)
            termios.tcsetattr(slave, termios.TCSADRAIN, attrs)

            # `_try_builtin` uses sys.stdin/sys.stdout; feed it the pty slave.
            monkeypatch.setattr("sys.stdin", os.fdopen(os.dup(slave), "r"))
            monkeypatch.setattr("sys.stdout", os.fdopen(os.dup(slave), "w"))

            calls = []
            monkeypatch.setitem(
                BUILTIN_COMMANDS,
                "probe",
                {
                    "fn": lambda args: calls.append(args),
                    "description": "p",
                    "usage": "",
                },
            )

            assert shell_mod.AssistantShell._try_builtin(None, "probe") is True
            assert calls == [[]]

            restored = termios.tcgetattr(slave)
            for flag in (termios.ICANON, termios.ECHO, termios.ISIG):
                assert restored[3] & flag, f"lflag bit {flag} not restored"
        finally:
            os.close(master)
            os.close(slave)


class TestAssistantBuiltin:
    """``assistant`` (no args) starts a new session or prints the intro."""

    @pytest.fixture()
    def assistant_shell(self, monkeypatch):
        from unittest.mock import MagicMock

        from xonsh.built_ins import XSH

        fake = MagicMock()
        monkeypatch.setattr(XSH, "shell", SimpleNamespace(shell=fake))
        monkeypatch.setitem(XSH.env, "XONSH_INTERACTIVE", False)
        return fake

    def test_registered_as_builtin(self):
        from assistant.shell.core.builtin.util import BUILTIN_COMMANDS, assist

        assert BUILTIN_COMMANDS["assistant"]["fn"] is assist

    def test_interactive_starts_new_session(self, assistant_shell):
        from xonsh.built_ins import XSH

        from assistant.shell.core.builtin.util import assist

        XSH.env["XONSH_INTERACTIVE"] = True
        assert assist([]) == 0
        assistant_shell.kernel_interface.agent_client.clear_context.assert_called_once()
        assistant_shell.generate_intro.assert_called_once()
        assistant_shell.kernel_interface.get_intro.assert_not_called()

    def test_interactive_intro_ctrlc_does_not_quit(self, assistant_shell):
        """A KeyboardInterrupt raised by generate_intro() (e.g. from the
        finally-block spinner cleanup) must NOT escape the call site: the
        interactive session still starts rather than quitting the shell."""
        from xonsh.built_ins import XSH

        from assistant.shell.core.builtin.util import assist

        XSH.env["XONSH_INTERACTIVE"] = True
        assistant_shell.generate_intro.side_effect = KeyboardInterrupt()

        # Returns 0 normally — the KI is swallowed at the call site.
        assert assist([]) == 0
        assistant_shell.generate_intro.assert_called_once()

    def test_interactive_survives_clear_failure(self, assistant_shell):
        from xonsh.built_ins import XSH

        from assistant.shell.core.builtin.util import assist

        XSH.env["XONSH_INTERACTIVE"] = True
        assistant_shell.kernel_interface.agent_client.clear_context.side_effect = (
            RuntimeError("boom")
        )
        assert assist([]) == 0
        assistant_shell.generate_intro.assert_called_once()

    def test_tool_call_starts_new_session_without_intro(
        self, assistant_shell, monkeypatch, capsys
    ):
        """Agent xonsh-tool call: new session, no intro, one-line confirmation."""
        from xonsh.built_ins import XSH

        from assistant.shell.core.builtin.util import assist

        monkeypatch.setitem(XSH.env, "ASSISTANT_TOOL_CALL", True)
        XSH.env["XONSH_INTERACTIVE"] = True  # sentinel must take precedence
        assert assist([]) == 0
        out = capsys.readouterr().out
        assert "New session started." in out
        assistant_shell.kernel_interface.agent_client.clear_context.assert_called_once()
        assistant_shell.generate_intro.assert_not_called()
        assistant_shell.kernel_interface.get_intro.assert_not_called()

    def test_tool_call_survives_clear_failure(
        self, assistant_shell, monkeypatch, capsys
    ):
        """A failing clear_context must not break the tool-call confirmation."""
        from xonsh.built_ins import XSH

        from assistant.shell.core.builtin.util import assist

        monkeypatch.setitem(XSH.env, "ASSISTANT_TOOL_CALL", True)
        assistant_shell.kernel_interface.agent_client.clear_context.side_effect = (
            RuntimeError("boom")
        )
        assert assist([]) == 0
        assert "New session started." in capsys.readouterr().out
        assistant_shell.generate_intro.assert_not_called()

    def test_tool_call_wins_over_noninteractive(
        self, assistant_shell, monkeypatch, capsys
    ):
        """The sentinel takes precedence over the non-interactive intro path."""
        from xonsh.built_ins import XSH

        from assistant.shell.core.builtin.util import assist

        monkeypatch.setitem(XSH.env, "ASSISTANT_TOOL_CALL", True)
        # XONSH_INTERACTIVE is False (fixture default): get_intro must not run.
        assert assist([]) == 0
        assert "New session started." in capsys.readouterr().out
        assistant_shell.kernel_interface.get_intro.assert_not_called()
        assistant_shell.generate_intro.assert_not_called()

    def test_no_intro_flag_starts_new_session(self, assistant_shell, capsys):
        """``assistant -n``: quick new session without the self-intro."""
        from xonsh.built_ins import XSH

        from assistant.shell.core.builtin.util import assist

        XSH.env["XONSH_INTERACTIVE"] = True
        assert assist(["-n"]) == 0
        assert "New session started." in capsys.readouterr().out
        assistant_shell.kernel_interface.agent_client.clear_context.assert_called_once()
        assistant_shell.generate_intro.assert_not_called()
        assistant_shell.kernel_interface.get_intro.assert_not_called()
        assistant_shell.kernel_interface.assistant.assert_not_called()

    def test_no_intro_long_flag_skips_noninteractive_intro(
        self, assistant_shell, capsys
    ):
        """``assistant --no-intro``: same behavior in a non-interactive context."""
        from assistant.shell.core.builtin.util import assist

        # XONSH_INTERACTIVE is False (fixture default) and no sentinel: the
        # flag must still skip get_intro and start a clean session.
        assert assist(["--no-intro"]) == 0
        assert "New session started." in capsys.readouterr().out
        assistant_shell.kernel_interface.agent_client.clear_context.assert_called_once()
        assistant_shell.kernel_interface.get_intro.assert_not_called()
        assistant_shell.generate_intro.assert_not_called()

    def test_no_intro_flag_survives_clear_failure(self, assistant_shell, capsys):
        """A failing clear_context must not break the -n confirmation."""
        from xonsh.built_ins import XSH

        from assistant.shell.core.builtin.util import assist

        XSH.env["XONSH_INTERACTIVE"] = True
        assistant_shell.kernel_interface.agent_client.clear_context.side_effect = (
            RuntimeError("boom")
        )
        assert assist(["-n"]) == 0
        assert "New session started." in capsys.readouterr().out
        assistant_shell.generate_intro.assert_not_called()

    def test_noninteractive_prints_intro(self, assistant_shell, capsys):
        from assistant.shell.core.builtin.util import assist

        def _get_intro(on_event=None, **kwargs):
            on_event({"type": "response_stream", "text": "Hello "})
            on_event({"type": "response_stream", "text": "world"})
            return [{"role": "assistant", "content": "Hello world"}]

        assistant_shell.kernel_interface.get_intro.side_effect = _get_intro
        assert assist([]) == 0
        assert "Hello world" in capsys.readouterr().out
        assistant_shell.say.assert_not_called()
        assistant_shell.kernel_interface.agent_client.clear_context.assert_not_called()

    def test_noninteractive_no_chunks_no_output(self, assistant_shell, capsys):
        from assistant.shell.core.builtin.util import assist

        def _get_intro(on_event=None, **kwargs):
            on_event({"type": "status", "text": "thinking"})
            return []

        assistant_shell.kernel_interface.get_intro.side_effect = _get_intro
        assert assist([]) == 0
        assert capsys.readouterr().out.strip() == ""

    def test_noninteractive_error_is_caught(self, assistant_shell):
        from assistant.shell.core.builtin.util import assist

        assistant_shell.kernel_interface.get_intro.side_effect = RuntimeError("boom")
        assert assist([]) == 0
        assistant_shell.log_error.assert_called_once()

    def test_script_path_runs_in_session_not_nlp(
        self, assistant_shell, monkeypatch, tmp_path
    ):
        """``assistant <script>``: an existing script path runs in-session, not via NLP."""
        from assistant.shell.core.builtin.util import assist

        script = tmp_path / "runme.py"
        script.write_text("print('hi')\n")

        called = {}

        def fake_run_script(path, extra_args=None, shell=None):
            called["path"] = path
            called["args"] = extra_args
            called["shell"] = shell
            return 0

        monkeypatch.setattr(
            "assistant.shell.core.builtin.util._run_script", fake_run_script
        )

        assert assist([str(script)]) == 0
        assert called["path"] == str(script)
        assert called["args"] == []
        assert called["shell"] is assistant_shell
        # must NOT fall through to the NLP route
        assistant_shell._route_to_nlp.assert_not_called()

    def test_nonexistent_query_routes_to_nlp(self, assistant_shell):
        """``assistant <query>`` where the path is not a file: route through NLP."""
        from assistant.shell.core.builtin.util import assist
        from xonsh.built_ins import XSH

        assert assist(["not_a_script"]) == 0
        assistant_shell._route_to_nlp.assert_called_once_with(
            "not_a_script", XSH.history
        )

    def test_subcommand_sent_to_assistant(self, assistant_shell):
        from assistant.shell.core.builtin.util import assist

        assert assist(["do", "thing"]) == 0
        # Routed through the normal NLP path (spinner + streamed panel), not a bare blocking call.
        assistant_shell._route_to_nlp.assert_called_once()
        assert assistant_shell._route_to_nlp.call_args[0][0] == "do thing"
        assistant_shell.kernel_interface.assistant.assert_not_called()
        assistant_shell.generate_intro.assert_not_called()

    def test_subcommand_error_is_caught(self, assistant_shell):
        """A failing NLP route must be logged, not crash the builtin."""
        from assistant.shell.core.builtin.util import assist

        assistant_shell._route_to_nlp.side_effect = RuntimeError("boom")
        assert assist(["do", "thing"]) == 0
        assistant_shell.kernel_interface.spinner.stop.assert_called()
        assistant_shell.log_error.assert_called_once()

    def test_version_subcommand(self, assistant_shell, monkeypatch):
        import assistant.shell.core.builtin.util as bi
        from assistant.shell.core.builtin.util import assist

        captured = []
        monkeypatch.setattr(
            bi, "_log_output", lambda shell, content: captured.append(content)
        )
        assert assist(["version"]) == 0
        # The version must be rendered locally (via _log_output), not sent to the LLM.
        assert any("Version" in c for c in captured)
        assistant_shell.kernel_interface.assistant.assert_not_called()
        assistant_shell.generate_intro.assert_not_called()

    def test_version_short_flag(self, assistant_shell, monkeypatch):
        """``assistant -v`` must show the version instantly, not hang as an LLM query."""
        import assistant.shell.core.builtin.util as bi
        from assistant.shell.core.builtin.util import assist

        captured = []
        monkeypatch.setattr(
            bi, "_log_output", lambda shell, content: captured.append(content)
        )
        assert assist(["-v"]) == 0
        assert any("Version" in c for c in captured)
        assistant_shell.kernel_interface.assistant.assert_not_called()
        assistant_shell.generate_intro.assert_not_called()

    def test_help_subcommand(self, assistant_shell):
        from assistant.shell.core.builtin.util import assist

        assert assist(["-h"]) == 0
        assistant_shell.kernel_interface.assistant.assert_not_called()
        assistant_shell.generate_intro.assert_not_called()


class TestContextArgParsing:
    """The ``context`` builtin argument parser (System Directives for Assistant)."""

    def test_verbs_accepted(self):
        from assistant.shell.core.builtin.util import _parse_context_args

        for verb in ("compact", "compress", "summarize", "sum", "comp"):
            ok, layer, err = _parse_context_args([verb])
            assert (ok, layer, err) == (True, None, ""), verb

    def test_full_scope(self):
        from assistant.shell.core.builtin.util import _parse_context_args

        for verb in ("compact", "sum"):
            ok, layer, err = _parse_context_args([verb, "full"])
            assert (ok, layer, err) == (True, None, ""), verb

    def test_layer_scope(self):
        from assistant.shell.core.builtin.util import _parse_context_args

        for n in (1, 2, 3):
            ok, layer, err = _parse_context_args(["compact", "layer", str(n)])
            assert (ok, layer, err) == (True, n, ""), n

    def test_invalid_args(self):
        from assistant.shell.core.builtin.util import _parse_context_args

        for args in ([], ["wipe"], ["compact", "layer"], ["compact", "layer", "x"]):
            ok, layer, err = _parse_context_args(args)
            assert ok is False and err, args
