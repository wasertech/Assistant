"""Phase 1 tests for the ``traces`` submodule and its agent wiring.

Covers the SQLite store, the schema roundtrip/classifier, the always-on
``_record_step`` wiring (replacing the v1 JSONL form), the ``traces`` built-in
command rendering/regen, and the previous-conversations prompt injection.
"""

import inspect
import re
import threading
from types import SimpleNamespace

import pytest


class TestSchema:
    def test_step_roundtrip_to_dict_from_dict(self):
        from assistant.traces.schema import Step

        step = Step(
            conversation_id="conv_20260101_000000_abc123",
            step=2,
            created_at="2026-01-01T10:00:00",
            model="qwen3.5:latest",
            execution="tool",
            status="ok",
            user_msg={"role": "user", "content": "run something"},
            assistant={
                "content": "done",
                "reasoning": "thinking",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "xonsh", "arguments": "{}"},
                    }
                ],
            },
            tool_results=[{"role": "tool", "name": "xonsh", "content": "out"}],
            tokens={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            edits=[{"step": 1}],
            messages=[{"role": "user", "content": "run something"}],
            tools=[{"type": "function", "function": {"name": "xonsh"}}],
        )

        restored = Step.from_dict(step.to_dict())

        assert restored == step
        assert restored.tool_results == step.tool_results
        assert restored.messages == step.messages

    def test_step_roundtrip_missing_optional_fields(self):
        from assistant.traces.schema import Step

        step = Step(
            conversation_id="c1",
            step=1,
            created_at="2026-01-01T00:00:00",
            model="m",
            execution="nlp",
            status="ok",
        )
        restored = Step.from_dict(step.to_dict())
        assert restored.user_msg is None
        assert restored.tool_results == []
        assert restored.edits == []

    def test_conversation_roundtrip(self):
        from assistant.traces.schema import Conversation

        conv = Conversation(
            id="conv_x",
            created_at="2026-01-01T00:00:00",
            status="active",
            model="m",
            n_steps=3,
            subject="hello",
        )
        assert Conversation.from_dict(conv.to_dict()) == conv

    def test_classify_execution_matrix(self):
        from assistant.traces.schema import Execution, classify_execution

        assert classify_execution("xonsh", True) == Execution.XONSH
        assert classify_execution("xonsh", False) == Execution.XONSH
        assert classify_execution("web_search", True) == Execution.TOOL
        assert classify_execution("transfer_to_system", True) == Execution.NLP
        assert classify_execution(None, False) == Execution.NLP
        assert classify_execution("", False) == Execution.NLP

    def test_execution_values_are_json_safe_strings(self):
        from assistant.traces.schema import Execution

        assert Execution.XONSH.value == "xonsh"
        assert Execution.SUBPROC.value == "subproc"
        assert Execution.NLP.value == "nlp"
        assert Execution.TOOL.value == "tool"


class TestStore:
    def _store(self, tmp_path):
        from assistant.traces.store import TraceStore

        return TraceStore(db_path=str(tmp_path / "assistant.db"))

    def _step(self, conv_id, idx, model="qwen3.5:latest", execution="nlp", status="ok"):
        from assistant.traces.schema import Step

        return Step(
            conversation_id=conv_id,
            step=idx,
            created_at=f"2026-01-01T00:00:{idx:02d}",
            model=model,
            execution=execution,
            status=status,
            user_msg={"role": "user", "content": f"msg {idx}"},
            assistant={"content": f"answer {idx}", "reasoning": "", "tool_calls": []},
        )

    def test_init_conversation_id_format_and_roundtrip(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="first")

        assert re.fullmatch(r"conv_\d{8}_\d{6}_[a-z0-9]{6}", conv_id)
        conv = store.get_conversation(conv_id)
        assert conv is not None
        assert conv.status == "active"
        assert conv.subject == "first"
        assert conv.n_steps == 0

    def test_get_conversation_missing_returns_none(self, tmp_path):
        store = self._store(tmp_path)
        assert store.get_conversation("conv_does_not_exist") is None

    def test_record_step_increments_and_updates_model(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        rowid = store.record_step(self._step(conv_id, 1, model="qwen3.5:latest"))
        store.record_step(self._step(conv_id, 2, model="other:model"))

        assert isinstance(rowid, int) and rowid > 0
        conv = store.get_conversation(conv_id)
        assert conv.n_steps == 2
        # First model used is remembered.
        assert conv.model == "qwen3.5:latest"
        assert [s.step for s in store.list_steps(conv_id)] == [1, 2]

    def test_list_conversations_filters_status_and_model(self, tmp_path):
        store = self._store(tmp_path)
        c1 = store.init_conversation(subject="a")
        c2 = store.init_conversation(subject="b")
        store.record_step(self._step(c1, 1, model="m1"))
        store.record_step(self._step(c2, 1, model="m2"))
        store.set_status(c2, "closed")

        assert {c.id for c in store.list_conversations(limit=10)} == {c1, c2}
        assert [c.id for c in store.list_conversations(limit=10, status="closed")] == [
            c2
        ]
        assert [c.id for c in store.list_conversations(limit=10, model="m1")] == [c1]

    def test_get_step_and_list_steps(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        store.record_step(self._step(conv_id, 1))
        store.record_step(self._step(conv_id, 2))

        step = store.get_step(conv_id, 2)
        assert step is not None
        assert step.step == 2
        assert step.user_msg == {"role": "user", "content": "msg 2"}
        assert store.get_step(conv_id, 99) is None

    def test_update_step_edits(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        rowid = store.record_step(self._step(conv_id, 1))

        store.update_step_edits(rowid, [{"step": 0}])

        step = store.get_step(conv_id, 1)
        assert step.edits == [{"step": 0}]

    def test_wal_mode_and_thread_safe_writes(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        assert store._conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"

        errors = []

        def worker(idx):
            try:
                store.record_step(self._step(conv_id, idx + 1))
                store.list_steps(conv_id)
            except Exception as e:  # pragma: no cover - failure surfaces below
                errors.append(e)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors
        assert len(store.list_steps(conv_id)) == 8


class TestRecordStep:
    """_record_step writes one SQLite Step per API call (always-on)."""

    def _orchestrator(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator
        from assistant.traces.store import TraceStore

        # Inject a temp trace store before the orchestrator uses it.
        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        monkeypatch.setattr("assistant.agent.trace_store", store)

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
                    "function": {"name": "xonsh", "arguments": '{"code": "ls"}'},
                }
            ],
        }
        tool_results = [
            {
                "role": "tool",
                "tool_call_id": "call_1",
                "name": "xonsh",
                "content": "file1",
            }
        ]

        orch._record_step(agent, kwargs, run_messages, response_meta, tool_results)

        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        step = store.get_step(orch._conversation_id, 1)
        assert step.execution == "xonsh"
        assert step.assistant["tool_calls"][0]["function"]["name"] == "xonsh"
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


class TestTracesCmd:
    def _store(self, tmp_path):
        from assistant.traces.store import TraceStore

        return TraceStore(db_path=str(tmp_path / "assistant.db"))

    def _shell(self):
        captured = []
        from rich.markdown import Markdown

        class FakeShell:
            def log_response(self, md):
                # _log_md passes Markdown(content), so we capture the markup.
                # If it's already a string, just use it.
                if isinstance(md, Markdown):
                    captured.append(md.markup)
                else:
                    captured.append(str(md))

        shell = FakeShell()
        return shell, captured

    def _install_xsh_shell(self, monkeypatch, shell):
        from xonsh.built_ins import XSH

        monkeypatch.setattr(XSH, "shell", SimpleNamespace(shell=shell))

    def _seed(self, store):
        from assistant.traces.schema import Step

        conv_id = store.init_conversation(subject="list files")
        step = Step(
            conversation_id=conv_id,
            step=1,
            created_at="2026-01-01T10:00:00",
            model="qwen3.5:latest",
            execution="xonsh",
            status="ok",
            user_msg={"role": "user", "content": "list files"},
            assistant={
                "content": "Here is the listing.",
                "reasoning": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "xonsh", "arguments": '{"code": "ls"}'},
                    }
                ],
            },
            tool_results=[
                {
                    "role": "tool",
                    "tool_call_id": "call_1",
                    "name": "xonsh",
                    "content": "file1 file2",
                }
            ],
            messages=[
                {"role": "user", "content": "list files"},
                {
                    "role": "assistant",
                    "content": "Here is the listing.",
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {
                                "name": "xonsh",
                                "arguments": '{"code": "ls"}',
                            },
                        }
                    ],
                },
                {
                    "role": "tool",
                    "tool_call_id": "call_1",
                    "name": "xonsh",
                    "content": "file1 file2",
                },
            ],
            tools=[
                {"type": "function", "function": {"name": "xonsh", "parameters": {}}}
            ],
        )
        store.record_step(step)
        return conv_id

    def test_list_renders_markdown_table(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_id = self._seed(store)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(["list"])

        assert rc == 0
        text = "\n".join(captured)
        assert "| id | date | model | status | steps | subject |" in text
        assert conv_id in text
        assert "list files" in text

    def test_list_filters(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        self._seed(store)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(["list", "--status", "active", "--model", "qwen3.5:latest"])

        assert rc == 0
        assert "No conversations recorded yet." not in "\n".join(captured)

    def test_show_displays_steps(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_id = self._seed(store)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(["show", conv_id])

        assert rc == 0
        text = "\n".join(captured)
        assert f"# Conversation {conv_id}" in text
        assert "## Step 1" in text
        assert "list files" in text
        assert "Here is the listing." in text
        assert "file1 file2" in text

    def test_show_step_filter(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_id = self._seed(store)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        assert tcmd.traces_fn(["show", conv_id, "--step", "1"]) == 0
        assert "## Step 1" in "\n".join(captured)

        assert tcmd.traces_fn(["show", conv_id, "--step", "99"]) == 1

    def test_help_and_unknown(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        assert tcmd.traces_fn([]) == 0
        assert "Usage: traces" in "\n".join(captured)
        assert tcmd.traces_fn(["help"]) == 0
        assert tcmd.traces_fn(["bogus"]) == 1
        assert "Unknown subcommand" in "\n".join(captured)

    def test_regen_creates_new_step_with_edits(self, tmp_path, monkeypatch):
        import assistant.nlp.providers as providers_mod
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_id = self._seed(store)
        monkeypatch.setattr(tcmd, "store", store)

        captured_calls = []

        class FakeUsage:
            prompt_tokens = 7
            completion_tokens = 3
            total_tokens = 10

        class FakeMessage:
            content = "regenerated answer"

        class FakeChoice:
            message = FakeMessage()
            finish_reason = "stop"

        class FakeResponse:
            choices = [FakeChoice()]
            usage = FakeUsage()
            id = "regen-1"
            model = "qwen3.5:latest"

        class FakeCompletions:
            def create(self, **kwargs):
                captured_calls.append(kwargs)
                return FakeResponse()

        class FakeChat:
            completions = FakeCompletions()

        class FakeClient:
            chat = FakeChat()

        class FakeProvider:
            def create_client(self, base_url, api_key):
                return FakeClient()

            def build_chat_kwargs(self, **kwargs):
                return dict(kwargs)

            def extract_thinking(self, response):
                return ""

        monkeypatch.setattr(providers_mod, "get_provider", lambda pid: FakeProvider())
        cfg = SimpleNamespace(
            temperature=0.1,
            traces_model=None,
            get_model_config=lambda mid: {
                "id": "qwen3.5:latest",
                "provider": "ollama",
                "think": False,
            },
            get_provider_config=lambda pid: {"endpoint": "http://x", "credential": "k"},
        )

        new_step = tcmd.regenerate_step(conv_id, 1, cfg=cfg)

        assert new_step.step == 2
        assert new_step.execution == "tool"
        assert new_step.assistant["content"] == "regenerated answer"
        assert new_step.edits == [store.get_step(conv_id, 1).to_dict()]
        # Non-streaming call.
        assert captured_calls[0]["stream"] is False
        assert [s.step for s in store.list_steps(conv_id)] == [1, 2]

    def test_regen_unknown_model_raises_clear_error(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_id = self._seed(store)
        monkeypatch.setattr(tcmd, "store", store)
        cfg = SimpleNamespace(
            traces_model=None,
            get_model_config=lambda mid: {"max_token": 4096},  # unknown: no "id"
        )

        with pytest.raises(ValueError, match="Unknown model: bogus"):
            tcmd.regenerate_step(conv_id, 1, model_id="bogus", cfg=cfg)

    def test_regen_command_unknown_model_renders_clean_error(
        self, tmp_path, monkeypatch
    ):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_id = self._seed(store)
        monkeypatch.setattr(tcmd, "store", store)
        # Restore the real config lookup so the unknown model check triggers
        # (regenerate_step imports get_config from assistant.config at call time).
        monkeypatch.setattr(
            "assistant.config.get_config",
            lambda: SimpleNamespace(
                temperature=0.1,
                traces_model=None,
                get_model_config=lambda mid: {"max_token": 4096},
                get_provider_config=lambda pid: {
                    "endpoint": "http://x",
                    "credential": "k",
                },
            ),
        )
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(["regen", conv_id, "1", "--model", "bogus"])

        assert rc == 1
        text = "\n".join(captured)
        assert "Unknown model: bogus" in text
        # The original step is untouched.
        original = store.get_step(conv_id, 1)
        assert original is not None
        assert original.step == 1

    def test_regen_command_renders_old_and_new(self, tmp_path, monkeypatch):
        import assistant.nlp.providers as providers_mod
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_id = self._seed(store)
        monkeypatch.setattr(tcmd, "store", store)

        class FakeResponse:
            choices = []
            usage = None

        class FakeCompletions:
            def create(self, **kwargs):
                return FakeResponse()

        class FakeChat:
            completions = FakeCompletions()

        class FakeClient:
            chat = FakeChat()

        class FakeProvider:
            def create_client(self, base_url, api_key):
                return FakeClient()

            def build_chat_kwargs(self, **kwargs):
                return dict(kwargs)

            def extract_thinking(self, response):
                return ""

        monkeypatch.setattr(providers_mod, "get_provider", lambda pid: FakeProvider())
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(["regen", conv_id, "1"])

        assert rc == 0
        text = "\n".join(captured)
        assert "Regenerated step" in text
        assert "## Previous" in text
        assert "## New" in text


class TestEnvSummaryConvList:
    def test_env_summary_includes_previous_conversations(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator
        from assistant.traces.store import TraceStore

        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        conv_id = store.init_conversation(subject="earlier subject")
        monkeypatch.setattr("assistant.agent.trace_store", store)

        orch = object.__new__(Orchestrator)
        summary, _dynamic = orch._get_env_summary()

        assert "Previous conversations" in summary
        assert conv_id in summary
        assert "earlier subject" in summary

    def test_env_summary_without_conversations_is_quiet(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator
        from assistant.traces.store import TraceStore

        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        monkeypatch.setattr("assistant.agent.trace_store", store)

        orch = object.__new__(Orchestrator)
        summary, _dynamic = orch._get_env_summary()

        assert "Previous conversations" not in summary

    # --- Phase 3: env index (static + dynamic blocks) ---

    def _fake_env_index(self, monkeypatch, entries=None, long=False):
        """Monkeypatch the env index with a deterministic fake."""
        entries = entries or [
            {
                "name": "git",
                "category": "bin",
                "description": "distributed version control",
                "help": False,
            },
            {"name": "customtool", "category": "bin", "description": "", "help": True},
        ]
        if long:
            entries = [
                {
                    "name": f"tool{i:03d}",
                    "category": "bin",
                    "description": "x" * 250,
                    "help": False,
                }
                for i in range(60)
            ]

        class FakeEnvIndex:
            def __init__(self):
                self.scan_count = 0

            def all_entries(self):
                self.scan_count += 1
                return list(entries)

            def search(self, query, limit=5):
                results = [e for e in entries if e["name"] == query]
                if not results:
                    results = entries[:limit]
                return {"results": results[:limit]}

        fake = FakeEnvIndex()
        monkeypatch.setattr("assistant.envindex.env_index", fake)
        return fake

    def _fake_xsh_history(self, monkeypatch, commands=None):
        """Patch the guarded xonsh import used by _recent_commands."""
        commands = commands or ["git status", "ls -la", "", "git status"]

        class FakeHistory:
            def items(self):
                return [{"inp": c} for c in commands]

        class FakeXSH:
            history = FakeHistory()

        monkeypatch.setattr("xonsh.built_ins.XSH", FakeXSH(), raising=False)

    def test_env_summary_blocks(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator
        from assistant.traces.store import TraceStore

        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        store.init_conversation(subject="earlier subject")
        monkeypatch.setattr("assistant.agent.trace_store", store)
        self._fake_env_index(monkeypatch)
        self._fake_xsh_history(monkeypatch)

        orch = object.__new__(Orchestrator)
        summary, _dynamic = orch._get_env_summary(query="git")

        assert "Available helpers" in summary
        assert "git" in summary
        assert "Relevant commands for this request" in summary
        assert "Recent commands" in summary
        assert "Previous conversations" in summary
        # Static block leads, dynamic blocks trail (KV-cache friendly order).
        assert summary.index("Available helpers") < summary.index("Relevant commands")
        assert summary.index("Relevant commands") < summary.index("Recent commands")
        assert summary.index("Recent commands") < summary.index(
            "Previous conversations"
        )

    def test_relevant_commands_absent_without_query(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator

        self._fake_env_index(monkeypatch)
        self._fake_xsh_history(monkeypatch)

        orch = object.__new__(Orchestrator)
        summary, _dynamic = orch._get_env_summary(query="")

        assert "Available helpers" in summary
        assert "Relevant commands for this request" not in summary

    def test_cache_avoids_rescanning_static_block(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator

        fake = self._fake_env_index(monkeypatch)

        orch = object.__new__(Orchestrator)
        first, _d = orch._get_env_summary(query="git")
        second, _d2 = orch._get_env_summary(query="git")

        assert first == second
        # all_entries() is the static scan; it must run only once (5s TTL).
        assert fake.scan_count == 1

    def test_cap_total_length(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator
        from assistant.traces.store import TraceStore

        # Seed enough conversations to push the total over the 3000-char cap
        # even though every block is individually bounded.
        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        for i in range(12):
            store.init_conversation(subject=f"subject {i} with some padding text")
        monkeypatch.setattr("assistant.agent.trace_store", store)

        self._fake_env_index(monkeypatch, long=True)
        self._fake_xsh_history(
            monkeypatch,
            commands=[f"echo command number {i} " + "x" * 200 for i in range(12)],
        )

        orch = object.__new__(Orchestrator)
        summary, _dynamic = orch._get_env_summary(query="git")

        assert len(summary) <= 3000

    def test_env_index_disabled_uses_minimal_scan(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator

        self._fake_env_index(monkeypatch)
        self._fake_xsh_history(monkeypatch)

        orch = object.__new__(Orchestrator)
        orch._cfg = SimpleNamespace(env_index_enabled=False, traces_enabled=False)
        summary, _dynamic = orch._get_env_summary(query="git")

        assert "Available helpers" not in summary
        assert "Relevant commands for this request" not in summary
