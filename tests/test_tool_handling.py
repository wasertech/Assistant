"""Tests for the tool-call execution guards in Orchestrator._process_tool_calls.

Covers two regressions:
- a `transfer_to_*` call for a non-existent agent must NOT crash the turn
  (previously it raised ``ValueError`` and dropped the user back to the prompt);
- SIGINT pipe FDs must only be forwarded to tools that declare them (only xonsh),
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
    from assistant.ptk_shell import shell as shell_mod

    monkeypatch.setattr(shell_mod, "_sigint_pipe_r", 7)
    monkeypatch.setattr(shell_mod, "_sigint_pipe_w", 8)

    calls = {}

    def _spy(args, sigint_pipe_r=-1, sigint_pipe_w=None):
        calls["r"] = sigint_pipe_r
        calls["w"] = sigint_pipe_w
        return {"content": "ran", "is_error": False}

    monkeypatch.setitem(tools_mod.TOOL_REGISTRY["xonsh"], "fn", _spy)
    orch._process_tool_calls([_FakeTC("xonsh", '{"code": "echo hi"}')], [])
    assert calls["r"] == 7
    assert calls["w"] == 8
