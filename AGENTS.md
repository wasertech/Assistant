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

## Note on External Modules
The following modules depend on external repositories:
- **listen/** - Audio listening functionality (separate repository)
- **say/** - TTS voice output functionality (separate repository). Tests mock these imports to run without the full module installed.