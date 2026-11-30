"""Tests for the tool-call execution guards in Orchestrator._process_tool_calls.

Covers two regressions:
- a `transfer_to_*` call for a non-existent agent must NOT crash the turn
  (previously it raised ``ValueError`` and dropped the user back to the prompt);
- SIGINT pipe FDs must only be forwarded to tools that declare them (only execute),
  otherwise tools such as memory_add fail with ``TypeError``.
"""

from assistant.agent import Orchestrator


class _FakeFn:
    def __init__(self, name, arguments):
        self.name = name
        self.arguments = arguments


class _FakeTC:
    def __init__(self, name, arguments="{}", call_id="call_fake"):
        self.id = call_id
        self.function = _FakeFn(name, arguments)


def _orchestrator():
    # Empty agent roster so no transfer_to_* target ever matches.
    orch = Orchestrator(on_event=lambda e: None)
    orch.agents = {}
    return orch


def test_handoff_to_unknown_agent_returns_tool_error():
    orch = _orchestrator()
    ctx = []
    result = orch._process_tool_calls(
        [_FakeTC("transfer_to_ghost_agent", "{}", "call_1")], ctx
    )
    assert result is None, "unknown transfer target must not hand off"
    assert len(ctx) == 1
    tool_msg = ctx[0]
    assert tool_msg["role"] == "tool"
    assert tool_msg["tool_call_id"] == "call_1"
    assert "ghost_agent" in tool_msg["content"]
    assert "not found" in tool_msg["content"]


def test_non_xonsh_tool_receives_no_sigint_pipes(monkeypatch):
    orch = _orchestrator()
    from assistant import tools as tools_mod

    calls = {}

    def _spy(args, **kwargs):
        calls["kwargs"] = kwargs
        return {"content": "stored", "is_error": False}

    monkeypatch.setitem(tools_mod.TOOL_REGISTRY["memory_add"], "fn", _spy)
    ctx = []
    result = orch._process_tool_calls([_FakeTC("memory_add", '{"text": "x"}')], ctx)
    assert result is None
    assert calls["kwargs"] == {}, f"expected no sigint kwargs, got {calls['kwargs']}"
    assert ctx[-1]["role"] == "tool"
    assert ctx[-1]["content"] == "stored"


def test_xonsh_receives_sigint_pipes(monkeypatch):
    orch = _orchestrator()
    from assistant import tools as tools_mod
    from assistant.shell.core.interface.user.prompt.toolkit import shell as shell_mod

    monkeypatch.setattr(shell_mod, "_sigint_pipe_r", 7)
    monkeypatch.setattr(shell_mod, "_sigint_pipe_w", 8)

    calls = {}

    def _spy(args, sigint_pipe_r=-1, sigint_pipe_w=None):
        calls["r"] = sigint_pipe_r
        calls["w"] = sigint_pipe_w
        return {"content": "ran", "is_error": False}

    monkeypatch.setitem(tools_mod.TOOL_REGISTRY["execute"], "fn", _spy)
    orch._process_tool_calls([_FakeTC("execute", '{"code": "echo hi"}')], [])
    assert calls["r"] == 7
    assert calls["w"] == 8


def test_search_hint_appended_to_tool_output(monkeypatch):
    """Search tools append a hint and set _full_output only when compressed."""
    orch = _orchestrator()
    from assistant import tools as tools_mod
    from assistant.agent import MEMORY_SEARCH_HINT

    def _spy(args, **kwargs):
        return {"content": "mem", "is_error": False, "result_kind": "memory"}

    monkeypatch.setitem(tools_mod.TOOL_REGISTRY["memory_search"], "fn", _spy)
    ctx = []
    orch._process_tool_calls([_FakeTC("memory_search", '{"query": "x"}')], ctx)
    assert len(ctx) == 1
    tool_msg = ctx[0]
    assert tool_msg["role"] == "tool"
    # hint rides the content; not compressed, so no _full_output/_compressed
    assert MEMORY_SEARCH_HINT in tool_msg["content"]
    assert "_full_output" not in tool_msg
    assert tool_msg.get("_compressed") is not True


def test_search_hint_sets_full_output_when_compressed(monkeypatch):
    """Compressed search output restores full content + hint via _full_output."""
    orch = _orchestrator()
    from assistant import tools as tools_mod
    from assistant.agent import MEMORY_SEARCH_HINT

    orch._cfg = type("Cfg", (), {"max_tool_output_in_context": 5})()

    def _spy(args, **kwargs):
        return {
            "content": "m" * 100,
            "is_error": False,
            "result_kind": "memory",
        }

    monkeypatch.setitem(tools_mod.TOOL_REGISTRY["memory_search"], "fn", _spy)
    ctx = []
    orch._process_tool_calls([_FakeTC("memory_search", '{"query": "x"}')], ctx)
    tool_msg = ctx[-1]
    assert tool_msg.get("_compressed") is True
    assert tool_msg["_full_output"] == ("m" * 100) + MEMORY_SEARCH_HINT
    # the visible content is the compressed form plus the hint
    assert MEMORY_SEARCH_HINT in tool_msg["content"]
    assert tool_msg["content"] != ("m" * 100) + MEMORY_SEARCH_HINT
