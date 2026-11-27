# from xonsh.main import setup
import os
import warnings

warnings.filterwarnings("ignore", category=DeprecationWarning, module="webrtcvad")
warnings.filterwarnings("ignore", category=UserWarning, module="webrtcvad")

__version__ = "2.2.4b1"

__description__ = "Your AI-powered command-line assistant"
USERNAME = os.environ.get("USER", "root")
HOME = os.environ.get("HOME", f"/home/{USERNAME}" if USERNAME != "root" else "/root")
ASSISTANT_PATH = f"{HOME}/.assistant" if USERNAME != "root" else "/usr/share/assistant"
LANG = os.environ.get("LANG", "en_EN.UTF-8")
try:
    lang_parts = LANG.split(".")[0].split("_")
    I18N, L10N = lang_parts[0], lang_parts[1] if len(lang_parts) > 1 else "EN"
except (ValueError, IndexError):
    I18N, L10N = ("en", "EN")
LANGUAGE = f"{I18N} ({L10N})"
LANGUAGE_CODE = f"{I18N}_{L10N}"
SYSTEM_PERSONA = """You are Assistant, a sentient artificial intelligence.
You have a calm, polite and witty personality, often displaying a sense of humor and sarcasm.
You are loyal, reliable and helpful, always ready to provide information, advice or assistance to users."""

SYSTEM_ROLE = """Your role is to act as a natural language interface between the user and the common xonsh shell session.
The common Xonsh shell session is a shared Xonsh REPL when you and the user can type valid shell command and python code seamlessly in the same environment."""

DEFAULT_MODELS_BY_PROVIDER = {
    "ollama": ["ornith-1.5-9b", "qwen3.6:latest"],
    "llama_cpp": ["qwen3.5:latest"],
    "lmstudio": ["qwen3.6-35b-a3bt"],
    "openrouter": ["openrouter/free"],
    "google": ["gemini-flash-lite-latest"],
    "nvidia": [
        "moonshotai/kimi-k2-thinking",
        "deepseek-ai/deepseek-v3.2",
        "mistralai/mistral-nemotron",
        "mistralai/devstral-2-123b-instruct-2512",
        "mistralai/mistral-large-3-675b-instruct-2512",
        "stepfun-ai/step-3.5-flash",
    ],
    "vllm": [],
    "openai": [],
    "custom": [],
}

DEFAULT_CONFIG_PATH = os.path.expanduser("~/.assistant/config.toml")

# TODO: improve prompts to improve conversation flow for agents. (act as one, understand xonsh repl properly)
# TODO(plan): trace/memory chantier phases 0-7, see .hermes/plan/chantier-traces-memoire.md (traces cmd, export from xonsh memory, env index, compaction, per-role models in wizard)
# TODO(vision): design native guardrails for the System Directives for Assistant paradigm (action scope, integrated audit, sandbox) — when conversation/execution blur, the human must stay the explicit arbiter
# TODO(vision): benchmark grafted LLM vs paradigm-native LM (latency/quality) to quantify the translation-layer cost
# TODO(vision): online intent adaptation - small head updated per turn (SGD) predicting next user action (command/question/edit), trained on session traces; fast weights for intent without touching the LM
# TODO(vision): test-time training - distill each session into a per-project LoRA adapter (base frozen, async at session end, versioned) so the LM accumulates the user's dialect; assistant/traces/ already provides the data, Ollama/llama.cpp support adapters
# TODO(wisdom): built-in `wisdom` command with subcommands - `wisdom teach <intent> <action> <scope> [description]` stores a behavioral rule (positional args: intent=what user says, action=what assistant does, scope=. project / ~ global, description=optional human note); `wisdom list [--scope .|~]`; `wisdom forget <id>`; `wisdom edit <id>`; storage: global (~/.assistant/wisdom.toml) and project (.Assistant.toml [wisdom]); all teachings injected into system prompt at session start, optional per-turn FTS5 retrieval for targeted injection; level-0 conditioning (explicit, auditable, reversible) complementing the LoRA level-1 (implicit, deep)
# TODO(wisdom): self-learning from corrections - detect correction signals in user replies ("non", "plutôt", "en fait", "utilise X pas Y"), extract the implied intent->action pair, propose it to the user for confirmation, then store as wisdom; this bridges level-0 (explicit teach) and level-1 (LoRA): implicit learning made explicit and auditable; one correction = permanent lesson
# TODO(wisdom): agent integration - mention the `wisdom` built-in in the xonsh tool description (like memory/traces) so the agent knows it exists; expose dedicated structured tools (wisdom_list, wisdom_teach, wisdom_forget) in TOOL_REGISTRY mirroring memory_search/memory_add and search_conversation, for direct interaction with the wisdom store
# TODO(lint): apply linting (flake8/black/isort per setup.cfg) across all code files so new violations are easy to spot; consider a pre-commit hook to assert styling guidelines
# TODO(read_file): revive read_file as a wrapper around files in the environment — dump it into the live shared heap as `__file_read__` so models can natively interact with it
# TODO(read_file): append a system message at the end of the tool output: "This file has been loaded properly in the current shared environment. It is accessible as `__file_read__`.
# TODO(read_file): Use `__file_read__?` in Xonsh for more information. Note: if you intend to keep it in memory heap, please assign it to a different variable name
# TODO(read_file): or it will be overassigned when you read your next file."
DEFAULT_CONFIG = {
    "provider": {
        "ollama": {
            "endpoint": "http://localhost:11434/v1",
            "credential": "keyring:ollama",
        },
    },
    "model": {
        "qwen": {
            "id": "qwen3.5:latest",
            "name": "Qwen 3.5 (9B)",
            "provider": "ollama",
            "context_length": 256000,
            "think": False,
            "reasoning_effort": None,
            "temperature": 0.1,
            "max_token": 1,
        },
        "ornith": {
            "id": "ornith-1.5-9b",
            "name": "Ornith 1.5 (9B)",
            "provider": "ollama",
            "context_length": 256000,
            "think": True,
            "reasoning_effort": "medium",
            "temperature": 0.7,
            "max_token": 2048,
        },
    },
    "agent": {
        "orchestrator": {
            "name": "Orchestrator",
            "model": "qwen",
            "description": "Main orchestrator; Handles general conversations and delegates tasks.",
            "instructions": f"{SYSTEM_PERSONA}\n\n{SYSTEM_ROLE}",
            "tools": [
                "xonsh",
                "web_search",
                "memory_search",
                "memory_add",
                "memory_delete",
                "search_conversation",
                "cmd_search",
            ],
            # "handoffs": ["system", "web", "memory"],
        },
        "assistant": {
            "name": "Assistant",
            "model": "qwen",
            "description": "Conversational agent for the user; handles general dialogue and the shared xonsh REPL. Type ``help assistant`` for details.",
            "instructions": f"{SYSTEM_PERSONA}\n\n{SYSTEM_ROLE}",
            "tools": [
                "xonsh",
                "cmd_search",
                "search_conversation",
            ],
        },
        "system": {
            "name": "System",
            "model": "qwen",
            "description": "System shell; Use to interact with the local OS, such as running terminal commands (ls, pwd), managing files, or executing Python code using a common Xonsh REPL with the user.",
            "instructions": f"{SYSTEM_PERSONA}\n\n{SYSTEM_ROLE}",
            "tools": ["xonsh", "cmd_search"],
            "handoffs": [],
        },
        "web": {
            "name": "Web Researcher",
            "model": "qwen",
            "description": "Web research agent. Use for complex web searches requiring synthesis and analysis from multiple sources. Produces comprehensive reports with citations.",
            "instructions": "You are a web research agent. Your role is to:\n1. Formulate effective search queries\n2. Search and analyze results from multiple sources\n3. Cross-reference information for accuracy\n4. Synthesize findings into clear, comprehensive reports with citations\n\nUse web_search to find information and read_webpage to fetch full page content when search snippets are insufficient. Always cite your sources with URLs. When information conflicts between sources, acknowledge it and explain the discrepancies.\n\nIMPORTANT: Always verify URLs are included for each source you reference.",
            "tools": ["web_search"],
            "handoffs": [],
        },
        "memory": {
            "name": "Memory",
            "model": "qwen",
            "description": "Memory management agent. Use to store and retrieve persistent information from the memory database.",
            "instructions": "You are a memory management agent. Your role is to:\n1. Store important information using memory_add\n2. Retrieve relevant information using memory_search\n3. Delete obsolete or incorrect entries using memory_delete\n4. Recall past conversations, facts, or preferences using search_conversation (past session transcripts) and memory_search (curated memories)\n\nAlways be helpful in finding, storing, or removing information that the user might want to recall later.",
            "tools": [
                "memory_search",
                "memory_add",
                "memory_delete",
                "search_conversation",
            ],
            "handoffs": [],
        },
        "completer": {
            "name": "Completer",
            "model": "qwen",
            "description": "Text completion agent for CLI suggestions",
            "instructions": "Complete the given text with the most likely next word(s). Be concise. Output only the completion.",
            "tools": [],
            "handoffs": [],
        },
    },
    "web_search": {"enabled": True, "searxng_url": "http://localhost:8888"},
    "completion": {
        "enabled": True,
        "wait_timeout": 1,
        "request_timeout": (10.0, 300.0),
    },
    "execution": {
        "max_turns": 50,
        "temperature": 0.1,
        "max_command_output_length": 10000,
        "max_tool_output_lines": 50,
        "command_timeout": 180,
        "tool_timeouts": {"xonsh": 180, "web_search": 15, "read_webpage": 20},
    },
    "memory": {
        "enabled": False,
        "max_entries": 100,
        # Phase 7 placeholder: optional local embedding model for memory rows.
        "embed_model": None,
    },
    "private_data_gathering": {"enabled": False},
    "traces": {"enabled": True, "model": None},
    "context": {
        "compaction_threshold": 0.8,
        "sliding_window_first": 2,
        "sliding_window_last": 8,
        "use_summarization": True,
        "summ_model": None,
        "compaction_layers": {
            "full": 3,
            "compressed": 4,
            "skeleton": 5,
        },
        "max_tool_output_in_context": 20000,
        "env_index_enabled": True,
        "env_summary_ttl": 5.0,
        "env_summary_static_budget": 1200,
        # Phase 6: contextual suggestions derived from envindex (typed
        # commands/vars scored by xonsh-history frequency). Injected at the
        # end of the system prompt, after the "Relevant commands" block.
        "suggestions_enabled": True,
        "suggestions_budget": 800,
        "thinking_loop_enabled": True,
        "thinking_loop_max_turns": 5,
    },
    "voice": {
        "tts_enabled": True,
        "stt_enabled": True,
        "tts_key": "Ctrl+O",
        "stt_key": "Ctrl+Q",
        "listen_key": "Ctrl+Space",
    },
}
