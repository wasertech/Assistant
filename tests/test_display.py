"""Tests for assistant/display.py — ASSISTANT_* environment variables."""

import pytest

from assistant.display import DisplayConfig, get_display_config, reset_display_config


@pytest.fixture(autouse=True)
def cleanup_display_config():
    """Reset the cached display config before and after each test."""
    reset_display_config()
    yield
    reset_display_config()


class TestDisplayConfigDefaults:
    """Test default values when no environment variables are set."""

    def test_shell_color_default(self):
        dc = DisplayConfig()
        assert dc.shell_color == "yellow"

    def test_web_color_default(self):
        dc = DisplayConfig()
        assert dc.web_color == "blue"

    def test_memory_color_default(self):
        dc = DisplayConfig()
        assert dc.memory_color == "magenta"

    def test_handoff_color_default(self):
        dc = DisplayConfig()
        assert dc.handoff_color == "cyan"

    def test_error_color_default(self):
        dc = DisplayConfig()
        assert dc.error_color == "red"

    def test_ok_color_default(self):
        dc = DisplayConfig()
        assert dc.ok_color == "green"

    def test_query_style_default(self):
        dc = DisplayConfig()
        assert dc.query_style == "italic green"

    def test_response_style_default(self):
        dc = DisplayConfig()
        assert dc.response_style == "italic dim"

    def test_thinking_style_default(self):
        dc = DisplayConfig()
        assert dc.thinking_style == "italic dim"

    def test_streaming_style_default(self):
        dc = DisplayConfig()
        assert dc.streaming_style == "dim"


class TestDisplayConfigEnvOverrides:
    """Test environment variable overrides."""

    def test_shell_color_override(self, monkeypatch):
        monkeypatch.setenv("ASSISTANT_SHELL_COLOR", "blue")
        dc = DisplayConfig()
        assert dc.shell_color == "blue"

    def test_web_color_override(self, monkeypatch):
        monkeypatch.setenv("ASSISTANT_WEB_COLOR", "red")
        dc = DisplayConfig()
        assert dc.web_color == "red"

    def test_memory_color_override(self, monkeypatch):
        monkeypatch.setenv("ASSISTANT_MEMORY_COLOR", "green")
        dc = DisplayConfig()
        assert dc.memory_color == "green"

    def test_handoff_color_override(self, monkeypatch):
        monkeypatch.setenv("ASSISTANT_HANDOFF_COLOR", "yellow")
        dc = DisplayConfig()
        assert dc.handoff_color == "yellow"

    def test_error_color_override(self, monkeypatch):
        monkeypatch.setenv("ASSISTANT_ERROR_COLOR", "magenta")
        dc = DisplayConfig()
        assert dc.error_color == "magenta"

    def test_ok_color_override(self, monkeypatch):
        monkeypatch.setenv("ASSISTANT_OK_COLOR", "blue")
        dc = DisplayConfig()
        assert dc.ok_color == "blue"

    def test_query_style_override(self, monkeypatch):
        monkeypatch.setenv("ASSISTANT_QUERY_STYLE", "bold blue")
        dc = DisplayConfig()
        assert dc.query_style == "bold blue"

    def test_response_style_override(self, monkeypatch):
        monkeypatch.setenv("ASSISTANT_RESPONSE_STYLE", "italic cyan")
        dc = DisplayConfig()
        assert dc.response_style == "italic cyan"

    def test_thinking_style_override(self, monkeypatch):
        monkeypatch.setenv("ASSISTANT_THINKING_STYLE", "bold dim")
        dc = DisplayConfig()
        assert dc.thinking_style == "bold dim"

    def test_streaming_style_override(self, monkeypatch):
        monkeypatch.setenv("ASSISTANT_STREAMING_STYLE", "italic")
        dc = DisplayConfig()
        assert dc.streaming_style == "italic"


class TestGetToolColor:
    """Test get_tool_color mapping."""

    def test_none_returns_shell_color(self):
        dc = DisplayConfig()
        assert dc.get_tool_color(None) == "yellow"

    def test_execute_returns_shell_color(self):
        dc = DisplayConfig()
        assert dc.get_tool_color("execute") == "yellow"

    def test_web_search_returns_web_color(self):
        dc = DisplayConfig()
        assert dc.get_tool_color("web_search") == "blue"

    def test_memory_search_returns_memory_color(self):
        dc = DisplayConfig()
        assert dc.get_tool_color("memory_search") == "magenta"

    def test_memory_add_returns_memory_color(self):
        dc = DisplayConfig()
        assert dc.get_tool_color("memory_add") == "magenta"

    def test_memory_delete_returns_memory_color(self):
        dc = DisplayConfig()
        assert dc.get_tool_color("memory_delete") == "magenta"

    def test_transfer_returns_handoff_color(self):
        dc = DisplayConfig()
        assert dc.get_tool_color("transfer_to_researcher") == "cyan"

    def test_unknown_returns_shell_color(self):
        dc = DisplayConfig()
        assert dc.get_tool_color("unknown_tool") == "yellow"


class TestGetToolTitle:
    """Test get_tool_title mapping."""

    def test_none_returns_command(self):
        dc = DisplayConfig()
        assert dc.get_tool_title(None) == "Command"

    def test_execute_returns_execution(self):
        dc = DisplayConfig()
        assert dc.get_tool_title("execute") == "Execution"

    def test_web_search_returns_web_search(self):
        dc = DisplayConfig()
        assert dc.get_tool_title("web_search") == "Web Search"

    def test_memory_search_returns_memory(self):
        dc = DisplayConfig()
        assert dc.get_tool_title("memory_search") == "Memory"

    def test_memory_add_returns_memory(self):
        dc = DisplayConfig()
        assert dc.get_tool_title("memory_add") == "Memory"

    def test_memory_delete_returns_memory(self):
        dc = DisplayConfig()
        assert dc.get_tool_title("memory_delete") == "Memory"

    def test_transfer_returns_handoff_with_target(self):
        dc = DisplayConfig()
        assert dc.get_tool_title("transfer_to_researcher") == "Handoff → researcher"

    def test_unknown_returns_command(self):
        dc = DisplayConfig()
        assert dc.get_tool_title("unknown_tool") == "Command"


class TestGetDisplayConfig:
    """Test get_display_config caching and reset."""

    def test_returns_same_instance(self):
        dc1 = get_display_config()
        dc2 = get_display_config()
        assert dc1 is dc2

    def test_reset_creates_new_instance(self):
        dc1 = get_display_config()
        reset_display_config()
        dc2 = get_display_config()
        assert dc1 is not dc2

    def test_env_change_after_reset(self, monkeypatch):
        dc1 = get_display_config()
        assert dc1.shell_color == "yellow"

        monkeypatch.setenv("ASSISTANT_SHELL_COLOR", "blue")
        reset_display_config()

        dc2 = get_display_config()
        assert dc2.shell_color == "blue"


class TestAsDict:
    """Test as_dict method."""

    def test_contains_all_keys(self):
        dc = DisplayConfig()
        d = dc.as_dict()
        expected_keys = {
            "ASSISTANT_SHELL_COLOR",
            "ASSISTANT_WEB_COLOR",
            "ASSISTANT_MEMORY_COLOR",
            "ASSISTANT_HANDOFF_COLOR",
            "ASSISTANT_ERROR_COLOR",
            "ASSISTANT_OK_COLOR",
            "ASSISTANT_USER_COLOR",
            "ASSISTANT_ASSISTANT_COLOR",
            "ASSISTANT_QUERY_STYLE",
            "ASSISTANT_RESPONSE_STYLE",
            "ASSISTANT_THINKING_STYLE",
            "ASSISTANT_STREAMING_STYLE",
        }
        assert set(d.keys()) == expected_keys

    def test_values_match_attributes(self):
        dc = DisplayConfig()
        d = dc.as_dict()
        assert d["ASSISTANT_SHELL_COLOR"] == dc.shell_color
        assert d["ASSISTANT_WEB_COLOR"] == dc.web_color
        assert d["ASSISTANT_USER_COLOR"] == dc.user_color
        assert d["ASSISTANT_ASSISTANT_COLOR"] == dc.assistant_color
        assert d["ASSISTANT_QUERY_STYLE"] == dc.query_style
