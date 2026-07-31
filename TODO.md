### TODOs
| Filename | line # | TODO |
|:------|:------:|:------|
| [assistant/tools.py](assistant/tools.py#L852) | 852 | @cmd-search add cmd_search tool resolving helpers from env index with help/docs, skills-like for xonsh (plan Phase 3) |
| [assistant/agent.py](assistant/agent.py#L234) | 234 | @history fix command history in prompt (recent commands, dedup, truncated, cwd-aware) (plan Phase 3/6) |
| [assistant/agent.py](assistant/agent.py#L248) | 248 | @env-index build lazy index of helpers from xonsh completions (CommandsCache.all_commands + xonsh.completers.*) resolved from $PATH; inject cmd_search tool for the model; replace hyper-minimal ctx scan (plan Phase 3) |
| [assistant/agent.py](assistant/agent.py#L676) | 676 | @traces keep thinking + full tool results at storage time, truncate at display only; v2 schema (plan Phase 0/1) |
| [assistant/agent.py](assistant/agent.py#L1079) | 1079 | @compaction density layers by age, recent rounds full precision, middle caveman think + rtk-like tool output via dedicated LLM (never orchestrator), oldest drop reasoning + tool outputs (skeleton: user intent + conclusion + key facts), last resort rolling LLM summary of oldest turns rendered in system prompt (dynamic_env pattern); wire use_summarization (plan Phase 5) |
| [assistant/__init__.py](assistant/__init__.py#L48) | 48 | improve prompts to improve conversation flow for agents. (act as one, understand xonsh repl properly) |
| [assistant/__init__.py](assistant/__init__.py#L49) | 49 | @plan trace/memory chantier phases 0-7, see .hermes/plan/chantier-traces-memoire.md (traces cmd, export from xonsh memory, env index, compaction, per-role models in wizard) |
| [assistant/builtin_cmds.py](assistant/builtin_cmds.py#L416) | 416 | @config-wizard per-role model selection (interactive/traces/prediction/memory) + agent create/customize at first launch (plan Phase 7) |
| [assistant/builtin_cmds.py](assistant/builtin_cmds.py#L794) | 794 | @mcp built-in mcp/acp server command to expose Assistant to other agents |
| [assistant/memory.py](assistant/memory.py#L15) | 15 | @memory-v2 real index in SQLite (assistant.db, FTS5 keyword search) + optional local embeddings; metadata (timestamp, source, status); smart cap (plan Phase 4) |
| [assistant/ptk_shell/completer.py](assistant/ptk_shell/completer.py#L139) | 139 | @prediction use xonsh completion suggestions (CommandsCache/completers) to guide model; dedicated model per role via wizard, never orchestrator (plan Phase 6) |
| [assistant/ptk_shell/shell.py](assistant/ptk_shell/shell.py#L310) | 310 | @project-file ./.Assistant.toml as free-form per-directory MEMORY (agent decides structure, created only when useful); unified with memory as scope "project"; prompt explains principle (plan Phase 3/4) |
| [assistant/ptk_shell/shell.py](assistant/ptk_shell/shell.py#L1286) | 1286 | @intro fix intro not showing sometimes + display reasoning_content |
