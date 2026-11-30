"""Tests for :mod:`assistant.traces.schema`: the Step/Conversation models, the Execution classifier, and their JSON round-trips."""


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

        assert classify_execution("execute", True) == Execution.XONSH
        assert classify_execution("execute", False) == Execution.XONSH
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
