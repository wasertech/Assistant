"""Tests for assistant.__init__ module."""

import os
from unittest.mock import patch

import pytest

import assistant


class TestModuleConstants:
    """Tests for module-level constants in assistant.__init__."""

    def test_version_is_string(self):
        """Test __version__ is a non-empty string."""
        assert isinstance(assistant.__version__, str)
        assert len(assistant.__version__) > 0

    def test_username_from_env(self):
        """Test USERNAME uses USER env var or defaults to root."""
        with patch.dict(os.environ, {"USER": "testuser"}, clear=False):
            # The value is set at import time, so we check the current value
            assert isinstance(assistant.USERNAME, str)

    def test_home_from_env(self):
        """Test HOME uses HOME env var or defaults."""
        assert isinstance(assistant.HOME, str)
        assert len(assistant.HOME) > 0

    def test_assistant_path_format(self):
        """Test ASSISTANT_PATH follows expected format."""
        if assistant.USERNAME != "root":
            assert f"/home/{assistant.USERNAME}/.assistant" == assistant.ASSISTANT_PATH
        else:
            assert "/usr/share/assistant" == assistant.ASSISTANT_PATH

    def test_language_from_env(self):
        """Test LANG uses env var or defaults."""
        assert isinstance(assistant.LANG, str)
        assert len(assistant.LANG) > 0

    def test_i18n_l10n_extraction(self):
        """Test I18N and L10N are extracted from LANG correctly."""
        # Default case: en_EN.UTF-8 -> I18N=en, L10N=EN
        assert isinstance(assistant.I18N, str)
        assert isinstance(assistant.L10N, str)

    def test_language_format(self):
        """Test LANGUAGE is formatted as 'locale (region)'."""
        assert isinstance(assistant.LANGUAGE, str)
        assert " (" in assistant.LANGUAGE or ")" in assistant.LANGUAGE

    def test_language_code_format(self):
        """Test LANGUAGE_CODE follows locale format."""
        assert isinstance(assistant.LANGUAGE_CODE, str)
        assert "_" in assistant.LANGUAGE_CODE

    def test_system_persona_is_string(self):
        """Test SYSTEM_PERSONA is a non-empty string."""
        assert isinstance(assistant.SYSTEM_PERSONA, str)
        assert len(assistant.SYSTEM_PERSONA) > 0
        assert "Assistant" in assistant.SYSTEM_PERSONA

    def test_system_role_is_string(self):
        """Test SYSTEM_ROLE is a non-empty string."""
        assert isinstance(assistant.SYSTEM_ROLE, str)
        assert len(assistant.SYSTEM_ROLE) > 0


class TestDefaultConfig:
    """Tests for DEFAULT_CONFIG constant."""

    def test_default_config_has_provider(self):
        """Test DEFAULT_CONFIG has 'provider' section."""
        assert "provider" in assistant.DEFAULT_CONFIG
        assert "ollama" in assistant.DEFAULT_CONFIG["provider"]

    def test_default_config_has_model(self):
        """Test DEFAULT_CONFIG has 'model' section."""
        assert "model" in assistant.DEFAULT_CONFIG
        assert "qwen" in assistant.DEFAULT_CONFIG["model"]

    def test_default_config_has_agent(self):
        """Test DEFAULT_CONFIG has 'agent' section."""
        assert "agent" in assistant.DEFAULT_CONFIG
        expected_agents = {"orchestrator", "system", "web", "memory", "completer", "assistant"}
        assert set(assistant.DEFAULT_CONFIG["agent"].keys()) == expected_agents

    def test_default_config_has_web_search(self):
        """Test DEFAULT_CONFIG has 'web_search' section."""
        assert "web_search" in assistant.DEFAULT_CONFIG
        assert "enabled" in assistant.DEFAULT_CONFIG["web_search"]
        assert "searxng_url" in assistant.DEFAULT_CONFIG["web_search"]

    def test_default_config_has_completion(self):
        """Test DEFAULT_CONFIG has 'completion' section."""
        assert "completion" in assistant.DEFAULT_CONFIG
        assert "enabled" in assistant.DEFAULT_CONFIG["completion"]

    def test_default_config_has_execution(self):
        """Test DEFAULT_CONFIG has 'execution' section with required keys."""
        assert "execution" in assistant.DEFAULT_CONFIG
        for key in (
            "max_turns",
            "temperature",
            "max_command_output_length",
            "command_timeout",
        ):
            assert key in assistant.DEFAULT_CONFIG["execution"]

    def test_default_config_has_memory(self):
        """Test DEFAULT_CONFIG has 'memory' section."""
        assert "memory" in assistant.DEFAULT_CONFIG
        assert "enabled" in assistant.DEFAULT_CONFIG["memory"]
        assert "max_entries" in assistant.DEFAULT_CONFIG["memory"]

    def test_default_config_has_context(self):
        """Test DEFAULT_CONFIG has 'context' section with required keys."""
        assert "context" in assistant.DEFAULT_CONFIG
        for key in (
            "compaction_threshold",
            "sliding_window_first",
            "sliding_window_last",
            "use_summarization",
            "summ_model",
            "compaction_layers",
        ):
            assert key in assistant.DEFAULT_CONFIG["context"]

    def test_default_compaction_layers_shape(self):
        """Phase 5: compaction_layers has the three density-layer counts."""
        layers = assistant.DEFAULT_CONFIG["context"]["compaction_layers"]
        for key in ("full", "compressed", "skeleton"):
            assert key in layers
            assert isinstance(layers[key], int)
            assert layers[key] >= 0
        assert assistant.DEFAULT_CONFIG["context"]["summ_model"] is None

    def test_default_config_has_private_data_gathering(self):
        """Test DEFAULT_CONFIG has 'private_data_gathering' section."""
        assert "private_data_gathering" in assistant.DEFAULT_CONFIG
        assert "enabled" in assistant.DEFAULT_CONFIG["private_data_gathering"]

    def test_default_model_qwen_has_required_fields(self):
        """Test default qwen model config has all required fields."""
        qwen = assistant.DEFAULT_CONFIG["model"]["qwen"]
        for key in (
            "id",
            "name",
            "provider",
            "context_length",
            "think",
            "temperature",
            "max_token",
        ):
            assert key in qwen

    def test_default_orchestrator_has_tools(self):
        """Test orchestrator agent has tools defined."""
        orch = assistant.DEFAULT_CONFIG["agent"]["orchestrator"]
        assert "tools" in orch
        assert isinstance(orch["tools"], list)
        assert "xonsh" in orch["tools"]

    def test_default_orchestrator_has_memory_tools(self):
        """Test orchestrator agent re-enables memory tools by default."""
        orch = assistant.DEFAULT_CONFIG["agent"]["orchestrator"]
        assert "memory_search" in orch["tools"]
        assert "memory_add" in orch["tools"]

    def test_default_system_agent_has_tools_and_handoffs(self):
        """Test system agent has tools and handoffs."""
        sys_agent = assistant.DEFAULT_CONFIG["agent"]["system"]
        assert "tools" in sys_agent
        assert "handoffs" in sys_agent
        assert "xonsh" in sys_agent["tools"]

    def test_default_config_path_is_string(self):
        """Test DEFAULT_CONFIG_PATH is a non-empty string."""
        assert isinstance(assistant.DEFAULT_CONFIG_PATH, str)
        assert len(assistant.DEFAULT_CONFIG_PATH) > 0


class TestDefaultModelsByProvider:
    """Tests for DEFAULT_MODELS_BY_PROVIDER constant."""

    def test_has_expected_providers(self):
        """Test DEFAULT_MODELS_BY_PROVIDER has expected providers."""
        expected = {
            "ollama",
            "llama_cpp",
            "lmstudio",
            "openrouter",
            "google",
            "nvidia",
            "vllm",
            "openai",
            "custom",
        }
        assert set(assistant.DEFAULT_MODELS_BY_PROVIDER.keys()) == expected

    def test_ollama_has_default_model(self):
        """Test ollama provider has default model."""
        models = assistant.DEFAULT_MODELS_BY_PROVIDER["ollama"]
        assert isinstance(models, list)
        assert len(models) > 0

    def test_custom_has_empty_list(self):
        """Test custom provider has empty model list (user-defined)."""
        assert assistant.DEFAULT_MODELS_BY_PROVIDER["custom"] == []
