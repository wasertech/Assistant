"""Tests for trace/storage foundations (Phase 0 + Phase 1).

Covers the source-level regressions (memory result key, recording wiring) and
the Phase 1 replacement of the v1 JSONL ``_log_interaction``: recording is
always-on and steps are written to the SQLite ``TraceStore``.
"""

import inspect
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

    def test_record_step_restores_full_output(self):
        """Trace storage keeps the full tool output, not the compressed one."""
        from assistant.agent import Orchestrator

        clean_src = inspect.getsource(Orchestrator._clean_message_for_storage)
        assert 'm.pop("_full_output")' in clean_src
        assert 'm.pop("_compressed", None)' in clean_src
        assert 'm.pop("_tokens", None)' in clean_src
        # _record_step routes every stored message (incl. tool_results) through it.
        step_src = inspect.getsource(Orchestrator._record_step)
        assert "_clean_message_for_storage" in step_src

    def test_trace_snapshot_before_context_compaction(self):
        from assistant.agent import Orchestrator

        source = inspect.getsource(Orchestrator.chat)
        # The trace snapshot must happen before _manage_context so compaction
        # shapes only the prompt, never the stored trace (Phase 5 contract).
        assert source.index("trace_messages = [dict(m) for m in run_messages]") < (
            source.index("self._manage_context(")
        )

    def test_config_exposes_context_soft_bound(self):
        from assistant import DEFAULT_CONFIG
        from assistant.config import Config

        assert DEFAULT_CONFIG["context"]["max_tool_output_in_context"] > 0
        cfg = Config(path="/nonexistent/path/config.toml")
        assert (
            cfg.max_tool_output_in_context
            == DEFAULT_CONFIG["context"]["max_tool_output_in_context"]
        )

    def test_config_exposes_traces_enabled(self):
        from assistant import DEFAULT_CONFIG
        from assistant.config import Config

        # Phase 1: on by default, explicit opt-out via traces.enabled.
        assert DEFAULT_CONFIG["traces"]["enabled"] is True
        cfg = Config(path="/nonexistent/path/config.toml")
        assert cfg.traces_enabled is True


class TestInitSession:
    """_init_session wires a conversation id in the SQLite trace store."""

    def _light_orchestrator(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator
        from assistant.traces.store import TraceStore

        monkeypatch.setattr(
            "assistant.agent.trace_store",
            TraceStore(db_path=str(tmp_path / "assistant.db")),
        )
        orch = object.__new__(Orchestrator)
        orch._cfg = SimpleNamespace(private_data_gathering_enabled=True)
        return orch

    def test_session_id_format_and_store_record(self, tmp_path, monkeypatch):
        from assistant.traces.store import TraceStore

        orch = self._light_orchestrator(tmp_path, monkeypatch)

        orch._init_session()

        assert re.fullmatch(
            r"conv_\d{8}_\d{6}_[a-z0-9]{6}", orch._conversation_id
        ), orch._conversation_id
        assert orch._step_counter == 0
        # A conversation row is created in the SQLite store (always-on).
        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        conv = store.get_conversation(orch._conversation_id)
        assert conv is not None
        assert conv.status == "active"

    def test_session_id_unique_across_calls(self, tmp_path, monkeypatch):
        orch = self._light_orchestrator(tmp_path, monkeypatch)

        orch._init_session()
        first = orch._conversation_id
        orch._init_session()
        second = orch._conversation_id

        assert first != second


class TestWiringGateRemoved:
    """Recording is on by default: the private_data_gathering gate is gone,
    replaced by the controllable ``traces.enabled`` switch."""

    def test_init_and_reset_call_init_session_without_gate(self):
        from assistant.agent import Orchestrator

        for method in (Orchestrator.__init__, Orchestrator.reset_session):
            source = inspect.getsource(method)
            assert "if self._cfg.private_data_gathering_enabled:" not in source
            assert "self._init_session()" in source

    def test_init_session_gates_on_traces_enabled(self):
        from assistant.agent import Orchestrator

        source = inspect.getsource(Orchestrator._init_session)
        assert "traces_enabled" in source

    def test_v1_jsonl_session_logging_removed(self):
        from assistant.agent import Orchestrator

        assert not hasattr(Orchestrator, "_init_session_logging")
        assert not hasattr(Orchestrator, "_conversation_file")
        assert not hasattr(Orchestrator, "_log_interaction")
