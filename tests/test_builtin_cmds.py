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
            # _log_md passes Markdown(content); capture the markup.
            if isinstance(md, Markdown):
                captured.append(md.markup)
            else:
                captured.append(str(md))

    return FakeShell(), captured


@pytest.fixture()
def shell(monkeypatch, fake_shell):
    """Install the fake shell on XSH so memory_fn can log output."""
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
        from assistant.builtin_cmds import memory_fn

        _shell, captured = fake_shell
        assert memory_fn(["--scope", "bogus", "count"]) == 1
        assert "Usage: memory --scope" in "\n".join(captured)

    def test_equals_form_accepted(self, shell, fake_shell, isolated_memory):
        from assistant.builtin_cmds import memory_fn

        assert memory_fn(["--scope=project", "count"]) == 0
        assert "0" in "\n".join(fake_shell[1])

    def test_bare_scope_token_form(self, shell, fake_shell, isolated_memory):
        from assistant.builtin_cmds import memory_fn

        assert memory_fn(["scope", "project", "count"]) == 0
        assert "0" in "\n".join(fake_shell[1])


class TestProjectScope:
    def test_add_creates_toml_with_memories(
        self, tmp_path, monkeypatch, shell, fake_shell, isolated_memory
    ):
        from assistant.builtin_cmds import memory_fn

        monkeypatch.chdir(tmp_path)
        assert memory_fn(["--scope", "project", "add", "remember this"]) == 0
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
        from assistant.builtin_cmds import memory_fn

        monkeypatch.chdir(tmp_path)
        memory_fn(["--scope", "project", "add", "project fact"])
        captured = []

        assert memory_fn(["--scope", "project", "search", "fact"]) == 0
        text = "\n".join(fake_shell[1])
        assert "project fact" in text
        assert "[scope: project]" in text

        assert memory_fn(["--scope", "project", "count"]) == 0
        assert "1" in "\n".join(fake_shell[1])

    def test_clear_with_scope(
        self, tmp_path, monkeypatch, shell, fake_shell, isolated_memory
    ):
        from assistant.builtin_cmds import memory_fn

        monkeypatch.chdir(tmp_path)
        memory_fn(["--scope", "project", "add", "to be cleared"])
        assert memory_fn(["--scope", "project", "clear"]) == 0
        assert memory_fn(["--scope", "project", "count"]) == 0
        assert "0" in "\n".join(fake_shell[1])

    def test_list_displays_scope_and_caps(
        self, tmp_path, monkeypatch, shell, fake_shell, isolated_memory
    ):
        from assistant.builtin_cmds import memory_fn

        monkeypatch.chdir(tmp_path)
        for i in range(3):
            memory_fn(["--scope", "project", "add", f"entry {i}"])

        assert memory_fn(["--scope", "project"]) == 0
        text = "\n".join(fake_shell[1])
        assert "memories (of 3 total) [scope: project]" in text
        assert "entry 2" in text

    def test_global_scope_still_default(self, shell, fake_shell, isolated_memory):
        from assistant.builtin_cmds import memory_fn

        assert memory_fn(["add", "global fact"]) == 0
        assert memory_fn(["count"]) == 0
        text = "\n".join(fake_shell[1])
        assert "1" in text
        assert any("global fact" in m for m in isolated_memory.get_all())
