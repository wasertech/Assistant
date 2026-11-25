"""Tests for the per-model ``reasoning_effort`` config key (issue #17).

Covers the full flow:
  config -> Agent.reasoning_effort -> Orchestrator.chat -> provider.build_chat_kwargs,
and each provider's wire mapping of the effort value.

Providers are instantiated directly (lazy clients, no network) and exercised via
``build_chat_kwargs``; the Agent is built from a stub config; the Orchestrator is
built with ``object.__new__`` and ``chat()`` is driven one turn to capture the
real ``build_chat_kwargs`` call.
"""

import threading
from types import SimpleNamespace

import pytest

from assistant.agent import Agent, Orchestrator
from assistant.natural_language.providers import get_provider


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _kwargs(provider, think, effort):
    """Call build_chat_kwargs with a fixed minimal payload."""
    return provider.build_chat_kwargs(
        model="m",
        messages=[],
        temperature=0.1,
        think=think,
        reasoning_effort=effort,
    )


def _extra_body(kwargs):
    return kwargs.get("extra_body") or {}


class _RecordingProvider:
    """Records the kwargs passed to build_chat_kwargs; returns them unchanged."""

    def __init__(self):
        self.calls = []

    def build_chat_kwargs(self, **kwargs):
        self.calls.append(kwargs)
        return dict(kwargs)


class _FakeAgent:
    def __init__(self, think=False, reasoning_effort=None):
        self.name = "orchestrator"
        self.instructions = "sys"
        self.model_name = "m"
        self.max_tokens = 4096
        self.tools = None
        self.think = think
        self.reasoning_effort = reasoning_effort
        self.provider = _RecordingProvider()


def _orch(is_intro=False, think=False, reasoning_effort=None):
    """Build a bare Orchestrator whose chat() runs exactly one turn and records
    the build_chat_kwargs call on the fake agent's provider."""
    orch = object.__new__(Orchestrator)
    orch._cfg = SimpleNamespace(memory_enabled=False, max_turns=1, temperature=0.1)
    orch._is_debug = lambda: False
    orch.on_event = None
    orch._emit = lambda event: None
    orch._abort_event = threading.Event()
    orch.agents = {"orchestrator": _FakeAgent(think=think, reasoning_effort=reasoning_effort)}
    orch._active_agent = None
    orch._last_user_time = None
    orch._is_intro = is_intro
    orch._ensure_config = lambda: None
    orch._get_env_summary = lambda user_input: ("", "")
    orch._manage_context = lambda *a, **k: None
    orch._record_step = lambda *a, **k: None
    orch._detect_thinking_loop = lambda *a, **k: None
    # _stream_response returns (visible, think_text, tool_calls, was_streamed, response_meta)
    orch._stream_response = lambda agent, kwargs, run_messages: ("visible", "", None, False, {})
    return orch


def _stub_cfg(model_cfg):
    """Stub config exposing the three accessors Agent.__init__ needs."""
    return SimpleNamespace(
        get_agent_config=lambda agent_id: {
            "name": agent_id,
            "instructions": "sys",
            "model": "default",
            "tools": [],
            "handoffs": [],
        },
        get_model_config=lambda model_id: dict(model_cfg),
        get_provider_config=lambda provider_id: {
            "endpoint": "http://localhost:11434/v1",
            "credential": "ollama",
        },
    )


# ---------------------------------------------------------------------------
# OpenRouter wire mapping
# ---------------------------------------------------------------------------

class TestOpenRouterReasoningEffort:
    @pytest.fixture
    def provider(self):
        return get_provider("openrouter")

    def test_no_effort_no_think_emits_no_reasoning(self, provider):
        kwargs = _kwargs(provider, think=False, effort=None)
        assert "reasoning_effort" not in _extra_body(kwargs)
        assert "reasoning" not in _extra_body(kwargs)

    def test_no_effort_think_uses_legacy_reasoning_block(self, provider):
        kwargs = _kwargs(provider, think=True, effort=None)
        eb = _extra_body(kwargs)
        assert eb.get("reasoning") == {"enabled": True, "effort": "high"}
        assert "reasoning_effort" not in eb

    def test_high_effort_alone(self, provider):
        kwargs = _kwargs(provider, think=False, effort="high")
        eb = _extra_body(kwargs)
        assert eb.get("reasoning_effort") == "high"
        assert "reasoning" not in eb

    def test_effort_wins_over_think(self, provider):
        """Explicit reasoning_effort takes precedence over the legacy think block."""
        kwargs = _kwargs(provider, think=True, effort="high")
        eb = _extra_body(kwargs)
        assert eb.get("reasoning_effort") == "high"
        assert "reasoning" not in eb

    def test_none_disables_reasoning_even_with_think(self, provider):
        for think in (False, True):
            kwargs = _kwargs(provider, think=think, effort="none")
            eb = _extra_body(kwargs)
            assert "reasoning_effort" not in eb
            assert "reasoning" not in eb

    def test_medium_effort(self, provider):
        kwargs = _kwargs(provider, think=False, effort="medium")
        assert _extra_body(kwargs).get("reasoning_effort") == "medium"


# ---------------------------------------------------------------------------
# vLLM wire mapping
# ---------------------------------------------------------------------------

class TestVLLMReasoningEffort:
    @pytest.fixture
    def provider(self):
        return get_provider("vllm")

    def test_no_effort_no_think_emits_no_budget(self, provider):
        kwargs = _kwargs(provider, think=False, effort=None)
        assert "thinking_token_budget" not in _extra_body(kwargs)

    @pytest.mark.parametrize(
        ("effort", "budget"),
        [
            ("low", 1024),
            ("medium", 2048),
            ("high", 4096),
            ("xhigh", 8192),
            ("max", 16384),
        ],
    )
    def test_effort_maps_to_budget(self, provider, effort, budget):
        kwargs = _kwargs(provider, think=False, effort=effort)
        assert _extra_body(kwargs).get("thinking_token_budget") == budget

    def test_unrecognized_effort_falls_back_to_default(self, provider):
        kwargs = _kwargs(provider, think=False, effort="ultra")
        assert _extra_body(kwargs).get("thinking_token_budget") == 4096

    def test_no_effort_think_uses_default_budget(self, provider):
        kwargs = _kwargs(provider, think=True, effort=None)
        assert _extra_body(kwargs).get("thinking_token_budget") == 4096

    def test_none_disables_budget_even_with_think(self, provider):
        for think in (False, True):
            kwargs = _kwargs(provider, think=think, effort="none")
            assert "thinking_token_budget" not in _extra_body(kwargs)


# ---------------------------------------------------------------------------
# No-op providers: reasoning_effort must not add effort-specific keys
# ---------------------------------------------------------------------------

class TestNoOpProviders:
    """Ollama / LlamaCpp / NIM / Google accept the param but map it to nothing."""

    @pytest.mark.parametrize(
        "provider_id",
        ["ollama", "llama.cpp", "nim", "google"],
    )
    def test_reasoning_effort_adds_no_keys(self, provider_id):
        provider = get_provider(provider_id)
        base = _kwargs(provider, think=False, effort=None)
        with_effort = _kwargs(provider, think=False, effort="high")
        # Identical output regardless of reasoning_effort (think off in both).
        assert with_effort == base
        eb = _extra_body(with_effort)
        assert "reasoning_effort" not in eb
        assert "thinking_token_budget" not in eb

    def test_ollama_think_behavior_unaffected_by_effort(self):
        provider = get_provider("ollama")
        kwargs = _kwargs(provider, think=True, effort="high")
        # Ollama's think path is unchanged: extra_body only carries {"think": True}.
        assert _extra_body(kwargs) == {"think": True}


# ---------------------------------------------------------------------------
# Agent reads reasoning_effort from model config
# ---------------------------------------------------------------------------

class TestAgentReadsReasoningEffort:
    def test_reads_high_from_model_config(self):
        cfg = _stub_cfg(
            {
                "id": "qwen3.5:latest",
                "provider": "ollama",
                "context_length": 256000,
                "max_token": 4096,
                "think": False,
                "reasoning_effort": "high",
            }
        )
        agent = Agent("orchestrator", cfg)
        assert agent.reasoning_effort == "high"

    def test_defaults_to_none_when_absent(self):
        cfg = _stub_cfg(
            {
                "id": "qwen3.5:latest",
                "provider": "ollama",
                "context_length": 256000,
                "max_token": 4096,
                "think": False,
            }
        )
        agent = Agent("orchestrator", cfg)
        assert agent.reasoning_effort is None


# ---------------------------------------------------------------------------
# Orchestrator.chat passes reasoning_effort through to build_chat_kwargs
# ---------------------------------------------------------------------------

class TestOrchestratorPassthrough:
    def test_passes_agent_reasoning_effort(self, monkeypatch):
        import assistant.agent as agent_mod

        monkeypatch.setattr(agent_mod, "count_message_tokens", lambda msg: 1)
        orch = _orch(is_intro=False, think=False, reasoning_effort="high")
        orch.chat("hello")
        provider = orch.agents["orchestrator"].provider
        assert len(provider.calls) == 1
        call = provider.calls[0]
        assert call["reasoning_effort"] == "high"
        assert call["think"] is False

    def test_intro_mode_forces_reasoning_effort_to_none(self, monkeypatch):
        import assistant.agent as agent_mod

        monkeypatch.setattr(agent_mod, "count_message_tokens", lambda msg: 1)
        orch = _orch(is_intro=True, think=True, reasoning_effort="high")
        orch.chat("hello")
        provider = orch.agents["orchestrator"].provider
        assert len(provider.calls) == 1
        call = provider.calls[0]
        # Intro mode: no tools, no reasoning — effort and think both suppressed.
        assert call["reasoning_effort"] is None
        assert call["think"] is False
