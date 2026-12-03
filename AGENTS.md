# Assitant: Repository Guidelines

You are Assistant. As this cohesive interface between the system and its users, you should help them describe the common shell environment so that the system, its users and their agents can cohexist in the same place. Do it in character.

## Project Overview

Assistant is a Python terminal AI assistant built on **xonsh**: it embeds an LLM agent inside an interactive shell so users can mix shell commands and natural language in one session. It supports multi-agent hand-offs, tool calls (shell, web search, memory), streaming Markdown display, and voice I/O (TTS/STT).

## Architecture & Data Flow

Request flow (one turn, end-to-end):

```
user input
  → assistant/ptk_shell/shell.py (AssistantShell — prompt_toolkit REPL)
      unrecognized command / syntax error → routed to the LLM
  → assistant/agent.py (Orchestrator.chat → Agent loop)
  → assistant/natural_language/interface.py (BaseProvider) + assistant/natural_language/providers/ (get_provider → Ollama/OpenAI/…)
  → assistant/tools.py (TOOL_REGISTRY: xonsh, web_search, memory_*) — executed mid-loop
  → events emitted via on_event(event_dict)  ← types: "status", "response_stream", …
  → shell renders: Rich Live panels, spinner, TTS karaoke (assistant/say/)
```

Key architectural patterns:

- **Provider abstraction** — providers inherit `BaseProvider` (`assistant/natural_language/interface.py`); resolved by id through `get_provider()` (`assistant/natural_language/providers/__init__.py`). Adding a provider = new subclass + id mapping, no core changes.
- **Event-driven UI** — `Orchestrator` never renders; it emits `event_dict`s and the shell consumes them. Keep this boundary: agent code emits, shell code displays.
- **Memory backends** — `SimpleJSONMemory` (`assistant/memory.py`) routes *global* scope to SQLite (`assistant/traces/store.py`, FTS5 + bm25) and *project* scope to TOML. Search supports `offset`/`max_chars`.
- **Config access** — always `get_config()` from `assistant/config.py` (deep-merges user TOML over `DEFAULT_CONFIG`); never read the TOML file directly.
- **Module placement** — before creating a new module, decide where it best belongs in the existing structure (`assistant/`, `xontrib/`, ...) and follow established conventions; if the right location is unclear, ask the user rather than guessing.
- **Models & agents** — `DEFAULT_CONFIG["model"]` maps agent name → model id; `DEFAULT_MODELS_BY_PROVIDER` lists fallback ids per provider (first entry is the default). The wizard (`setup_wizard.py`) reads these as autocomplete choices, so adding an id to the list makes it selectable. `DEFAULT_CONFIG["agent"]` maps agent id → `{name, model, description, instructions, tools}`.
- **Recommended local model** — **Ornith 1.5 (9B)** (`ornith-1.5-9b`, provider `ollama`, `think: true`, `reasoning_effort: "medium"`, `temperature: 0.7`). Small footprint, thinking enabled, conversational temperature. Recommended for fast, fluid local interactions; faster than the large Qwen/DeepSeek models while staying ~9B. Listed first in `DEFAULT_MODELS_BY_PROVIDER["ollama"]` and in the README config example.
- **Debug gating** — `_is_debug()` checks `DEBUG=true` env var; in the shell use `self.is_debug`. Debug logs MUST be gated this way.

## Key Directories

| Path | Purpose |
|:---|:---|
| `assistant/` | Core package: agent loop, config, memory, tools, display |
| `assistant/ptk_shell/` | Interactive shell (`shell.py`) + tool-box rendering (`toolbox.py`) |
| `assistant/natural_language/` | NL layer: provider abstraction + kernel directives protocol; `providers/` = concrete clients |
| `assistant/traces/` | SQLite trace store, FTS5 memory search, `traces` CLI command |
| `assistant/listen/`, `assistant/say/` | Thin wrappers around the **external** `listen` (STT) and `say` (TTS) packages |
| `xontrib/` | xonsh xontrib (`xontrib load assistant`) that swaps the inner `PromptToolkitShell` for `AssistantShell`; `xontrib_unload` restores it. Import errors are logged to `/tmp/assistant_xontrib_error.log` |
| `tests/` | pytest suite + root `conftest.py` fixtures |
| `.assistant/` | `xonsh-cheatsheet.md` (shell cheat sheet) |

## Development Commands

```bash
pip install -e .                      # editable install (use the project .venv)
make test                             # == .venv/bin/python -m pytest tests
.venv/bin/python -m pytest tests/test_display.py::TestDisplay::test_env  # single test
.venv/bin/assistant -n                  # skip intro — fast REPL for live/tmux drives
DEBUG=True .venv/bin/assistant -n       # same, with debug event logging
make release                          # python -m build + twine upload (CI/release only)
npx leasot --reporter markdown $(find assistant -name '*.py') > TODO.md   # regenerate TODO.md
```

Lint/format (config in `setup.cfg` / `pyproject.toml`):

```bash
flake8 assistant/                     # max-line-length = 180
black assistant/
isort assistant/                      # profile = "black"
```

## Code Conventions & Common Patterns

- **Python ≥3.8,<4**, 4-space indent, snake_case functions / PascalCase classes, type hints where practical.
- **Line length 180** (flake8); Black default formatting; isort black-profile.
- **Docstrings**: NumPy convention (pydocstyle); flake8 ignores most D-codes, keep them anyway.
- **Error handling**: specific exceptions, no bare `except` (except deliberate import guards in `xontrib/assistant.py` and `assistant/listen|say/__init__.py`).
- **No async framework** — threaded UI (Rich Live, TTS) rather than asyncio; the only asyncio is inside the external `say` package.
- **Display colors**: Rich ≥14.3.3 rejects plain `gray`/`grey` — use `dim`. All UI colors/styles go through `DisplayConfig` (`assistant/display.py`, `ASSISTANT_*` env vars); never hardcode Rich colors in new rendering code.
- **xonsh captured results**: `&&` chains evaluate captured output as a bool — empty-stdout commands are falsy and short-circuit. Use the `_CapturedResult` wrapper (bool = `returncode == 0`) in `assistant/tools.py`.
- **Rich Live cleanup**: always stop Live instances and join refresh threads (`_join_live` in `shell.py`); leaked `_RefreshThread`s outlive test scopes and produce zombie spinners.

 - **Module placement**: before creating a new module, decide the best existing location for it in the code (a dedicated subpackage or an existing one that owns the concern) — NEVER drop a bare module directly under the top-level `assistant/` package (e.g. `assistant/foo.py`) unless no subpackage fits. If unsure where it belongs, ask the user. Placing a module under `assistant/` also forces a `setup.py` `packaged_modules` entry, so prefer an existing subpackage.
- **User's commented-out code**: NEVER delete or modify user-authored commented-out code without explicit approval. When adding live functionality alongside it (e.g. a live CLI arg next to a commented-out one), keep the comment verbatim and offer cleanup at the end of the task, only if approved.

## Language & Publication Docs

- **English by default** — all commit messages and internal documents intended for publication MUST be written in English unless explicitly stated otherwise. This includes but is not limited to `README.md`, `PR.md`, `RELEASE.md`, and `ISSUE.md`. The rule exists for accessibility; internationalisation/localisation can be added later on demand via [Translator](https://github.com/wasertech/Translator).

## Important Files

| File | Role |
|:---|:---|
| `setup.py` | **Packaging authority**: `packaged_modules` list, deps, entry points (`assistant` console script, `assistant` xontrib) |
| `assistant/entry_points/run_assistant.py` | Console-script entry point |
| `assistant/main.py` | Bootstrap + mode dispatcher (`XonshMode`) |
| `assistant/agent.py` | `Agent` + `Orchestrator`: LLM loop, tool execution, thinking-loop detection, compaction |
| `assistant/config.py` | `DEFAULT_CONFIG`, `get_config()`, config accessors |
| `assistant/display.py` | `DisplayConfig` — all `ASSISTANT_*` display settings |
| `assistant/ptk_shell/shell.py` | `AssistantShell` — the interactive REPL, event consumption, idle reflection timer |
| `assistant/shell/core/builtin/util/` | `assistant` and `clear` builtins, `traces` command, `expand_envvars` |
| `assistant/setup_wizard.py` | Interactive config wizard (primary discovery path for new options) |
| `conftest.py` | Root pytest fixtures (leaked-Live teardown) |
| `Makefile` | `test` / `tests` / `release` targets; venv-aware `PYTHON` |
| `.gitlab-ci.yml` | CI pipeline |

## Runtime/Tooling Preferences

- **Always use the project virtualenv**: `.venv/bin/python` / `.venv/bin/python -m pytest`. System Python breaks xonsh module imports.
- **Packaging gotcha (release-breaking)**: `setup.py` uses an **explicit** `packaged_modules` list — package discovery is NOT automatic. **Any new subdirectory under `assistant/` (e.g. `assistant/foo/`) MUST be added to `packaged_modules` in `setup.py`**, otherwise the wheel/editable install silently omits it and the release breaks at runtime. Current list: `assistant`, `assistant.ptk_shell`, `assistant.say`, `assistant.listen`, `assistant.entry_points`, `assistant.natural_language`, `assistant.natural_language.providers`, `assistant.natural_language.kernel`, `assistant.natural_language.kernel.directives`, `assistant.traces`, `xontrib`.
- **Voice deps are external**: `listen` (STT) and `say` (TTS) are separate repositories — install via their own requirements; `assistant/listen|say` are only import wrappers. Tests mock these imports.
- **CI**: GitLab (`.gitlab-ci.yml`); releases via `make release` (build + twine).

## Testing & QA

- **Framework**: pytest (plus some unittest-style tests); run with `make test` or `.venv/bin/python -m pytest tests`.
- **No coverage gate** — but new behavior ships with a test file (e.g. `tests/test_display.py`, `tests/test_thinking_loop.py`, `tests/test_compaction.py`); follow that convention.
- **XSH isolation**: tests that touch `xonsh.built_ins.XSH` must back up/restore it (see `_cleanup_xsh` in `tests/test_startup_performance.py`) — background threads otherwise crash on teardown.
- **Live cleanup**: the root `conftest.py` autouse fixture stops leaked `rich.live.Live` threads; if you add Live usage in tests, stop it explicitly.
- **Integration over mocks where cheap**: `tests/test_tts_streaming.py` exercises real code paths (e.g. `_strip_markdown`) without mocks — prefer this for pure logic.
- **External modules mocked**: `listen`/`say` imports are mocked in tests so the suite runs without the voice repos installed.
- **Never print debug statements** if `$DEBUG` is not set to `True`.
- **Always use the user config in _~/.assistant/config.toml_ to select a model**, if you need a model to test assistant. Don't choose yourself a random provider and model. Use either configured agents' model `orchestrator` (if present) or `assistant`. Those should be set by the user themself for such purposes. If config is missing, explain to the user and ask them to run `assistant config` and set at least one agent with a model.