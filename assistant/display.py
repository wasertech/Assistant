"""Display settings via ``ASSISTANT_*`` environment variables.

Mirrors the ``XONSH_*`` convention: users set ``$ASSISTANT_*`` in their shell
to customize Assistant's display without editing code or config files.

All variables are optional; unset variables fall back to the defaults below.
"""

import os
from typing import Dict, Optional


def _env(name: str, default: str) -> str:
    """Read an ``ASSISTANT_*`` env var, falling back to ``default``."""
    return os.environ.get(name, default)


class DisplayConfig:
    """Display settings resolved from ``ASSISTANT_*`` environment variables.

    Attributes:
        shell_color: Border/title color for the execute tool boxes.
        web_color: Border/title color for web search boxes.
        memory_color: Border/title color for memory tool boxes.
        handoff_color: Border/title color for agent handoff boxes.
        error_color: Border color for error states.
        ok_color: Border color for successful states.
        query_style: Rich style for user query text.
        response_style: Rich style for assistant response text.
        thinking_style: Rich style for thinking/reasoning text.
        streaming_style: Rich style for streaming (in-progress) content.
    """

    def __init__(self):
        # Tool box colors (border + title).
        self.shell_color: str = _env("ASSISTANT_SHELL_COLOR", "yellow")
        self.web_color: str = _env("ASSISTANT_WEB_COLOR", "blue")
        self.memory_color: str = _env("ASSISTANT_MEMORY_COLOR", "magenta")
        self.handoff_color: str = _env("ASSISTANT_HANDOFF_COLOR", "cyan")

        # State colors.
        self.error_color: str = _env("ASSISTANT_ERROR_COLOR", "red")
        self.ok_color: str = _env("ASSISTANT_OK_COLOR", "green")

        # Conversational colors (user input vs assistant response).
        self.user_color: str = _env("ASSISTANT_USER_COLOR", "blue")
        self.assistant_color: str = _env("ASSISTANT_ASSISTANT_COLOR", "cyan")
        # Text styles (Rich style strings).
        self.query_style: str = _env("ASSISTANT_QUERY_STYLE", "italic green")
        self.response_style: str = _env("ASSISTANT_RESPONSE_STYLE", "italic dim")
        self.thinking_style: str = _env("ASSISTANT_THINKING_STYLE", "italic dim")
        self.streaming_style: str = _env("ASSISTANT_STREAMING_STYLE", "dim")

    def get_tool_color(self, tool_name: Optional[str]) -> str:
        """Resolve the display color for a tool name.

        Args:
            tool_name: The tool name (e.g. "execute", "web_search", "memory_add").

        Returns:
            The Rich color string for this tool type.
        """
        if tool_name is None:
            return self.shell_color
        if tool_name == "execute":
            return self.shell_color
        if tool_name == "interpret":
            return self.shell_color
        if tool_name == "web_search":
            return self.web_color
        if tool_name in ("memory_search", "memory_add", "memory_delete"):
            return self.memory_color
        if tool_name and tool_name.startswith("transfer_to_"):
            return self.handoff_color
        return self.shell_color

    def get_tool_title(self, tool_name: Optional[str]) -> str:
        """Resolve the display title for a tool name.

        Args:
            tool_name: The tool name (e.g. "execute", "web_search", "memory_add").

        Returns:
            The plain-text title for this tool type.
        """
        if tool_name is None:
            return "Command"
        if tool_name == "execute":
            return "Execution"
        if tool_name == "interpret":
            return "Interpretation"
        if tool_name == "web_search":
            return "Web Search"
        if tool_name in ("memory_search", "memory_add", "memory_delete"):
            return "Memory"
        if tool_name and tool_name.startswith("transfer_to_"):
            target = tool_name.replace("transfer_to_", "")
            return f"Handoff → {target}"
        return "Command"

    def as_dict(self) -> Dict[str, str]:
        """Return all settings as a flat dict (useful for debugging)."""
        return {
            "ASSISTANT_SHELL_COLOR": self.shell_color,
            "ASSISTANT_WEB_COLOR": self.web_color,
            "ASSISTANT_MEMORY_COLOR": self.memory_color,
            "ASSISTANT_HANDOFF_COLOR": self.handoff_color,
            "ASSISTANT_ERROR_COLOR": self.error_color,
            "ASSISTANT_OK_COLOR": self.ok_color,
            "ASSISTANT_USER_COLOR": self.user_color,
            "ASSISTANT_ASSISTANT_COLOR": self.assistant_color,
            "ASSISTANT_QUERY_STYLE": self.query_style,
            "ASSISTANT_RESPONSE_STYLE": self.response_style,
            "ASSISTANT_THINKING_STYLE": self.thinking_style,
            "ASSISTANT_STREAMING_STYLE": self.streaming_style,
        }


# Module-level singleton (lazy-initialized on first access).
_display_config: Optional[DisplayConfig] = None


def get_display_config() -> DisplayConfig:
    """Get the display config, creating it on first call.

    The config is cached after the first call. To force a re-read of
    environment variables (e.g. after the user changes them), call
    ``reset_display_config()`` first.
    """
    global _display_config
    if _display_config is None:
        _display_config = DisplayConfig()
    return _display_config


def reset_display_config() -> None:
    """Force a re-read of ``ASSISTANT_*`` environment variables.

    Call this after the user changes environment variables at runtime
    (e.g. via ``$ASSISTANT_SHELL_COLOR = "blue"`` in xonsh).
    """
    global _display_config
    _display_config = None
