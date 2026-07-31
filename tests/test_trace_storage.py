"""Tests for trace/storage foundations (Phase 0).

Covers the source-level regressions (memory result key, session logging gating)
and the v1 ``_log_interaction`` form, which stays unwired in Phase 0.
"""

import inspect
import json
import os
import re
from types import SimpleNamespace


class TestSourceRegressions:
    """Source inspection locks the memory key fixes in place."""

    def test_chat_reads_content_key_from_memory_results(self):
        from assistant.agent import Orchestrator

        source = inspect.getsource(Orchestrator.chat)
        assert "e['content']" in source
        assert "e['memory']" not in source

    def test_memory_fn_reads_content_key(self):
        from assistant.builtin_cmds import memory_fn

        source = inspect.getsource(memory_fn)
        assert 'entry.get("content", "")' in source
        assert 'entry.get("memory"' not in source

    def test_cleanup_history_for_storage_removed(self):
        from assistant.agent import Orchestrator

        assert not hasattr(Orchestrator, "_cleanup_history_for_storage")
        assert "_cleanup_history_for_storage" not in inspect.getsource(
            Orchestrator.chat
        )

    def test_soft_bound_uses_compress_tool_output(self):
        """The context soft bound compresses oversized tool results (rtk-like)."""
        from assistant.agent import Orchestrator

        source = inspect.getsource(Orchestrator._process_tool_calls)
        assert "compress_tool_output" in source
        assert "max_tool_output_in_context" in source
        assert "_full_output" in source

    def test_log_interaction_restores_full_output(self):
        """Trace storage keeps the full tool output, not the compressed one."""
        from assistant.agent import Orchestrator

        source = inspect.getsource(Orchestrator._log_interaction)
        assert 'm.pop("_full_output")' in source
        assert 'm.pop("_compressed", None)' in source

    def test_config_exposes_context_soft_bound(self):
        from assistant import DEFAULT_CONFIG
        from assistant.config import Config

        assert DEFAULT_CONFIG["context"]["max_tool_output_in_context"] > 0
        cfg = Config(path="/nonexistent/path/config.toml")
        assert cfg.max_tool_output_in_context == DEFAULT_CONFIG["context"][
            "max_tool_output_in_context"
        ]


class TestInitSessionLogging:
    """_init_session_logging wires a session id + conversation file path."""

    def _light_orchestrator(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator

        monkeypatch.setattr("assistant.agent.ASSISTANT_PATH", str(tmp_path))
        orch = object.__new__(Orchestrator)
        orch._cfg = SimpleNamespace(private_data_gathering_enabled=True)
        return orch

    def test_session_id_format_and_file_creation(self, tmp_path, monkeypatch):
        orch = self._light_orchestrator(tmp_path, monkeypatch)

        orch._init_session_logging()

        assert re.fullmatch(
            r"conv_\d{8}_\d{6}_[a-z0-9]{6}", orch._session_id
        ), orch._session_id
        expected_path = os.path.join(
            tmp_path, "data", "conversations", f"{orch._session_id}.jsonl"
        )
        assert orch._conversation_file == expected_path
        # The conversations data dir is created; the jsonl is written on first use.
        assert os.path.isdir(os.path.join(tmp_path, "data", "conversations"))

    def test_session_id_unique_across_calls(self, tmp_path, monkeypatch):
        orch = self._light_orchestrator(tmp_path, monkeypatch)

        orch._init_session_logging()
        first = orch._session_id
        orch._init_session_logging()
        second = orch._session_id

        assert first != second

    def test_init_and_reset_gate_on_private_data_gathering(self):
        from assistant.agent import Orchestrator

        for method in (Orchestrator.__init__, Orchestrator.reset_session):
            source = inspect.getsource(method)
            assert "if self._cfg.private_data_gathering_enabled:" in source
            assert "self._init_session_logging()" in source


class TestLogInteractionV1:
    """The v1 _log_interaction form (kept unwired in Phase 0) writes full JSONL."""

    def _make_response(self):
        usage = SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15)
        return SimpleNamespace(
            id="chatcmpl-test-1",
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(role="assistant", content="hello there"),
                    finish_reason="stop",
                )
            ],
            usage=usage,
            model="qwen3.5:latest",
            created=1234567890,
        )

    def _call_log_interaction(self, orch, kwargs, run_messages):
        orch._log_interaction(kwargs, run_messages, self._make_response())

    def test_writes_full_messages_and_response_fields(self, tmp_path):
        from assistant.agent import Orchestrator

        log_file = tmp_path / "conv_test.jsonl"
        orch = object.__new__(Orchestrator)
        orch._conversation_file = str(log_file)

        long_tool_output = "x" * 5000
        kwargs = {
            "model": "qwen3.5:latest",
            "temperature": 0.1,
            "tools": [{"type": "function", "function": {"name": "xonsh"}}],
        }
        run_messages = [
            {"role": "user", "content": "run something"},
            {
                "role": "tool",
                "tool_call_id": "call_abc123",
                "name": "xonsh",
                "content": long_tool_output,
            },
        ]

        self._call_log_interaction(orch, kwargs, run_messages)

        assert log_file.exists()
        lines = log_file.read_text().splitlines()
        assert len(lines) == 1
        entry = json.loads(lines[0])

        # request_args are preserved, including the full untruncated messages.
        assert entry["request_args"]["model"] == "qwen3.5:latest"
        assert entry["request_args"]["temperature"] == 0.1
        assert entry["request_args"]["tools"] == kwargs["tools"]
        assert entry["request_args"]["messages"] == run_messages
        tool_msg = entry["request_args"]["messages"][1]
        assert tool_msg["content"] == long_tool_output
        assert len(tool_msg["content"]) == 5000

        # response fields are captured.
        response = entry["response"]
        assert response["id"] == "chatcmpl-test-1"
        assert response["choices"][0]["message"]["role"] == "assistant"
        assert response["choices"][0]["message"]["content"] == "hello there"
        assert response["choices"][0]["finish_reason"] == "stop"
        assert response["usage"] == {
            "prompt_tokens": 10,
            "completion_tokens": 5,
            "total_tokens": 15,
        }
        assert response["model"] == "qwen3.5:latest"
        assert response["created"] == 1234567890

    def test_append_writes_one_line_per_call(self, tmp_path):
        from assistant.agent import Orchestrator

        log_file = tmp_path / "conv_test.jsonl"
        orch = object.__new__(Orchestrator)
        orch._conversation_file = str(log_file)

        kwargs = {"model": "qwen3.5:latest", "temperature": 0.1, "tools": None}
        run_messages = [
            {"role": "user", "content": "first"},
            {"role": "user", "content": "second"},
        ]

        self._call_log_interaction(orch, kwargs, run_messages)
        self._call_log_interaction(orch, kwargs, run_messages)

        lines = log_file.read_text().splitlines()
        assert len(lines) == 2
        for line in lines:
            entry = json.loads(line)
            assert entry["request_args"]["messages"] == run_messages
