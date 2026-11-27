"""Tests for assistant.config module."""

import os
import tomllib
from unittest.mock import MagicMock, patch

import pytest

from assistant.config import Config, get_config


class TestConfig:
    """Tests for the Config class."""

    def test_init_with_nonexistent_path(self, empty_config_file):
        """Test Config initialization with nonexistent config file."""
        cfg = Config(path=empty_config_file)
        assert cfg.path is not None
        assert cfg.raw == {}

    def test_exists_returns_true_for_existing_file(self, temp_config_file):
        """Test exists() returns True when config file exists."""
        cfg = Config(path=temp_config_file)
        assert cfg.exists() is True

    def test_exists_returns_false_for_nonexisting_file(self):
        """Test exists() returns False when config file does not exist."""
        cfg = Config(path="/nonexistent/path/config.toml")
        assert cfg.exists() is False

    def test_load_reads_config_file(self, temp_config_file):
        """Test that load() reads the TOML config file correctly."""
        cfg = Config(path=temp_config_file)
        assert "provider" in cfg.raw
        assert "ollama" in cfg.raw["provider"]
        assert cfg.raw["provider"]["ollama"]["endpoint"] == "http://localhost:11434/v1"

    def test_load_empty_file(self, empty_config_file):
        """Test that load() handles an empty config file."""
        cfg = Config(path=empty_config_file)
        assert cfg.raw == {}

    def test_load_invalid_toml_falls_back_to_empty(self, temp_config_file):
        """Test that load() falls back to empty dict on TOML parse error."""
        with open(temp_config_file, "w") as f:
            f.write("invalid [[[[[ toml content")
        cfg = Config(path=temp_config_file)
        assert cfg.raw == {}

    def test_get_credential_from_plain_text(self, temp_config_file):
        """Test get_credential() returns plain text credential."""
        with open(temp_config_file, "w") as f:
            f.write("[provider]\n")
            f.write("  [provider.test_provider]\n")
            f.write('    credential = "my-secret-key"\n')
        cfg = Config(path=temp_config_file)
        assert cfg.get_credential("test_provider") == "my-secret-key"

    def test_get_credential_from_env_var(self, temp_config_file):
        """Test get_credential() prioritizes env var over plain text."""
        with open(temp_config_file, "w") as f:
            f.write("[provider]\n")
            f.write("  [provider.test_provider]\n")
            f.write('    credential = "plain-text-key"\n')

        with patch.dict(os.environ, {"ASSISTANT_TEST_PROVIDER_API_KEY": "env-key"}):
            cfg = Config(path=temp_config_file)
            assert cfg.get_credential("test_provider") == "env-key"

    def test_get_credential_from_standard_env(self, temp_config_file):
        """Test get_credential() falls back to standard env vars."""
        with open(temp_config_file, "w") as f:
            f.write("[provider]\n")
            f.write("  [provider.openai]\n")
            f.write('    credential = ""\n')

        with patch.dict(os.environ, {"OPENAI_API_KEY": "standard-openai-key"}):
            cfg = Config(path=temp_config_file)
            assert cfg.get_credential("openai") == "standard-openai-key"

    def test_get_credential_from_openrouter_env(self, temp_config_file):
        """Test get_credential() uses OPENROUTER_API_KEY for openrouter."""
        with open(temp_config_file, "w") as f:
            f.write("[provider]\n")
            f.write("  [provider.openrouter]\n")
            f.write('    credential = ""\n')

        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "openrouter-key"}):
            cfg = Config(path=temp_config_file)
            assert cfg.get_credential("openrouter") == "openrouter-key"

    def test_get_agent_config_returns_dict(self, temp_config_file):
        """Test get_agent_config() returns the agent config dict."""
        with open(temp_config_file, "w") as f:
            f.write("[agent]\n")
            f.write("  [agent.orchestrator]\n")
            f.write('    name = "Orchestrator"\n')
            f.write('    model = "qwen"\n')
        cfg = Config(path=temp_config_file)
        agent_cfg = cfg.get_agent_config("orchestrator")
        assert isinstance(agent_cfg, dict)
        assert agent_cfg["name"] == "Orchestrator"

    def test_get_agent_config_returns_empty_for_unknown(self, temp_config_file):
        """Test get_agent_config() returns empty dict for unknown agent."""
        cfg = Config(path=temp_config_file)
        assert cfg.get_agent_config("nonexistent") == {}

    def test_set_value_creates_nested_structure(self, temp_config_file):
        """Test set_value() creates nested dict structure when needed."""
        with open(temp_config_file, "w") as f:
            f.write("# empty config\n")

        cfg = Config(path=temp_config_file)
        cfg.set_value(["new_section", "nested", "key"], "value")
        assert cfg.raw["new_section"]["nested"]["key"] == "value"

    def test_set_value_converts_string_true_to_bool(self, temp_config_file):
        """Test set_value() converts 'true' string to boolean True."""
        with open(temp_config_file, "w") as f:
            f.write("# empty config\n")

        cfg = Config(path=temp_config_file)
        cfg.set_value(["section", "flag"], "true")
        assert cfg.raw["section"]["flag"] is True

    def test_set_value_converts_string_false_to_bool(self, temp_config_file):
        """Test set_value() converts 'false' string to boolean False."""
        with open(temp_config_file, "w") as f:
            f.write("# empty config\n")

        cfg = Config(path=temp_config_file)
        cfg.set_value(["section", "flag"], "false")
        assert cfg.raw["section"]["flag"] is False

    def test_set_value_converts_digit_string_to_int(self, temp_config_file):
        """Test set_value() converts digit strings to int."""
        with open(temp_config_file, "w") as f:
            f.write("# empty config\n")

        cfg = Config(path=temp_config_file)
        cfg.set_value(["section", "count"], "42")
        assert cfg.raw["section"]["count"] == 42

    def test_set_value_converts_float_string_to_float(self, temp_config_file):
        """Test set_value() converts float strings to float."""
        with open(temp_config_file, "w") as f:
            f.write("# empty config\n")

        cfg = Config(path=temp_config_file)
        cfg.set_value(["section", "ratio"], "3.14")
        assert cfg.raw["section"]["ratio"] == 3.14

    def test_get_model_config_returns_dict(self, temp_config_file):
        """Test get_model_config() returns model config dict."""
        with open(temp_config_file, "w") as f:
            f.write("[model]\n")
            f.write("  [model.qwen]\n")
            f.write('    id = "qwen3.5:latest"\n')
            f.write("    think = true\n")
            f.write("    max_token = 4096\n")

        cfg = Config(path=temp_config_file)
        model_cfg = cfg.get_model_config("qwen")
        assert isinstance(model_cfg, dict)
        assert model_cfg["id"] == "qwen3.5:latest"

    def test_get_model_config_defaults_max_token(self, temp_config_file):
        """Test get_model_config() defaults max_token when not set."""
        with open(temp_config_file, "w") as f:
            f.write("[model]\n")
            f.write("  [model.qwen]\n")
            f.write('    id = "qwen3.5:latest"\n')

        cfg = Config(path=temp_config_file)
        model_cfg = cfg.get_model_config("qwen")
        assert model_cfg["max_token"] == 1

    def test_get_provider_config_returns_credential_resolved(self, temp_config_file):
        """Test get_provider_config() resolves credentials."""
        with open(temp_config_file, "w") as f:
            f.write("[provider]\n")
            f.write("  [provider.ollama]\n")
            f.write('    endpoint = "http://localhost:11434/v1"\n')
            f.write('    credential = "test-cred"\n')

        cfg = Config(path=temp_config_file)
        provider_cfg = cfg.get_provider_config("ollama")
        assert provider_cfg["endpoint"] == "http://localhost:11434/v1"
        assert provider_cfg["credential"] == "test-cred"

    def test_max_turns_property(self, temp_config_file):
        """Test max_turns property returns correct value."""
        with open(temp_config_file, "w") as f:
            f.write("[execution]\n")
            f.write("  max_turns = 100\n")

        cfg = Config(path=temp_config_file)
        assert cfg.max_turns == 100

    def test_max_turns_returns_default(self, empty_config_file):
        """Test max_turns property returns default when not set."""
        cfg = Config(path=empty_config_file)
        assert cfg.max_turns == 50

    def test_temperature_property(self, temp_config_file):
        """Test temperature property returns correct value."""
        with open(temp_config_file, "w") as f:
            f.write("[execution]\n")
            f.write("  temperature = 0.7\n")

        cfg = Config(path=temp_config_file)
        assert cfg.temperature == 0.7

    def test_command_timeout_property(self, temp_config_file):
        """Test command_timeout property returns correct value."""
        with open(temp_config_file, "w") as f:
            f.write("[execution]\n")
            f.write("  command_timeout = 300\n")

        cfg = Config(path=temp_config_file)
        assert cfg.command_timeout == 300

    def test_memory_enabled_property(self, temp_config_file):
        """Test memory_enabled property returns correct value."""
        with open(temp_config_file, "w") as f:
            f.write("[memory]\n")
            f.write("  enabled = true\n")

        cfg = Config(path=temp_config_file)
        assert cfg.memory_enabled is True

    def test_memory_disabled_property(self, empty_config_file):
        """Test memory_enabled property returns default (False)."""
        cfg = Config(path=empty_config_file)
        assert cfg.memory_enabled is False

    def test_private_data_gathering_enabled_property(self, temp_config_file):
        """Test private_data_gathering_enabled property."""
        with open(temp_config_file, "w") as f:
            f.write("[private_data_gathering]\n")
            f.write("  enabled = true\n")

        cfg = Config(path=temp_config_file)
        assert cfg.private_data_gathering_enabled is True

    def test_max_command_output_length_property(self, temp_config_file):
        """Test max_command_output_length property."""
        with open(temp_config_file, "w") as f:
            f.write("[execution]\n")
            f.write("  max_command_output_length = 20000\n")

        cfg = Config(path=temp_config_file)
        assert cfg.max_command_output_length == 20000

    def test_compaction_threshold_property(self, temp_config_file):
        """Test compaction_threshold property."""
        with open(temp_config_file, "w") as f:
            f.write("[context]\n")
            f.write("  compaction_threshold = 0.9\n")

        cfg = Config(path=temp_config_file)
        assert cfg.compaction_threshold == 0.9

    def test_sliding_window_first_property(self, temp_config_file):
        """Test sliding_window_first property."""
        with open(temp_config_file, "w") as f:
            f.write("[context]\n")
            f.write("  sliding_window_first = 5\n")

        cfg = Config(path=temp_config_file)
        assert cfg.sliding_window_first == 5

    def test_sliding_window_last_property(self, temp_config_file):
        """Test sliding_window_last property."""
        with open(temp_config_file, "w") as f:
            f.write("[context]\n")
            f.write("  sliding_window_last = 10\n")

        cfg = Config(path=temp_config_file)
        assert cfg.sliding_window_last == 10

    def test_use_summarization_property(self, temp_config_file):
        """Test use_summarization property."""
        with open(temp_config_file, "w") as f:
            f.write("[context]\n")
            f.write("  use_summarization = false\n")

        cfg = Config(path=temp_config_file)
        assert cfg.use_summarization is False

    def test_summ_model_property(self, temp_config_file):
        """Test summ_model property returns the dedicated model id or None."""
        with open(temp_config_file, "w") as f:
            f.write("[context]\n")
            f.write('  summ_model = "qwen"\n')

        cfg = Config(path=temp_config_file)
        assert cfg.summ_model == "qwen"

    def test_summ_model_defaults_to_none(self, empty_config_file):
        """An unset summ_model falls back to the orchestrator model (Phase 5)."""
        cfg = Config(path=empty_config_file)
        assert cfg.summ_model is None

    def test_compaction_layers_defaults(self, empty_config_file):
        """compaction_layers returns the merged default dict on an empty config."""
        cfg = Config(path=empty_config_file)
        layers = cfg.compaction_layers
        assert layers == {"full": 3, "compressed": 4, "skeleton": 5}

    def test_compaction_layers_merges_and_clamps(self, temp_config_file):
        """compaction_layers merges raw values and clamps them to ints >= 0."""
        with open(temp_config_file, "w") as f:
            f.write("[context]\n")
            f.write("  [context.compaction_layers]\n")
            f.write('    full = "10"\n')
            f.write("    compressed = -2\n")
        cfg = Config(path=temp_config_file)
        layers = cfg.compaction_layers
        assert layers["full"] == 10
        assert layers["compressed"] == 0
        assert layers["skeleton"] == 5

    def test_compaction_layer_accessors(self, temp_config_file):
        """Defensive int accessors for each layer count."""
        with open(temp_config_file, "w") as f:
            f.write("[context]\n")
            f.write("  [context.compaction_layers]\n")
            f.write("    full = 2\n")
            f.write("    compressed = 3\n")
            f.write("    skeleton = 4\n")
        cfg = Config(path=temp_config_file)
        assert cfg.compaction_layer_full == 2
        assert cfg.compaction_layer_compressed == 3
        assert cfg.compaction_layer_skeleton == 4

    def test_searxng_url_property(self, temp_config_file):
        """Test searxng_url property."""
        with open(temp_config_file, "w") as f:
            f.write("[web_search]\n")
            f.write('  searxng_url = "http://custom:8888"\n')

        cfg = Config(path=temp_config_file)
        assert cfg.searxng_url == "http://custom:8888"

    def test_completion_enabled_property(self, temp_config_file):
        """Test completion_enabled property."""
        with open(temp_config_file, "w") as f:
            f.write("[completion]\n")
            f.write("  enabled = true\n")

        cfg = Config(path=temp_config_file)
        assert cfg.completion_enabled is True

    def test_completion_disabled_property(self, temp_config_file):
        """Test completion_enabled property returns False when disabled."""
        with open(temp_config_file, "w") as f:
            f.write("[completion]\n")
            f.write("  enabled = false\n")

        cfg = Config(path=temp_config_file)
        assert cfg.completion_enabled is False

    def test_traces_model_defaults_to_none(self, empty_config_file):
        """Test traces_model defaults to None when the key is absent."""
        cfg = Config(path=empty_config_file)
        assert cfg.traces_model is None

    def test_traces_model_reflects_raw(self, temp_config_file):
        """Test traces_model reflects the traces.model key."""
        with open(temp_config_file, "w") as f:
            f.write("[traces]\n")
            f.write('  model = "traces-role"\n')

        cfg = Config(path=temp_config_file)
        assert cfg.traces_model == "traces-role"


class TestGetConfig:
    """Tests for the get_config() function."""

    def test_get_config_returns_instance(self, temp_config_file):
        """Test get_config() returns a Config instance."""
        with patch.dict(os.environ, {}, clear=False):
            from assistant.config import _config_instance as ci

            cfg = get_config(path=temp_config_file)
            assert isinstance(cfg, Config)

    def test_get_config_with_force_reload(self, temp_config_file):
        """Test get_config() with force_reload=True."""
        cfg1 = get_config(path=temp_config_file, force_reload=True)
        cfg2 = get_config(path=temp_config_file, force_reload=True)
        assert isinstance(cfg1, Config)
        assert isinstance(cfg2, Config)


class TestGatedMerge:
    """Feature-gated deep merge of DEFAULT_CONFIG (config.py)."""

    def _write(self, path, content):
        with open(path, "w") as f:
            f.write(content)

    def test_build_gated_defaults_all_disabled(self):
        """Disabled features drop their agent and tools from the defaults."""
        from assistant.config import build_gated_defaults

        d = build_gated_defaults(
            {"web_search": {"enabled": False}, "memory": {"enabled": False}}
        )
        assert sorted(d["agent"]) == ["assistant", "completer", "orchestrator", "system"]
        assert d["agent"]["orchestrator"]["tools"] == [
            "xonsh",
            "cmd_search",
            "search_conversation",
        ]

    def test_build_gated_defaults_features_enabled(self):
        """Enabling features adds their agent and tools to the defaults."""
        from assistant.config import build_gated_defaults

        d = build_gated_defaults(
            {"web_search": {"enabled": True}, "memory": {"enabled": True}}
        )
        assert {"web", "memory"} <= set(d["agent"])
        tools = d["agent"]["orchestrator"]["tools"]
        for t in (
            "xonsh",
            "cmd_search",
            "web_search",
            "memory_search",
            "memory_add",
            "memory_delete",
        ):
            assert t in tools

    def test_merge_does_not_mutate_base(self):
        """deep_merge leaves both inputs untouched."""
        from assistant.config import deep_merge

        base = {"a": {"x": 1}, "t": ["xonsh"]}
        overlay = {"a": {"y": 2}, "t": ["web_search"]}
        out = deep_merge(base, overlay)
        assert out == {"a": {"x": 1, "y": 2}, "t": ["web_search"]}
        assert base == {"a": {"x": 1}, "t": ["xonsh"]}
        assert overlay == {"a": {"y": 2}, "t": ["web_search"]}

    def test_merge_user_scalar_and_list_override(self):
        """User scalars and lists replace, never concatenate, default values."""
        from assistant.config import deep_merge

        out = deep_merge(
            {"execution": {"max_turns": 50}, "agent": {"orch": {"tools": ["xonsh"]}}},
            {
                "execution": {"max_turns": 5},
                "agent": {"orch": {"tools": ["cmd_search"]}},
            },
        )
        assert out["execution"]["max_turns"] == 5
        assert out["agent"]["orch"]["tools"] == ["cmd_search"]

    def test_raw_stays_minimal_merged_is_never_persisted(self, temp_config_file):
        """save() only persists the user's file content, not merged defaults."""
        pytest.importorskip("tomli_w")
        self._write(
            temp_config_file,
            "[agent]\n"
            "  [agent.orchestrator]\n"
            '    name = "Orchestrator"\n'
            '    model = "my-model"\n'
            '    tools = ["xonsh"]\n'
            '[model."my-model"]\n'
            'id = "my-model"\n'
            'provider = "ollama"\n',
        )
        cfg = Config(path=temp_config_file)
        # merged carries default agents the file does not mention
        assert "system" in cfg.merged["agent"]
        assert "system" not in cfg.raw.get("agent", {})
        cfg.save()
        with open(temp_config_file, "rb") as f:
            saved = tomllib.load(f)
        assert "system" not in saved.get("agent", {})
        assert "orchestrator" in saved["agent"]

    def test_merged_gates_memory_agent_off(self, temp_config_file):
        """Memory is off by default: no memory agent, no memory tools."""
        cfg = Config(path=temp_config_file)
        assert "memory" not in cfg.merged["agent"]
        tools = cfg.get_agent_config("orchestrator").get("tools")
        assert "memory_search" not in tools

    def test_merged_exposes_default_agents_absent_from_file(self, empty_config_file):
        """Default agents are visible through the merged view even when absent."""
        cfg = Config(path=empty_config_file)
        assert "orchestrator" in cfg.merged["agent"]
        assert cfg.get_agent_config("system")  # default agent resolves
        assert cfg.get_agent_config("nonexistent") == {}  # unknown stays empty

    def test_user_orchestrator_tools_override_defaults(self, temp_config_file):
        """An explicit tools list replaces the gated default list (no append)."""
        self._write(
            temp_config_file,
            "[agent]\n" "  [agent.orchestrator]\n" '    tools = ["xonsh"]\n',
        )
        cfg = Config(path=temp_config_file)
        assert cfg.get_agent_config("orchestrator").get("tools") == ["xonsh"]


class TestProviderResolution:
    """get_provider() must resolve the provider ids written by setup_wizard."""

    def test_llama_cpp_dot_py_resolves_to_llama_cpp_provider(self):
        from assistant.natural_language.providers import get_provider
        from assistant.natural_language.providers.llama_cpp import LlamaCppProvider

        assert isinstance(get_provider("llama.cpp"), LlamaCppProvider)

    def test_llama_cpp_alias_still_resolves(self):
        from assistant.natural_language.providers import get_provider
        from assistant.natural_language.providers.llama_cpp import LlamaCppProvider

        assert isinstance(get_provider("llama_cpp"), LlamaCppProvider)

    def test_unknown_provider_falls_back_to_ollama(self):
        from assistant.natural_language.providers import get_provider
        from assistant.natural_language.providers.ollama import OllamaProvider

        assert isinstance(get_provider("bogus_provider"), OllamaProvider)


class TestAgentCategories:
    """Tests for agent category / property_tag config accessors."""

    def test_get_agent_category_returns_default_shell(self, temp_config_file):
        """orchestrator has no category set, so it maps to the ``shell`` default."""
        cfg = Config(path=temp_config_file)
        assert cfg.get_agent_category("orchestrator") == "shell"
        assert cfg.get_agent_category("nonexistent") == "shell"

    def test_get_agent_category_reads_configured_category(self, temp_config_file):
        """A category set in the user config is honored over the default."""
        with open(temp_config_file, "w") as f:
            f.write('[agent]\n')
            f.write('  orchestrator = { category = "completer" }\n')
        cfg = Config(path=temp_config_file)
        assert cfg.get_agent_category("orchestrator") == "completer"

    def test_get_agent_categories_sorted(self, temp_config_file):
        """Distinct categories across agents, sorted and deduped."""
        cfg = Config(path=temp_config_file)
        cats = cfg.get_agent_categories()
        assert cats == sorted(cats)
        assert len(cats) == len(set(cats))

    def test_get_model_property_tags(self, temp_config_file):
        """property_tags read from merged config, defaulting to empty list."""
        cfg = Config(path=temp_config_file)
        tags = cfg.get_model_property_tags("qwen")
        assert tags == []

    def test_model_tags_available_for_agent_bound_model_always_allowed(self, temp_config_file):
        """An agent may always use its currently bound model."""
        cfg = Config(path=temp_config_file)
        tags = cfg.model_tags_available_for_agent("orchestrator", "qwen")
        assert "qwen" in tags

    def test_model_tags_available_for_agent_filters_by_category(self, temp_config_file):
        """A model whose property_tags include the agent's category is allowed."""
        cfg = Config(path=temp_config_file)
        tags = cfg.model_tags_available_for_agent("orchestrator", "qwen")
        assert tags == ["qwen"]


class TestDisplayReasoning:
    """Tests for the display_reasoning accessor."""

    def test_defaults_to_true(self, temp_config_file, monkeypatch):
        """No env / no config entry -> reasoning trace renders (default True)."""
        monkeypatch.delenv("ASSISTANT_DISPLAY_REASONING", raising=False)
        cfg = Config(path=temp_config_file)
        assert cfg.display_reasoning is True

    def test_env_false_disables(self, temp_config_file, monkeypatch):
        """ASSISTANT_DISPLAY_REASONING=false is the only falsy value."""
        monkeypatch.setenv("ASSISTANT_DISPLAY_REASONING", "false")
        cfg = Config(path=temp_config_file)
        assert cfg.display_reasoning is False

    def test_env_true_enables(self, temp_config_file, monkeypatch):
        """ASSISTANT_DISPLAY_REASONING=true enables the reasoning trace."""
        monkeypatch.setenv("ASSISTANT_DISPLAY_REASONING", "true")
        cfg = Config(path=temp_config_file)
        assert cfg.display_reasoning is True

    def test_env_full_enables(self, temp_config_file, monkeypatch):
        """'full' is truthy."""
        monkeypatch.setenv("ASSISTANT_DISPLAY_REASONING", "full")
        cfg = Config(path=temp_config_file)
        assert cfg.display_reasoning is True

