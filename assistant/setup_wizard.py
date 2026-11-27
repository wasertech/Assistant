import os
import sys
from pathlib import Path
from typing import Any, Optional

import questionary
from rich.console import Console

from assistant import DEFAULT_MODELS_BY_PROVIDER, SYSTEM_PERSONA, SYSTEM_ROLE
from assistant.config import (
    DEFAULT_CONFIG,
    Config,
    build_gated_defaults,
    get_config,
)
from assistant.tools import TOOL_REGISTRY

console = Console()


def fetch_provider_models(provider_type: str, endpoint: str, api_key: str) -> list[str]:
    """Fetch available models from a provider's API.

    Returns list of model IDs, or empty list if fetch fails.
    """
    import requests

    headers = {}
    if api_key and not api_key.startswith("keyring:"):
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        if provider_type == "ollama":
            base_url = endpoint.rsplit("/v1", 1)[0]
            resp = requests.get(f"{base_url}/api/tags", timeout=5)
            if resp.status_code == 200:
                data = resp.json()
                return [
                    m.get("name", "") for m in data.get("models", []) if m.get("name")
                ]

        elif provider_type == "openrouter":
            resp = requests.get(
                "https://openrouter.ai/api/v1/models", headers=headers, timeout=10
            )
            if resp.status_code == 200:
                data = resp.json()
                return [m.get("id", "") for m in data.get("data", []) if m.get("id")]

        elif provider_type == "google":
            base_url = endpoint.rsplit("/v1beta", 1)[0]
            resp = requests.get(
                f"{base_url}/v1beta/models", headers=headers, timeout=10
            )
            if resp.status_code == 200:
                data = resp.json()
                return [
                    m.get("name", "").split("/")[-1]
                    for m in data.get("models", [])
                    if m.get("name")
                ]

        else:
            base_url = endpoint.rsplit("/v1", 1)[0]
            resp = requests.get(f"{base_url}/models", headers=headers, timeout=10)
            if resp.status_code == 200:
                data = resp.json()
                return [m.get("id", "") for m in data.get("data", []) if m.get("id")]

    except Exception as e:
        console.print(f"[dim]Could not fetch models from {provider_type}: {e}[/dim]")

    return []


_config_path: Optional[str] = None


def _get_config_instance() -> Config:
    """Get config instance, optionally with custom path."""
    global _config_path
    return (
        get_config(force_reload=True, path=_config_path)
        if _config_path
        else get_config(force_reload=True)
    )


def load_existing_config(config_path: Optional[str] = None) -> bool:
    """Load existing config if it exists."""
    global _config_path
    if config_path:
        _config_path = config_path
    get_config(force_reload=True, path=_config_path)
    cfg = get_config(force_reload=False)
    if cfg.exists() and cfg.raw:
        return True
    return False


def _confirm_exit_without_saving() -> bool:
    """Ask the user to confirm exiting without saving.

    Returns True if the user confirms, False if they cancel.
    """
    return questionary.confirm(
        "Are you sure you want to exit without saving?", default=False
    ).ask()

def run_main_menu() -> bool:
    """Main interactive menu for configuration management."""
    cfg = get_config(force_reload=False)

    while True:
        choices = [
            "Provider Settings",
            "Model Management",
            "Agent Management",
            "Models by Usage",
            "Web Search Settings",
            "Memory Settings",
            "Completion Settings",
            "Execution Settings",
            "Context Settings",
            "Voice Settings",
            "Reload Config",
            "Exit Without Saving ([Ctrl] + [C])",
            "Save & Exit",
        ]

        choice = questionary.select(
            "What would you like to configure?",
            choices=choices,
        ).ask()

        if choice == "Provider Settings":
            manage_providers(cfg)
        elif choice == "Model Management":
            manage_models(cfg)
        elif choice == "Agent Management":
            manage_agents(cfg)
        elif choice == "Models by Usage":
            manage_role_models(cfg)
        elif choice == "Web Search Settings":
            manage_web_search(cfg)
        elif choice == "Memory Settings":
            manage_memory(cfg)
        elif choice == "Completion Settings":
            manage_completion(cfg)
        elif choice == "Execution Settings":
            manage_execution(cfg)
        elif choice == "Context Settings":
            manage_context(cfg)
        elif choice == "Voice Settings":
            manage_voice(cfg)
        elif choice == "Reload Config":
            get_config(force_reload=True)
            console.print("[dim]Configuration reloaded from disk[/dim]")
        elif choice == "Save & Exit":
            cfg.save()
            get_config(force_reload=True)
            console.print(f"[bold green]Configuration saved to {cfg.path}[/bold green]")
            return True
        elif choice == "Exit Without Saving ([Ctrl] + [C])":
            # Explicit menu item: confirm once, then exit (or re-ask if cancelled).
            if _confirm_exit_without_saving():
                return False
            continue
        elif choice is None:
            # Ctrl+C in a menu: treat as "exit without saving" (with confirmation)
            # instead of re-asking forever.
            if _confirm_exit_without_saving():
                return False
            continue

def manage_providers(cfg) -> None:
    """Manage LLM providers."""
    while True:
        providers = cfg.raw.get("provider", {})
        choices = ["Back", "Add New Provider"]

        for p_id in sorted(providers.keys()):
            p = providers[p_id]
            ep = p.get("endpoint", "N/A")

            # Show credential hint (plain text: questionary choices are not
            # rendered by Rich, so markup tags would leak into the prompt).
            cred = p.get("credential", "")
            if cred.startswith("keyring:"):
                cred_display = "(keyring)"
            elif cred == "" and cfg._check_env_cred(p_id):
                cred_display = "(env)"
            elif len(cred) > 10:
                cred_display = f"({cred[:10]}...)"
            else:
                cred_display = ""

            choices.append(f"Edit: {p_id} ({ep}) {cred_display}".rstrip())

        choice = questionary.select("Provider Settings", choices=choices).ask()

        if choice == "Add New Provider":
            add_provider(cfg)
        elif choice == "Back" or choice is None:
            break
        elif choice and choice.startswith("Edit: "):
            # Extract p_id from the choice string (the part after 'Edit: ')
            p_id = choice.replace("Edit: ", "").split(" ")[0]
            edit_provider(cfg, p_id)
def add_provider(cfg) -> None:
    """Add a new provider."""
    provider_choice = questionary.select(
        "Choose Provider Type:",
        choices=[
            "Back",
            "vllm",
            "llama.cpp",
            "ollama",
            "lmstudio",
            "openai",
            "google",
            "openrouter",
            "nvidia",
            "custom (OpenAI-compatible)",
        ],
    ).ask()

    if not provider_choice or provider_choice == "Back":
        return

    provider_type = provider_choice.split(" ")[0].strip()

    default_url = "http://localhost:11434/v1"
    default_key = "ollama"

    if provider_type == "llama.cpp":
        default_url = "http://localhost:9931/v1"
        default_key = os.environ.get("LLAMA_CPP_API_KEY", "")
    elif provider_type == "lmstudio":
        default_url = "http://localhost:1234/v1"
        default_key = os.environ.get("LMSTUDIO_API_KEY", "")
    elif provider_type == "vllm":
        default_url = "http://localhost:8000/v1"
        default_key = os.environ.get("VLLM_API_KEY", "EMPTY")
    elif provider_type == "openai":
        default_url = "https://api.openai.com/v1"
        default_key = os.environ.get("OPENAI_API_KEY", "")
    elif provider_type == "openrouter":
        default_url = "https://openrouter.ai/api/v1"
        default_key = os.environ.get("OPENROUTER_API_KEY", "")
    elif provider_type == "nvidia":
        default_url = "https://integrate.api.nvidia.com/v1"
        default_key = os.environ.get(
            "NIM_API_KEY", os.environ.get("NVIDIA_API_KEY", "")
        )
    elif provider_type == "google":
        default_url = "https://generativelanguage.googleapis.com/v1beta/openai/"
        default_key = os.environ.get(
            "GEMINI_API_KEY", os.environ.get("GOOGLE_API_KEY", "")
        )
    elif provider_type == "custom":
        default_url = "http://localhost:8000/v1"
        default_key = ""
        provider_type = questionary.text("Provider ID (unique identifier):").ask()
        if not provider_type:
            return

    endpoint = questionary.text("API Base URL:", default=default_url).ask()
    if not endpoint:
        return

    api_key = questionary.password("API Key:", default=default_key).ask()
    # Allow empty API key (use default or empty string)
    if api_key is None:
        return

    # Only ask about keyring if API key is not empty
    store_keyring = False
    if api_key and api_key not in ("ollama", "EMPTY"):
        store_keyring = questionary.confirm(
            "Store API key in system keyring?", default=True
        ).ask()

    if store_keyring and api_key:
        try:
            import keyring

            keyring.set_password("assistant", provider_type, api_key)
            api_key = f"keyring:{provider_type}"
            console.print("[dim]API key stored in keyring[/dim]")
        except Exception:
            pass

    if "provider" not in cfg.raw:
        cfg.raw["provider"] = {}

    cfg.raw["provider"][provider_type] = {
        "endpoint": endpoint,
        "credential": api_key,
    }
    console.print(f"[green]Provider '{provider_type}' added[/green]")


def edit_provider(cfg, provider_id: str) -> None:
    """Edit an existing provider."""
    providers = cfg.raw.get("provider", {})
    current = providers.get(provider_id, {})

    choices = [
        "Back",
        "Edit Endpoint",
        "Edit Credential",
        "Remove Provider",
    ]
    choice = questionary.select(f"Edit {provider_id}", choices=choices).ask()

    if choice == "Edit Endpoint":
        new_endpoint = questionary.text(
            "API Base URL:", default=current.get("endpoint", "")
        ).ask()
        if new_endpoint:
            cfg.raw["provider"][provider_id]["endpoint"] = new_endpoint

    elif choice == "Edit Credential":
        new_key = questionary.password(
            "API Key:", default=current.get("credential", "")
        ).ask()
        if new_key:
            cfg.raw["provider"][provider_id]["credential"] = new_key

    elif choice == "Remove Provider":
        confirm = questionary.confirm(
            f"Remove provider '{provider_id}'?", default=False
        ).ask()
        if confirm:
            del cfg.raw["provider"][provider_id]
            console.print(f"[dim]Provider '{provider_id}' removed[/dim]")


def manage_models(cfg) -> None:
    """Manage models."""
    while True:
        models = cfg.raw.get("model", {})
        choices = ["Back", "Add New Model"]

        for m_id, m in models.items():
            p = m.get("provider", "N/A")
            choices.append(f"Edit: {m_id} ({p})")

        choice = questionary.select("Model Management", choices=choices).ask()

        if choice == "Add New Model":
            add_model(cfg)
        elif choice == "Back" or choice is None:
            break
        elif choice and choice.startswith("Edit: "):
            m_id = choice.replace("Edit: ", "").split(" (")[0]
            edit_model(cfg, m_id)


def _ask_reasoning_effort(default_value=None):
    """Prompt for a model's reasoning effort; returns None or an effort string."""
    labels = ["Default (model default)", "low", "medium", "high", "max"]
    values = [None, "low", "medium", "high", "max"]
    try:
        idx = values.index(default_value)
    except ValueError:
        idx = 0
    selected_label = questionary.select(
        "Reasoning effort (Default = model default):",
        choices=labels,
        default=labels[idx],
    ).ask()
    if selected_label is None:
        return None
    return values[labels.index(selected_label)]


def add_model(cfg) -> None:
    """Add a new model with interactive provider selection and autocomplete."""
    while True:
        providers = list(cfg.raw.get("provider", {}).keys())
        if not providers:
            console.print("[red]No providers configured. Add a provider first.[/red]")
            add_provider(cfg)
            providers = list(cfg.raw.get("provider", {}).keys())
            if not providers:
                return

        choices = ["Back", "Add New Provider"] + providers
        provider = questionary.select("Select Provider:", choices=choices).ask()

        if not provider or provider == "Back":
            return

        if provider == "Add New Provider":
            add_provider(cfg)
            providers = list(cfg.raw.get("provider", {}).keys())
            if not providers:
                return
            continue

        provider_config = cfg.raw.get("provider", {}).get(provider, {})
        endpoint = provider_config.get("endpoint", "")
        api_key = cfg.get_credential(provider)

        console.print("[dim]Fetching available models...[/dim]")
        fetched_models = fetch_provider_models(provider, endpoint, api_key)

        fallback_defaults = DEFAULT_MODELS_BY_PROVIDER.get(provider, [])
        if fetched_models:
            all_choices = fetched_models
            console.print(
                f"[dim]Found {len(fetched_models)} models from {provider}[/dim]"
            )
        else:
            all_choices = fallback_defaults if fallback_defaults else []
            console.print(
                f"[dim]Using defaults (could not fetch from {provider})[/dim]"
            )
        if not all_choices:
            model_choice = questionary.text(
                "Enter Model ID (e.g., qwen3.5:latest):"
            ).ask()
        else:
            model_choice = questionary.autocomplete(
                "Select or Enter Model ID:",
                choices=["Type Manually"] + all_choices,
            ).ask()

        if model_choice == "Type Manually":
            model_id = questionary.text("Model ID (e.g., qwen3.5:latest):").ask()
        else:
            model_id = model_choice

        if not model_id:
            return

        break

    name = questionary.text("Display Name:", default=model_id).ask()
    if not name:
        return

    ctx = questionary.text("Context Length:", default="128000").ask()
    try:
        context_length = int(ctx)
    except (ValueError, TypeError):
        context_length = 128000

    temp = questionary.text("Temperature (0.0-2.0):", default="0.1").ask()
    try:
        temperature = float(temp)
        temperature = max(0.0, min(2.0, temperature))
    except (ValueError, TypeError):
        temperature = 0.1

    think = questionary.confirm("Enable Reasoning (think mode)?", default=False).ask()

    reasoning_effort = _ask_reasoning_effort(None)

    property_tags = questionary.checkbox(
        "Property Tags (filter when assigned to an agent):",
        default=[],
    ).ask()
    if property_tags is None:
        property_tags = []

    if "model" not in cfg.raw:
        cfg.raw["model"] = {}

    model_entry = {
        "id": model_id,
        "name": name,
        "provider": provider,
        "context_length": context_length,
        "think": think,
        "temperature": temperature,
        "property_tags": property_tags,
    }
    if reasoning_effort is not None:
        model_entry["reasoning_effort"] = reasoning_effort

    cfg.raw["model"][model_id] = model_entry
    console.print(f"[green]Model '{model_id}' added[/green]")


def edit_model(cfg, model_id: str) -> None:
    """Edit an existing model."""
    models = cfg.raw.get("model", {})
    current = models.get(model_id, {})

    choices = [
        "Back",
        "Remove Model",
        "Edit Name",
        "Edit Provider",
        "Edit Context Length",
        "Edit Temperature",
        "Edit Reasoning",
        "Edit Property Tags",
        "Edit Category",
    ]
    choice = questionary.select(f"Edit {model_id}", choices=choices).ask()

    if choice == "Edit Name":
        new_name = questionary.text(
            "Display Name:", default=current.get("name", "")
        ).ask()
        if new_name:
            cfg.raw["model"][model_id]["name"] = new_name

    elif choice == "Edit Provider":
        providers = list(cfg.raw.get("provider", {}).keys())
        current_provider = current.get("provider")
        if current_provider and current_provider in providers:
            marked_providers = [f"{current_provider} (current)"] + [
                p for p in providers if p != current_provider
            ]
        else:
            marked_providers = providers
        new_provider = questionary.select("Provider:", choices=marked_providers).ask()
        if new_provider:
            if new_provider.endswith(" (current)"):
                new_provider = new_provider.replace(" (current)", "")
            cfg.raw["model"][model_id]["provider"] = new_provider

    elif choice == "Edit Context Length":
        ctx = questionary.text(
            "Context Length:", default=str(current.get("context_length", 128000))
        ).ask()
        try:
            cfg.raw["model"][model_id]["context_length"] = int(ctx)
        except (ValueError, TypeError):
            pass

    elif choice == "Edit Temperature":
        temp = questionary.text(
            "Temperature (0.0-2.0):", default=str(current.get("temperature", 0.1))
        ).ask()
        try:
            temperature = float(temp)
            temperature = max(0.0, min(2.0, temperature))
            cfg.raw["model"][model_id]["temperature"] = temperature
        except (ValueError, TypeError):
            pass

    elif choice == "Edit Reasoning":
        think = questionary.confirm(
            "Enable Reasoning (think mode)?", default=current.get("think", False)
        ).ask()
        cfg.raw["model"][model_id]["think"] = think

        reasoning_effort = _ask_reasoning_effort(current.get("reasoning_effort"))
        if reasoning_effort is None:
            cfg.raw["model"][model_id].pop("reasoning_effort", None)
        else:
            cfg.raw["model"][model_id]["reasoning_effort"] = reasoning_effort

    elif choice == "Edit Property Tags":
        tags = questionary.checkbox(
            "Property Tags:",
            choices=list(current.get("property_tags", []) or []),
            default=list(current.get("property_tags", []) or []),
        ).ask()
        if tags is not None:
            cfg.raw["model"][model_id]["property_tags"] = tags

    elif choice == "Edit Category":
        categories = ["shell", "research", "memory", "orchestration", "completion"]
        category = questionary.select(
            "Agent Category (models are filtered by category when assigned to an agent):",
            choices=categories,
            default=current.get("category", "shell"),
        ).ask()
        if category is not None:
            cfg.raw["model"][model_id]["category"] = category

    elif choice == "Remove Model":
        confirm = questionary.confirm(
            f"Remove model '{model_id}'?", default=False
        ).ask()
        if confirm:
            del cfg.raw["model"][model_id]
            console.print(f"[dim]Model '{model_id}' removed[/dim]")


def manage_agents(cfg) -> None:
    """Manage agents."""
    while True:
        agents = cfg.raw.get("agent", {})
        choices = ["Back", "Create New Agent"]

        for a_id, a in agents.items():  # type: ignore
            choices.append(f"Edit: {a_id} ({a.get('model') or 'default'})")

        choice = questionary.select("Agent Management", choices=choices).ask()

        if choice == "Create New Agent":
            create_agent(cfg)
        elif choice == "Back" or choice is None:
            break
        elif choice and choice.startswith("Edit: "):
            a_id = choice[len("Edit: ") :].rsplit(" (", 1)[0]
            edit_agent(cfg, a_id)


def manage_role_models(cfg) -> None:
    """Configure a different model per role (Phase 7).

    Roles: interactive chat, trace generation/regen, prediction (completer)
    and memory (embeddings). Writes land directly in ``cfg.raw`` and are
    persisted by "Save & Exit" (same pattern as the other management
    screens).
    """
    roles = [
        ("Interactive chat", ("agent", "orchestrator", "model"), None),
        ("Trace generation / regen", ("traces", "model"), None),
        ("Prediction (completer)", ("agent", "completer", "model"), "latency"),
        ("Memory (embeddings)", ("memory", "embed_model"), "placeholder"),
    ]

    for title, path, flag in roles:
        node = cfg.raw
        for key in path[:-1]:
            node = node.setdefault(key, {})
        current = node.get(path[-1])
        console.print(f"\n[bold cyan]{title}[/bold cyan]")
        console.print(f"[dim]Current: {current or 'not set'}[/dim]")
        if flag == "placeholder":
            console.print(
                "[dim]Placeholder Phase 7: no embeddings are generated today (config-only).[/dim]"
            )
        model_id = _select_model_with_add_option(cfg, current)
        if not model_id:
            continue
        node[path[-1]] = model_id
        if flag == "latency":
            provider = cfg.raw.get("model", {}).get(model_id, {}).get("provider", "")
            _warn_if_latency_provider(provider)


def _select_model_with_add_option(
    cfg, current_model: Optional[str] = None
) -> Optional[str]:
    """Recursive model selection with 'Add New Model' option.

    Args:
        cfg: Config instance
        current_model: Optional currently selected model ID to mark with "*"

    Returns the selected model ID or None if user backed out.
    """
    while True:
        models = cfg.raw.get("model", {})
        if not models:
            console.print("[red]No models configured. Add a model first.[/red]")
            return None

        model_ids = list(models.keys())
        if current_model and current_model in model_ids:
            marked_models = [f"{current_model} (current)"] + [
                m for m in model_ids if m != current_model
            ]
        else:
            marked_models = model_ids

        choices = ["Back", "Add New Model"] + marked_models

        choice = questionary.select("Select Model:", choices=choices).ask()

        if choice == "Back" or choice is None:
            return None
        elif choice == "Add New Model":
            add_model(cfg)
            new_models = cfg.raw.get("model", {})
            if model_ids != list(new_models.keys()):
                new_model_id = list(set(new_models.keys()) - set(model_ids))
                if new_model_id:
                    set_active = questionary.confirm(
                        f"Set '{new_model_id[0]}' as the active model for this agent?",
                        default=True,
                    ).ask()
                    if set_active:
                        return new_model_id[0]
        else:
            if choice and choice.endswith(" (current)"):
                choice = choice.replace(" (current)", "")
            return choice.strip()


def _agent_tool_choices() -> list:
    """Full tool registry as the canonical checkbox choices."""
    return sorted(TOOL_REGISTRY)


# Agents and tools tied to optional features. ``build_gated_defaults`` scopes
# the runtime agents/tools to the enabled features; these helpers materialize
# the same configuration explicitly when the user toggles a feature on/off in
# the wizard (so it becomes visible and editable in the TOML).
_FEATURE_AGENTS = {
    "web_search": {
        "agent_id": "web",
        "label": "Web Researcher",
        "tools": ["web_search", "read_webpage"],
        "handoff": "web",
    },
    "memory": {
        "agent_id": "memory",
        "label": "Memory",
        "tools": ["memory_search", "memory_add", "memory_delete"],
        "handoff": "memory",
    },
}


def _offer_feature_agent(cfg, feature: str) -> None:
    """Ask to materialize the agent for a just-enabled feature and wire its tools.

    Writes explicit ``[agent.*]`` config: the feature's agent (defaulting to
    the orchestrator's model) plus its tools appended to an explicit
    orchestrator entry. When the user has no explicit ``[agent]`` section, the
    merged defaults already provide the gated agents/tools at runtime, so
    nothing is forced into the file.
    """
    spec = _FEATURE_AGENTS[feature]
    agents = cfg.raw.setdefault("agent", {})
    agent_id = spec["agent_id"]

    if agent_id not in agents:
        create = questionary.confirm(
            f"Create the '{spec['label']}' agent and add its tools to the "
            f"orchestrator?",
            default=True,
        ).ask()
        if not create:
            return
        default_model = agents.get("orchestrator", {}).get("model")
        model = None
        model_choice = questionary.select(
            "Model for this agent?",
            choices=[
                "Use the orchestrator's model",
                "Choose a different model...",
            ],
        ).ask()
        if model_choice == "Choose a different model...":
            model = _select_model_with_add_option(cfg)
        if not model:
            model = default_model or "default"
        default_agent = DEFAULT_CONFIG["agent"][agent_id]
        agents[agent_id] = {
            "name": default_agent.get("name", agent_id.title()),
            "model": model,
            "description": default_agent.get("description", ""),
            "instructions": default_agent.get("instructions", ""),
            "tools": list(default_agent.get("tools", [])),
            "handoffs": [],
        }
        console.print(f"[green]Agent '{agent_id}' created[/green]")
    else:
        console.print(f"[dim]Agent '{agent_id}' already configured[/dim]")

    # Wire the feature's tools into an explicit orchestrator entry. The merged
    # defaults already cover the no-explicit-orchestrator case.
    orch = agents.get("orchestrator")
    if orch is not None:
        cur = list(orch.get("tools") or [])
        added = [t for t in spec["tools"] if t not in cur]
        if added:
            orch["tools"] = cur + added
            console.print(f"[dim]Added tools to orchestrator: {', '.join(added)}[/dim]")


def _prune_feature_agent(cfg, feature: str) -> None:
    """Ask to remove the agent/tools of a just-disabled feature."""
    spec = _FEATURE_AGENTS[feature]
    agents = cfg.raw.get("agent", {})
    agent_id = spec["agent_id"]
    orch = agents.get("orchestrator", {})
    orch_tools = orch.get("tools") or []
    if agent_id not in agents and not any(t in orch_tools for t in spec["tools"]):
        return
    remove = questionary.confirm(
        f"Remove the '{spec['label']}' agent and its tools from the " f"orchestrator?",
        default=False,
    ).ask()
    if not remove:
        return
    agents.pop(agent_id, None)
    if agent_id in orch.get("handoffs", []):
        orch["handoffs"] = [h for h in orch.get("handoffs", []) if h != agent_id]
    if "tools" in orch:
        orch["tools"] = [t for t in orch_tools if t not in spec["tools"]]
    console.print(f"[dim]Removed agent '{agent_id}' and its tools[/dim]")


def create_agent(cfg) -> None:
    """Create a new agent."""
    agent_id = questionary.text("Agent ID (unique identifier):").ask()
    if not agent_id:
        return

    name = questionary.text("Display Name:", default=agent_id.title()).ask()
    if not name:
        return

    description = questionary.text("Description:").ask()
    if not description:
        return

    model = None
    model_choice = questionary.select(
        "Model for this agent?",
        choices=["Use default (orchestrator's model)", "Choose a different model..."],
    ).ask()
    if model_choice == "Choose a different model...":
        model = _select_model_with_add_option(cfg)
    if not model:
        model = (
            cfg.raw.get("agent", {}).get("orchestrator", {}).get("model") or "default"
        )

    instructions = questionary.text(
        "Instructions:", default=f"{SYSTEM_PERSONA}\n\n{SYSTEM_ROLE}"
    ).ask()

    tools = questionary.checkbox(
        "Select Tools:",
        choices=_agent_tool_choices(),
    ).ask()

    all_agents = list(cfg.raw.get("agent", {}).keys())
    handoffs = questionary.checkbox(
        "Select Handoffs:",
        choices=all_agents + ["system", "web"],
    ).ask()

    category = questionary.select(
        "Agent Category:",
        choices=["shell", "research", "memory", "orchestration", "completion"],
    ).ask()
    if category is None:
        return

    reasoning = questionary.confirm(
        "Enable reasoning (think mode) for this agent?", default=True
    ).ask()

    if "agent" not in cfg.raw:
        cfg.raw["agent"] = {}

    cfg.raw["agent"][agent_id] = {
        "name": name,
        "model": model,
        "description": description,
        "instructions": instructions,
        "tools": tools,
        "handoffs": handoffs,
        "category": category,
        "reasoning": bool(reasoning),
    }
    console.print(f"[green]Agent '{agent_id}' created[/green]")


def edit_agent(cfg, agent_id: str) -> None:
    """Edit an existing agent."""
    agents = cfg.raw.get("agent", {})
    current = agents.get(agent_id, {})

    choices = [
        "Back",
        "Remove Agent",
        "Edit Name",
        f"Edit Model ({current.get('model') or 'default'})",
        "Edit Description",
        "Edit Instructions",
        "Edit Tools",
        "Edit Handoffs",
        "Edit Category",
        "Edit Reasoning",
    ]
    choice = questionary.select(f"Edit {agent_id}", choices=choices).ask()

    if choice == "Edit Name":
        new_name = questionary.text("Name:", default=current.get("name", "")).ask()
        if new_name:
            cfg.raw["agent"][agent_id]["name"] = new_name

    elif choice.startswith("Edit Model"):
        current_model = current.get("model")
        new_model = _select_model_with_add_option(cfg, current_model)
        if new_model:
            cfg.raw["agent"][agent_id]["model"] = new_model

    elif choice == "Edit Description":
        new_desc = questionary.text(
            "Description:", default=current.get("description", "")
        ).ask()
        if new_desc:
            cfg.raw["agent"][agent_id]["description"] = new_desc

    elif choice == "Edit Instructions":
        new_inst = questionary.text(
            "Instructions:", default=current.get("instructions", "")
        ).ask()
        if new_inst:
            cfg.raw["agent"][agent_id]["instructions"] = new_inst

    elif choice == "Edit Tools":
        tools = questionary.checkbox(
            "Select Tools:",
            choices=_agent_tool_choices(),
        ).ask()
        if tools is not None:
            cfg.raw["agent"][agent_id]["tools"] = tools

    elif choice == "Edit Handoffs":
        all_agents = list(cfg.raw.get("agent", {}).keys())
        handoffs = questionary.checkbox(
            "Select Handoffs:",
            choices=all_agents + ["system", "web"],
        ).ask()
        if handoffs is not None:
            cfg.raw["agent"][agent_id]["handoffs"] = handoffs

    elif choice == "Edit Category":
        all_agents = list(cfg.raw.get("agent", {}).keys())
        category = questionary.select(
            "Agent Category:",
            choices=["shell", "research", "memory", "orchestration", "completion"],
            default=current.get("category", "shell"),
        ).ask()
        if category is not None:
            cfg.raw["agent"][agent_id]["category"] = category

    elif choice == "Edit Reasoning":
        reasoning = questionary.confirm(
            "Enable reasoning (think mode) for this agent?", default=bool(current.get("reasoning", True))
        ).ask()
        if reasoning is not None:
            cfg.raw["agent"][agent_id]["reasoning"] = bool(reasoning)

        confirm = questionary.confirm(
            f"Remove agent '{agent_id}'?", default=False
        ).ask()
        if confirm:
            del cfg.raw["agent"][agent_id]
            console.print(f"[dim]Agent '{agent_id}' removed[/dim]")


def manage_web_search(cfg) -> None:
    """Manage web search settings."""
    enabled = cfg.raw.get("web_search", {}).get("enabled", True)
    searxng_url = cfg.raw.get("web_search", {}).get(
        "searxng_url", "http://localhost:8888"
    )

    new_enabled = questionary.confirm(
        "Enable Web Search (SearXNG)?", default=enabled
    ).ask()

    cfg.raw.setdefault("web_search", {})["enabled"] = new_enabled

    if new_enabled:
        new_url = questionary.text("SearXNG URL:", default=searxng_url).ask()
        if new_url:
            cfg.raw["web_search"]["searxng_url"] = new_url
        if not enabled:
            _offer_feature_agent(cfg, "web_search")
    elif enabled:
        _prune_feature_agent(cfg, "web_search")


def manage_memory(cfg) -> None:
    """Manage memory settings."""
    memory_cfg = cfg.raw.setdefault("memory", {})
    enabled = memory_cfg.get("enabled", DEFAULT_CONFIG["memory"]["enabled"])

    new_enabled = questionary.confirm(
        "Enable persistent memory?", default=enabled
    ).ask()
    memory_cfg["enabled"] = new_enabled

    if new_enabled and not enabled:
        _offer_feature_agent(cfg, "memory")
    elif not new_enabled and enabled:
        _prune_feature_agent(cfg, "memory")


def manage_execution(cfg) -> None:
    """Manage execution settings."""
    exec_cfg = cfg.raw.setdefault("execution", {})

    max_turns = questionary.text(
        "Max Turns:", default=str(exec_cfg.get("max_turns", 50))
    ).ask()
    try:
        exec_cfg["max_turns"] = int(max_turns)
    except (ValueError, TypeError):
        pass

    temp = questionary.text(
        "Temperature:", default=str(exec_cfg.get("temperature", 0.1))
    ).ask()
    try:
        exec_cfg["temperature"] = float(temp)
    except (ValueError, TypeError):
        pass

    max_out = questionary.text(
        "Max Command Output Length:",
        default=str(exec_cfg.get("max_command_output_length", 25000)),
    ).ask()
    try:
        exec_cfg["max_command_output_length"] = int(max_out)
    except (ValueError, TypeError):
        pass

    timeout = questionary.text(
        "Command Timeout (seconds, for interactive commands):",
        default=str(exec_cfg.get("command_timeout", 1)),
    ).ask()
    try:
        exec_cfg["command_timeout"] = int(timeout)
    except (ValueError, TypeError):
        pass


def _warn_if_latency_provider(provider_type: str) -> None:
    """Warn when a provider is ill-suited to low-latency completion calls.

    Phase 7: shared by manage_completion, the "Models by Usage" prediction
    role and the initial setup flow (text copied verbatim).
    """
    if provider_type == "ollama":
        console.print(
            "\n[yellow]⚠ Warning: Ollama is not recommended for the completion model.[/yellow]"
        )
        console.print(
            "[dim]Ollama does not support request abortion, which can cause latency issues[/dim]\n"
        )
    if provider_type == "lmstudio":
        console.print(
            "\n[yellow]⚠ Warning: LM Studio has limited multi-token completion support.[/yellow]"
        )
        console.print(
            "[dim]LM Studio does not support multi-token completions (e.g. 3 examples of 1 token)[/dim]\n"
        )


def manage_completion(cfg) -> None:
    """Manage completion settings."""
    comp_cfg = cfg.raw.setdefault("completion", {})

    enabled = questionary.confirm(
        "Enable AI-powered CLI text completion?", default=comp_cfg.get("enabled", True)
    ).ask()

    comp_cfg["enabled"] = enabled

    if enabled:
        models = cfg.raw.get("model", {})
        if models:
            current_model = (
                cfg.raw.get("agent", {}).get("completer", {}).get("model", "default")
            )
            model_choices = list(models.keys())
            if current_model in model_choices:
                idx = model_choices.index(current_model)
                model_choice = questionary.select(
                    "Model for completion:",
                    choices=model_choices,
                    default=model_choices[idx],
                ).ask()
            else:
                model_choice = questionary.select(
                    "Model for completion:",
                    choices=model_choices,
                ).ask()

            if model_choice and model_choice in models:
                m = models[model_choice]
                provider = m.get("provider", "")
                _warn_if_latency_provider(provider)

                cfg.raw["agent"]["completer"]["model"] = model_choice
                max_tok = questionary.text(
                    "Max tokens per completion:",
                    default=str(m.get("max_token", 1)),
                ).ask()
                try:
                    models[model_choice]["max_token"] = int(max_tok)
                except (ValueError, TypeError):
                    pass


def manage_context(cfg) -> None:
    """Manage context settings (thinking-loop, suggestions, summarization)."""
    ctx = cfg.raw.setdefault("context", {})

    # Thinking-loop detection
    enabled = questionary.confirm(
        "Enable thinking-loop detection (nudge model after N thinking turns)?",
        default=ctx.get("thinking_loop_enabled", True),
    ).ask()
    if enabled is not None:
        ctx["thinking_loop_enabled"] = enabled

    if enabled:
        max_turns = questionary.text(
            "Max consecutive thinking turns before nudge (0 = disabled):",
            default=str(ctx.get("thinking_loop_max_turns", 5)),
        ).ask()
        if max_turns is not None:
            try:
                ctx["thinking_loop_max_turns"] = int(max_turns)
            except (ValueError, TypeError):
                pass

    # Suggestions
    sugg_enabled = questionary.confirm(
        "Enable contextual suggestions?",
        default=ctx.get("suggestions_enabled", True),
    ).ask()
    if sugg_enabled is not None:
        ctx["suggestions_enabled"] = sugg_enabled

    if sugg_enabled:
        budget = questionary.text(
            "Suggestion budget (chars):",
            default=str(ctx.get("suggestions_budget", 800)),
        ).ask()
        if budget is not None:
            try:
                ctx["suggestions_budget"] = int(budget)
            except (ValueError, TypeError):
                pass

    # Summarization
    summ_enabled = questionary.confirm(
        "Use LLM summarization for compaction?",
        default=ctx.get("use_summarization", True),
    ).ask()
    if summ_enabled is not None:
        ctx["use_summarization"] = summ_enabled

    console.print("[green]Context settings updated[/green]")


def manage_voice(cfg) -> None:
    """Manage voice settings (TTS, STT, key bindings)."""
    voice_cfg = cfg.raw.setdefault("voice", {})

    # TTS enabled
    tts_enabled = questionary.confirm(
        "Enable Text-To-Speech (TTS)?", default=voice_cfg.get("tts_enabled", True)
    ).ask()
    voice_cfg["tts_enabled"] = tts_enabled

    # STT enabled
    stt_enabled = questionary.confirm(
        "Enable Speech-To-Text (STT)?", default=voice_cfg.get("stt_enabled", True)
    ).ask()
    voice_cfg["stt_enabled"] = stt_enabled

    # TTS key binding
    tts_key = questionary.text(
        "TTS toggle key binding:",
        default=voice_cfg.get("tts_key", "Ctrl+O"),
    ).ask()
    if tts_key:
        voice_cfg["tts_key"] = tts_key

    # STT key binding
    stt_key = questionary.text(
        "STT toggle key binding:",
        default=voice_cfg.get("stt_key", "Ctrl+Q"),
    ).ask()
    if stt_key:
        voice_cfg["stt_key"] = stt_key

    # Listen key binding
    listen_key = questionary.text(
        "One-shot listen key binding:",
        default=voice_cfg.get("listen_key", "Ctrl+Space"),
    ).ask()
    if listen_key:
        voice_cfg["listen_key"] = listen_key


def run_setup_wizard(config_path: Optional[str] = None) -> bool:
    """Run the setup wizard - entry point."""
    global _config_path
    if config_path:
        _config_path = config_path
    console.print("\n[bold cyan]Assistant Configuration Wizard[/bold cyan]\n")

    config_exists = load_existing_config()

    if config_exists:
        console.print("[dim]Existing configuration loaded - entering edit mode[/dim]\n")
        sys.stdout.flush()
        return run_main_menu()
    else:
        console.print("[dim]No configuration found - running initial setup[/dim]\n")
        sys.stdout.flush()
        return run_initial_setup()


def run_initial_setup() -> bool:
    """Run the initial configuration wizard."""
    console.print("\n[bold cyan]Assistant TOML Configuration Wizard[/bold cyan]")
    console.print("Let's configure your multi-agent architecture.\n")
    sys.stdout.flush()

    provider_choice = questionary.select(
        "Choose your primary LLM Provider:",
        choices=[
            "lmstudio (Local)",
            "ollama (Local)",
            "llama.cpp (Local)",
            "vllm (Local)",
            "openai (API)",
            "openrouter (API)",
            "nvidia (API)",
            "google (API)",
            "custom (OpenAI-compatible)",
        ],
    ).ask()

    if not provider_choice:
        return False

    provider_type = provider_choice.split(" ")[0].strip()

    default_url = "http://localhost:11434/v1"
    default_key = "ollama"

    if provider_type == "llama.cpp":
        default_url = "http://localhost:9931/v1"
        default_key = os.environ.get("LLAMA_CPP_API_KEY", "")
    elif provider_type == "lmstudio":
        default_url = "http://localhost:1234/v1"
        default_key = os.environ.get("LMSTUDIO_API_KEY", "")
    elif provider_type == "vllm":
        default_url = "http://localhost:8000/v1"
        default_key = os.environ.get("VLLM_API_KEY", "EMPTY")
    elif provider_type == "openai":
        default_url = "https://api.openai.com/v1"
        default_key = os.environ.get("OPENAI_API_KEY", "")
    elif provider_type == "openrouter":
        default_url = "https://openrouter.ai/api/v1"
        default_key = os.environ.get("OPENROUTER_API_KEY", "")
    elif provider_type == "nvidia":
        default_url = "https://integrate.api.nvidia.com/v1"
        default_key = os.environ.get(
            "NIM_API_KEY", os.environ.get("NVIDIA_API_KEY", "")
        )
    elif provider_type == "google":
        default_url = "https://generativelanguage.googleapis.com/v1beta/openai/"
        default_key = os.environ.get(
            "GEMINI_API_KEY", os.environ.get("GOOGLE_API_KEY", "")
        )
    elif provider_type == "custom":
        default_url = "http://localhost:8000/v1"
        default_key = ""
        provider_type = questionary.text("Provider ID (unique identifier):").ask()
        if not provider_type:
            return False

    base_url = questionary.text("API Base URL:", default=default_url).ask()
    if not base_url:
        return False

    api_key = questionary.password(
        "API Key:",
        default=default_key,
    ).ask()
    # if not api_key:
    #     return False
    store_in_keyring = None
    if api_key:
        store_in_keyring = questionary.confirm(
            "Store API key in system keyring?",
            default=True,
        ).ask()

    if store_in_keyring and api_key and api_key not in ("ollama", "EMPTY", ""):
        try:
            import keyring

            keyring.set_password("assistant", provider_type, api_key)
            api_key = f"keyring:{provider_type}"
            console.print("[dim]API key stored securely in system keyring[/dim]")
        except Exception as e:
            console.print(
                f"[dim]Could not store in keyring: {e}. Using plain text.[/dim]"
            )

    console.print("[dim]Fetching available models...[/dim]")
    fetched_models = fetch_provider_models(provider_type, base_url, api_key)

    fallback_defaults = DEFAULT_MODELS_BY_PROVIDER.get(provider_type, [])
    if fetched_models:
        all_choices = fetched_models
        console.print(
            f"[dim]Found {len(fetched_models)} models from {provider_type}[/dim]"
        )
    else:
        all_choices = fallback_defaults if fallback_defaults else []
        console.print(
            f"[dim]Using defaults (could not fetch from {provider_type})[/dim]"
        )

    if not all_choices:
        model_choice = questionary.text(
            "Enter Default Model ID (e.g., qwen3.5:latest):"
        ).ask()
    else:
        model_choice = questionary.autocomplete(
            "Select or Enter Default Model ID:",
            choices=["Type Manually"] + all_choices,
        ).ask()

    if model_choice == "Type Manually":
        model_name = questionary.text("🗪    Model ID (e.g., qwen3.5:latest):").ask()
    else:
        model_name = model_choice

    if not model_name:
        return False

    context_length = questionary.text(
        "Context Length (tokens):", default="128000"
    ).ask()

    temp = questionary.text("Temperature (0.0-2.0):", default="0.1").ask()
    try:
        temperature = float(temp)
        temperature = max(0.0, min(2.0, temperature))
    except (ValueError, TypeError):
        temperature = 0.1

    should_think = questionary.confirm(
        "Enable reasoning (think mode)?", default=False
    ).ask()

    reasoning_effort = _ask_reasoning_effort(None)

    completion_enabled = questionary.confirm(
        "Enable AI-powered CLI text completion? (suggests next words as you type)",
        default=True,
    ).ask()

    if completion_enabled and provider_type == "ollama":
        console.print(
            "\n[yellow]⚠ Warning: Ollama is not recommended for the completion model.[/yellow]"
        )
        console.print(
            "[dim]Ollama does not support request abortion, which can cause latency issues[/dim]\n"
        )

    if completion_enabled and provider_type == "lmstudio":
        console.print(
            "\n[yellow]⚠ Warning: LM Studio has limited multi-token completion support.[/yellow]"
        )
        console.print(
            "[dim]LM Studio does not support multi-token completions (e.g. 3 examples of 1 token)[/dim]\n"
        )

    max_token = 1
    if completion_enabled:
        max_token_input = questionary.text(
            "Max tokens per completion:", default="1"
        ).ask()
        try:
            max_token = int(max_token_input)
        except (ValueError, TypeError):
            max_token = 1

    web_search_enabled = questionary.confirm(
        "Enable web search (SearXNG)?", default=True
    ).ask()

    searxng_url = "http://localhost:8888"
    if web_search_enabled:
        searxng_url = questionary.text(
            "SearXNG URL:", default="http://localhost:8888"
        ).ask()

    cfg = _get_config_instance()

    # Feature-gated defaults: only agents/tools for enabled features are created.
    # Memory is not asked about during initial setup, so it stays off (default).
    cfg.raw = build_gated_defaults(
        {"web_search": {"enabled": web_search_enabled}, "memory": {"enabled": False}}
    )

    cfg.raw["provider"] = {provider_type: {"endpoint": base_url, "credential": api_key}}

    try:
        context_length = int(context_length)
    except (ValueError, TypeError):
        context_length = 128000

    default_model = {
        "id": model_name,
        "name": model_name,
        "provider": provider_type,
        "context_length": context_length,
        "temperature": temperature,
        "think": should_think,
        "max_token": max_token,
    }
    if reasoning_effort is not None:
        default_model["reasoning_effort"] = reasoning_effort

    cfg.raw["model"] = {"default": default_model}

    for a_id in cfg.raw.get("agent", {}):
        cfg.raw["agent"][a_id]["model"] = "default"

    role_models = questionary.confirm(
        "Assign different models per role? (trace generation, prediction, memory)",
        default=False,
    ).ask()

    if role_models:
        for title, path, current in [
            ("Trace generation / regen", ("traces", "model"), None),
            ("Prediction (completer)", ("agent", "completer", "model"), "default"),
            ("Memory (embeddings)", ("memory", "embed_model"), None),
        ]:
            console.print(f"\n[bold cyan]{title}[/bold cyan]")
            console.print(f"[dim]Current: {current or 'not set'}[/dim]")
            model_id = _select_model_with_add_option(cfg, current)
            if not model_id:
                continue
            node = cfg.raw
            for key in path[:-1]:
                node = node.setdefault(key, {})
            node[path[-1]] = model_id
            if path == ("agent", "completer", "model"):
                provider = (
                    cfg.raw.get("model", {}).get(model_id, {}).get("provider", "")
                )
                _warn_if_latency_provider(provider)

    cfg.raw["web_search"] = {"enabled": web_search_enabled, "searxng_url": searxng_url}

    cfg.raw["completion"] = {"enabled": completion_enabled}

    console.print("\n[dim]Initializing multi-agent structure...[/dim]")
    cfg.save()
    get_config(force_reload=True)
    console.print(f"[bold green]Configuration saved to {cfg.path}[/bold green]\n")
    return True


if __name__ == "__main__":
    run_setup_wizard()
