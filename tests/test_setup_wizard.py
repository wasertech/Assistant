"""Tests for the setup wizard custom agents."""


class TestAgentToolChoices:
    """Agent tool checkbox derives from TOOL_REGISTRY."""

    def test_agent_tool_choices_full_registry(self):
        from assistant.setup_wizard import _agent_tool_choices

        assert set(_agent_tool_choices()) == {
            "xonsh",
            "cmd_search",
            "search_conversation",
            "memory_search",
            "memory_add",
            "memory_delete",
            "web_search",
            "read_webpage",
            "read_file",
            "edit_file",
            "write_file",
        }
