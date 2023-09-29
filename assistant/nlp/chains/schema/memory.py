
from typing import Sequence

from langchain.schema.messages import BaseMessage, HumanMessage, AIMessage, SystemMessage, FunctionMessage, ChatMessage

def get_buffer_string(
    messages: Sequence[BaseMessage], human_prefix: str = "Human", ai_prefix: str = "AI"
) -> str:
    """Convert sequence of Messages to strings and concatenate them into one string.

    Args:
        messages: Messages to be converted to strings.
        human_prefix: The prefix to prepend to contents of HumanMessages.
        ai_prefix: THe prefix to prepend to contents of AIMessages.

    Returns:
        A single string concatenation of all input messages.

    Example:
        .. code-block:: python

            from langchain.schema import AIMessage, HumanMessage

            messages = [
                HumanMessage(content="Hi, how are you?"),
                AIMessage(content="Good, how are you?"),
            ]
            get_buffer_string(messages)
            >>> <s>[INST] Hi, how are you? [/INST] ```json
            {"action": "Final Answer",
            "action_input": "Good, how are you?",
            "observation": "User has seen this message."
            }
            ```</s>
    """
    user_message = None
    assistant_message = None
    string_messages = []
    for m in messages:
        if isinstance(m, HumanMessage):
            role = human_prefix
        elif isinstance(m, AIMessage):
            role = ai_prefix
        elif isinstance(m, SystemMessage):
            role = "System"
        elif isinstance(m, FunctionMessage):
            role = "Function"
        elif isinstance(m, ChatMessage):
            role = m.role
        else:
            raise ValueError(f"Got unsupported message type: {m}")
        if role == human_prefix:
            user_message = f"[INST] {m.content} [/INST]"
        elif role == ai_prefix:
            assistant_message = f"""```json
{{"action": "Final Answer",
"action_input": "{m.content}",
"observation": "User has seen this message."}}
```"""
        #message = f"{role}: {m.content}"
        # if isinstance(m, AIMessage) and "function_call" in m.additional_kwargs:
        #     message += f"{m.additional_kwargs['function_call']}"
        if user_message and assistant_message:
            string_messages.append(f"<s>{user_message} {assistant_message} </s>")
            user_message = None
            assistant_message = None
        #string_messages.append(f"{message}")

    return str(" \\ ".join(string_messages) + " \\ ") if string_messages else ""