"""Tests for the setup wizard custom agents."""


class TestAgentToolChoices:
    """Agent tool checkbox derives from TOOL_REGISTRY."""

    def test_agent_tool_choices_full_registry(self):
        from assistant.setup_wizard import _agent_tool_choices

        assert set(_agent_tool_choices()) == {
            "execute",
            "interpret",
            "cmd_search",
            "prompt_user",
            "run_privileged",
            "store_secret",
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


class TestWizardFlushBeforeMenu:
    """Regression: flush stdout before questionary.select so buffered
    Rich output does not land after the menu render."""

    def test_flush_before_main_menu(self, monkeypatch):
        import sys

        from assistant import setup_wizard

        call_order = []

        def fake_select(*args, **kwargs):
            call_order.append("select")

            class FakePrompt:
                def ask(self):
                    return "Save & Exit"

            return FakePrompt()

        def fake_print(*args, **kwargs):
            call_order.append("print")

        def fake_flush():
            call_order.append("flush")

        class FakeCfg:
            path = "/tmp/test-config.toml"

            def save(self):
                pass

        monkeypatch.setattr(setup_wizard.questionary, "select", fake_select)
        monkeypatch.setattr(setup_wizard.console, "print", fake_print)
        monkeypatch.setattr(sys.stdout, "flush", fake_flush)
        monkeypatch.setattr(setup_wizard, "load_existing_config", lambda: True)
        monkeypatch.setattr(setup_wizard, "get_config", lambda **kw: FakeCfg())

        setup_wizard.run_setup_wizard(None)

        assert "flush" in call_order
        assert "select" in call_order
        assert call_order.index("flush") < call_order.index("select")

