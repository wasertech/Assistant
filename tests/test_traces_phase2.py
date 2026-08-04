"""Phase 2 tests for the trace exporters and the ``traces export`` command.

Covers the legacy OneOS envelope shape, the OneOS parsing invariants (a)/(b)/(c)
on multi-turn flows, old-step fallbacks without ``response_meta``, ``--all``
multi-file export, the SFT single-sample export and the optional Arrow export.
Validation is synthetic only (no comparison against real legacy files), per the
phase 2 plan.
"""

import datetime
import json
from types import SimpleNamespace

import pytest


def _legacy_messages():
    """A cumulative run_messages snapshot shaped like the legacy files."""
    return [
        {"role": "system", "content": "You are Assistant, a sentient artificial..."},
        {"role": "user", "content": "Quelle heure est-il?"},
        {
            "role": "assistant",
            "content": "",
            "reasoning": "L'utilisateur demande l'heure.",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "xonsh", "arguments": '{"code": "date"}'},
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "call_1",
            "name": "xonsh",
            "content": "18:23:18",
        },
        {"role": "assistant", "content": "Il est 18h23.", "reasoning": ""},
    ]


def _step(
    conv_id, idx, messages, response_meta=None, status="ok", tokens=None, edits=None
):
    from assistant.traces.schema import Step

    return Step(
        conversation_id=conv_id,
        step=idx,
        created_at="2026-01-01T00:00:00",
        model="glm-4.7-flash:latest",
        execution="tool" if idx % 2 else "nlp",
        status=status,
        user_msg={"role": "user", "content": "Quelle heure est-il?"},
        assistant={
            "content": "Il est 18h23." if idx % 2 else "Bonjour !",
            "reasoning": "",
            "tool_calls": [],
        },
        tool_results=[],
        tokens=tokens,
        messages=messages,
        tools=[{"type": "function", "function": {"name": "xonsh", "parameters": {}}}],
        response_meta=response_meta,
        edits=edits or [],
    )


class TestExportOneos:
    def _store(self, tmp_path):
        from assistant.traces.store import TraceStore

        return TraceStore(db_path=str(tmp_path / "assistant.db"))

    def test_legacy_envelope_shape(self, tmp_path):
        from assistant.traces.export import export_oneos

        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        messages = _legacy_messages()
        tokens = {"prompt_tokens": 100, "completion_tokens": 42, "total_tokens": 142}
        store.record_step(
            _step(
                conv_id,
                1,
                messages,
                response_meta={
                    "id": "chatcmpl-818",
                    "model": "glm-4.7-flash:latest",
                    "finish_reason": "stop",
                    "temperature": 0.1,
                },
                tokens=tokens,
            )
        )

        records = export_oneos(store, conv_id)

        assert len(records) == 1
        record = records[0]
        assert record["request_args"]["messages"] == messages
        # The reasoning key is preserved (OneOS ignores unknown keys).
        assert record["request_args"]["messages"][2]["reasoning"] == (
            "L'utilisateur demande l'heure."
        )
        assert record["request_args"]["model"] == "glm-4.7-flash:latest"
        assert record["request_args"]["temperature"] == 0.1
        assert record["request_args"]["tools"] is not None
        assert record["response"]["id"] == "chatcmpl-818"
        # Legacy contract: only role + content, never tool_calls.
        assert record["response"]["choices"] == [
            {
                "message": {"role": "assistant", "content": "Il est 18h23."},
                "finish_reason": "stop",
            }
        ]
        assert record["response"]["usage"] == tokens
        assert record["response"]["model"] == "glm-4.7-flash:latest"
        assert isinstance(record["response"]["created"], int)
        assert record["response"]["created"] == int(
            datetime.datetime.fromisoformat("2026-01-01T00:00:00").timestamp()
        )

    def test_progressive_snapshots_one_record_per_step(self, tmp_path):
        from assistant.traces.export import export_oneos

        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        base = _legacy_messages()
        store.record_step(
            _step(conv_id, 1, base, response_meta={"finish_reason": "tool_calls"})
        )
        later = base + [{"role": "user", "content": "Et demain?"}]
        store.record_step(
            _step(conv_id, 2, later, response_meta={"finish_reason": "stop"})
        )

        records = export_oneos(store, conv_id)

        assert len(records) == 2
        # Each line is the cumulative snapshot at that point.
        assert records[0]["request_args"]["messages"] == base
        assert records[1]["request_args"]["messages"] == later
        # OneOS consumes only the last line: it holds the full conversation.
        assert (
            records[-1]["response"]["choices"][0]["message"]["content"] == "Bonjour !"
        )

    def test_oneos_invariants_multi_turn(self, tmp_path):
        """Invariants (a)/(b)/(c) the OneOS parser relies on."""
        from assistant.traces.export import export_oneos

        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        # Realistic snapshot: pre-call, ends on the last input (user).
        messages = [
            {"role": "system", "content": "You are Assistant."},
            {"role": "user", "content": "list files"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "xonsh", "arguments": '{"code": "ls"}'},
                    }
                ],
            },
            {
                "role": "tool",
                "tool_call_id": "call_1",
                "name": "xonsh",
                "content": "file1",
            },
            {"role": "assistant", "content": "Here is the listing.", "reasoning": ""},
            {"role": "user", "content": "and now?"},
        ]
        store.record_step(_step(conv_id, 1, messages))

        records = export_oneos(store, conv_id)

        msgs = records[0]["request_args"]["messages"]
        for i, m in enumerate(msgs):
            if m.get("role") == "assistant" and m.get("tool_calls"):
                # (a) tool_calls assistant messages have empty content.
                assert not (m.get("content") or "").strip()
            if m.get("role") == "tool" and i < len(msgs) - 1:
                # (b) every non-terminal tool result is followed by an assistant.
                assert any(x.get("role") == "assistant" for x in msgs[i + 1 :])
        # (c) the snapshot ends on the last input (user or tool); the
        # completion lives in the response envelope, never in the array.
        assert msgs[-1]["role"] in ("user", "tool")
        env_msg = records[0]["response"]["choices"][0]["message"]
        assert env_msg["role"] == "assistant"
        assert (env_msg.get("content") or "").strip()

    def test_oneos_invariants_terminal_tool_allowed(self, tmp_path):
        """A snapshot may end on a tool result (verified on real legacy files).

        The terminal tool has no following assistant by design: the completion
        is in the response envelope, which is what (b)'s non-terminal bound
        and (c)'s reformulation express.
        """
        from assistant.traces.export import export_oneos

        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        messages = [
            {"role": "system", "content": "You are Assistant."},
            {"role": "user", "content": "list files"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "xonsh", "arguments": '{"code": "ls"}'},
                    }
                ],
            },
            {
                "role": "tool",
                "tool_call_id": "call_1",
                "name": "xonsh",
                "content": "file1",
            },
        ]
        store.record_step(_step(conv_id, 1, messages))

        records = export_oneos(store, conv_id)

        msgs = records[0]["request_args"]["messages"]
        assert msgs[-1]["role"] == "tool"
        env_msg = records[0]["response"]["choices"][0]["message"]
        assert env_msg["role"] == "assistant"
        assert (env_msg.get("content") or "").strip()

    def test_old_steps_without_response_meta_fallbacks(self, tmp_path):
        from assistant.traces.export import export_oneos

        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        store.record_step(
            _step(conv_id, 3, _legacy_messages(), response_meta=None, tokens=None)
        )

        records = export_oneos(store, conv_id)

        record = records[0]
        assert record["response"]["id"] == "chatcmpl-3"
        assert record["response"]["model"] == "glm-4.7-flash:latest"
        assert record["request_args"]["model"] == "glm-4.7-flash:latest"
        assert record["request_args"]["temperature"] == 0.1
        assert record["response"]["created"] == int(
            datetime.datetime.fromisoformat("2026-01-01T00:00:00").timestamp()
        )
        assert record["response"]["usage"] == {
            "prompt_tokens": None,
            "completion_tokens": None,
            "total_tokens": None,
        }
        assert record["response"]["choices"][0]["finish_reason"] == "stop"

    def test_cfg_temperature_fallback(self, tmp_path):
        from assistant.traces.export import export_oneos

        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        store.record_step(_step(conv_id, 1, _legacy_messages(), response_meta=None))

        records = export_oneos(store, conv_id, cfg=SimpleNamespace(temperature=0.3))

        assert records[0]["request_args"]["temperature"] == 0.3

    def test_aborted_status_derives_finish_reason(self, tmp_path):
        from assistant.traces.export import export_oneos

        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        store.record_step(
            _step(
                conv_id,
                1,
                _legacy_messages(),
                response_meta={"finish_reason": None},
                status="aborted",
            )
        )

        records = export_oneos(store, conv_id)

        assert records[0]["response"]["choices"][0]["finish_reason"] == "aborted"

    def test_edits_not_exported(self, tmp_path):
        from assistant.traces.export import export_oneos

        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        current_messages = _legacy_messages()
        old_version = _step(conv_id, 1, [{"role": "user", "content": "old"}])
        store.record_step(
            _step(
                conv_id,
                2,
                current_messages,
                response_meta={"finish_reason": "stop"},
                edits=[old_version.to_dict()],
            )
        )

        records = export_oneos(store, conv_id)

        # One line for the current version; the old regen version is absent.
        assert len(records) == 1
        assert records[0]["request_args"]["messages"] == current_messages

    def test_unknown_conversation_raises(self, tmp_path):
        from assistant.traces.export import export_oneos

        store = self._store(tmp_path)
        with pytest.raises(ValueError, match="no steps"):
            export_oneos(store, "conv_does_not_exist")


class TestExportSft:
    def _store(self, tmp_path):
        from assistant.traces.store import TraceStore

        return TraceStore(db_path=str(tmp_path / "assistant.db"))

    def test_single_sample_from_last_step(self, tmp_path):
        from assistant.traces.export import export_sft

        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        first = _legacy_messages()
        last = first + [{"role": "user", "content": "et demain?"}]
        store.record_step(_step(conv_id, 1, first))
        store.record_step(_step(conv_id, 2, last))

        samples = export_sft(store, conv_id)

        assert len(samples) == 1
        sample = samples[0]
        assert sample["conversation_id"] == conv_id
        assert sample["model"] == "glm-4.7-flash:latest"
        assert sample["created_at"] == "2026-01-01T00:00:00"
        assert sample["messages"][0]["role"] == "system"
        # The sample is a complete conversation: ends on the agent, never on a
        # dangling user/tool input, and carries the explicit completion target.
        assert sample["messages"][-1]["role"] == "assistant"
        assert sample["completion"] == "Bonjour !"  # step 2 assistant content
        # Every assistant message carries a reasoning key (reflection slot).
        for m in sample["messages"]:
            if m["role"] == "assistant":
                assert "reasoning" in m

    def test_sft_turns_close_with_reflection_and_agent(self, tmp_path):
        """After every user message and tool result: an assistant message with
        a reflection, and the sample always ends on the agent."""
        from assistant.traces.export import export_sft

        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        snapshot = [
            {"role": "system", "content": "You are Assistant."},
            {"role": "user", "content": "list files"},
            {
                "role": "assistant",
                "content": "",
                "reasoning": "Reflecting on the listing request.",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "xonsh", "arguments": '{"code": "ls"}'},
                    }
                ],
            },
            {
                "role": "tool",
                "tool_call_id": "call_1",
                "name": "xonsh",
                "content": "file1",
            },
        ]
        store.record_step(_step(conv_id, 1, snapshot))

        samples = export_sft(store, conv_id)

        msgs = samples[0]["messages"]
        # Always ends on the agent.
        assert msgs[-1]["role"] == "assistant"
        # After the user message: an assistant message with a reflection.
        user_idx = next(i for i, m in enumerate(msgs) if m["role"] == "user")
        assert msgs[user_idx + 1]["role"] == "assistant"
        assert "reasoning" in msgs[user_idx + 1]
        # After the tool result: an assistant message with a reflection.
        tool_idx = next(i for i, m in enumerate(msgs) if m["role"] == "tool")
        assert msgs[tool_idx + 1]["role"] == "assistant"
        assert "reasoning" in msgs[tool_idx + 1]
        # Dedicated completion target (the step's final assistant text).
        assert samples[0]["completion"] == "Il est 18h23."

    def test_normalize_messages_raises_without_messages(self, tmp_path):
        from assistant.traces.export import normalize_messages
        from assistant.traces.schema import Step

        step = Step(
            conversation_id="conv_x",
            step=1,
            created_at="2026-01-01T00:00:00",
            model="m",
            execution="nlp",
            status="ok",
            messages=None,
        )
        with pytest.raises(ValueError, match="has no messages"):
            normalize_messages(step)

    def test_unknown_conversation_raises(self, tmp_path):
        from assistant.traces.export import export_sft

        store = self._store(tmp_path)
        with pytest.raises(ValueError, match="no steps"):
            export_sft(store, "conv_does_not_exist")


class TestExportArrow:
    def _store(self, tmp_path):
        from assistant.traces.store import TraceStore

        return TraceStore(db_path=str(tmp_path / "assistant.db"))

    def test_parquet_write_and_reread(self, tmp_path):
        pa = pytest.importorskip("pyarrow")
        from assistant.traces.export import export_arrow

        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        store.record_step(_step(conv_id, 1, _legacy_messages()))
        store.record_step(_step(conv_id, 2, _legacy_messages()))
        path = str(tmp_path / "traces.parquet")

        result = export_arrow(store, [conv_id], path)

        assert result == path
        table = pa.parquet.read_table(path)
        assert sorted(table.column_names) == [
            "conversation_id",
            "created_at",
            "execution",
            "model",
            "request_args",
            "response",
            "status",
            "step",
        ]
        assert table.num_rows == 2
        first = json.loads(table.column("request_args")[0].as_py())
        assert first["messages"] == _legacy_messages()

    def test_all_conversations_concatenated(self, tmp_path):
        pytest.importorskip("pyarrow")
        from pyarrow import json as paj

        from assistant.traces.export import export_arrow

        store = self._store(tmp_path)
        c1 = store.init_conversation(subject="a")
        c2 = store.init_conversation(subject="b")
        store.record_step(_step(c1, 1, _legacy_messages()))
        store.record_step(_step(c2, 1, _legacy_messages()))
        path = str(tmp_path / "all.json")

        result = export_arrow(store, [c1, c2], path)

        assert result == path
        table = paj.read_json(path)
        assert table.num_rows == 2
        assert set(table.column("conversation_id").to_pylist()) == {c1, c2}


class TestExportCmd:
    def _store(self, tmp_path):
        from assistant.traces.store import TraceStore

        return TraceStore(db_path=str(tmp_path / "assistant.db"))

    def _shell(self):
        captured = []
        from rich.markdown import Markdown

        class FakeShell:
            def log_response(self, md):
                if isinstance(md, Markdown):
                    captured.append(md.markup)
                else:
                    captured.append(str(md))

        return FakeShell(), captured

    def _install_xsh_shell(self, monkeypatch, shell):
        from xonsh.built_ins import XSH

        monkeypatch.setattr(XSH, "shell", SimpleNamespace(shell=shell))

    def _seed(self, store, n_convs=2):
        conv_ids = []
        for i in range(n_convs):
            conv_id = store.init_conversation(subject=f"conv {i}")
            store.record_step(
                _step(
                    conv_id,
                    1,
                    _legacy_messages(),
                    response_meta={"finish_reason": "stop"},
                )
            )
            conv_ids.append(conv_id)
        return conv_ids

    def test_export_oneos_renders_path(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_id = self._seed(store, 1)[0]
        monkeypatch.setattr(tcmd, "store", store)
        monkeypatch.setattr(tcmd, "_default_export_dir", lambda: str(tmp_path))
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(["export", conv_id, "--format", "oneos"])

        assert rc == 0
        text = "\n".join(captured)
        path = str(tmp_path / f"{conv_id}.jsonl")
        assert f"Exported to `{path}`" in text
        records = [json.loads(line) for line in open(path) if line.strip()]
        assert len(records) == 1
        assert records[0]["request_args"]["messages"] == _legacy_messages()

    def test_export_unknown_conversation_error(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(["export", "conv_nope", "--format", "oneos"])

        assert rc == 1
        assert "traces export error: conversation conv_nope not found" in "\n".join(
            captured
        )

    def test_export_unknown_format_error(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        self._seed(store, 1)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(["export", "x", "--format", "csv"])

        assert rc == 1
        assert "unknown format 'csv'" in "\n".join(captured)

    def test_export_all_oneos_writes_two_files(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_ids = self._seed(store, 2)
        monkeypatch.setattr(tcmd, "store", store)
        out_dir = str(tmp_path / "out")
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(
            ["export", "--all", "--format", "oneos", "--output-dir", out_dir]
        )

        assert rc == 0
        written = sorted(p for p in (tmp_path / "out").iterdir())
        assert {p.name for p in written} == {f"{c}.jsonl" for c in conv_ids}
        text = "\n".join(captured)
        assert "Exported:" in text

    def test_export_all_sft_matches_last_step(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_ids = self._seed(store, 2)
        monkeypatch.setattr(tcmd, "store", store)
        out_dir = str(tmp_path / "sft")
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(
            ["export", "--all", "--format", "sft", "--output-dir", out_dir]
        )

        assert rc == 0
        for conv_id in conv_ids:
            path = tmp_path / "sft" / f"{conv_id}_sft.jsonl"
            assert path.exists()
            sample = json.loads(path.read_text().splitlines()[0])
            assert sample["messages"] == _legacy_messages()
            # Dedicated completion target present.
            assert sample["completion"] == "Il est 18h23."

    def test_export_all_skips_empty_conversations(self, tmp_path, monkeypatch):
        """Empty sessions (n_steps=0 rows) never abort --all exports."""
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        # One empty conversation (init only, no steps) + one seeded.
        store.init_conversation(subject="empty")
        conv_ids = self._seed(store, 1)
        monkeypatch.setattr(tcmd, "store", store)
        out_dir = str(tmp_path / "out")
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(
            ["export", "--all", "--format", "oneos", "--output-dir", out_dir]
        )

        assert rc == 0
        written = {p.name for p in (tmp_path / "out").iterdir()}
        assert written == {f"{c}.jsonl" for c in conv_ids}
        assert "Exported:" in "\n".join(captured)

    def test_export_all_with_output_errors(self, tmp_path, monkeypatch):
        """--output is meaningless with --all: explicit error, not silent."""
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        self._seed(store, 1)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(
            ["export", "--all", "--format", "oneos", "--output", "x.jsonl"]
        )

        assert rc == 1
        text = "\n".join(captured)
        assert "--output cannot be used with --all" in text
        assert "(use --output-dir)" in text

    def test_export_all_no_steps_errors(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        store.init_conversation(subject="empty")
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(["export", "--all", "--format", "oneos"])

        assert rc == 1
        assert "no conversations with steps to export" in "\n".join(captured)

    def test_export_arrow_cmd_writes_parquet(self, tmp_path, monkeypatch):
        pytest.importorskip("pyarrow")
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_id = self._seed(store, 1)[0]
        monkeypatch.setattr(tcmd, "store", store)
        out_dir = str(tmp_path / "arrow")
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(
            ["export", conv_id, "--format", "arrow", "--output-dir", out_dir]
        )

        assert rc == 0
        path = tmp_path / "arrow" / f"{conv_id}.parquet"
        assert path.exists()
        assert "Exported to" in "\n".join(captured)

    def test_export_help_lists_subcommand(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        assert tcmd.traces_fn(["export", "--help"]) == 0
        assert "export <id|--all>" in "\n".join(captured)


class TestRecordStepResponseMeta:
    def _orchestrator(self, tmp_path, monkeypatch):
        from assistant.agent import Orchestrator
        from assistant.traces.store import TraceStore

        store = TraceStore(db_path=str(tmp_path / "assistant.db"))
        monkeypatch.setattr("assistant.agent.trace_store", store)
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


class TestResolveRegenModel:
    """Phase 7: model cascade for ``traces regen`` (pure, no network)."""

    def _cfg(self, models=None, traces_model=None):
        """Stub config exposing get_model_config + traces_model."""
        from types import SimpleNamespace

        models = models or {}

        def get_model_config(model_id):
            return dict(models.get(model_id, {}))

        return SimpleNamespace(
            traces_model=traces_model, get_model_config=get_model_config
        )

    def _resolve(self, model_id, cfg, step_model="step-old"):
        import assistant.traces.cmd as tcmd

        return tcmd._resolve_regen_model(model_id, cfg, step_model)

    def test_explicit_model_wins(self):
        cfg = self._cfg(
            models={
                "explicit": {"id": "e", "provider": "openai"},
                "traces-role": {"id": "t", "provider": "ollama"},
            },
            traces_model="traces-role",
        )
        result = self._resolve("explicit", cfg)
        assert result["id"] == "e"
        assert result["provider"] == "openai"

    def test_traces_role_model_used_when_no_explicit(self):
        cfg = self._cfg(
            traces_model="traces-role",
            models={"traces-role": {"id": "t", "provider": "ollama"}},
        )
        result = self._resolve(None, cfg)
        assert result["id"] == "t"
        assert result["provider"] == "ollama"

    def test_traces_role_unknown_raises(self):
        cfg = self._cfg(traces_model="ghost", models={})
        with pytest.raises(ValueError, match="Unknown model"):
            self._resolve(None, cfg)

    def test_explicit_unknown_raises(self):
        cfg = self._cfg(models={})
        with pytest.raises(ValueError, match="Unknown model"):
            self._resolve("ghost", cfg)

    def test_falls_back_to_step_model(self):
        cfg = self._cfg(models={"step-old": {"id": "s", "provider": "ollama"}})
        result = self._resolve(None, cfg)
        assert result["id"] == "s"
        assert result["provider"] == "ollama"


class TestAgentToolChoices:
    """Phase 7: agent tool checkbox derives from TOOL_REGISTRY."""

    def test_agent_tool_choices_full_registry(self):
        from assistant.setup_wizard import _agent_tool_choices

        assert set(_agent_tool_choices()) == {
            "xonsh",
            "cmd_search",
            "memory_search",
            "memory_add",
            "memory_delete",
            "web_search",
            "read_webpage",
            "read_file",
            "edit_file",
            "write_file",
        }
