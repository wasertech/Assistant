import os
from pathlib import Path
import sys

# For reading TOML in Python 3.11+
import tomllib

# For writing TOML, we'll install and use tomli_w
try:
    import tomli_w
except ImportError:
    pass  # We will handle this gracefully or ensure it's installed

DEFAULT_CONFIG_PATH = os.path.expanduser("~/.assistant/config.toml")


# TODO: improve prompts to imporove conversation flow for agents. (act as one, understand xonsh repl properly)
DEFAULT_CONFIG = {
    "provider": {
        "ollama": {"endpoint": "http://localhost:11434/v1", "credential": "ollama"}
    },
    "model": {
        "qwen": {"id": "qwen3.5:latest", "name": "Qwen 3.5 (9B)", "provider": "ollama"}
    },
    "agent": {
        "orchestrator": {
            "name": "Orchestrator",
            "model": "qwen",
            "description": "Main orchestrator; Handles general conversations and delegates tasks.",
            "instructions": "You orchestrate task resolution. Delegate to sub-agents (system, archivist) when they are better suited for the task, then synthesize a final answer. If you can answer directly, do so. IMPORTANT: For ANY system command (ls, cat, pwd, grep, etc.), use the xonsh tool directly or transfer to the system agent.",
            "tools": ["xonsh"],
            "handoffs": ["system"],  # , "archivist"],
        },
        "system": {
            "name": "System",
            "model": "qwen",
            "description": "System shell; Use to interact with the local OS, such as running terminal commands (ls, pwd), managing files, or executing Python code using a common Xonsh REPL with the user.",
            "instructions": "You are a system shell agent. Use the xonsh tool to execute commands on the user's local machine.\n\nIMPORTANT - How to use the xonsh tool correctly:\n1. For SIMPLE shell commands (echo, ls, cat, grep, date, sensors, nvidia-smi, etc.): write them directly in the code field.\n2. For Python code: write Python code with print().\n3. For COMPLEX BASH scripts (if/then/fi, for/done, while/done, multi-line scripts with pipes & conditionals, here-documents):\n   - You MUST wrap them in a $(cat << 'BASH'\\nYOUR_BASH_CODE\\nBASH) subshell.\n   - Example: $(cat << 'BASH'\\necho test\\nif true; then echo ok; fi\\nBASH)\n   - Or use Python with subprocess: import subprocess; result = subprocess.run('your command', shell=True, capture_output=True, text=True); print(result.stdout)\n\nIMPORTANT - After executing a command, ALWAYS respond to the user with the output/results. Don't just run the command and stop - the user needs to see the results!",
            "tools": ["xonsh"],
            "handoffs": [],
        },
        # "archivist": {
        #     "name": "Archivist",
        #     "model": "qwen",
        #     "description": "Memory management agent. Use this to permanently store user preferences, save long-term context, or search past memories.",
        #     "instructions": "You manage the user's memory. Use memory_search and memory_add tools to store and recall information from persistent storage.",
        #     "tools": ["memory_search", "memory_add"],
        #     "handoffs": [],
        # },
    },
    "execution": {"max_turns": 50, "temperature": 0.1},
    "memory": {"enabled": False, "max_entries": 100},
    "tuis": [
        "vi",
        "vim",
        "nvim",
        "htop",
        "top",
        "gping",
        "less",
        "more",
        "man",
        "nano",
        "view",
        "edit",
    ],
}


class Config:
    def __init__(self, path: str = DEFAULT_CONFIG_PATH):
        self.path = Path(path)
        self.raw = {}
        self.load()

    def exists(self) -> bool:
        return self.path.exists()

    def load(self):
        if self.path.exists():
            try:
                with open(self.path, "rb") as f:
                    self.raw = tomllib.load(f)
            except Exception as e:
                print(f"Error loading config from {self.path}: {e}")
                self.raw = {}
        else:
            self.raw = {}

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

    # Helpers
    def get_agent_config(self, agent_id: str) -> dict:
        return self.raw.get("agent", {}).get(agent_id, {})

    def get_model_config(self, model_id: str) -> dict:
        return self.raw.get("model", {}).get(model_id, {})

    def get_provider_config(self, provider_id: str) -> dict:
        return self.raw.get("provider", {}).get(provider_id, {})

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
    def memory_enabled(self) -> bool:
        return self.raw.get("memory", {}).get(
            "enabled", DEFAULT_CONFIG["memory"]["enabled"]
        )

    @property
    def tuis(self) -> list:
        return self.raw.get("tuis", DEFAULT_CONFIG["tuis"])


_config_instance = None


def get_config(force_reload=False) -> Config:
    global _config_instance
    if _config_instance is None or force_reload:
        _config_instance = Config()
    return _config_instance
