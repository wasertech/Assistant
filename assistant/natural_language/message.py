"""Message class for LLM responses with reasoning tokens and tool calls."""

import json
from typing import Any, Dict, List, Optional


class Message:
    """Wraps a full LLM response including reasoning tokens, spoken answer, tool calls, and output.

    Usage::

        msg = ?("What time is it?")
        print(msg)           # str: shows the final spoken answer
        print(json.dumps(msg))  # json: shows all fields as JSON

    Attributes:
        spoken: The final answer text displayed to the user.
        reasoning_tokens: Internal reasoning/thinking tokens from the model.
        tool_calls: List of tool/function calls made during response generation.
        output: Raw subprocess or Python output if tools were executed.
        context: Full conversation context messages for reference.
    """

    def __init__(
        self,
        spoken: str = "",
        reasoning_tokens: Optional[List[Dict[str, Any]]] = None,
        tool_calls: Optional[List[Dict[str, Any]]] = None,
        output: Optional[Any] = None,
        context: Optional[List[Dict[str, Any]]] = None,
    ):
        self.spoken = spoken or ""
        self.reasoning_tokens = reasoning_tokens or []
        self.tool_calls = tool_calls or []
        self.output = output
        self.context = context or []

    def __repr__(self) -> str:
        return self.__str__()

    def __str__(self) -> str:
        """Return the spoken (final answer) text."""
        return self.spoken

    def __bool__(self) -> bool:
        return bool(self.spoken)

    def to_dict(self) -> Dict[str, Any]:
        """Convert message to a dictionary."""
        return {
            "spoken": self.spoken,
            "reasoning_tokens": self.reasoning_tokens,
            "tool_calls": self.tool_calls,
            "output": self.output,
            "context": self.context,
        }

    def __json__(self) -> Dict[str, Any]:
        """Rich JSON representation for display."""
        return self.to_dict()
