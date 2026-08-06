### TODOs
| Filename | line # | TODO |
|:------|:------:|:------|
| [assistant/agent.py](assistant/agent.py#L270) | 270 | @history session history by cwd (recent commands for the current |
| [assistant/agent.py](assistant/agent.py#L1364) | 1364 | @compaction density layers by age, recent rounds full precision, middle caveman think + rtk-like tool output via dedicated LLM (never orchestrator), oldest drop reasoning + tool outputs (skeleton: user intent + conclusion + key facts), last resort rolling LLM summary of oldest turns rendered in system prompt (dynamic_env pattern); wire use_summarization (plan Phase 5) |
| [assistant/__init__.py](assistant/__init__.py#L49) | 49 | improve prompts to improve conversation flow for agents. (act as one, understand xonsh repl properly) |
| [assistant/__init__.py](assistant/__init__.py#L50) | 50 | @plan trace/memory chantier phases 0-7, see .hermes/plan/chantier-traces-memoire.md (traces cmd, export from xonsh memory, env index, compaction, per-role models in wizard) |
| [assistant/builtin_cmds.py](assistant/builtin_cmds.py#L520) | 520 | @config-wizard per-role model selection (interactive/traces/prediction/memory) + agent create/customize at first launch (plan Phase 7) |
| [assistant/builtin_cmds.py](assistant/builtin_cmds.py#L898) | 898 | @mcp built-in mcp/acp server command to expose Assistant to other agents |
| [assistant/ptk_shell/completer.py](assistant/ptk_shell/completer.py#L139) | 139 | @prediction use xonsh completion suggestions (CommandsCache/completers) to guide model; dedicated model per role via wizard, never orchestrator (plan Phase 6) |
| [assistant/ptk_shell/shell.py](assistant/ptk_shell/shell.py#L1286) | 1286 | @intro fix intro not showing sometimes + display reasoning_content |
