### TODOs
| Filename | line # | TODO |
|:------|:------:|:------|
| [assistant/main.py](assistant/main.py#L355) | 355 | Skips assistant xontrib. |
| [assistant/__init__.py](assistant/__init__.py#L45) | 45 | improve prompts to improve conversation flow for agents. (act as one, understand xonsh repl properly) |

### Features
- [ ] Améliorer la mémoire et la compaction du contexte
- [ ] Améliorer la prediction
- [ ] Corriger l'historique des commande (dans la prompt)
- [ ] Corriger et améliorer la commande built in config
- [ ] Faire une commande built-in mcp/acp pour lancer un serveur mcp/acp Assistant pour laisser d'autres agent les utiliser.
- [ ] Fix intro (not showing sometimes) + missing display reasoning_content
- [ ] create a cmd_search tool and builtin cmd that allows to search for commands index with help and docs (skills-like for xonsh)
- [ ] automatic ./.Assistant.md file generation and loading for the current directory at the start of a new session or dir change.