import re
import json
from typing import List, Dict, Any, Callable
from openai import OpenAI

from assistant.config import get_config
from assistant.memory import memory
from assistant.tools import TOOL_REGISTRY


# Handoff exception to break the tool loop and switch agents
class AgentHandoff(Exception):
    def __init__(self, target_agent: str):
        self.target_agent = target_agent


class Agent:
    def __init__(self, agent_id: str, cfg):
        self.id = agent_id
        config = cfg.get_agent_config(agent_id)

        self.name = config.get("name", agent_id)
        self.instructions = config.get("instructions", "")

        # Resolve Model
        model_id = config.get("model", "default")
        model_cfg = cfg.get_model_config(model_id)
        self.model_name = model_cfg.get("id", "qwen3.5:latest")

        # Resolve Provider
        provider_id = model_cfg.get("provider", "ollama")
        provider_cfg = cfg.get_provider_config(provider_id)

        # Initialize Client
        base_url = provider_cfg.get("endpoint", "http://localhost:11434/v1")
        api_key = provider_cfg.get("credential", "ollama")
        self.client = OpenAI(base_url=base_url, api_key=api_key)

        # Gather Tools
        tool_names = config.get("tools", [])
        self.tools = []
        for t_name in tool_names:
            if t_name in TOOL_REGISTRY:
                self.tools.append(TOOL_REGISTRY[t_name]["spec"])

        # Gather Handoffs
        self.handoffs = config.get("handoffs", [])
        for target in self.handoffs:
            target_config = cfg.get_agent_config(target)
            target_desc = target_config.get(
                "description", f"Hand off to the {target} agent."
            )
            self.tools.append(
                {
                    "type": "function",
                    "function": {
                        "name": f"transfer_to_{target}",
                        "description": f"Transfer conversation to the '{target}' agent. CRITICAL USE CASE: {target_desc}",
                        "parameters": {
                            "type": "object",
                            "properties": {},
                            "required": [],
                        },
                    },
                }
            )


class Orchestrator:
    def __init__(self, on_event: Callable[[dict], None] = None):
        import builtins

        if not (
            hasattr(builtins, "__xonsh__") and hasattr(builtins.__xonsh__, "execer")
        ):
            from xonsh.main import setup

            setup()

        self.cfg = get_config()
        self.on_event = on_event

        # Load all agents dynamically
        self.agents = {}
        agents_dict = self.cfg.raw.get("agent", {})
        for a_id in agents_dict:
            self.agents[a_id] = Agent(a_id, self.cfg)

        # Ensure we have an orchestrator
        if "orchestrator" not in self.agents:
            print(
                "Warning: No 'orchestrator' agent found in config. Relying on fallback."
            )

    def _emit(self, event: dict):
        if self.on_event:
            self.on_event(event)

    def _extract_think_and_content(self, content: str) -> tuple:
        if not content:
            return ("", "")
        think_match = re.search(r"<think>(.*?)</think>", content, flags=re.DOTALL)
        think_text = think_match.group(1).strip() if think_match else ""
        visible = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()
        return (visible, think_text)

    def chat(
        self,
        user_input: str,
        user_id: str = "anonymous",
        context_messages: List[Dict[str, Any]] = None,
        on_event: Callable[[dict], None] = None,
    ) -> List[Dict[str, Any]]:
        self.cfg = get_config(force_reload=True)
        if on_event:
            self.on_event = on_event

        if context_messages is None:
            context_messages = []

        self._emit({"type": "status", "text": "Analyzing..."})

        # Prepend memory text only if enabled
        memory_str = ""
        if self.cfg.memory_enabled:
            try:
                mem = memory.search(query=user_input, user_id=user_id, limit=3)
                results = mem.get("results", [])
                memory_str = "\n".join(f"- {e['memory']}" for e in results)
            except:
                pass

        context_messages.append({"role": "user", "content": user_input})

        # Start with the orchestrator
        active_agent_id = "orchestrator"

        total_turns = 0
        max_turns = self.cfg.max_turns

        while total_turns < max_turns:
            if active_agent_id not in self.agents:
                context_messages.append(
                    {
                        "role": "assistant",
                        "content": f"Error: Agent '{active_agent_id}' not found.",
                    }
                )
                break

            agent = self.agents[active_agent_id]
            self._emit({"type": "status", "text": f"[{agent.name}] Thinking..."})

            # Prepare messages: inject system prompt for the current agent
            sys_prompt = agent.instructions
            if memory_str:
                # TODO: add current time as last message timestamp and memory timestamp for time awareness
                sys_prompt += f"\n\nRelevant Memories:\n{memory_str}"

            # Filter existing system prompts and prepend the active one
            run_messages = [{"role": "system", "content": sys_prompt}]
            run_messages.extend([m for m in context_messages if m["role"] != "system"])

            # Call API
            try:
                # Omit tools if empty
                kwargs = {
                    "model": agent.model_name,
                    "messages": run_messages,
                    "temperature": self.cfg.temperature,
                }
                if agent.tools:
                    kwargs["tools"] = agent.tools
                    kwargs["tool_choice"] = "auto"

                response = agent.client.chat.completions.create(**kwargs)
            except Exception as e:
                context_messages.append(
                    {"role": "assistant", "content": f"API Error ({agent.name}): {e}"}
                )
                break

            msg = response.choices[0].message
            content_raw = msg.content or ""
            visible, think_text = self._extract_think_and_content(content_raw)

            reasoning = getattr(msg, "reasoning_content", None) or ""
            if reasoning and not think_text:
                think_text = reasoning.strip()

            if think_text:
                self._emit({"type": "thinking", "text": think_text})

            assistant_msg = {"role": "assistant", "content": visible}

            if msg.tool_calls:
                assistant_msg["tool_calls"] = [
                    {
                        "id": t.id,
                        "type": "function",
                        "function": {
                            "name": t.function.name,
                            "arguments": t.function.arguments,
                        },
                    }
                    for t in msg.tool_calls
                ]
                context_messages.append(assistant_msg)

                handoff_target = None
                for t in msg.tool_calls:
                    fn_name = t.function.name

                    # Process Handoffs
                    if fn_name.startswith("transfer_to_"):
                        target = fn_name.replace("transfer_to_", "")
                        self._emit(
                            {
                                "type": "status",
                                "text": f"Handing off to {target}...",
                            }
                        )
                        # Add essentially a silent system tool response
                        context_messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": t.id,
                                "name": fn_name,
                                "content": f"Successfully transferred to {target}.",
                            }
                        )
                        handoff_target = target
                        # continue

                # Standard Tools
                if fn_name in TOOL_REGISTRY:
                    args = {}
                    try:
                        args = json.loads(t.function.arguments)
                    except:
                        pass

                    # Build display command based on tool type
                    if fn_name == "xonsh":
                        cmd_display = args.get("code", "")
                    elif fn_name == "web_search":
                        query = args.get("query", "")
                        num = args.get("num_results", 5)
                        cmd_display = f'web_search("{query}"{f", num_results={num}" if num != 5 else ""})'
                    elif fn_name == "memory_search":
                        cmd_display = f'memory_search("{args.get("query", "")}")'
                    elif fn_name == "memory_add":
                        text = args.get("text", "")[:50]
                        cmd_display = f'memory_add("{text}...")' if len(args.get("text", "")) > 50 else f'memory_add("{text}")'
                    else:
                        cmd_display = fn_name

                    self._emit(
                        {
                            "type": "tool_command",
                            "tool": fn_name,
                            "command": cmd_display,
                        }
                    )

                    res = TOOL_REGISTRY[fn_name]["fn"](args)
                    self._emit(
                        {
                            "type": "tool_output",
                            "command": cmd_display,
                            "output": res["content"],
                            "is_error": res["is_error"],
                        }
                    )

                    context_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": t.id,
                            "name": fn_name,
                            "content": res["content"],
                        }
                    )
                else:
                    context_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": t.id,
                            "name": fn_name,
                            "content": f"Error: Tool {fn_name} not found.",
                        }
                    )

                if handoff_target:
                    active_agent_id = handoff_target
                    total_turns += 1
                    continue  # Start inner loop with new agent

                # Tool calls processed, continue to get agent's response
                total_turns += 1
                continue  # Loop back to get agent's response to tool outputs

            # No tool calls - agent has generated a response
            self._emit({"type": "status", "text": "Generating response..."})
            context_messages.append(assistant_msg)

            if self.cfg.memory_enabled:
                try:
                    memory.add(context_messages, user_id=user_id)
                except:
                    pass
            break
        else:
            context_messages.append(
                {"role": "assistant", "content": "Max tool executions reached."}
            )

        return context_messages


def query_agent(user_input: str, user_id: str) -> str:
    orch = Orchestrator()
    messages = orch.chat(user_input, user_id)
    return messages[-1]["content"] if messages else "Error: No response generated."
