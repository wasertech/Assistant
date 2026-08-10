"""Trace schema: Conversation/Step dataclasses and execution classification.

Phase 1 of the trace/memory chantier: a step is one API call (one ``chat()``
loop turn), serialized as JSON into the ``steps.payload`` SQLite column.
``dataclassjson``-free: ``to_dict()``/``from_dict()`` are hand-written for the
stdlib ``json`` module.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class Execution(str, Enum):
    """Execution kind of a step, stored as its ``.value`` string."""

    XONSH = "xonsh"
    SUBPROC = "subproc"
    NLP = "nlp"
    TOOL = "tool"


def classify_execution(fn_name: Optional[str], had_tool_calls: bool) -> Execution:
    """Classify a step's execution kind (Phase 1 heuristic).

    Mapping (Phase 1):
    - tool name ``xonsh`` -> ``xonsh`` (no capture distinction yet)
    - tool name ``transfer_to_*`` -> ``nlp``
    - any other tool -> ``tool``
    - turn without tool calls -> ``nlp``

    Gap (Phase 2): distinguishing ``xonsh`` from ``subproc`` via capture/flags
    is deferred; every ``xonsh`` tool call is classified ``xonsh``.
    """
    if fn_name == "xonsh":
        return Execution.XONSH
    if had_tool_calls:
        if fn_name and fn_name.startswith("transfer_to_"):
            return Execution.NLP
        return Execution.TOOL
    return Execution.NLP


@dataclass
class Conversation:
    """A traced conversation (one Orchestrator session)."""

    id: str
    created_at: str
    status: str
    model: Optional[str]
    n_steps: int
    subject: Optional[str]
    first_user: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "created_at": self.created_at,
            "status": self.status,
            "model": self.model,
            "n_steps": self.n_steps,
            "subject": self.subject,
            "first_user": self.first_user,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Conversation":
        return cls(
            id=data["id"],
            created_at=data["created_at"],
            status=data["status"],
            model=data.get("model"),
            n_steps=data.get("n_steps", 0),
            subject=data.get("subject"),
            first_user=data.get("first_user"),
        )


@dataclass
class Step:
    """One API call recorded for a conversation.

    ``messages`` (the full run_messages sent to the API, cleaned) and ``tools``
    are stored in the payload so ``traces regen`` can replay the exact input.
    """

    conversation_id: str
    step: int
    created_at: str
    model: str
    execution: str
    status: str
    user_msg: Optional[Dict[str, Any]] = None
    assistant: Optional[Dict[str, Any]] = None  # {content, reasoning, tool_calls}
    tool_results: List[Dict[str, Any]] = field(default_factory=list)
    tokens: Optional[Dict[str, Any]] = None  # usage (may be absent in streaming)
    edits: List[Dict[str, Any]] = field(default_factory=list)
    messages: Optional[List[Dict[str, Any]]] = None  # run_messages for regen
    tools: Optional[List[Dict[str, Any]]] = None
    response_meta: Optional[Dict[str, Any]] = None  # {id, model, finish_reason, temp}

    def to_dict(self) -> Dict[str, Any]:
        data = {
            "conversation_id": self.conversation_id,
            "step": self.step,
            "created_at": self.created_at,
            "model": self.model,
            "execution": self.execution,
            "status": self.status,
            "user_msg": self.user_msg,
            "assistant": self.assistant,
            "tool_results": self.tool_results,
            "tokens": self.tokens,
            "edits": self.edits,
            "messages": self.messages,
            "tools": self.tools,
        }
        if self.response_meta is not None:
            data["response_meta"] = self.response_meta
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Step":
        return cls(
            conversation_id=data["conversation_id"],
            step=data["step"],
            created_at=data["created_at"],
            model=data["model"],
            execution=data["execution"],
            status=data["status"],
            user_msg=data.get("user_msg"),
            assistant=data.get("assistant"),
            tool_results=data.get("tool_results") or [],
            tokens=data.get("tokens"),
            edits=data.get("edits") or [],
            messages=data.get("messages"),
            tools=data.get("tools"),
            response_meta=data.get("response_meta"),
        )
