# `.assistant/` — local reference & working docs for Assistant

Hidden directory at the repo root holding local reference material and working
documents for the Assistant project. (Not to be confused with `~/.assistant/`,
which is the *runtime* config/data dir.) Its contents evolve with the work in
progress, so they are mostly **untracked** — committed only when intentional.

## Files

| File | Purpose | Committable? |
|:-----|:--------|:------------:|
| `README.md` | This file — describes the directory's utility to Assistant. | `True` |
| `cheatsheet.xsh` | Executable xonsh script: fetches the upstream [xonsh-cheatsheet](https://github.com/anki-code/xonsh-cheatsheet) README and prints it to stdout — run `./.assistant/cheatsheet.xsh`, or refresh the local copy with `./.assistant/cheatsheet.xsh > xonsh-cheatsheet.md`. | yes |
| `.keep` | Empty marker so the directory stays tracked even if every other file is removed. | `True` |
| `xonsh-cheatsheet.md` | Local copy of the xonsh cheatsheet — reference for the shell syntax Assistant builds on. Regenerate with `cheatsheet.xsh`. | `False` (gitignored, evolves) |
| `neo-meta-shell.md` | neo-meta-shell spec — the §5 communication protocol implemented in this project. | `False` (commit manually if it should stay in the tree) |

## Git policy

`.assistant/*.md` is gitignored by default (see `.gitignore`); only explicitly
negated files (`README.md`) are committable, anything else needs `git add -f`.
Non-`.md` tooling like `cheatsheet.xsh` is committable as-is.

## Update Policy

[This file](./README.md) should be keep updated.