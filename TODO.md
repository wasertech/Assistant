### TODOs
| Filename | line # | TODO |
|:------|:------:|:------|
| [assistant/agent.py](assistant/agent.py#L270) | 270 | @history session history by cwd (recent commands for the current |
| [assistant/agent.py](assistant/agent.py#L1364) | 1364 | @compaction density layers by age, recent rounds full precision, middle caveman think + rtk-like tool output via dedicated LLM (never orchestrator), oldest drop reasoning + tool outputs (skeleton: user intent + conclusion + key facts), last resort rolling LLM summary of oldest turns rendered in system prompt (dynamic_env pattern); wire use_summarization (plan Phase 5) |
| [assistant/__init__.py](assistant/__init__.py#L49) | 49 | improve prompts to improve conversation flow for agents. (act as one, understand xonsh repl properly) |
| [assistant/__init__.py](assistant/__init__.py#L50) | 50 | @plan trace/memory chantier phases 0-7, see .hermes/plan/chantier-traces-memoire.md (traces cmd, export from xonsh memory, env index, compaction, per-role models in wizard) |
| [assistant/builtin_cmds.py](assistant/builtin_cmds.py#L447) | 447 | @config-wizard per-role model selection (interactive/traces/prediction/memory) + agent create/customize at first launch (plan Phase 7) |
| [assistant/builtin_cmds.py](assistant/builtin_cmds.py#L825) | 825 | @mcp built-in mcp/acp server command to expose Assistant to other agents |
| [assistant/projectfile.py](assistant/projectfile.py#L66) | 66 | @atomic-write write-to-temp + os.replace to survive crashes (plan Phase 4) |
| [assistant/memory.py](assistant/memory.py#L27) | 27 | @memory-v2 real index in SQLite (assistant.db, FTS5 keyword search) + optional local embeddings; metadata (timestamp, source, status); smart cap (plan Phase 4) |
| [assistant/ptk_shell/completer.py](assistant/ptk_shell/completer.py#L139) | 139 | @prediction use xonsh completion suggestions (CommandsCache/completers) to guide model; dedicated model per role via wizard, never orchestrator (plan Phase 6) |
| [assistant/ptk_shell/shell.py](assistant/ptk_shell/shell.py#L310) | 310 | @project-file project memory metadata (source/status) + smart cap (plan Phase 4) |
| [assistant/ptk_shell/shell.py](assistant/ptk_shell/shell.py#L1286) | 1286 | @intro fix intro not showing sometimes + display reasoning_content |
