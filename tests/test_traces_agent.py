"""Tests for the agent-side tracing wiring: Orchestrator._record_step writes.

Covers the SQLite step (privacy stripping, execution classification, restricted
response_meta, XSH.history mirror), the always-on session wiring replacing the v1
JSONL form, and source-level regressions.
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

    def test_interact_memory_reads_content_key(self):
        from assistant.shell.core.builtin.util import interact_memory

        source = inspect.getsource(interact_memory)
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
        # shapes only the prompt, never the stored trace (compaction must shape only the prompt).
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

        # Recording is on by default, explicit opt-out via traces.enabled.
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


class TestRecordStep:
    """_record_step writes one SQLite Step per API call (always-on)."""

    def _orchestrator(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator
        from assistant.traces.store import TraceStore

        # Inject a temp trace store before the orchestrator uses it.
        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        monkeypatch.setattr("assistant.agent.trace_store", store)
        # Isolate the xonsh-history mirror: _record_step calls append_step, whose
        # history=None fallback resolves to XSH.history (the REAL user sqlite when a
        # prior test loaded XSH). Patch it so these fixture steps never leak into the
        # user's actual history.
        monkeypatch.setattr("assistant.history.append_step", lambda step: None)

        orch = Orchestrator(on_event=lambda e: None)
        # Fresh conversation regardless of what __init__ did with the real config.
        orch._init_session()
        return orch

    def test_writes_step_and_strips_private_keys(self, tmp_path, monkeypatch):
        from assistant.traces.store import TraceStore

        orch = self._orchestrator(tmp_path, monkeypatch)
        agent = SimpleNamespace(model_name="qwen3.5:latest")
        kwargs = {"model": "qwen3.5:latest", "temperature": 0.1, "tools": None}
        run_messages = [
            {"role": "user", "content": "run something", "_tokens": 7},
            {
                "role": "tool",
                "tool_call_id": "call_abc123",
                "name": "xonsh",
                "content": "compressed...",
                "_full_output": "x" * 5000,
                "_compressed": True,
                "_tokens": 3,
            },
        ]
        response_meta = {
            "id": "chatcmpl-1",
            "model": "qwen3.5:latest",
            "finish_reason": "stop",
            "usage": None,
            "content": "hello there",
            "reasoning": "thinking...",
            "tool_calls": [],
        }

        orch._record_step(agent, kwargs, run_messages, response_meta, [])

        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        steps = store.list_steps(orch._conversation_id)
        assert len(steps) == 1
        step = steps[0]
        assert step.step == 1
        assert step.status == "ok"
        assert step.execution == "nlp"
        assert step.model == "qwen3.5:latest"
        assert step.user_msg == {"role": "user", "content": "run something"}
        assert step.assistant["content"] == "hello there"
        assert step.assistant["reasoning"] == "thinking..."
        assert step.tokens is None  # streaming usage absent -> fallback

        tool_msg = [m for m in step.messages if m.get("name") == "xonsh"][0]
        # Full output restored, private context-only keys stripped.
        assert tool_msg["content"] == "x" * 5000
        assert "_full_output" not in tool_msg
        assert "_compressed" not in tool_msg
        assert "_tokens" not in tool_msg
        # Step counter increments per call.
        orch._record_step(agent, kwargs, run_messages, response_meta, [])
        assert orch._step_counter == 2

    def test_triggered_routing_skips_history_mirror(self, tmp_path, monkeypatch):
        """A shell-failure routing (``_nlp_trigger`` set) must NOT mirror into xonsh
        history — the failed command is already recorded by the shell's own
        ``_append_history``. A prose routing (no trigger) still mirrors what the
        user typed."""
        orch = self._orchestrator(tmp_path, monkeypatch)

        calls = []
        # Override the helper's no-op mirror with a spy to observe the call.
        monkeypatch.setattr("assistant.history.append_step", lambda step: calls.append(step))

        agent = SimpleNamespace(model_name="qwen3.5:latest")
        kwargs = {"model": "qwen3.5:latest", "temperature": 0.1, "tools": None}
        meta = {"id": "c1", "model": "qwen3.5:latest", "finish_reason": "stop", "usage": None, "content": "ok"}

        # Triggered routing (shell failure): mirror must be skipped.
        orch._nlp_trigger = "Command returned non-zero exit code 2"
        orch._record_step(agent, kwargs, [{"role": "user", "content": "make tests"}], meta, [])
        assert calls == [], "triggered routing must not mirror into xonsh history"

        # Prose routing (no trigger): mirror must run.
        orch._nlp_trigger = None
        orch._record_step(agent, kwargs, [{"role": "user", "content": "what is a pipe"}], meta, [])
        assert len(calls) == 1, "prose routing must mirror into xonsh history"

    def test_tool_calls_classify_execution_and_keep_tool_results(
        self, tmp_path, monkeypatch
    ):
        from assistant.traces.store import TraceStore

        orch = self._orchestrator(tmp_path, monkeypatch)
        agent = SimpleNamespace(model_name="qwen3.5:latest")
        kwargs = {"model": "qwen3.5:latest", "temperature": 0.1, "tools": None}
        run_messages = [{"role": "user", "content": "list files"}]
        response_meta = {
            "id": "chatcmpl-2",
            "model": "qwen3.5:latest",
            "finish_reason": "tool_calls",
            "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
            "content": "",
            "reasoning": "",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "execute", "arguments": '{"code": "ls"}'},
                }
            ],
        }
        tool_results = [
            {
                "role": "tool",
                "tool_call_id": "call_1",
                "name": "execute",
                "content": "file1",
            }
        ]

        orch._record_step(agent, kwargs, run_messages, response_meta, tool_results)

        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        step = store.get_step(orch._conversation_id, 1)
        assert step.execution == "xonsh"
        assert step.assistant["tool_calls"][0]["function"]["name"] == "execute"
        assert step.tool_results == tool_results
        assert step.tokens == {
            "prompt_tokens": 5,
            "completion_tokens": 2,
            "total_tokens": 7,
        }

    def test_recording_is_enabled_by_default(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator

        orch = self._orchestrator(tmp_path, monkeypatch)
        assert orch._traces_ok is True
        agent = SimpleNamespace(model_name="m")
        kwargs = {"model": "m", "tools": None}
        response_meta = {
            "content": "hi",
            "reasoning": "",
            "tool_calls": [],
            "usage": None,
        }

        orch._record_step(
            agent, kwargs, [{"role": "user", "content": "hi"}], response_meta, []
        )

        # A step row exists even though the v1 private_data_gathering gate would
        # have been False. The switch is now traces.enabled (default true).
        from assistant.traces.store import TraceStore

        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        assert len(store.list_steps(orch._conversation_id)) == 1
        # And the source no longer contains the old gate.
        source = inspect.getsource(Orchestrator.__init__)
        assert "if self._cfg.private_data_gathering_enabled:" not in source

    def test_recording_disabled_when_traces_enabled_false(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator
        from assistant.traces.store import TraceStore

        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        monkeypatch.setattr("assistant.agent.trace_store", store)
        orch = object.__new__(Orchestrator)
        orch._cfg = SimpleNamespace(traces_enabled=False)

        orch._init_session()

        assert orch._traces_ok is False
        assert orch._conversation_id is None
        # No conversation row is created when traces are disabled.
        assert store.list_conversations(limit=10) == []

    def test_degraded_mode_short_circuits_recording(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator
        from assistant.traces.store import TraceStore

        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        monkeypatch.setattr("assistant.agent.trace_store", store)

        def boom(subject=None):
            raise RuntimeError("db down")

        monkeypatch.setattr(store, "init_conversation", boom)
        orch = object.__new__(Orchestrator)
        orch._cfg = SimpleNamespace(traces_enabled=True)
        orch._is_debug = lambda: False

        orch._init_session()

        assert orch._traces_ok is False
        assert orch._conversation_id is not None  # fallback id kept for identity
        # _record_step is a no-op in degraded mode: no FK crash, no rows.
        agent = SimpleNamespace(model_name="m")
        orch._record_step(
            agent,
            {"model": "m", "tools": None},
            [{"role": "user", "content": "hi"}],
            {"content": "hi", "reasoning": "", "tool_calls": [], "usage": None},
            [],
        )
        assert store.list_conversations(limit=10) == []


class TestRecordStepResponseMeta:
    def _orchestrator(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator
        from assistant.traces.store import TraceStore

        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        monkeypatch.setattr("assistant.agent.trace_store", store)
        # Isolate the xonsh-history mirror (see TestRecordStep._orchestrator).
        monkeypatch.setattr("assistant.history.append_step", lambda step: None)
        orch = Orchestrator(on_event=lambda e: None)
        orch._init_session()
        return orch

    def test_record_step_mirrors_to_xonsh_history(self, tmp_path, monkeypatch):
        from types import SimpleNamespace

        from assistant.agent import Orchestrator
        from assistant.traces.store import TraceStore

        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        monkeypatch.setattr("assistant.agent.trace_store", store)
        calls = []
        monkeypatch.setattr(
            "assistant.history.append_step", lambda step: calls.append(step)
        )
        orch = Orchestrator(on_event=lambda e: None)
        orch._init_session()
        agent = SimpleNamespace(model_name="qwen3.5:latest")
        kwargs = {"model": "qwen3.5:latest", "temperature": 0.7, "tools": None}
        response_meta = {
            "id": "chatcmpl-42",
            "model": "qwen3.5:latest",
            "finish_reason": "stop",
            "usage": None,
            "content": "hello",
            "reasoning": "thinking",
            "tool_calls": [],
        }

        orch._record_step(
            agent, kwargs, [{"role": "user", "content": "hi"}], response_meta, []
        )

        # The step is both stored in SQLite and mirrored into XSH.history.
        assert len(calls) == 1
        assert calls[0].step == 1
        assert calls[0].conversation_id == orch._conversation_id

    def test_response_meta_stored_restricted(self, tmp_path, monkeypatch):
        from types import SimpleNamespace

        from assistant.traces.store import TraceStore

        orch = self._orchestrator(tmp_path, monkeypatch)
        agent = SimpleNamespace(model_name="qwen3.5:latest")
        kwargs = {"model": "qwen3.5:latest", "temperature": 0.7, "tools": None}
        response_meta = {
            "id": "chatcmpl-42",
            "model": "qwen3.5:latest",
            "finish_reason": "stop",
            "usage": None,
            "content": "hello",
            "reasoning": "thinking",
            "tool_calls": [],
        }

        orch._record_step(
            agent, kwargs, [{"role": "user", "content": "hi"}], response_meta, []
        )

        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        step = store.get_step(orch._conversation_id, 1)
        assert step.response_meta == {
            "id": "chatcmpl-42",
            "model": "qwen3.5:latest",
            "finish_reason": "stop",
            "temperature": 0.7,
        }
        # content/reasoning/tool_calls never leak into response_meta.
        assert "content" not in step.response_meta
        assert "reasoning" not in step.response_meta
        assert "tool_calls" not in step.response_meta


class TestToolDisplayName:
    """_get_tool_display_name renders the tool_command panel label."""

    def _orchestrator(self):
        from assistant.agent import Orchestrator

        return object.__new__(Orchestrator)

    def test_memory_search_shows_query(self):
        orch = self._orchestrator()
        assert (
            orch._get_tool_display_name("memory_search", {"query": "setup notes"})
            == "setup notes"
        )

    def test_web_search_shows_query(self):
        orch = self._orchestrator()
        assert (
            orch._get_tool_display_name("web_search", {"query": "llama.cpp"})
            == "llama.cpp"
        )

    def test_memory_add_shows_text(self):
        orch = self._orchestrator()
        assert (
            orch._get_tool_display_name("memory_add", {"text": "remember this"})
            == "remember this"
        )

    def test_xonsh_returns_raw_code(self):
        orch = self._orchestrator()
        assert (
            orch._get_tool_display_name("execute", {"code": "git status\nls"})
            == "git status\nls"
        )

    def test_default_tool_returns_name(self):
        orch = self._orchestrator()
        assert orch._get_tool_display_name("read", {"path": "foo"}) == "read"

    def test_search_tools_handle_missing_query(self):
        orch = self._orchestrator()
        assert orch._get_tool_display_name("memory_search", {}) == "memory_search"
        assert orch._get_tool_display_name("web_search", {}) == "web_search"
        assert orch._get_tool_display_name("memory_add", {}) == "memory_add"


class TestNewPromptStripping:
    """§5 "New Prompt" events must not leak their wrapper into traces.

    The "New Prompt" event wraps raw user input in protocol text
    ("User: Event: New Prompt:\n```txt\n...\n```"). The persisted trace must
    store the raw input, never the wrapper (otherwise the directive leaks into
    replayed history).
    """

    def test_clean_message_strips_new_prompt_wrapper(self):
        from assistant.agent import Orchestrator
        from assistant.natural_language.kernel.directives import (
            is_new_prompt_event,
        )

        wrapped = "User: Event: New Prompt:\n```txt\nlist files\n```"
        assert is_new_prompt_event(wrapped)
        cleaned = Orchestrator._clean_message_for_storage(
            {"role": "user", "content": wrapped, "_tokens": 3}
        )
        assert cleaned["content"] == "list files\n"
        assert "_tokens" not in cleaned

    def test_clean_message_leaves_plain_user_input(self):
        from assistant.agent import Orchestrator

        cleaned = Orchestrator._clean_message_for_storage(
            {"role": "user", "content": "plain question"}
        )
        assert cleaned["content"] == "plain question"
