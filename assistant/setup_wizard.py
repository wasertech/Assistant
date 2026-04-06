import questionary
from rich.console import Console
from assistant.config import get_config, DEFAULT_CONFIG

console = Console()


def run_setup_wizard() -> bool:
    """Run an interactive wizard to create the initial TOML configuration."""
    console.print("\n[bold cyan]Assistant TOML Configuration Wizard[/bold cyan]")
    console.print("Let's configure your multi-agent architecture.\n")

    provider_choice = questionary.select(
        "Choose your LLM Provider:",
        choices=["ollama (Local - Recommended)", "vllm (Local)", "openai (API)"],
    ).ask()

    if not provider_choice:
        return False

    provider_type = provider_choice.split(" ")[0]

    # Defaults based on provider
    default_url = "http://localhost:11434/v1"
    default_key = "ollama"
    default_model = "qwen3.5:latest"

    if provider_type == "vllm":
        default_url = "http://localhost:8000/v1"
        default_key = "EMPTY"
        default_model = "meta-llama/Llama-3-8b-instruct"
    elif provider_type == "openai":
        default_url = "https://api.openai.com/v1"
        default_key = ""
        default_model = "gpt-4o"

    base_url = questionary.text("Enter the API Base URL:", default=default_url).ask()

    api_key = questionary.password(
        "Enter API Key (leave default for local Ollama/vLLM unless secured):",
        default=default_key,
    ).ask()

    store_in_keyring = questionary.confirm(
        "Store API key in system keyring (recommended for security)?",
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

    model_name = questionary.text(
        "Enter Default Model Name:", default=default_model
    ).ask()

    context_length = questionary.text(
        "Enter model context length (tokens):", default="128000"
    ).ask()

    should_think = questionary.confirm("Enable reasoning?", default=False).ask()

    web_search_enabled = questionary.confirm(
        "Enable web search (SearXNG)?", default=True
    ).ask()

    if not all([base_url, model_name]):
        return False

    searxng_url = "http://localhost:8888"
    if web_search_enabled:
        searxng_url = questionary.text(
            "Enter SearXNG URL:", default="http://localhost:8888"
        ).ask()

    cfg = get_config()

    # Apply default structure and patch provider/model
    cfg.raw = DEFAULT_CONFIG.copy()

    cfg.raw["provider"] = {provider_type: {"endpoint": base_url, "credential": api_key}}

    try:
        context_length = int(context_length)
    except (ValueError, TypeError):
        context_length = 128000

    cfg.raw["model"] = {
        "default": {
            "id": model_name,
            "name": model_name,
            "provider": provider_type,
            "context_length": context_length,
        }
    }

    cfg.raw["execution"]["think"] = should_think or False

    # Re-bind default agents to the "default" model key we just defined
    for a_id in cfg.raw.get("agent", {}):
        cfg.raw["agent"][a_id]["model"] = "default"

    cfg.raw["web_search"] = {"enabled": web_search_enabled, "searxng_url": searxng_url}

    console.print("\n[dim]Initializing multi-agent structure...[/dim]")
    cfg.save()
    console.print(f"[bold green]Configuration saved to {cfg.path}[/bold green]\n")
    return True


if __name__ == "__main__":
    run_setup_wizard()
