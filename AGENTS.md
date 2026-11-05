# Agent Guidelines for Assistant Project

## Build/Lint/Test Commands
- **Test all**: `make test` (runs unittest + pytest)
- **Test single**: `python -m pytest tests/test_filename.py::TestClass::test_method`
- **Lint**: `flake8 assistant/`
- **Format**: `black assistant/`
- **Sort imports**: `isort assistant/`
- **Type check**: `mypy assistant/`
- **Build**: `python -m build`

## Code Style Guidelines
- **Formatting**: Black with default settings
- **Imports**: isort with black profile, src_paths=["assistant"]
- **Line length**: 180 characters (flake8)
- **Indentation**: 4 spaces (Python standard)
- **Encoding**: UTF-8, LF line endings
- **Docstrings**: NumPy convention (pydocstyle)
- **Naming**: snake_case for functions/variables, PascalCase for classes
- **Error handling**: Use specific exceptions, avoid bare except
- **Types**: Use type hints where possible, mypy for checking
- **Trailing whitespace**: Trimmed automatically
- **Final newlines**: Required in all files
- When adding debug logs, make sure to only show them if the DEBUG env var is set to true. If you work inside AssistantShell you can use self.is_debug as a shortcut for that.

## Project Structure
- Main package: `assistant/`
- Tests: `tests/` with pytest/unittest
- Cheat-Sheet for Xonsh: `.assistant/xonsh-cheatsheet.md`

## Dependencies
- Core: Listed in setup.py
- Test: pytest, xonsh (requirements_test.txt)
- Build: setuptools, wheel
- External Modules: `listen/` and `say/` are separate projects in their own repos. Install them separately via their respective repo requirements.

## Testing Interactive Mode
- **Interactive shell**: `script -q -c "python -m assistant" /dev/null` — runs assistant in a pseudo-terminal, captures all output including Rich/Live rendering and prompt_toolkit ANSI codes. Use `timeout` to prevent hanging: `timeout 15 script -q -c "python -m assistant" /dev/null`. The output shows spinner → markdown streaming → TTS karaoke → final markdown response → prompt.
- **Single command**: `python -m assistant -c "echo hello"` — fast path, no interactive shell.
- **No intro**: `python -m assistant -n` — skips the intro message (model warmup).
- **tmux interactive test**: Use the `tmux-assistant-test` skill for real terminal testing. Launch a tmux session, load the xontrib, send input, and verify the prompt cycle completes. This is the only way to truly validate interactive behavior (Rich Live rendering, prompt_toolkit cycles, NLP routing, single-quote SyntaxError handling). Example: `tmux_test_run syntax "T'es la?"`

## Xontrib Interactive Testing
- The xontrib (`xontrib/assistant.py`) loads Assistant as a proper xonsh xontrib via `xontrib load assistant`.
- It replaces the inner `PromptToolkitShell` with `AssistantShell` and monkey-patches the running cmdloop to delegate methods (push, default, singleline, precmd, emptyline, reset_buffer) and attributes (prompter, key_bindings, _key_bindings_merge, is_debug, is_speaking, etc.) to the new shell.
- The monkey-patching is wrapped in try/except to handle test mocks gracefully.
- **Test xontrib load**: `tmux_test_run xontrib "xontrib load assistant"` then `tmux_test_run syntax "T'es la?"` to verify NLP routing.
- **Test shell commands**: `tmux_test_run shell "echo hello"` then `tmux_test_run shell "ls /tmp"` to verify shell commands still work.
- **Test single-quote SyntaxError**: `tmux_test_run syntax "c'est quoi?"` to verify SyntaxError → NLP routing.
- **Test xontrib unload**: `tmux_test_run xontrib "xontrib unload assistant"` to verify cleanup.

## Note on External Modules
The following modules depend on external repositories:
- **listen/** - Audio listening functionality (separate repository)
- **say/** - TTS voice output functionality (separate repository). Tests mock these imports to run without the full module installed.
- NEVER pip install with --break-system-packages! Use the setup virtual environment.

## Adding Config Options

When adding a new user-facing config option, register it in **all three** places so it is discoverable and consistent:

1. **Defaults** — add the key to `DEFAULT_CONFIG["<section>"]` in `assistant/__init__.py`.
2. **Accessor** — add a `@property` in `assistant/config.py` that reads `raw["<section>"]["<key>"]` with the default from `DEFAULT_CONFIG`.
3. **Wizard** — surface the option in the setup wizard (`assistant/setup_wizard.py`) under the matching section (e.g. `[context]` options go in `manage_context` → "Context Settings"). The generic `config <section> <key> [value]` subcommand (`assistant/builtin_cmds.py`) is a fallback, but the wizard is the primary discovery path — do not skip it.

Group related options into a section (e.g. "Context Settings" for `[context]`, "Execution Settings" for `[execution]`).

## Display Settings (`ASSISTANT_*` Environment Variables)

Assistant exposes display settings as `ASSISTANT_*` environment variables, mirroring
the `XONSH_*` convention. Users set these in their shell (e.g. `~/.xonshrc`) to
customize the terminal UI without editing code or config files.

### Current Variables

| Variable | Default | Description |
|:---------|:--------|:------------|
| `ASSISTANT_SHELL_COLOR` | `yellow` | Border/title color for shell (xonsh) tool boxes |
| `ASSISTANT_WEB_COLOR` | `blue` | Border/title color for web search boxes |
| `ASSISTANT_MEMORY_COLOR` | `magenta` | Border/title color for memory tool boxes |
| `ASSISTANT_HANDOFF_COLOR` | `cyan` | Border/title color for agent handoff boxes |
| `ASSISTANT_ERROR_COLOR` | `red` | Border color for error states |
| `ASSISTANT_OK_COLOR` | `green` | Border color for successful states |
| `ASSISTANT_QUERY_STYLE` | `italic green` | Rich style for user query text |
| `ASSISTANT_RESPONSE_STYLE` | `italic dim` | Rich style for assistant response text |
| `ASSISTANT_THINKING_STYLE` | `italic dim` | Rich style for thinking/reasoning text |
| `ASSISTANT_STREAMING_STYLE` | `dim` | Rich style for streaming (in-progress) content |

### Adding New Variables

1. Add the variable to `assistant/display.py` in the `DisplayConfig.__init__` method.
2. Use `get_display_config()` in `shell.py` (or other rendering code) to read the value.
3. Document the variable in the table above.
4. The variable name SHOULD be descriptive and follow the `ASSISTANT_<SETTING>` pattern.

### Example Usage

```python
from assistant.display import get_display_config

dc = get_display_config()
color = dc.shell_color  # "yellow" or user's custom value
style = dc.thinking_style  # "italic dim" or user's custom value
```

### Runtime Changes

Users can change these at runtime in xonsh:

```python
$ASSISTANT_SHELL_COLOR = "blue"
from assistant.display import reset_display_config
reset_display_config()  # Force re-read of environment variables
```
