import copy
import os

# For reading TOML in Python 3.11+
import tomllib
from pathlib import Path
from typing import Any, Optional

from assistant import DEFAULT_CONFIG, DEFAULT_CONFIG_PATH

# For writing TOML, we'll install and use tomli_w
# (imported in save() method when needed)


def _feature_enabled(user_raw: dict, section: str) -> bool:
    """Resolve an ``enabled`` feature flag: user value wins, else the default."""
    return bool(
        user_raw.get(section, {}).get("enabled", DEFAULT_CONFIG[section]["enabled"])
    )


def build_gated_defaults(user_raw: Optional[dict] = None) -> dict:
    """Deep copy of ``DEFAULT_CONFIG`` with agents/tools scoped to enabled features.

    Agents and tools that depend on a disabled feature (``memory``, ``web_search``)
    are dropped so the runtime only carries what the user actually enabled. The
    ``orchestrator`` and ``assistant`` agents keep their base tools (``xonsh``,
    ``cmd_search``, ``search_conversation``) plus the tools of every enabled feature.
    """
    user_raw = user_raw or {}
    web_on = _feature_enabled(user_raw, "web_search")
    mem_on = _feature_enabled(user_raw, "memory")

    defaults = copy.deepcopy(DEFAULT_CONFIG)
    agents = defaults["agent"]

    orch_tools = ["xonsh", "cmd_search", "search_conversation"]
    if web_on:
        orch_tools.append("web_search")
    else:
        agents.pop("web", None)
    if mem_on:
        orch_tools += ["memory_search", "memory_add", "memory_delete"]
    else:
        agents.pop("memory", None)
    agents["orchestrator"]["tools"] = orch_tools
    agents["assistant"]["tools"] = orch_tools
    return defaults


def deep_merge(base: dict, overlay: dict) -> dict:
    """Recursively merge ``overlay`` onto a copy of ``base``.

    Dicts merge key-by-key; every other value (lists, scalars) is replaced by
    the overlay's value, so an explicit user ``tools = [...]`` list replaces the
    default list rather than appending to it.
    """
    out = copy.deepcopy(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


class Config:
    def __init__(self, path: str = DEFAULT_CONFIG_PATH):
        self.path = Path(path)
        self.raw = {}
        self.merged = {}
        self.load()

    def exists(self) -> bool:
        return self.path.exists()

    def load(self):
        """Load the user's TOML into ``self.raw`` and build the effective view.

        ``raw`` stays the user's file content (what ``save()`` persists), and
        ``merged`` is the feature-gated deep merge of ``DEFAULT_CONFIG`` with
        ``raw`` so consumers always see defaults for anything the file omits.
        """
        if self.path.exists():
            try:
                with open(self.path, "rb") as f:
                    self.raw = tomllib.load(f)
            except Exception as e:
                print(f"Error loading config from {self.path}: {e}")
                self.raw = {}
        else:
            self.raw = {}
        self.merged = deep_merge(build_gated_defaults(self.raw), self.raw)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            import tomli_w

            with open(self.path, "wb") as f:
                tomli_w.dump(self.raw, f)
        except ImportError:
            print(
                "Error: tomli_w is required to save TOML files. Please install it with 'pip install tomli-w'."
            )

    def get_credential(self, provider_id: str) -> str:
        """Resolve credentials with priority: env var > keyring > plain text."""
        provider_cfg = self.raw.get("provider", {}).get(provider_id, {})
        cred = provider_cfg.get("credential", "")

        env_key = f"ASSISTANT_{provider_id.upper()}_API_KEY"
        env_val = os.environ.get(env_key)
        if env_val:
            return env_val

        if cred.startswith("keyring:"):
            key_name = cred.replace("keyring:", "")
            try:
                import keyring

                stored = keyring.get_password("assistant", key_name)
                if stored:
                    return stored
            except Exception:
                pass

        if provider_id == "openai":
            standard_key = os.environ.get("OPENAI_API_KEY")
            if standard_key:
                return standard_key
        elif provider_id == "openrouter":
            standard_key = os.environ.get("OPENROUTER_API_KEY")
            if standard_key:
                return standard_key
        elif provider_id == "nim":
            standard_key = os.environ.get("NIM_API_KEY") or os.environ.get(
                "NVIDIA_API_KEY"
            )
            if standard_key:
                return standard_key
        elif provider_id == "google":
            standard_key = os.environ.get("GEMINI_API_KEY") or os.environ.get(
                "GOOGLE_API_KEY"
            )
            if standard_key:
                return standard_key
        elif provider_id == "vllm":
            standard_key = os.environ.get("VLLM_API_KEY")
            if standard_key:
                return standard_key
        elif provider_id == "llama_cpp":
            standard_key = os.environ.get("LLAMA_CPP_API_KEY")
            if standard_key:
                return standard_key

        return cred

    def _check_env_cred(self, provider_id: str) -> bool:
        """Return True if credential for this provider is resolvable from environment variables."""
        env_key = f"ASSISTANT_{provider_id.upper()}_API_KEY"
        if os.environ.get(env_key):
            return True

        standard_vars = {
            "openai": ["OPENAI_API_KEY"],
            "openrouter": ["OPENROUTER_API_KEY"],
            "nim": ["NIM_API_KEY", "NVIDIA_API_KEY"],
            "google": ["GEMINI_API_KEY", "GOOGLE_API_KEY"],
            "vllm": ["VLLM_API_KEY"],
            "llama_cpp": ["LLAMA_CPP_API_KEY"],
        }
        for key in standard_vars.get(provider_id, []):
            if os.environ.get(key):
                return True

        return False

    # Helpers
    def get_agent_config(self, agent_id: str) -> dict:
        return self.merged.get("agent", {}).get(agent_id, {})

    def set_value(self, path_list: list[str], value: Any):
        """Update a value in the config using a list of keys."""
        if not path_list:
            return

        target = self.raw
        for key in path_list[:-1]:
            if key not in target or not isinstance(target[key], dict):
                target[key] = {}
            target = target[key]

        last_key = path_list[-1]
        if isinstance(value, str):
            if value.lower() == "true":
                value = True
            elif value.lower() == "false":
                value = False
            elif value.isdigit():
                value = int(value)
            elif value.replace(".", "", 1).isdigit():
                try:
                    value = float(value)
                except ValueError:
                    pass

        target[last_key] = value
        self.save()
        get_config(force_reload=True)

    def get_model_config(self, model_id: str) -> dict:
        model_cfg = self.merged.get("model", {}).get(model_id, {})
        if "think" in model_cfg:
            model_cfg = model_cfg.copy()
            model_cfg["think"] = model_cfg.get("think", False)
        if "max_token" not in model_cfg:
            model_cfg = model_cfg.copy() if model_cfg else {}
            model_cfg["max_token"] = DEFAULT_CONFIG["model"]["qwen"]["max_token"]
        return model_cfg

    def get_agent_category(self, agent_id: str) -> str:
        return self.merged.get("agent", {}).get(agent_id, {}).get("category", "shell")

    def get_agent_categories(self) -> list[str]:
        """Distinct agent categories (sorted, stable)."""
        cats = {
            a.get("category", "shell") for a in self.merged.get("agent", {}).values()
        }
        return sorted(cats)

    def get_model_property_tags(self, model_id: str) -> list[str]:
        return list(self.merged.get("model", {}).get(model_id, {}).get("property_tags", []))

    def model_tags_available_for_agent(self, agent_id: str, model_id: str) -> list[str]:
        """Models the agent may use: its own bound model, plus any model whose
        ``property_tags`` include the agent's category.

        An agent with category ``C`` may use model ``M`` when ``C`` is among
        ``M``'s ``property_tags``. The agent's currently bound model is always
        allowed so a freshly created agent keeps its default model.
        """
        category = self.get_agent_category(agent_id)
        agent_cfg = self.merged.get("agent", {}).get(agent_id, {})
        bound = agent_cfg.get("model")
        tags = {model_id} if bound else set()
        for t in self.get_model_property_tags(model_id):
            if category in t:
                tags.add(t)
        return sorted(tags)

    @property
    def display_reasoning(self) -> bool:
        """Whether the reasoning trace is rendered.

        Honors ``ASSISTANT_DISPLAY_REASONING``; ``true``/``full`` are truthy,
        ``false``/``compact`` are falsy. Falls back to ``display.reasoning``.
        """
        raw = os.environ.get("ASSISTANT_DISPLAY_REASONING", "").strip().lower()
        if raw in ("true", "full"):
            return True
        if raw in ("false", "compact"):
            return False
        return bool(self.merged.get("display", {}).get("reasoning", True))

    def get_provider_config(self, provider_id: str) -> dict:
        cfg = self.merged.get("provider", {}).get(provider_id, {})
        if "credential" in cfg:
            cfg = cfg.copy()
            cfg["credential"] = self.get_credential(provider_id)
        return cfg

    @property
    def max_turns(self) -> int:
        return self.raw.get("execution", {}).get(
            "max_turns", DEFAULT_CONFIG["execution"]["max_turns"]
        )

    @property
    def temperature(self) -> float:
        return self.raw.get("execution", {}).get(
            "temperature", DEFAULT_CONFIG["execution"]["temperature"]
        )

    @property
    def command_timeout(self) -> int:
        return self.raw.get("execution", {}).get(
            "command_timeout", DEFAULT_CONFIG["execution"]["command_timeout"]
        )

    @property
    def tool_timeouts(self) -> dict:
        """Per-tool timeout (seconds) overrides; falls back to command_timeout."""
        return self.raw.get("execution", {}).get(
            "tool_timeouts", DEFAULT_CONFIG["execution"]["tool_timeouts"]
        )

    def get_tool_timeout(self, tool_name: str) -> int:
        """Resolve the timeout (seconds) for a tool, falling back to command_timeout.

        An explicit per-tool value wins; a missing or invalid entry falls back
        to the global ``command_timeout``.
        """
        timeouts = self.tool_timeouts
        if tool_name in timeouts:
            try:
                return int(timeouts[tool_name])
            except (TypeError, ValueError):
                pass
        return self.command_timeout

    @property
    def memory_enabled(self) -> bool:
        return self.raw.get("memory", {}).get(
            "enabled", DEFAULT_CONFIG["memory"]["enabled"]
        )

    @property
    def memory_max_entries(self) -> int:
        """Hard per-scope cap on the number of memory rows kept by the facade.

        ``0`` means "no cap" (the store reads with no limit). The default is
        resolved purely by ``get(key, default)`` so an explicit ``0`` is never
        silently replaced by the default.
        """
        return int(
            self.raw.get("memory", {}).get(
                "max_entries", DEFAULT_CONFIG["memory"]["max_entries"]
            )
        )

    @property
    def memory_embed_model(self) -> Optional[str]:
        """Optional per-role embedding model (Phase 7 placeholder).

        Not wired to any embedding generation today; the memory table has an
        ``embedding`` BLOB column that is populated only when a caller passes
        ``embedding=`` to ``memory_add``.
        """
        return self.raw.get("memory", {}).get(
            "embed_model", DEFAULT_CONFIG["memory"]["embed_model"]
        )

    @property
    def private_data_gathering_enabled(self) -> bool:
        return self.raw.get("private_data_gathering", {}).get(
            "enabled", DEFAULT_CONFIG["private_data_gathering"]["enabled"]
        )

    @property
    def max_command_output_length(self) -> int:
        return self.raw.get("execution", {}).get(
            "max_command_output_length",
            DEFAULT_CONFIG["execution"]["max_command_output_length"],
        )

    @property
    def max_tool_output_lines(self) -> int:
        """Display-only line cap for tool output panels (0 = no line cap)."""
        return self.raw.get("execution", {}).get(
            "max_tool_output_lines",
            DEFAULT_CONFIG["execution"]["max_tool_output_lines"],
        )

    @property
    def compaction_threshold(self) -> float:
        return self.raw.get("context", {}).get(
            "compaction_threshold", DEFAULT_CONFIG["context"]["compaction_threshold"]
        )

    @property
    def sliding_window_first(self) -> int:
        return int(
            self.raw.get("context", {}).get(
                "sliding_window_first",
                DEFAULT_CONFIG["context"]["sliding_window_first"],
            )
            or 0
        )

    @property
    def sliding_window_last(self) -> int:
        return int(
            self.raw.get("context", {}).get(
                "sliding_window_last", DEFAULT_CONFIG["context"]["sliding_window_last"]
            )
            or 0
        )

    @property
    def use_summarization(self) -> bool:
        return self.raw.get("context", {}).get(
            "use_summarization", DEFAULT_CONFIG["context"]["use_summarization"]
        )

    @property
    def max_tool_output_in_context(self) -> int:
        return self.raw.get("context", {}).get(
            "max_tool_output_in_context",
            DEFAULT_CONFIG["context"]["max_tool_output_in_context"],
        )

    @property
    def summ_model(self) -> Optional[str]:
        """Dedicated model id for conversation summarization (couche 3).

        ``None`` means "fallback to the active orchestrator agent". The
        dedicated model is a hard requirement only when one is actually
        configured (Phase 5 decision: the fallback guarantees the density
        layers work out-of-the-box before the Phase 7 wizard).
        """
        return self.raw.get("context", {}).get(
            "summ_model", DEFAULT_CONFIG["context"]["summ_model"]
        )

    @property
    def compaction_layers(self) -> dict:
        """Density layer counts for context compaction.

        Returns the merged dict {full, compressed, skeleton} with validated
        non-negative ints; defaults come from DEFAULT_CONFIG. ``full`` rounds
        stay at full precision (layer 0), ``compressed`` get thinking + tool
        compression (layer 1), ``skeleton`` collapse to intent+conclusion
        (layer 2), and everything older is the rolling-summary layer 3.
        """
        default = DEFAULT_CONFIG["context"]["compaction_layers"]
        raw_layers = self.raw.get("context", {}).get("compaction_layers", {})
        layers = {}
        for key, fallback in (("full", 3), ("compressed", 4), ("skeleton", 5)):
            try:
                value = int(raw_layers.get(key, default.get(key, fallback)))
            except (TypeError, ValueError):
                value = fallback
            layers[key] = max(0, value)
        return {
            "full": layers.get("full", 3),
            "compressed": layers.get("compressed", 4),
            "skeleton": layers.get("skeleton", 5),
        }

    @property
    def compaction_layer_full(self) -> int:
        return self.compaction_layers["full"]

    @property
    def compaction_layer_compressed(self) -> int:
        return self.compaction_layers["compressed"]

    @property
    def compaction_layer_skeleton(self) -> int:
        return self.compaction_layers["skeleton"]

    @property
    def env_index_enabled(self) -> bool:
        return self.raw.get("context", {}).get(
            "env_index_enabled", DEFAULT_CONFIG["context"]["env_index_enabled"]
        )

    @property
    def env_summary_ttl(self) -> float:
        """TTL (seconds) for the static env summary cache."""
        return float(
            self.raw.get("context", {}).get(
                "env_summary_ttl", DEFAULT_CONFIG["context"]["env_summary_ttl"]
            )
        )

    @property
    def env_summary_static_budget(self) -> int:
        """Char budget for the static env summary block."""
        return int(
            self.raw.get("context", {}).get(
                "env_summary_static_budget",
                DEFAULT_CONFIG["context"]["env_summary_static_budget"],
            )
        )

    @property
    def suggestions_enabled(self) -> bool:
        """Toggle for the Phase 6 "Suggested completions" block."""
        return self.raw.get("context", {}).get(
            "suggestions_enabled", DEFAULT_CONFIG["context"]["suggestions_enabled"]
        )

    @property
    def suggestions_budget(self) -> int:
        """Char budget for the "Suggested completions" block (Phase 6)."""
        return int(
            self.raw.get("context", {}).get(
                "suggestions_budget",
                DEFAULT_CONFIG["context"]["suggestions_budget"],
            )
        )

    @property
    def thinking_loop_enabled(self) -> bool:
        """Toggle for thinking-loop detection (nudge model after N thinking turns)."""
        return self.raw.get("context", {}).get(
            "thinking_loop_enabled", DEFAULT_CONFIG["context"]["thinking_loop_enabled"]
        )

    @property
    def thinking_loop_max_turns(self) -> int:
        """Max consecutive thinking turns before a nudge (0 disables)."""
        return int(
            self.raw.get("context", {}).get(
                "thinking_loop_max_turns",
                DEFAULT_CONFIG["context"]["thinking_loop_max_turns"],
            )
        )

    @property
    def traces_enabled(self) -> bool:
        """Trace recording switch (Phase 1: on by default, explicit opt-out)."""
        return self.raw.get("traces", {}).get(
            "enabled", DEFAULT_CONFIG["traces"]["enabled"]
        )

    @property
    def traces_model(self) -> Optional[str]:
        """Per-role model id for trace (re)generation (Phase 7).

        ``None`` means "not configured": regeneration falls back to the
        step's original model.
        """
        return self.raw.get("traces", {}).get(
            "model", DEFAULT_CONFIG["traces"]["model"]
        )

    @property
    def searxng_url(self) -> str:
        return self.raw.get("web_search", {}).get(
            "searxng_url", DEFAULT_CONFIG["web_search"]["searxng_url"]
        )

    @property
    def completion_enabled(self) -> bool:
        return self.raw.get("completion", {}).get(
            "enabled", DEFAULT_CONFIG["completion"]["enabled"]
        )

    @property
    def completion_wait_timeout(self) -> float:
        return self.raw.get("completion", {}).get(
            "wait_timeout", DEFAULT_CONFIG["completion"]["wait_timeout"]
        )

    @property
    def completion_request_timeout(self) -> tuple:
        return self.raw.get("completion", {}).get(
            "request_timeout", DEFAULT_CONFIG["completion"]["request_timeout"]
        )


_config_instance = None
_config_path: Optional[str] = None


def get_config(force_reload=False, path: Optional[str] = None) -> Config:
    global _config_instance, _config_path
    if path:
        _config_path = path
    if _config_instance is None or force_reload or path:
        _config_instance = Config(path=_config_path) if _config_path else Config()
    return _config_instance
