"""Shared fixtures for assistant tests."""

import sys
import os

# Add the Say module to the path so tests can import it
_say_src = os.path.join(os.path.dirname(__file__), "..", "..", "Say", "src")
if os.path.isdir(_say_src) and _say_src not in sys.path:
    sys.path.insert(0, _say_src)

# Import operators early to trigger class-level Execer.parse patching
# before any .xsh files are compiled by pytest-xonsh.
import assistant.shell.core.interface.user.prompt.toolkit.operators  # noqa: E402


def _inject_assistant_symbols():
    """Inject mocked _assistant_call and Message into xonsh module namespace for .xsh tests.

    pytest-xonsh imports .xsh files via Python's importlib.import_module(), which triggers
    xonsh's XonshImportHook. The hook creates a module with an empty __dict__ and executes
    the compiled code in that namespace. We patch create_module() to inject mocked symbols
    into the module's __dict__ before execution happens, preventing actual LLM calls during
    test collection/execution.
    """
    try:
        from unittest.mock import MagicMock

        from assistant.shell.core.interface.user.prompt.toolkit.operators import Message

        import xonsh.imphooks as xi

        mock_assistant_call = MagicMock(return_value=Message(content="Mocked response"))

        original_create_module = xi.XonshImportHook.create_module

        def patched_create_module(self, spec):
            mod = original_create_module(self, spec)
            filename = getattr(mod, "__file__", None)
            if filename and filename.endswith(".xsh"):
                mod.__dict__["_assistant_call"] = mock_assistant_call
                mod.__dict__["Message"] = Message
            return mod

        xi.XonshImportHook.create_module = patched_create_module
    except Exception:
        pass


_inject_assistant_symbols()

import os
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture()
def temp_config_file():
    """Create a temporary config file with minimal valid TOML content.

    Yields the path to the temp file and cleans it up after the test.
    """
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".toml", delete=False, encoding="utf-8"
    ) as f:
        f.write("[provider]\n")
        f.write("  [provider.ollama]\n")
        f.write('    endpoint = "http://localhost:11434/v1"\n')
        f.write('    credential = "test-key"\n')
        temp_path = f.name

    try:
        yield temp_path
    finally:
        os.unlink(temp_path)


@pytest.fixture()
def empty_config_file():
    """Create a temporary empty config file.

    Yields the path to the temp file and cleans it up after the test.
    """
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".toml", delete=False, encoding="utf-8"
    ) as f:
        temp_path = f.name

    try:
        yield temp_path
    finally:
        os.unlink(temp_path)


@pytest.fixture()
def complex_config_file():
    """Create a temporary config file with all sections.

    Yields the path to the temp file and cleans it up after the test.
    """
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".toml", delete=False, encoding="utf-8"
    ) as f:
        f.write("[provider]\n")
        f.write("  [provider.ollama]\n")
        f.write('    endpoint = "http://localhost:11434/v1"\n')
        f.write('    credential = "keyring:ollama-key"\n')
        f.write("\n")
        f.write("[model]\n")
        f.write("  [model.qwen]\n")
        f.write('    id = "qwen3.5:latest"\n')
        f.write('    name = "Qwen 3.5 (9B)"\n')
        f.write('    provider = "ollama"\n')
        f.write("    context_length = 256000\n")
        f.write("    think = true\n")
        f.write("    temperature = 0.2\n")
        f.write("    max_token = 4096\n")
        f.write("\n")
        f.write("[agent]\n")
        f.write("  [agent.orchestrator]\n")
        f.write('    name = "Orchestrator"\n')
        f.write('    model = "qwen"\n')
        f.write('    description = "Main orchestrator"\n')
        f.write("\n")
        f.write("[web_search]\n")
        f.write("  enabled = true\n")
        f.write('  searxng_url = "http://localhost:8888"\n')
        f.write("\n")
        f.write("[completion]\n")
        f.write("  enabled = false\n")
        f.write("\n")
        f.write("[execution]\n")
        f.write("  max_turns = 100\n")
        f.write("  temperature = 0.5\n")
        f.write("  max_command_output_length = 20000\n")
        f.write("  command_timeout = 300\n")
        f.write("\n")
        f.write("[memory]\n")
        f.write("  enabled = true\n")
        f.write("  max_entries = 500\n")
        f.write("\n")
        f.write("[private_data_gathering]\n")
        f.write("  enabled = true\n")
        f.write("\n")
        f.write("[context]\n")
        f.write("  compaction_threshold = 0.9\n")
        f.write("  sliding_window_first = 5\n")
        f.write("  sliding_window_last = 10\n")
        f.write("  use_summarization = false\n")
        temp_path = f.name

    try:
        yield temp_path
    finally:
        os.unlink(temp_path)


@pytest.fixture()
def mock_xsh_env():
    """Mock the xonsh session environment."""
    with patch("assistant.utils.XSH") as mock_xsh:
        mock_env = {"XONSH_DEBUG": False}
        mock_xsh.env = mock_env
        mock_xsh.shell = None
        yield mock_xsh


@pytest.fixture()
def sample_messages():
    """Provide sample messages for token counting tests."""
    return [
        {"role": "user", "content": "Hello, how are you?"},
        {
            "role": "assistant",
            "content": "I'm doing well, thank you for asking!",
            "tool_calls": [
                {
                    "function": {
                        "name": "execute",
                        "arguments": '{"code": "ls -la"}',
                    }
                }
            ],
        },
        {"role": "user", "content": ""},
    ]
