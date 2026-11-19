### TODOs
| Filename | line # | TODO |
|:------|:------:|:------|
| [assistant/agent.py](assistant/agent.py#L323) | 323 | @history session history by cwd (recent commands for the current |
| [assistant/__init__.py](assistant/__init__.py#L49) | 49 | improve prompts to improve conversation flow for agents. (act as one, understand xonsh repl properly) |
| [assistant/__init__.py](assistant/__init__.py#L50) | 50 | @plan trace/memory chantier phases 0-7, see .hermes/plan/chantier-traces-memoire.md (traces cmd, export from xonsh memory, env index, compaction, per-role models in wizard) |
| [assistant/__init__.py](assistant/__init__.py#L51) | 51 | @vision neo-meta-shell — document the concept in README (Philosophy section): shell -> meta-shell (xonsh) -> neo-meta-shell (Assistant: shell + natural language + shared live Python heap) |
| [assistant/__init__.py](assistant/__init__.py#L52) | 52 | @vision explore fine-tuning a LM natively on Assistant session traces (human prompt -> command -> output -> reasoning), so shell/NL is one language, no tool-call translation layer |
| [assistant/__init__.py](assistant/__init__.py#L53) | 53 | @vision design native guardrails for the neo-meta-shell paradigm (action scope, integrated audit, sandbox) — when conversation/execution blur, the human must stay the explicit arbiter |
| [assistant/__init__.py](assistant/__init__.py#L54) | 54 | @vision benchmark grafted LLM vs paradigm-native LM (latency/quality) to quantify the translation-layer cost |
| [assistant/__init__.py](assistant/__init__.py#L55) | 55 | @vision online intent adaptation - small head updated per turn (SGD) predicting next user action (command/question/edit), trained on session traces; fast weights for intent without touching the LM |
| [assistant/__init__.py](assistant/__init__.py#L56) | 56 | @vision test-time training - distill each session into a per-project LoRA adapter (base frozen, async at session end, versioned) so the LM accumulates the user's dialect; assistant/traces/ already provides the data, Ollama/llama.cpp support adapters |
| [assistant/__init__.py](assistant/__init__.py#L57) | 57 | @wisdom built-in `wisdom` command with subcommands - `wisdom teach "<intent>" -> "<behavior>"` stores a behavioral rule; `wisdom list [--scope global|project]`; `wisdom forget <id>`; `wisdom edit <id>`; storage: global (~/.assistant/wisdom.toml) and project (.Assistant.toml [wisdom]); all teachings injected into system prompt at session start, optional per-turn FTS5 retrieval for targeted injection; level-0 conditioning (explicit, auditable, reversible) complementing the LoRA level-1 (implicit, deep) |
| [assistant/builtin_cmds.py](assistant/builtin_cmds.py#L595) | 595 | Implement LM response to version |
| [assistant/builtin_cmds.py](assistant/builtin_cmds.py#L1396) | 1396 | @mcp built-in mcp/acp server command to expose Assistant to other agents |
| [assistant/ptk_shell/shell.py](assistant/ptk_shell/shell.py#L2166) | 2166 | @intro fix intro not showing sometimes + display reasoning_content |
