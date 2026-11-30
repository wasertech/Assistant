"""Tests for :mod:`assistant.traces.export`: the OneOS, SFT and Arrow exporters."""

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
                    "function": {"name": "execute", "arguments": '{"code": "date"}'},
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "call_1",
            "name": "execute",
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
        tools=[{"type": "function", "function": {"name": "execute", "parameters": {}}}],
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
