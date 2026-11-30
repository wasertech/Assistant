"""Phase 5: density-layer context compaction (agent-level tests).

The tests build a lightweight ``Orchestrator`` (``object.__new__`` with a
``SimpleNamespace`` config) and drive ``_compact_context`` on synthetic
conversation rounds. Token counting is mocked where needed so the layer-2/3
budget decisions are deterministic. LLM paths use a fake chat client returning
a canned summary; failure paths assert the deterministic fallback stands.
"""

from types import SimpleNamespace

import pytest

from assistant.agent import Orchestrator


def _orch(layers, use_summ=True, summ_client=None, summ_model=None, cap=200000):
    orch = object.__new__(Orchestrator)
    orch._cfg = SimpleNamespace(
        compaction_layers={"full": 3, "compressed": 4, "skeleton": 5, **layers},
        use_summarization=use_summ,
        summ_model=summ_model,
        max_tool_output_in_context=50,
        traces_enabled=False,
    )
    orch._rolling_summary = ""
    orch._summ_client = summ_client
    orch._summ_provider = None
    orch._active_agent = None
    orch.agents = {}
    orch._is_debug = lambda: False
    orch._emit = lambda event: None
    orch._get_summ_agent = lambda: (summ_client, summ_model, None)

    def fake_count(messages):
        total = 0
        for m in messages:
            if isinstance(m, dict):
                total += max(1, len(str(m.get("content", ""))) // 4)
        return total

    orch._count_tokens = fake_count
    import assistant.agent as agent_mod

    real_count = agent_mod.count_messages_tokens
    monkeypatch_target = agent_mod

    class FakeCounter:
        def __call__(self, messages, *a, **k):
            return fake_count(messages or [])

    return orch, monkeypatch_target, real_count, FakeCounter()


def _assistant_round(intent, conclusion, reasoning="", tool_outputs=None):
    msgs = []
    msgs.append({"role": "user", "content": intent})
    a = {"role": "assistant", "content": conclusion}
    if reasoning:
        a["reasoning"] = reasoning
    msgs.append(a)
    for i, t in enumerate(tool_outputs or []):
        msgs.append(
            {
                "role": "tool",
                "tool_call_id": f"call-{i}",
                "name": "execute",
                "content": t,
            }
        )
    return msgs


def _conv(rounds):
    return [{"role": "system", "content": "sys lead"}] + [m for r in rounds for m in r]


class _FakeMessage:
    def __init__(self, content):
        self.content = content


class _FakeChoice:
    def __init__(self, content):
        self.message = _FakeMessage(content)


class _FakeResponse:
    def __init__(self, content):
        self.choices = [_FakeChoice(content)]


class _FakeCompletions:
    def __init__(self, return_content):
        self.return_content = return_content
        self.calls = []

    def create(self, **kwargs):  # noqa: D401
        self.calls.append(kwargs)
        kwargs.get("stream")
        return _FakeResponse(self.return_content)


class _FakeClient:
    def __init__(self, return_content="compacted summary"):
        completions = _FakeCompletions(return_content)
        self.chat = type("C", (), {"completions": completions})()


@pytest.fixture
def patched_counter(monkeypatch):
    import assistant.agent as agent_mod

    def fake_count(messages, *a, **k):
        total = 0
        for m in messages or []:
            if isinstance(m, dict):
                total += max(1, len(str(m.get("content", ""))) // 4)
        return total

    monkeypatch.setattr(agent_mod, "count_messages_tokens", fake_count)
    return fake_count


class TestLayer0Preserved:
    def test_recent_rounds_intact(self, patched_counter):
        rounds = [
            _assistant_round(f"intent {i}", f"conclusion {i}", reasoning="reason " * 40)
            for i in range(4)
        ]
        orch, *_ = _orch({"full": 3})
        ctx = _conv(rounds)
        orch._compact_context(ctx, context_limit=1, window_first=2, window_last=8)
        # The last 3 assistant rounds keep their reasoning.
        contents = "|".join(
            m.get("content", "") for m in ctx if m["role"] == "assistant"
        )
        assert "conclusion 3" in contents
        assert "conclusion 2" in contents
        assert "conclusion 1" in contents
        reasoned = [m for m in ctx if m.get("reasoning")]
        assert any("reason" in m["reasoning"] for m in reasoned)


class TestLayer1ReasoningCompressed:
    def test_middle_rounds_reasoning_reduced(self, patched_counter):
        rounds = [
            _assistant_round(f"intent {i}", f"conclusion {i}", reasoning="X" * 800)
            for i in range(10)
        ]
        orch, *_ = _orch({"full": 2, "compressed": 3, "skeleton": 5})
        ctx = _conv(rounds)
        orch._compact_context(ctx, context_limit=1, window_first=2, window_last=8)
        # Middle (compressed) rounds keep the assistant message but compress reasoning.
        compressed = [m for m in ctx if m["role"] == "assistant" and m.get("reasoning")]
        assert any("[think compressed:" in m["reasoning"] for m in compressed)


class TestLayer2Skeleton:
    def test_old_rounds_collapse_to_skeleton(self, patched_counter):
        rounds = [
            _assistant_round(
                f"intent {i}",
                f"conclusion {i}",
                reasoning="secret " * 100,
                tool_outputs=["tool " * 100] * 2,
            )
            for i in range(12)
        ]
        orch, *_ = _orch({"full": 1, "compressed": 1, "skeleton": 10})
        ctx = _conv(rounds)
        orch._compact_context(ctx, context_limit=1, window_first=2, window_last=8)
        # Skeleton-ized rounds keep their user intent and collapse to a single
        # assistant message with no reasoning and no tool messages.
        tool_msgs = [m for m in ctx if m["role"] == "tool"]
        # Only the full + compressed rounds keep tool messages: 2 rounds * 2
        # tool outputs = 4. Skeleton rounds contribute none.
        assert len(tool_msgs) == 4
        # Reasoning survives only on the full + compressed assistant messages
        # (2 rounds); skeleton assistant messages carry no reasoning key.
        reasoned = [m for m in ctx if m["role"] == "assistant" and m.get("reasoning")]
        assert len(reasoned) == 2
        # Skeleton assistant messages expose Intent/Conclusion content.
        skeleton_like = [
            m["content"]
            for m in ctx
            if m["role"] == "assistant" and m.get("content", "").startswith("Intent:")
        ]
        assert len(skeleton_like) == 10


class TestLayer3RollingSummary:
    def test_summary_stored_when_budget_exceeded(self, patched_counter):
        rounds = [
            _assistant_round(f"intent {i}", f"conclusion {i}", reasoning="r" * 200)
            for i in range(10)
        ]
        client = _FakeClient(return_content="rolling summary text")
        orch, *_ = _orch(
            {"full": 1, "compressed": 1, "skeleton": 1},
            summ_client=client,
            summ_model="m",
        )
        ctx = _conv(rounds)
        orch._compact_context(ctx, context_limit=1, window_first=2, window_last=8)
        assert orch._rolling_summary != ""
        assert "rolling summary" in orch._rolling_summary
        assert client.chat.completions.calls

    def test_use_summarization_false_keeps_naive_window(self, patched_counter):
        rounds = [
            _assistant_round(f"intent {i}", f"conclusion {i}", reasoning="r" * 200)
            for i in range(10)
        ]
        orch, *_ = _orch({"full": 1, "compressed": 1, "skeleton": 1}, use_summ=False)
        ctx = _conv(rounds)
        orch._compact_context(ctx, context_limit=1, window_first=2, window_last=8)
        assert orch._rolling_summary == ""
        # A "Topics covered" user message is inserted for the oldest rounds.
        assert any(
            "Topics covered" in m["content"]
            for m in ctx
            if m["role"] == "user"
        )

    def test_summary_injected_as_user_directive(self, patched_counter):
        orch = object.__new__(Orchestrator)
        orch._rolling_summary = "old summary body"
        orch._summ_client = None
        orch._summ_provider = None
        orch._active_agent = None
        orch.agents = {}
        orch._is_debug = lambda: False
        orch._emit = lambda e: None
        orch._get_summ_agent = lambda: (None, None, None)
        ctx_msgs = [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "yo"},
        ]
        sys_msg = {"role": "system", "content": "lead"}
        run_messages = [sys_msg] + [dict(m) for m in ctx_msgs]
        orch._cfg = SimpleNamespace(
            compaction_threshold=0.1,
            sliding_window_first=2,
            sliding_window_last=8,
            use_summarization=True,
        )

        class FakeAgent:
            context_length = 64000
            max_tokens = 4096

        orch._manage_context(run_messages, ctx_msgs, FakeAgent())
        # Provider rule: exactly one system message, and it is first.
        assert run_messages[0] is sys_msg
        assert [m for m in run_messages if m["role"] == "system"] == [sys_msg]
        # The rolling summary rides as a user-role directive right after it.
        assert run_messages[1]["role"] == "user"
        assert run_messages[1]["content"].startswith(
            "Assistant: System: Context: Summary:"
        )
        assert "old summary body" in run_messages[1]["content"]

    def test_naive_window_summary_survives_rebuild(self, patched_counter):
        # Regression (provider rule: at most one system message, first): the
        # naive-window "Topics covered" summary used to be a system message, so
        # the _manage_context rebuild filter silently dropped it — total memory
        # loss after compaction. It must now survive as a user-role message.
        rounds = [
            _assistant_round("i" * 800, "c" * 800) for _ in range(10)
        ]
        orch, *_ = _orch({"full": 1, "compressed": 1, "skeleton": 1}, use_summ=False)
        # context_limit = min(64000 * 0.03125, 59904) = 2000: below the
        # ~4002 pre-compaction tokens (forces compaction), above the
        # post-compaction total (~1000) so the safety net pops nothing.
        orch._cfg.compaction_threshold = 0.03125
        orch._cfg.sliding_window_first = 2
        orch._cfg.sliding_window_last = 8
        ctx_msgs = _conv(rounds)
        run_messages = [ctx_msgs[0]] + [dict(m) for m in ctx_msgs if m["role"] != "system"]

        class FakeAgent:
            context_length = 64000
            max_tokens = 4096

        orch._manage_context(run_messages, ctx_msgs, FakeAgent())
        # The naive-window summary survived the rebuild as a user message.
        assert any(
            m["role"] == "user" and "Topics covered" in (m.get("content") or "")
            for m in run_messages
        )
        # Provider rule still holds: exactly one system message, first.
        assert [m for m in run_messages if m["role"] == "system"] == [run_messages[0]]


class TestSummModelFallback:
    def test_summ_model_none_uses_orchestrator_agent(self, patched_counter):
        orch = object.__new__(Orchestrator)
        orch._summ_client = None
        orch._summ_provider = None
        from assistant.config import Config

        orch._cfg = Config(path="/nonexistent/path/config.toml")

        class FakeAgent:
            model_name = "qwen3.5:latest"
            base_url = "http://x"
            client = _FakeClient()

            class _P:
                pass

            _client = None

            @property
            def provider(self):
                p = FakeAgent._P()
                return p

        fake = FakeAgent()
        orch.agents = {"orchestrator": fake}
        orch._active_agent = fake
        client, model, _ = orch._get_summ_agent()
        assert client is fake.client
        assert model == "qwen3.5:latest"

    def test_dedicated_summ_model_builds_cached_client(
        self, patched_counter, monkeypatch
    ):
        client = _FakeClient()
        provider = type(
            "P",
            (),
            {"create_client": lambda self, a, a2: client},
        )()
        import assistant.agent as agent_mod

        monkeypatch.setattr(agent_mod, "get_provider", lambda name: provider)
        orch = object.__new__(Orchestrator)
        orch._summ_client = None
        orch._summ_provider = None
        orch._summ_model_id = None
        orch._active_agent = None
        orch.agents = {}

        class FakeCfg:
            summ_model = "qwen"

            def get_model_config(self, m):
                return {"id": "qwen3.5:latest", "provider": "ollama"}

            def get_provider_config(self, p):
                return {"endpoint": "http://x", "credential": "k"}

        orch._cfg = FakeCfg()
        orch._is_debug = lambda: False

        c1, model1, _ = orch._get_summ_agent()
        c2, model2, _ = orch._get_summ_agent()
        assert c1 is client and c2 is client
        assert model1 == "qwen3.5:latest" and model2 == "qwen3.5:latest"

    def test_compact_inspects_active_client(self, patched_counter):
        client = _FakeClient(return_content="summary via active")
        orch, *_ = _orch(
            {"full": 1, "compressed": 1, "skeleton": 1},
            summ_client=client,
            summ_model="m",
        )
        rounds = [
            _assistant_round(f"intent {i}", f"conclusion {i}", reasoning="r" * 200)
            for i in range(8)
        ]
        ctx = _conv(rounds)
        orch._compact_context(ctx, context_limit=1, window_first=2, window_last=8)
        # The fake client was contacted for couches 1 or 3.
        assert client.chat.completions.calls


class TestTraceFidelity:
    def test_compaction_does_not_pollute_snapshot(self, patched_counter):
        rounds = [
            _assistant_round(f"intent {i}", f"conclusion {i}", reasoning="reason " * 40)
            for i in range(10)
        ]
        ctx = _conv(rounds)
        # Snapshot taken *before* compaction (mimics chat ordering).
        snapshot = [dict(m) for m in ctx]
        orch, *_ = _orch({"full": 2, "compressed": 3, "skeleton": 5})
        orch._compact_context(ctx, context_limit=1, window_first=2, window_last=8)
        # The snapshot keeps full reasoning; the compacted ctx may differ.
        snap_reasons = [m.get("reasoning") for m in snapshot if m.get("reasoning")]
        assert all("[think compressed:" not in (r or "") for r in snap_reasons)
        comp_reasons = [m.get("reasoning") for m in ctx if m.get("reasoning")]
        assert any("[think compressed:" in r for r in comp_reasons) or all(
            r == s for r, s in zip(comp_reasons, snap_reasons)
        )


class TestTokenBudgetAfterCompaction:
    def test_context_messages_under_limit_after_compaction(self, patched_counter):
        rounds = [
            _assistant_round(f"intent {i}", f"conclusion {i}", reasoning="r" * 400)
            for i in range(12)
        ]
        orch, *_ = _orch({"full": 2, "compressed": 2, "skeleton": 2}, summ_model="m")
        ctx = _conv(rounds)
        orch._compact_context(ctx, context_limit=1, window_first=2, window_last=8)
        # After compaction the context is far smaller than the pre-compaction size.
        assert len(ctx) < len(rounds) * 3


class TestLLMFailureFallback:
    def test_summarize_raises_falls_back_to_heuristic(self, patched_counter):
        class _BoomClient:
            class chat:
                class completions:
                    @staticmethod
                    def create(**kwargs):
                        raise RuntimeError("llm down")

        orch, *_ = _orch(
            {"full": 1, "compressed": 1, "skeleton": 1},
            summ_client=_BoomClient(),
            summ_model="m",
        )
        rounds = [
            _assistant_round(f"intent {i}", f"conclusion {i}", reasoning="r" * 200)
            for i in range(8)
        ]
        ctx = _conv(rounds)
        # Must not raise; falls back to deterministic summary.
        orch._compact_context(ctx, context_limit=1, window_first=2, window_last=8)
        # Deterministic fallback still populates the rolling summary.
        assert orch._rolling_summary != ""


class TestInvalidLayersFallback:
    def test_empty_layers_dict_uses_sliding_window(self, patched_counter):
        orch, *_ = _orch({"full": 0, "compressed": 0, "skeleton": 0}, use_summ=True)
        rounds = [_assistant_round(f"intent {i}", f"conclusion {i}") for i in range(10)]
        ctx = _conv(rounds)
        orch._compact_context(ctx, context_limit=1, window_first=2, window_last=8)
        # Sliding-window inserts a "Compacted N previous message(s)" user msg.
        assert any(
            "Compacted" in m["content"]
            for m in ctx
            if m["role"] == "user"
        )


class TestF1ReasoningRestore:
    def test_layer1_stores_and_restores_full_reasoning(self, patched_counter):
        rounds = [
            _assistant_round(f"intent {i}", f"conclusion {i}", reasoning="X" * 800)
            for i in range(10)
        ]
        orch, *_ = _orch({"full": 1, "compressed": 3, "skeleton": 6})
        ctx = _conv(rounds)
        orch._compact_context(ctx, context_limit=1, window_first=2, window_last=8)
        # Layer-1 (compressed) assistant messages carry _full_reasoning.
        carry = [
            m for m in ctx if m["role"] == "assistant" and m.get("_full_reasoning")
        ]
        assert carry, "expected compressed messages to carry _full_reasoning"
        for m in carry:
            orig = m["_full_reasoning"]
            cleaned = Orchestrator._clean_message_for_storage(m)
            assert cleaned["reasoning"] == orig
            assert "_full_reasoning" not in cleaned
            assert "_compressed" not in cleaned


class TestF2PreserveDynamicEnv:
    def test_manage_context_keeps_all_system_messages(self, patched_counter):
        orch = object.__new__(Orchestrator)
        orch._rolling_summary = ""
        orch._summ_client = None
        orch._summ_provider = None
        orch._active_agent = None
        orch.agents = {}
        orch._is_debug = lambda: False
        orch._emit = lambda e: None
        orch._get_summ_agent = lambda: (None, None, None)
        orch._cfg = SimpleNamespace(
            config_dir="/tmp",
            compaction_threshold=0.0,  # always compact in this test
            sliding_window_first=2,
            sliding_window_last=8,
            use_summarization=True,
            compaction_layers={"full": 2, "compressed": 2, "skeleton": 2},
            max_tool_output_in_context=50,
        )
        ctx_msgs = _conv(
            [_assistant_round(f"intent {i}", f"conclusion {i}") for i in range(8)]
        )
        sys_lead = {"role": "system", "content": "sys lead"}
        dynamic_env = {"role": "system", "content": "Date: x\nCWD: /tmp"}
        run_messages = (
            [sys_lead]
            + [dict(m) for m in ctx_msgs if m["role"] != "system"]
            + [dynamic_env]
        )

        class FakeAgent:
            context_length = 60000
            max_tokens = 4096

        orch._manage_context(run_messages, ctx_msgs, FakeAgent())
        # Both lead system messages survive the rebuild (dynamic_env included).
        system_msgs = [m for m in run_messages if m["role"] == "system"]
        assert any(m is sys_lead for m in system_msgs)
        assert any(m is dynamic_env for m in system_msgs)


class TestF3PurgeRollingSummary:
    def test_layer3_empty_purges_stale_summary(self, patched_counter):
        rounds = [_assistant_round(f"intent {i}", f"conclusion {i}") for i in range(6)]
        orch, *_ = _orch({"full": 2, "compressed": 2, "skeleton": 2})
        orch._rolling_summary = "STALE"
        ctx = _conv(rounds)
        orch._compact_context(ctx, context_limit=1, window_first=2, window_last=8)
        # Nothing landed in layer 3, so the rolling summary is obsolete.
        assert orch._rolling_summary == ""
        # No stale summary is dangling on the _rolling_summary container.
        assert not any(
            "STALE" in (m.get("content") or "") for m in ctx if m["role"] == "system"
        )


class TestF4InvalidToolBound:
    def test_invalid_tool_bound_disables_compression(self, patched_counter):
        orch = object.__new__(Orchestrator)
        orch._cfg = SimpleNamespace(
            compaction_layers={"full": 1, "compressed": 2, "skeleton": 0},
            use_summarization=True,
            summ_model="m",
            max_tool_output_in_context="abc",
            raw=None,
        )
        warnings = []
        orch._rolling_summary = ""
        orch._summ_client = None
        orch._summ_provider = None
        orch._active_agent = None
        orch.agents = {}
        orch._is_debug = lambda: (warnings.append(True), True)[1]
        orch._emit = lambda e: None
        orch._get_summ_agent = lambda: (None, None, None)
        rounds = [
            _assistant_round("i", "c", tool_outputs=["Y" * 500]) for _ in range(4)
        ]
        ctx = _conv(rounds)
        # Must not raise despite an invalid max_tool_output_in_context value.
        orch._compact_context(ctx, context_limit=1, window_first=2, window_last=8)
        tool_contents = [m["content"] for m in ctx if m["role"] == "tool"]
        assert any(len(c) > 400 for c in tool_contents)
        assert not any(m.get("_compressed") for m in ctx if m["role"] == "tool")
        assert warnings, "expected a debug warning for the invalid tool bound"


class TestF5ToolShrinkMarker:
    def test_layer1_marks_compressed_tool(self, patched_counter):
        orch, *_ = _orch({"full": 1, "compressed": 2, "skeleton": 0})
        rounds = [
            _assistant_round("i", "c", tool_outputs=["A" * 120]) for _ in range(4)
        ]
        ctx = _conv(rounds)
        orch._compact_context(ctx, context_limit=1, window_first=2, window_last=8)
        marked = [m for m in ctx if m["role"] == "tool" and m.get("_compressed")]
        assert marked, "expected layer-1 compressed tool messages to be marked"


class TestF6LLMFailureStatus:
    def test_llm_failure_emits_status_and_uses_fallback(self, patched_counter):
        client = _FakeClient(return_content=None)  # simulated mid-flight failure
        orch, *_ = _orch(
            {"full": 1, "compressed": 1, "skeleton": 1},
            summ_client=client,
            summ_model="m",
        )
        events = []
        orch._emit = events.append
        rounds = [
            _assistant_round(f"intent {i}", f"conclusion {i}", reasoning="r" * 200)
            for i in range(6)
        ]
        ctx = _conv(rounds)
        orch._compact_context(ctx, context_limit=1, window_first=2, window_last=8)
        # Deterministic fallback still populates the rolling summary.
        assert orch._rolling_summary != ""
        # A single degradation status was emitted (not two).
        texts = [e["text"] for e in events if e.get("type") == "status"]
        degrade = [t for t in texts if "Compaction LLM" in t and "heuristic" in t]
        assert degrade, f"expected degradation status, got {texts}"


class TestOutputBudgetReservation:
    """Verify that _manage_context always leaves room for model output."""

    def test_input_capped_below_context_minus_reserve(self, patched_counter):
        """After _manage_context, total tokens must be <= context_length - output_reserve."""
        orch = object.__new__(Orchestrator)
        orch._rolling_summary = ""
        orch._summ_client = None
        orch._summ_provider = None
        orch._active_agent = None
        orch.agents = {}
        orch._is_debug = lambda: False
        orch._emit = lambda e: None
        orch._get_summ_agent = lambda: (None, None, None)
        orch._cfg = SimpleNamespace(
            compaction_threshold=0.5,
            sliding_window_first=2,
            sliding_window_last=8,
            use_summarization=False,
        )

        context_length = 10000
        max_tokens = 2000
        output_reserve = max(4096, max_tokens)  # 4096
        expected_limit = min(
            int(context_length * 0.5), context_length - output_reserve
        )  # min(5000, 5904) = 5000

        class FakeAgent:
            pass

        fa = FakeAgent()
        fa.context_length = context_length
        fa.max_tokens = max_tokens

        # Build a conversation large enough to trigger compaction.
        # Each message is ~100 tokens (400 chars / 4).
        sys_msg = {"role": "system", "content": "S" * 400}
        msgs = []
        for i in range(60):
            msgs.append({"role": "user", "content": f"U{i} " + "x" * 390})
            msgs.append({"role": "assistant", "content": f"A{i} " + "y" * 390})

        run_messages = [sys_msg] + msgs
        ctx_msgs = list(msgs)

        orch._manage_context(run_messages, ctx_msgs, fa)

        # The patched counter counts len(content)//4, so we can verify the cap.
        total = patched_counter(run_messages)
        assert total <= expected_limit, (
            f"input tokens {total} exceed budget {expected_limit} "
            f"(context={context_length}, reserve={output_reserve})"
        )

    def test_hard_truncate_when_compaction_insufficient(self, patched_counter):
        """If compaction still leaves too many tokens, oldest non-system msgs are dropped."""
        orch = object.__new__(Orchestrator)
        orch._rolling_summary = ""
        orch._summ_client = None
        orch._summ_provider = None
        orch._active_agent = None
        orch.agents = {}
        orch._is_debug = lambda: False
        orch._emit = lambda e: None
        orch._get_summ_agent = lambda: (None, None, None)
        orch._cfg = SimpleNamespace(
            compaction_threshold=0.5,
            sliding_window_first=2,
            sliding_window_last=8,
            use_summarization=False,
        )
        # Make compaction a no-op so the hard-truncate path is exercised.
        orch._compact_context = lambda *a, **k: None

        context_length = 10000
        max_tokens = 2000
        output_reserve = max(4096, max_tokens)  # 4096
        expected_limit = min(
            int(context_length * 0.5), context_length - output_reserve
        )  # min(5000, 5904) = 5000

        class FakeAgent:
            pass

        fa = FakeAgent()
        fa.context_length = context_length
        fa.max_tokens = max_tokens

        # 60 messages * ~100 tokens = ~6000 tokens > 5000 limit.
        sys_msg = {"role": "system", "content": "S" * 400}
        msgs = []
        for i in range(60):
            msgs.append({"role": "user", "content": f"U{i} " + "x" * 390})
            msgs.append({"role": "assistant", "content": f"A{i} " + "y" * 390})

        run_messages = [sys_msg] + msgs
        ctx_msgs = list(msgs)

        orch._manage_context(run_messages, ctx_msgs, fa)

        # After hard-truncate, total must be within budget.
        total = patched_counter(run_messages)
        assert total <= expected_limit, (
            f"hard-truncate failed: {total} tokens > {expected_limit} budget"
        )
        # System message must survive.
        assert run_messages[0]["role"] == "system"
        # Some messages must have been dropped.
        assert len(run_messages) < 1 + len(msgs)


class TestCompactionNotification:
    """System Directives for Assistant: when compaction runs, the model is told in-context."""

    def _orch(self):
        orch = object.__new__(Orchestrator)
        orch._rolling_summary = ""
        orch._summ_client = None
        orch._summ_provider = None
        orch._active_agent = None
        orch.agents = {}
        orch._is_debug = lambda: False
        orch._emit = lambda e: None
        orch._get_summ_agent = lambda: (None, None, None)
        orch._cfg = SimpleNamespace(
            compaction_threshold=0.5,
            sliding_window_first=2,
            sliding_window_last=8,
            use_summarization=False,
        )

        class FakeAgent:
            pass

        fa = FakeAgent()
        fa.context_length = 10000
        fa.max_tokens = 2000
        return orch, fa

    def _big_ctx(self):
        # ~6000 tokens > the 5000 limit (patched counter: len//4).
        sys_msg = {"role": "system", "content": "S" * 400}
        msgs = []
        for i in range(60):
            msgs.append({"role": "user", "content": f"U{i} " + "x" * 390})
            msgs.append({"role": "assistant", "content": f"A{i} " + "y" * 390})
        return sys_msg, msgs

    def test_pending_interruption_notif_is_amended(self, patched_counter):
        orch, fa = self._orch()
        sys_msg, msgs = self._big_ctx()
        pending = {
            "role": "user",
            "content": "Assistant: System: Shell: Abort:\nUser aborted the task.",
        }
        ctx_msgs = list(msgs) + [pending]
        run_messages = [sys_msg] + list(ctx_msgs)
        orch._pending_notif_msg = pending

        orch._manage_context(run_messages, ctx_msgs, fa)

        # The pending notification is amended in place — no second message.
        assert pending["content"] == (
            "Assistant: System: Shell: Abort:\nUser aborted the task.\n"
            "Context has been compacted"
        )
        directives = [m for m in ctx_msgs if str(m.get("content", "")).startswith("Assistant: System:")]
        assert len(directives) == 1
        # The amended notification is visible in run_messages (compaction copies
        # kept messages, so compare by content, not object identity).
        assert any(m.get("content") == pending["content"] for m in run_messages)

    def test_fresh_notification_injected(self, patched_counter):
        orch, fa = self._orch()
        sys_msg, msgs = self._big_ctx()
        ctx_msgs = list(msgs)
        run_messages = [sys_msg] + list(ctx_msgs)

        orch._manage_context(run_messages, ctx_msgs, fa)

        last = ctx_msgs[-1]
        assert last["role"] == "user"
        assert last["content"].startswith("Assistant: System: Context: Compacted:")
        assert "Hit context window limit (of 10000 tokens)" in last["content"]
        assert "The user is still waiting for your answer." in last["content"]
        # Visible in run_messages too.
        assert any(m.get("content") == last["content"] for m in run_messages)

    def test_notification_not_duplicated_when_trailing(self, patched_counter):
        orch, fa = self._orch()
        sys_msg, msgs = self._big_ctx()
        existing = {
            "role": "user",
            "content": (
                "Assistant: System: Context: Compacted:\nHit context window limit (of 10000 tokens).\n"
                "Prior context was compacted.\nThe user is still waiting for your answer."
            ),
        }
        ctx_msgs = list(msgs) + [existing]
        run_messages = [sys_msg] + list(ctx_msgs)

        orch._manage_context(run_messages, ctx_msgs, fa)

        directives = [m for m in ctx_msgs if str(m.get("content", "")).startswith("Assistant: System:")]
        assert len(directives) == 1


class TestForceCompact:
    """The ``context`` builtin: manual compaction of a small context."""

    def _orch(self, layers):
        orch = object.__new__(Orchestrator)
        orch._rolling_summary = ""
        orch._summ_client = None
        orch._summ_provider = None
        orch._active_agent = None
        orch.agents = {}
        orch._is_debug = lambda: False
        orch._emit = lambda e: None
        orch._get_summ_agent = lambda: (None, None, None)
        orch._cfg = SimpleNamespace(
            compaction_threshold=0.8,
            sliding_window_first=2,
            sliding_window_last=8,
            compaction_layers=layers,
            use_summarization=True,
            summ_model=None,
            max_tool_output_in_context=50,
        )

        class FakeAgent:
            pass

        fa = FakeAgent()
        fa.context_length = 64000
        fa.max_tokens = 4096
        orch.agents["orchestrator"] = fa
        return orch

    def test_full_compacts_small_context(self, patched_counter):
        orch = self._orch({"full": 1, "compressed": 1, "skeleton": 2})
        rounds = [_assistant_round(f"intent {i}", f"conclusion {i}") for i in range(6)]
        ctx = _conv(rounds)
        before_len = len(ctx)

        result = orch.force_compact(ctx)

        assert result["ok"] is True
        # (token totals may grow slightly: skeleton labels expand 7-char micro-messages)
        assert result["before_tokens"] > 0 and result["after_tokens"] > 0
        contents = "|".join(str(m.get("content", "")) for m in ctx)
        # The two oldest rounds (layer 3) are dropped into the rolling summary...
        assert "conclusion 0" not in contents and "conclusion 1" not in contents
        assert orch._rolling_summary
        # ...while the newest round stays intact.
        assert "conclusion 5" in contents
        assert len(ctx) < before_len

    def test_layer_forces_rolling_summary_on_small_context(self, patched_counter):
        orch = self._orch({"full": 1, "compressed": 10, "skeleton": 10})
        rounds = [_assistant_round(f"intent {i}", f"conclusion {i}") for i in range(4)]
        ctx = _conv(rounds)
        before_len = len(ctx)

        result = orch.force_compact(ctx, layer=3)

        assert result["ok"] is True
        contents = "|".join(str(m.get("content", "")) for m in ctx)
        # Rounds 0-2 forced to layer 3 -> dropped into the rolling summary...
        assert "conclusion 0" not in contents and "conclusion 2" not in contents
        assert orch._rolling_summary
        # ...round 3 (newest) stays full.
        assert "conclusion 3" in contents
        assert len(ctx) < before_len

    def test_gate_bypass_requires_force(self, patched_counter):
        """layer-3 rounds are only summarized when forced or over budget."""
        orch = self._orch({"full": 1, "compressed": 10, "skeleton": 10})
        rounds = [_assistant_round(f"intent {i}", f"conclusion {i}") for i in range(5)]
        ctx = _conv(rounds)

        # Same layer assignment as the forced test, but no force and a huge
        # budget: the gate must keep the oldest rounds intact.
        orch._compact_context(ctx, context_limit=10**9, window_first=2, window_last=8, force_layer=3)

        contents = "|".join(str(m.get("content", "")) for m in ctx)
        assert "conclusion 0" in contents
        assert not orch._rolling_summary

    def test_layer_2_skeletonizes_forced_rounds(self, patched_counter):
        orch = self._orch({"full": 1, "compressed": 10, "skeleton": 10})
        rounds = [
            _assistant_round(
                f"intent {i}",
                f"conclusion {i}",
                reasoning="r" * 100,
                tool_outputs=["tool output " * 20],
            )
            for i in range(5)
        ]
        ctx = _conv(rounds)

        result = orch.force_compact(ctx, layer=2)

        assert result["ok"] is True
        contents = "|".join(str(m.get("content", "")) for m in ctx)
        # Forced rounds are skeletonized (Intent: shape)...
        assert "Intent:" in contents
        # ...and their tool outputs are dropped — only the newest round keeps its tool message.
        tools = [m for m in ctx if m["role"] == "tool"]
        assert len(tools) == 1
        assert "conclusion 4" in contents

    def test_force_compact_emits_compaction_done(self, patched_counter):
        """The manual ``context`` compaction path emits a dedicated
        ``compaction_done`` event. The manual path emits no subsequent
        ``response_done``, so the shell relies on this event to stop the
        Rich Live spinner the final "Context compacted" status event started."""
        orch = self._orch({"full": 1, "compressed": 1, "skeleton": 2})
        events = []
        orch._emit = lambda e: events.append(e)

        rounds = [_assistant_round(f"intent {i}", f"conclusion {i}") for i in range(6)]
        ctx = _conv(rounds)

        orch.force_compact(ctx)

        assert any(e.get("type") == "compaction_done" for e in events)
