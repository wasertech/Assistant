import builtins
import datetime
import getpass
import inspect
import json
import os
import random
import re
import sys
import time
import types
from typing import Any, Callable, Dict, List, Optional

from assistant.config import DEFAULT_CONFIG_PATH, get_config
from assistant.memory import memory
from assistant.natural_language.interface import get_random_thinking_sentence
from assistant.natural_language.kernel.directives import (
    AMENDABLE,
    COMPACTION_MARKER,
    CONTEXT_COMPACTED,
    DIRECTIVE_PREFIX,
    extract_new_prompt_input,
    is_new_prompt_event,
    REASONING_LOOP,
    RESPONSE_TRUNCATED,
    SAY_MISSING,
    SHELL_ABORT,
    context_compacted,
    context_summary,
    shell_interpretation,
)
from assistant.natural_language.providers import get_provider
from assistant.natural_language.xonsh import XONSH_INTRO
from assistant.tools import TOOL_REGISTRY
from assistant.traces.store import store as trace_store
from assistant.utils import count_message_tokens, count_messages_tokens

# Appended to a search tool's output so the model knows the structured result
# object landed in the session (see _process_tool_calls).
CONVERSATION_SEARCH_HINT = (
    "\n\nResults assigned to __conversation__ in the session environment. "
    "You can interact with them using the execute tool. Use `__conversation__?` "
    "to get more information about them."
)
MEMORY_SEARCH_HINT = (
    "\n\nResults assigned to __memory__ in the session environment. "
    "You can interact with them using the execute tool. Use `__memory__?` "
    "to get more information about them."
)

# Bounded number of times a truncated response (finish_reason == "length") may be
# relaunched with a Response: Truncated directive within a single chat() call.
MAX_TRUNCATION_RETRIES = 2


def _abort_actor() -> str:
    """Human-readable name of whoever aborted (Ctrl+C), with a sane fallback.

    ``USER`` may be undefined on some systems/accounts, so fall back through
    ``LOGNAME`` and finally a neutral phrase.
    """
    try:
        name = getpass.getuser().strip()
        if name:
            return name
    except Exception:
        pass
    for var in ("USER", "LOGNAME"):
        name = (os.environ.get(var) or "").strip()
        if name:
            return name
    return "the user"


# Handoff exception to break the tool loop and switch agents
class AgentHandoff(Exception):
    def __init__(self, target_agent: str):
        self.target_agent = target_agent


def _nl_rc_context():
    """Standing context from Assistant NL rc files (.nl/.nlp), if any."""
    try:
        from xonsh.built_ins import XSH

        nl_rc = getattr(XSH, "nl_rc", "") or ""
    except Exception:
        return ""
    if not nl_rc:
        return ""
    return f"\n\nStanding user context (from Assistant NL rc files):\n{nl_rc}"


def _merge_consecutive_same_role(messages):
    """Merge consecutive messages that share a role into a single message.

    Some inference engines reject requests where two or more messages with the
    same role (assistant or user) appear consecutively — e.g. llama.cpp returns
    HTTP 400 "Cannot have 2 or more assistant messages at the end of the list".
    Consecutive same-role messages are joined into one, their content combined
    with ``"\\n".join(...)``.

    Returns a new list; the input is not mutated.
    """
    if not messages:
        return []
    merged = [dict(messages[0])]
    for msg in messages[1:]:
        prev = merged[-1]
        if msg.get("role") == prev.get("role"):
            prev_content = prev.get("content") or ""
            msg_content = msg.get("content") or ""
            parts = [c for c in (prev_content, msg_content) if c]
            if parts:
                prev["content"] = "\n".join(parts)
        else:
            merged.append(dict(msg))
    return merged


class Agent:
    def __init__(self, agent_id: str, cfg, model_override: Optional[str] = None):
        self.id = agent_id
        config = cfg.get_agent_config(agent_id)

        self.name = config.get("name", agent_id)
        self.instructions = config.get("instructions", "")

        # Resolve Model
        model_id = (
            model_override
            if model_override is not None
            else config.get("model", "default")
        )
        model_cfg = cfg.get_model_config(model_id)
        self.model_name = model_cfg.get("id", "qwen3.5:latest")
        self.context_length = model_cfg.get("context_length", 256000)
        # NOTE: config key "max_token" is shared between the completer (wants 1 = single word)
        # and the main agent (wants a full output budget). The clamp below enforces a minimum
        # of 4096 tokens for the agent, so the completer's max_token=1 is safely overridden.
        self.max_tokens = max(4096, int(model_cfg.get("max_token", 4096)))
        self.think = model_cfg.get("think", False)
        self.reasoning_effort = model_cfg.get("reasoning_effort", None)
        # Resolve Provider
        provider_id = model_cfg.get("provider", "ollama")
        provider_cfg = cfg.get_provider_config(provider_id)

        # Initialize Client via provider
        self.base_url = provider_cfg.get("endpoint", "http://localhost:11434/v1")
        self.api_key = provider_cfg.get("credential", "ollama")
        self.provider = get_provider(provider_id)
        self._client = None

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

    @property
    def client(self):
        if self._client is None:
            self._client = self.provider.create_client(self.base_url, self.api_key)
        return self._client

    def close_client(self):
        """Close the client connection to abort any ongoing request."""
        if self._client:
            try:
                self._client.close()
            except:
                pass
            self._client = None


def _usage_to_dict(usage):
    """Normalize a response/chunk usage object into a JSON-safe dict."""
    if usage is None:
        return None
    return {
        "prompt_tokens": getattr(usage, "prompt_tokens", None),
        "completion_tokens": getattr(usage, "completion_tokens", None),
        "total_tokens": getattr(usage, "total_tokens", None),
    }


class Orchestrator:
    def __init__(self, on_event: Callable[[dict], None] = None, is_intro=False):
        # Probe disabled to spare disk I/O in the daily shell — re-enable for debugging:
        # try:
        #     with open("/tmp/orch_probe.log", "a") as _pf:
        #         _pf.write(f"[ORCH-INIT] is_intro={is_intro}\n")
        # except Exception:
        #     pass
        if not (
            hasattr(builtins, "__xonsh__") and hasattr(builtins.__xonsh__, "execer")
        ):
            from xonsh.main import setup

            setup()

        self.on_event = on_event
        self._is_intro = is_intro
        self._last_hist_idx = 0
        self._source_cache = {}  # Cache for function source code {func_id: source}
        self._cfg = None
        self._cfg_mtime = 0
        self.agents = {}

        # Abort control for cancelling ongoing requests
        import threading

        self._abort_event = threading.Event()
        # Cooperative suspend/resume (job control for LM responses): pausing the
        # loop at a step boundary without aborting, so `bg`/`fg` can move it.
        self._suspend_event = threading.Event()
        self._resume_event = threading.Event()

        # Conversation context tracking
        self._last_user_time = None  # Time of last user message
        self._msg_count = 0  # Total messages exchanged

        # Density-layer compaction (Phase 5): rolling summary + dedicated LLM.
        self._rolling_summary = ""  # Couche 3 rolling summary (user-role directive)
        self._summ_client = None  # Lazily built dedicated summarization client
        self._summ_provider = None
        self._summ_model_id = None  # Resolved dedicated model id
        self._active_agent = None  # Agent of the current chat turn
        # Shell-failure trigger for the current chat() call (#3): set when a shell
        # command failed and was routed to the LLM. _record_step reads it to skip
        # mirroring the step into xonsh history (the command is already recorded).
        self._nlp_trigger = None

        # Thinking-loop detection (Phase 8): consecutive thinking turns + one-shot nudge flag.
        self._consecutive_thinking_turns = 0
        self._thinking_warned = False

        # System-protocol notifications (System Directives for Assistant): mark an interrupted
        # turn so the next chat() injects the "User aborted the task" notification,
        # and track whether a compaction happened since the interruption (adds the
        # "Context has been compacted" line). _pending_notif_msg is the live
        # notification dict (amended in place when a compaction follows).
        self._interrupted = False
        self._compacted_since_interrupt = False
        self._pending_notif_msg = None

        self._ensure_config()

        # Session setup: trace recording (Phase 1). Controlled by config
        # traces.enabled (default true); _init_session only needs a conversation
        # id (the session object no longer writes jsonl files).
        self._conversation_id = None
        self._step_counter = 0
        self._traces_ok = False
        self._init_session()

    def abort(self):
        """Abort any ongoing request by closing all agent clients."""
        self._abort_event.set()

        # Close all agent clients to abort ongoing requests
        for agent in self.agents.values():
            if hasattr(agent, "close_client"):
                agent.close_client()

        if self._is_debug():
            sys.stderr.write("[DEBUG] Abort signal sent, clients closed\n")

        # Note: Ollama doesn't support request cancellation server-side.
        # The request will continue processing on the server but client disconnects.
        # To fully cancel, user would need to restart Ollama manually.

    def _check_abort(self):
        """Check if abort was requested. Returns True if should abort."""
        if self._abort_event.is_set():
            if self._is_debug():
                sys.stderr.write("[DEBUG] Abort detected, stopping stream\n")
            return True
        return False

    def suspend(self):
        """Request a cooperative pause at the next step boundary.

        Unlike ``abort()`` this does NOT cancel the request or close clients; it
        just asks the running loop to stop at the next safe point (after the
        current turn's response/tool calls complete) and wait. ``bg``/``fg``
        then move the generation. See ``_wait_if_suspended``.
        """
        self._suspend_event.set()
        if self._is_debug():
            sys.stderr.write("[DEBUG] Suspend requested\n")

    def resume(self):
        """Release a pending cooperative pause so the loop can continue."""
        self._resume_event.set()
        if self._is_debug():
            sys.stderr.write("[DEBUG] Resume signal sent\n")

    def _wait_if_suspended(self):
        """Block at a step boundary until a pending suspend is released.

        Waits in short slices so an abort can still take priority while paused.
        Clears the suspend/resume flags when released. Returns True if the loop
        should stop (abort won), False to continue.
        """
        if getattr(self, "_suspend_event", None) is None or not self._suspend_event.is_set():
            return False
        if self._is_debug():
            sys.stderr.write("[DEBUG] Pausing at step boundary, waiting for resume\n")
        while self._suspend_event.is_set():
            if self._abort_event.is_set():
                break
            # Short slice so abort is honored promptly while paused.
            if self._resume_event.wait(timeout=0.2):
                break
        # Always clear both flags (whether resume or abort released the wait)
        # so a stale suspend can never leak into the next chat() call.
        self._suspend_event.clear()
        self._resume_event.clear()
        # Abort wins: caller breaks out of the loop; otherwise continue.
        return self._abort_event.is_set()

    def _ensure_config(self, force=False):
        """Reload config and agents only if config file changed."""
        try:
            mtime = (
                os.path.getmtime(DEFAULT_CONFIG_PATH)
                if os.path.exists(DEFAULT_CONFIG_PATH)
                else 0
            )
        except OSError:
            mtime = 0

        if force or self._cfg is None or mtime > self._cfg_mtime:
            self._cfg = get_config(force_reload=True)
            self._cfg_mtime = mtime
            # Reload agents but KEEP clients if parameters are identical
            new_agents = {}
            agents_dict = self._cfg.merged.get("agent", {})
            for a_id in agents_dict:
                new_agent = Agent(a_id, self._cfg)
                # If we had this agent before and it's compatible, keep the client
                if a_id in self.agents:
                    old = self.agents[a_id]
                    if (
                        old.model_name == new_agent.model_name
                        and old.base_url == new_agent.base_url
                    ):
                        new_agent._client = old._client
                new_agents[a_id] = new_agent
            self.agents = new_agents

    def _init_session(self):
        """Start a new traced conversation in the SQLite store.

        The v1 JSONL session logging was removed: a conversation row is created
        in ``TraceStore`` and only ``self._conversation_id`` (plus the per-call
        ``self._step_counter``) is kept in memory. Recording is controlled by
        ``traces.enabled`` (default true); when disabled, no DB row is created
        and ``_record_step`` is a no-op.
        """
        self._step_counter = 0
        self._conversation_id = None
        self._traces_ok = False
        if not getattr(self._cfg, "traces_enabled", True):
            return
        try:
            self._conversation_id = trace_store.init_conversation(subject=None)
            self._traces_ok = True
        except Exception as e:
            if self._is_debug():
                sys.stderr.write(f"[DEBUG] _init_session failed: {e}\n")
            # Degraded mode: no DB row. Keep a plain id for session identity but
            # mark traces as unavailable so _record_step short-circuits instead
            # of failing on every step (FK violation on the orphan id).
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            random_suffix = "".join(
                random.choices("abcdefghijklmnopqrstuvwxyz0123456789", k=6)
            )
            self._conversation_id = f"conv_{timestamp}_{random_suffix}"

    def reset_session(self, context_messages=None):
        """Create a new session and optionally compact the context."""
        if context_messages is None:
            context_messages = []
        if self._traces_ok:
            try:
                trace_store.set_status(self._conversation_id, "closed")
            except Exception:
                pass
        # New session == fresh shell state: drop user variables from the live
        # xonsh context (XSH.ctx) so scenarios/sessions don't leak state into
        # each other (runner calls reset_session() per scenario; a leak would
        # make scenario N+1 see variables defined in scenario N, polluting the
        # traces). Keep only the vital keys (__builtins__, __xonsh__).
        try:
            from xonsh.built_ins import XSH

            # Stale search results across a reset would mislead the next
            # session — drop them (they start with __ and would otherwise
            # survive the vital filter).
            stale_search = ("__conversation__", "__memory__")
            vital = {
                k: v
                for k, v in XSH.ctx.items()
                if k.startswith("__") and k not in stale_search
            }
            XSH.ctx.clear()
            XSH.ctx.update(vital)
        except Exception:
            pass
        self._init_session()
        # Reset conversation context tracking for new session
        self._last_user_time = None
        self._msg_count = 0
        return {"session_id": self._conversation_id, "compacted": False}

    def _emit(self, event: dict):
        if self.on_event:
            self.on_event(event)

    def _extract_think_and_content(self, content: str) -> tuple:
        if not content:
            return ("", "")

        # Try to find a complete think block
        think_match = re.search(r"<think>(.*?)</think>", content, flags=re.DOTALL)
        if think_match:
            think_text = think_match.group(1).strip()
            visible = re.sub(
                r"<think>.*?</think>", "", content, flags=re.DOTALL
            ).strip()
            return (visible, think_text)

        # If no closing tag, everything after <think> is thinking
        if "<think>" in content:
            parts = content.split("<think>", 1)
            visible = parts[0].strip()
            think_text = parts[1].strip()
            return (visible, think_text)

        return (content.strip(), "")

    def _get_dynamic_env(self):
        """Coarsened dynamic info for KV-cache stability."""
        cwd = os.getcwd()
        t_now = time.time()
        # Round time to 5 minutes to maximize KV-cache reuse.
        epoch_mins = int(t_now // 300)
        coarse_timestamp = time.strftime(
            "%Y-%m-%d %H:%M:%S", time.localtime(epoch_mins * 300)
        )

        dynamic_env = f"Date: {coarse_timestamp}\nCWD: {cwd}\nLANG: {os.environ.get('LANG', 'en_US.UTF_8')}"
        return cwd, dynamic_env

    def _get_env_summary(self, query: str = "") -> str:
        """Build the environment summary injected into the system prompt.

        Static blocks (cacheable, kept in the ``context.env_summary_ttl`` TTL)
        lead for KV-cache stability; dynamic blocks (relevant commands, recent
        commands, previous conversations) are recomputed each call and appended
        at the end. The env index gate (``context.env_index_enabled``) selects
        between the new index-based source and the legacy minimal ctx scan.
        """
        now = time.time()
        cwd, dynamic_info = self._get_dynamic_env()
        cfg = getattr(self, "_cfg", None)
        ttl = getattr(cfg, "env_summary_ttl", 5.0) if cfg else 5.0

        # Static (cacheable) part.
        if (
            hasattr(self, "_cached_env_summary")
            and getattr(self, "_cached_env_cwd", "") == cwd
            and now - getattr(self, "_cached_env_time", 0) < ttl
        ):
            static = getattr(self, "_cached_env_summary", "")
        else:
            static = self._build_static_env_summary()
            self._cached_env_summary = static
            self._cached_env_cwd = cwd
            self._cached_env_time = now

        blocks = [static] if static else []
        # Dynamic blocks (recomputed every call).
        blocks.extend(self._dynamic_env_blocks(query, cwd))

        final_summary = "\n\n".join(b for b in blocks if b)
        if len(final_summary) > 3000:
            final_summary = final_summary[:2997] + "..."

        return final_summary, dynamic_info

    def _build_static_env_summary(self) -> str:
        """Cacheable environment block (top of the summary)."""
        cfg = getattr(self, "_cfg", None)
        static_budget = getattr(cfg, "env_summary_static_budget", 1200) or 1200
        if getattr(cfg, "env_index_enabled", True):
            try:
                from assistant.envindex import env_index, render_entries

                entries = env_index.all_entries()
                if entries:
                    body = render_entries(entries, budget=static_budget)
                    if body:
                        return "--- Available helpers ---\n" + body
            except Exception:
                pass
            return ""
        # Degraded fallback: legacy minimal ctx scan (when the index is gated
        # off). Mirrors the previous HYPER-MINIMAL behaviour.
        body = self._minimal_ctx_scan()
        if body:
            return "--- User Context ---\n" + body
        return ""

    def _minimal_ctx_scan(self) -> str:
        """Legacy minimal XSH.ctx scan used only when env_index_enabled is off."""
        var_texts = []
        try:
            if hasattr(builtins, "__xonsh__") and hasattr(builtins.__xonsh__, "ctx"):
                ctx = builtins.__xonsh__.ctx
                _safe_types = (int, float, str, bool)
                keys = []
                _xonsh_prefixes = ("XONSH_", "BASH_")
                _system_vars = {"USER", "TERM", "PWD", "LANG", "HOME"}
                try:
                    for k in ctx.keys():
                        if not k.startswith("_") and not k.isupper():
                            if k in _system_vars:
                                continue
                            if any(k.startswith(p) for p in _xonsh_prefixes):
                                continue
                            keys.append(k)
                        if len(keys) >= 20:
                            break
                except Exception:
                    pass

                for k in keys:
                    try:
                        v = ctx[k]
                        if isinstance(v, types.FunctionType):
                            mod = getattr(v, "__module__", "")
                            if mod in ("__main__", "<run_path>"):
                                v_id = id(v)
                                _source_cache = getattr(self, "_source_cache", {})
                                if v_id in _source_cache:
                                    var_texts.append(_source_cache[v_id])
                                else:
                                    if self._is_debug():
                                        try:
                                            src = inspect.getsource(v)
                                            _source_cache[v_id] = src[:500]
                                            var_texts.append(_source_cache[v_id])
                                        except Exception:
                                            pass
                        elif isinstance(v, _safe_types):
                            if k in ("XSH", "builtins", "ctx"):
                                continue
                            var_texts.append(f"${k}={repr(v)[:100]}")
                    except Exception:
                        pass
                    if len(var_texts) >= 5:
                        break
        except Exception:
            pass
        return "\n".join(var_texts) if var_texts else ""

    def _dynamic_env_blocks(self, query: str, cwd=None) -> list:
        """Recomputed-per-call blocks: relevant commands, recent commands,
        previous conversations."""
        cfg = getattr(self, "_cfg", None)
        env_index_on = getattr(cfg, "env_index_enabled", True)
        blocks = []

        # Relevant commands for this request (depends on query, only when the
        # index is enabled and a query was provided).
        if query and env_index_on:
            try:
                from assistant.envindex import env_index, render_entries

                results = env_index.search(query=query, limit=5)
                entries = results.get("results", [])
                if entries:
                    body = render_entries(entries, budget=600)
                    if body:
                        blocks.append(
                            "--- Relevant commands for this request ---\n" + body
                        )
            except Exception:
                pass

        # Suggested completions (Phase 6): typed, frequency-scored suggestions
        # from envindex, separate from "Relevant commands" (focus type+usage).
        if query and env_index_on and getattr(cfg, "suggestions_enabled", True):
            try:
                from assistant.envindex import env_index, render_suggestions

                budget = int(getattr(cfg, "suggestions_budget", 800) or 800)
                # Completion case: when the query is a single token, the user
                # is mid-typing a completion — only names that extend the typed
                # stem are valid candidates (``rm R`` → ``RELEASE_NOTES_*``,
                # never ``README.md``). Multi-token queries stay unfiltered.
                prefix = None
                if len(query.split()) == 1:
                    prefix = query.strip()
                suggestion = env_index.suggestions(query=query, limit=6, prefix=prefix)
                entries = suggestion.get("results", [])
                if entries:
                    body = render_suggestions(entries, budget=budget)
                    if body:
                        blocks.append("--- Suggested completions ---\n" + body)
            except Exception:
                pass

        # Recent shell commands from XSH.history (guarded, deduped), scoped to
        # this project's cwd when the backend records per-entry cwds.
        recent = self._recent_commands(cwd=cwd, limit=10)
        if recent:
            blocks.append("--- Recent commands (this project) ---\n" + "\n".join(recent))

        # Previous conversations for trace-awareness (Phase 1).
        if getattr(cfg, "traces_enabled", True):
            try:
                convs = trace_store.list_conversations(limit=10)
                if convs:
                    conv_lines = ["--- Previous conversations ---"]
                    for c in convs:
                        subject = (c.subject or "")[:60]
                        conv_lines.append(
                            f"- {c.id} ({c.created_at}, {c.model or '?'}, {c.status}, "
                            f"{c.n_steps} steps): {subject}"
                        )
                    blocks.append("\n".join(conv_lines))
            except Exception:
                pass

        return blocks

    def _recent_commands(self, cwd=None, limit: int = 10) -> list:
        """Best-effort recent shell commands from XSH.history, scoped to the
        given project directory when history entries carry a cwd (xonsh saves
        one per entry by default), deduped and truncated. Entries without a
        recorded cwd are always included — there is no way to tell which
        project they came from. Never raises: history must not break the chat
        loop."""
        inps = None
        cwds = None
        try:
            try:
                from xonsh.built_ins import XSH
            except Exception:
                return []
            if XSH is None:
                return []
            history = getattr(XSH, "history", None)
            if history is None:
                return []
            inps = getattr(history, "inps", None)
            cwds = getattr(history, "cwds", None)
            if inps is None and cwds is None:
                # Backend without parallel arrays (e.g. dummy): fall back to
                # items(), which carries no cwd information (no filtering).
                entries = list(history.items())
                inps = [
                    e.get("inp") if isinstance(e, dict) else getattr(e, "cmd", None)
                    for e in entries
                ]
        except Exception:
            return []
        try:
            n = len(inps)
        except Exception:
            return []
        target = os.path.normpath(cwd) if cwd else None
        commands: list = []
        # inps is oldest->newest; walk newest->oldest for recency and stop once
        # the dedup'd list is full (bounded scan window of the last 200).
        for i in range(n - 1, max(0, n - 200) - 1, -1):
            try:
                inp = inps[i]
            except Exception:
                continue
            if not isinstance(inp, str):
                continue
            inp = inp.strip()
            if not inp:
                continue
            if target is not None and cwds is not None:
                try:
                    entry_cwd = cwds[i]
                except Exception:
                    continue
                if entry_cwd and os.path.normpath(entry_cwd) != target:
                    continue
            if inp in commands:
                continue
            commands.append(inp)
            if len(commands) >= limit:
                break
        return [c if len(c) <= 100 else c[:97] + "..." for c in commands]

    def _is_debug(self):
        """Check if debug mode is active via config or ENV."""
        if hasattr(builtins, "__xonsh__") and hasattr(builtins.__xonsh__, "env"):
            if builtins.__xonsh__.env.get("DEBUG"):
                return True
        return os.environ.get("DEBUG", "false").lower() == "true"

    def chat(
        self,
        user_input: str,
        user_id: str = "anonymous",
        context_messages: List[Dict[str, Any]] = None,
        on_event: Callable[[dict], None] = None,
        trigger: str = None,
        interpreted: str = None,
    ) -> List[Dict[str, Any]]:
        _is_debug = self._is_debug()
        if _is_debug:
            sys.stderr.write(f"[DEBUG] chat() started for user_id={user_id}\n")
        _t_start = time.perf_counter()

        _p_t0 = time.perf_counter()
        self._ensure_config()
        if _is_debug:
            sys.stderr.write(
                f"[DEBUG] _ensure_config took {time.perf_counter() - _p_t0:.4f}s\n"
            )

        if on_event:
            self.on_event = on_event
        if context_messages is None:
            context_messages = []

        # Clear abort event at start of new request
        self._abort_event.clear()
        # Shell-failure trigger (#3) for this turn; _record_step reads it to skip
        # the xonsh-history mirror (the command is already recorded by the shell).
        self._nlp_trigger = trigger

        # Install signal handler only right before streaming
        # Only works in main thread; ignore in thread workers
        import signal as _sig

        _sigint_active = True

        def _sigint_handler(signum, frame):
            if not _sigint_active:
                return
            # Close the current streaming response to abort the network request
            if hasattr(self, "_current_stream") and self._current_stream:
                try:
                    self._current_stream.close()
                except Exception:
                    pass
                self._current_stream = None
            for _ag in self.agents.values():
                if hasattr(_ag, "close_client"):
                    _ag.close_client()
            # Set abort event so the streaming loop detects it at line 683
            self._abort_event.set()
            # Also write to the SIGINT pipe so select.select() wakes up
            # This ensures Ctrl+C works during TTS karaoke even when the
            # Orchestrator's handler fires instead of _force_sigint.
            from assistant.shell.core.interface.user.prompt.toolkit import shell as _shell_mod

            if hasattr(_shell_mod, "_sigint_pipe_w") and _shell_mod._sigint_pipe_w >= 0:
                try:
                    os.write(_shell_mod._sigint_pipe_w, b"\x01")
                except OSError:
                    pass
            raise KeyboardInterrupt("Ctrl+C")

        try:
            _sig.signal(_sig.SIGINT, _sigint_handler)
        except ValueError:
            # signal only works in main thread of the main interpreter
            pass

        self._emit({"type": "status", "text": "Searching memory..."})

        # Memory Search (if enabled)
        memory_str = ""
        if self._cfg.memory_enabled:
            _m_t0 = time.perf_counter()
            try:
                mem = memory.search(query=user_input, user_id=user_id, limit=3)
                results = mem.get("results", [])
                global_lines = [f"- {e['content']}" for e in results]
                if global_lines:
                    memory_str = "Recent Memories (global):\n" + "\n".join(global_lines)
            except (KeyError, TypeError):
                pass
            # Project memory: only if a .Assistant.toml exists in the cwd. The
            # read path never creates the file (Phase 3 scope unification).
            # (memory_enabled is already checked by the outer guard.)
            try:
                from assistant import projectfile

                if projectfile.exists():
                    try:
                        pmem = memory.search(
                            query=user_input, user_id=user_id, limit=3, scope="project"
                        )
                        presults = pmem.get("results", [])
                        if presults:
                            project_lines = [f"- {e['content']}" for e in presults]
                            project_block = (
                                "Recent Memories (project .Assistant.toml):\n"
                                + "\n".join(project_lines)
                            )
                            memory_str = (
                                (memory_str + "\n" + project_block)
                                if memory_str
                                else project_block
                            )
                    except (KeyError, TypeError):
                        pass
            except Exception:
                pass
            if memory_str:
                memory_str = f"\n{memory_str}"
            if _is_debug:
                sys.stderr.write(
                    f"[DEBUG] Memory search took {time.perf_counter() - _m_t0:.4f}s\n"
                )
        # System-protocol interruption notification (System Directives for Assistant): if the
        # previous turn was interrupted mid-generation, tell the model so it
        # continues instead of stalling. Injected before this turn's user message
        # so the context order is [...old..., NOTIF, new prompt]. Idempotent: skip
        # when the last message is already such a notification. A pending
        # notification only lives for the turn right after the interruption; any
        # later compaction injects a fresh Shell: Abort directive instead.
        self._pending_notif_msg = None
        if getattr(self, "_interrupted", False):
            _last_ctx = context_messages[-1] if context_messages else None
            _last_content = _last_ctx.get("content", "") if isinstance(_last_ctx, dict) else ""
            if not (
                _last_content.startswith(SHELL_ABORT.prefix)
                or _last_content.startswith(CONTEXT_COMPACTED.prefix)
            ):
                notif_lines = [SHELL_ABORT.render()]
                if getattr(self, "_compacted_since_interrupt", False):
                    notif_lines.append(COMPACTION_MARKER)
                notif_msg = {"role": "user", "content": "\n".join(notif_lines)}
                notif_msg["_tokens"] = count_message_tokens(notif_msg)
                context_messages.append(notif_msg)
                self._pending_notif_msg = notif_msg
            self._interrupted = False
            self._compacted_since_interrupt = False

        self._emit({"type": "status", "text": "Tokenizing..."})
        _u_t0 = time.perf_counter()
        # System-protocol framing: label the user's input as a
        # New Prompt event so the model distinguishes what was typed from system
        # directives elsewhere in the message stream.
        user_msg = {
            "role": "user",
            "content": f"User: Event: New Prompt:\n```txt\n{user_input}\n```",
        }
        user_msg["_tokens"] = count_message_tokens(user_msg)
        self._last_user_time = time.time()
        context_messages.append(user_msg)
        if _is_debug:
            sys.stderr.write(
                f"[DEBUG] User msg added & tokens counted in {time.perf_counter() - _u_t0:.4f}s\n"
            )

        # Shell-failure routing (#2 interpreted + #3 trigger): surface WHY this call
        # is happening as a labeled user-role system message, right after the New
        # Prompt event. Role `user` for provider compatibility; the "Assistant:
        # System:" prefix marks it as a directive (System Directives for Assistant).
        if trigger:
            interp_msg = {
                "role": "user",
                "content": shell_interpretation(user_input, interpreted, trigger).render(),
            }
            interp_msg["_tokens"] = count_message_tokens(interp_msg)
            context_messages.append(interp_msg)

        active_agent_id = "orchestrator"
        total_turns = 0
        max_turns = self._cfg.max_turns or 50

        # Reset thinking-loop detection state for this chat() call.
        self._consecutive_thinking_turns = 0
        self._thinking_warned = False
        # Truncation relaunches used by this chat() call (bounded, see MAX_TRUNCATION_RETRIES).
        truncation_retries = 0

        # Sync the static sys prompt once per session if possible
        # Cache for system prompt tokens to avoid re-calculating identical blocks
        while total_turns < max_turns:
            # Check for abort at start of each turn
            if self._abort_event.is_set():
                self._abort_event.clear()
                context_messages.append(
                    {"role": "assistant", "content": "Aborted by user."}
                )
                break

            # Cooperative pause (job control): if a suspend was requested, block at
            # this step boundary until resumed. The current turn's work is already
            # complete, so nothing is lost or restarted — `bg`/`fg` then move it.
            if self._wait_if_suspended():
                context_messages.append(
                    {"role": "assistant", "content": "Aborted by user."}
                )
                break

            _turn_t0 = time.perf_counter()
            agent = self.agents.get(active_agent_id)
            if not agent:
                raise ValueError(f"Agent {active_agent_id} not found")
            self._active_agent = agent

            # Get fresh env info
            _e_t0 = time.perf_counter()
            env_summary, dynamic_env = self._get_env_summary(user_input)
            if _is_debug:
                sys.stderr.write(
                    f"[DEBUG] _get_env_summary took {time.perf_counter() - _e_t0:.4f}s\n"
                )

            # Construct system prompt (instructions + env + memory)
            sys_prompt = agent.instructions + f"\n{XONSH_INTRO}\n" + env_summary + _nl_rc_context()

            # Add conversation context (time since last user msg, total exchanges)
            if self._last_user_time is not None:
                elapsed = time.time() - self._last_user_time
                days = int(elapsed // 86400)
                hours = int((elapsed % 86400) // 3600)
                mins = int((elapsed % 3600) // 60)
                if days > 0:
                    time_str = f"il y a {days} jour(s)"
                elif hours > 0:
                    time_str = f"il y a {hours} heure(s)"
                else:
                    time_str = f"il y a {mins} minute(s)"
            else:
                time_str = "premier message"

            msg_count = len(context_messages)
            sys_prompt += f"\n\nConversation context:\n- Last user message: {time_str}\n- Total messages exchanged: {msg_count}"

            if memory_str:
                sys_prompt += memory_str

            sys_msg = {"role": "system", "content": sys_prompt}
            _s_t0 = time.perf_counter()

            # Optimization: Cache system prompt tokens
            cache_key = (active_agent_id, hash(sys_prompt))
            if not hasattr(self, "_sys_token_cache"):
                self._sys_token_cache = {}

            if cache_key in self._sys_token_cache:
                sys_msg["_tokens"] = self._sys_token_cache[cache_key]
            else:
                sys_msg["_tokens"] = count_message_tokens(sys_msg)
                self._sys_token_cache[cache_key] = sys_msg["_tokens"]

            if _is_debug:
                sys.stderr.write(
                    f"[DEBUG] Sys prompt tokens ({sys_msg['_tokens']}) counted in {time.perf_counter() - _s_t0:.4f}s\n"
                )

            # Rebuild candidate messages
            run_messages = [sys_msg]
            run_messages.extend([m for m in context_messages if m["role"] != "system"])

            # Merge dynamic context (time, cwd) into the first system message
            # instead of appending a second system message. Qwen3's chat template
            # requires system messages to be at the beginning only.
            if dynamic_env:
                sys_msg["content"] += "\n" + dynamic_env

            # Trace fidelity: snapshot the real conversation before
            # _manage_context mutates run_messages in place (compaction must
            # shape the prompt only, never what is stored in the trace).
            trace_messages = [dict(m) for m in run_messages]

            # Sync tokens and compact if needed
            _ctx_t0 = time.perf_counter()
            self._manage_context(run_messages, context_messages, agent)
            if _is_debug:
                sys.stderr.write(
                    f"[DEBUG] Context management took {time.perf_counter() - _ctx_t0:.4f}s\n"
                )

            # Clean messages for API: remove internal context-only fields
            # (_tokens, _full_output, _full_reasoning, _compressed, ...) that
            # some providers reject. Only public API fields are sent.
            api_messages = []
            for msg in run_messages:
                clean_msg = {k: v for k, v in msg.items() if not k.startswith("_")}
                api_messages.append(clean_msg)
            # Some inference engines reject consecutive same-role messages at the
            # end of the list (llama.cpp HTTP 400 "Cannot have 2 or more assistant
            # messages at the end of the list"). Merge them into one message.
            api_messages = _merge_consecutive_same_role(api_messages)

            # Call API with streaming
            try:
                # Intro mode: no tools, no reasoning — generate fast.
                use_tools = (
                    None if self._is_intro else (agent.tools if agent.tools else None)
                )
                use_think = False if self._is_intro else agent.think
                use_reasoning_effort = (
                    None if self._is_intro else agent.reasoning_effort
                )

                kwargs = agent.provider.build_chat_kwargs(
                    model=agent.model_name,
                    messages=api_messages,
                    temperature=self._cfg.temperature,
                    think=use_think,
                    reasoning_effort=use_reasoning_effort,
                    tools=use_tools,
                    max_tokens=agent.max_tokens,
                )
                if _is_debug:
                    sys.stderr.write(f"[DEBUG] Calling API ({agent.model_name})...\n")

                # Update status - this also starts the thinking spinner in the UI
                self._emit(
                    {
                        "type": "status",
                        "text": f"{agent.name}: {get_random_thinking_sentence()}...",
                    }
                )
                if _is_debug:
                    sys.stderr.write(f"[DEBUG] Emitted status event for {agent.name}\n")

                _api_t0 = time.perf_counter()
                visible, think_text, tool_calls, was_streamed, response_meta = (
                    self._stream_response(agent, kwargs, run_messages)
                )
                if _is_debug:
                    sys.stderr.write(
                        f"[DEBUG] _stream_response returned: visible={repr(visible[:100])}, think_text_len={len(think_text)}, tool_calls={bool(tool_calls)}, was_streamed={was_streamed}\n"
                    )
                if was_streamed:
                    self._emit({"type": "response_done"})
                if _is_debug:
                    sys.stderr.write(
                        f"[DEBUG] API Response completed in {time.perf_counter() - _api_t0:.4f}s\n"
                    )
                if _is_debug:
                    sys.stderr.write(
                        f"[DEBUG] _stream_response returned: visible={repr(visible[:100])}, tool_calls={bool(tool_calls)}, was_streamed={was_streamed}\n"
                    )
            except KeyboardInterrupt:
                # Restore the shell's SIGINT handler before propagating so it
                # never outlives this turn (prevents stale-handler re-invocation).
                self._restore_sigint_handler()
                # System-protocol (System Directives for Assistant): mark the turn as interrupted
                # so the next chat() injects "User aborted the task", and clear the
                # abort event so it doesn't instantly kill the next turn.
                self._abort_event.clear()
                self._interrupted = True
                raise
            except Exception as e:
                if _is_debug:
                    sys.stderr.write(f"[ERROR] API Call failed: {e}\n")
                if "Aborted" in str(e):
                    if _is_debug:
                        sys.stderr.write(
                            "[DEBUG] Abort exception caught, returning empty response\n"
                        )
                    self._abort_event.clear()
                    # System-protocol (System Directives for Assistant): mark the turn as
                    # interrupted so the next chat() injects the notification.
                    self._interrupted = True
                    # Return empty response instead of raising
                    ctx = context_messages or []
                    return ctx + [{"role": "assistant", "content": ""}]
                raise e

            # Thinking-loop detection (Phase 8): nudge the model after N consecutive
            # thinking turns so it stops reasoning and answers directly.
            self._detect_thinking_loop(think_text, context_messages, visible, tool_calls)

            assistant_msg = {"role": "assistant", "content": visible}
            # Count tokens after adding reasoning - reasoning is preserved for trace
            # fidelity (kept in the message), so it counts toward the token budget.
            assistant_msg["_tokens"] = count_message_tokens(assistant_msg)

            # Persist native reasoning extracted by _stream_response from the streaming deltas.
            # LM Studio (and other providers) return it as delta.reasoning_content; without
            # storing it, thinking never appears in traces or conversation history.
            if think_text:
                assistant_msg["reasoning"] = think_text

            if tool_calls:
                assistant_msg["tool_calls"] = [
                    {
                        "id": t.id,
                        "type": "function",
                        "function": {
                            "name": t.function.name,
                            "arguments": t.function.arguments,
                        },
                    }
                    for t in tool_calls
                ]
                context_messages.append(assistant_msg)

                # Record this API-call step (always-on), collecting the tool
                # messages that _process_tool_calls appended this turn.
                _ctx_len_before = len(context_messages)
                handoff_target = self._process_tool_calls(tool_calls, context_messages)
                tool_results = context_messages[_ctx_len_before:]
                self._record_step(
                    agent, kwargs, trace_messages, response_meta, tool_results
                )
                if handoff_target:
                    active_agent_id = handoff_target
                    total_turns += 1
                    continue
                total_turns += 1
                continue

            # Truncated response (finish_reason == "length", or a metadata-omitting
            # server that returned empty content with partial reasoning): keep the
            # partial turn for continuity, nudge the model to finish (Response: Truncated directive)
            # and let the loop continue. Bounded so a genuinely long answer can't burn
            # all remaining turns.
            if (
                truncation_retries < MAX_TRUNCATION_RETRIES
                and self._is_truncated_response(response_meta, visible, think_text)
            ):
                truncation_retries += 1
                context_messages.append(assistant_msg)
                self._record_step(agent, kwargs, trace_messages, response_meta, [])
                context_messages.append(
                    {
                        "role": "user",
                        "content": RESPONSE_TRUNCATED.render(),
                    }
                )
                self._emit(
                    {
                        "type": "status",
                        "text": "⚠️ response truncated — asking model to finish",
                    }
                )
                total_turns += 1
                continue

            # No tool calls - agent finished
            if active_agent_id != "orchestrator":
                self._handle_handoff_return(
                    agent.name, visible, context_messages, active_agent_id
                )
                self._record_step(agent, kwargs, trace_messages, response_meta, [])
                active_agent_id = "orchestrator"
                total_turns += 1
                continue

            # self._emit({"type": "status", "text": "Generating response..."})
            context_messages.append(assistant_msg)
            self._record_step(agent, kwargs, trace_messages, response_meta, [])
            if self._cfg.memory_enabled:
                try:
                    memory.add(context_messages, user_id=user_id)
                except:
                    pass
            break
        else:
            context_messages.append(
                {"role": "assistant", "content": "Max tool executions reached."}
            )

        # Tool results and reasoning stay integral in the context for the next turn
        # (trace fidelity); display truncation lives in log_tool_output, and the size
        # is bounded by _manage_context / compaction (plan Phase 5).
        self._restore_sigint_handler()
        return context_messages

    def _restore_sigint_handler(self):
        """Restore the shell's SIGINT handler (idempotent, exception-safe).

        Called from ``chat()`` on every exit path — normal return and
        ``KeyboardInterrupt`` — so the assistant's temporary handler never
        outlives the streaming turn.  Without this, a stale handler with
        ``_sigint_active=True`` would intercept subsequent Ctrl+C presses
        (TTS karaoke, prompt interrupts) and misbehave.
        """
        import signal as _sig

        from assistant.shell.core.interface.user.prompt.toolkit import shell as _shell_mod

        _force_handler = getattr(_shell_mod, "_force_sigint_handler", None)
        if _force_handler is not None:
            try:
                _sig.signal(_sig.SIGINT, _force_handler)
            except ValueError:
                pass
        else:
            try:
                _sig.signal(_sig.SIGINT, _sig.SIG_DFL)
            except ValueError:
                pass

    def _stream_response(self, agent, kwargs, run_messages):
        kwargs["stream"] = True
        response_stream = agent.client.chat.completions.create(**kwargs)
        # Store stream reference so _sigint_handler can abort it
        self._current_stream = response_stream

        visible = ""
        think_text = ""
        tool_calls = []
        is_streamed = True

        # Streaming metadata for trace recording: id/model usually arrive on the
        # first chunk, finish_reason/usage on the last one. Track the last seen
        # non-None value; usage is frequently absent on ollama/llama_cpp.
        resp_id = None
        resp_model = None
        finish_reason = None
        usage = None

        in_think_tag = False
        full_content = ""

        class MockFunction:
            def __init__(self):
                self.name = ""
                self.arguments = ""

        class MockToolCall:
            def __init__(self):
                self.id = ""
                self.type = "function"
                self.function = MockFunction()

        first_chunk = True
        chunk_count = 0
        last_emit_time = time.time()
        for chunk in response_stream:
            # Check for abort - raise exception to immediately stop streaming
            if self._abort_event.is_set():
                # Close the client to cancel the request server-side
                for agent in self.agents.values():
                    if hasattr(agent, "close_client"):
                        agent.close_client()
                if self._is_debug():
                    sys.stderr.write("[DEBUG] Abort detected, stopping stream\n")
                raise KeyboardInterrupt("Aborted by user")

            chunk_count += 1
            if getattr(chunk, "id", None):
                resp_id = chunk.id
            if getattr(chunk, "model", None):
                resp_model = chunk.model
            if chunk.choices:
                fr = chunk.choices[0].finish_reason
                if fr:
                    finish_reason = fr
                usage = getattr(chunk, "usage", None) or usage
            if chunk_count % 20 == 0:
                # Debug every 20 chunks to see progress
                now = time.time()
                if now - last_emit_time > 5 and self._is_debug():
                    sys.stderr.write(
                        f"[DEBUG] Stream stalled: {chunk_count} chunks, no output for {now - last_emit_time:.1f}s\n"
                    )
                    last_emit_time = now

            if first_chunk:
                self._emit({"type": "status", "text": "Receiving stream..."})
                first_chunk = False

            if not chunk.choices:
                continue

            delta = chunk.choices[0].delta
            # 1. Native reasoning_content
            reasoning = getattr(delta, "reasoning_content", None)
            if (
                reasoning is None
                and hasattr(delta, "model_extra")
                and delta.model_extra
            ):
                reasoning = delta.model_extra.get(
                    "reasoning_content"
                ) or delta.model_extra.get("reasoning")

            if reasoning:
                think_text += reasoning
                self._emit({"type": "thinking_stream", "text": reasoning})
                # Do NOT `continue` here: a delta may carry reasoning_content
                # alongside content and/or tool_calls. Fall through so the
                # visible text and tool calls in the SAME delta are processed
                # too; dropping them leaks tool calls into the visible stream.

            # 2. Content (with potential <think> tags)
            content = getattr(delta, "content", None)
            if content:
                full_content += content

                # Streaming parser: switch modes based on tags
                temp_content = content
                while temp_content:
                    if not in_think_tag:
                        if "<think>" in temp_content:
                            parts = temp_content.split("<think>", 1)
                            if len(parts) == 2:
                                before, after = parts
                                if before:
                                    visible += before
                                    self._emit(
                                        {"type": "response_stream", "text": before}
                                    )
                                in_think_tag = True
                                temp_content = after
                            else:
                                # No split happened, treat as visible
                                visible += temp_content
                                self._emit(
                                    {"type": "response_stream", "text": temp_content}
                                )
                                temp_content = ""
                        else:
                            visible += temp_content
                            self._emit(
                                {"type": "response_stream", "text": temp_content}
                            )
                            temp_content = ""
                    else:
                        if "</think>" in temp_content:
                            parts = temp_content.split("</think>", 1)
                            if len(parts) == 2:
                                before, after = parts
                                if before:
                                    think_text += before
                                    if self._is_debug():
                                        sys.stderr.write(
                                            f"[DEBUG] Input: {repr(before)[:50]}\n"
                                        )
                                        sys.stderr.flush()
                                    self._emit(
                                        {"type": "thinking_stream", "text": before}
                                    )
                                in_think_tag = False
                                temp_content = after
                            else:
                                # No split happened, treat as thinking
                                think_text += temp_content
                                self._emit(
                                    {"type": "thinking_stream", "text": temp_content}
                                )
                                temp_content = ""
                        else:
                            think_text += temp_content
                            self._emit(
                                {"type": "thinking_stream", "text": temp_content}
                            )
                            temp_content = ""

            # 3. Tool calls
            if hasattr(delta, "tool_calls") and delta.tool_calls:
                for tc_delta in delta.tool_calls:
                    idx = int(getattr(tc_delta, "index", 0) or 0)
                    while len(tool_calls) <= idx:
                        tool_calls.append(MockToolCall())

                    if getattr(tc_delta, "id", None):
                        tool_calls[idx].id = tc_delta.id
                    if getattr(tc_delta, "function", None):
                        changed = False
                        if getattr(tc_delta.function, "name", None):
                            tool_calls[idx].function.name += tc_delta.function.name
                            changed = True
                        if getattr(tc_delta.function, "arguments", None):
                            tool_calls[
                                idx
                            ].function.arguments += tc_delta.function.arguments
                            changed = True
                        # Stream the assembled tool call so the UI can show the
                        # agent generating it live instead of a bare spinner.
                        if changed:
                            self._emit(
                                {
                                    "type": "tool_call_stream",
                                    "index": idx,
                                    "name": tool_calls[idx].function.name,
                                    "arguments": tool_calls[idx].function.arguments,
                                }
                            )

        # Final pass to ensure clean split if tags were half-generated or weirdly chunked
        # Safety Fallback: If we finished and have no visible content but had full_content, try to re-parse.
        # If still nothing, treat the whole thing as visible.
        if not visible and full_content and not tool_calls:
            rescued_visible, rescued_think = self._extract_think_and_content(
                full_content
            )
            if not rescued_visible:  # Still nothing? The whole thing is the response.
                rescued_visible = full_content
            visible = rescued_visible
            think_text = rescued_think or think_text
            # Emit the rescued content so the UI actually displays it!
            if visible:
                self._emit({"type": "response_stream", "text": visible})
        elif not think_text and "<think>" in full_content:
            visible, think_text = self._extract_think_and_content(full_content)
            if visible and not tool_calls:
                # If we had to re-extract and found new visible content, emit it?
                # (Usually visible was already streamed if not in tags, but just in case)
                pass

        # Assemble trace metadata from the stream chunks (the raw response
        # object is never materialized in streaming mode).
        response_meta = {
            "id": resp_id,
            "model": resp_model,
            "finish_reason": finish_reason,
            "usage": _usage_to_dict(usage),
            "content": visible,
            "reasoning": think_text,
            "tool_calls": [
                {
                    "id": t.id,
                    "type": "function",
                    "function": {
                        "name": t.function.name,
                        "arguments": t.function.arguments,
                    },
                }
                for t in tool_calls
            ],
        }

        return visible, think_text, tool_calls, is_streamed, response_meta

# TODO(loop-detection): extend thinking-loop detection to also fire on repeated tool calls and repeated responses, not only reasoning-only turns (loop-detection.md issue).
    def _detect_thinking_loop(
        self, think_text, context_messages, visible="", tool_calls=None
    ):
        """Detect a thinking loop and nudge the model to answer directly.

        After ``thinking_loop_max_turns`` consecutive turns where the model
        produced only reasoning (no visible content, no tool calls), inject a
        one-shot user-role nudge into ``context_messages`` and emit a status
        event. The nudge fires once per ``chat()`` call (``_thinking_warned``);
        any turn with visible content or tool calls resets the counter.

        Args:
            think_text: The reasoning text from this turn (empty if none).
            context_messages: The mutable message list to append the nudge to.
            visible: Visible (non-reasoning) text produced this turn. Any
                non-empty value counts as useful work and resets the streak.
            tool_calls: Tool calls produced this turn. A non-empty list counts
                as useful work and resets the streak.
        """
        # A turn that produced visible content or tool calls did useful work;
        # reset the streak (matches the docstring: any turn with visible
        # content or tool calls resets the counter). Only pure reasoning turns
        # — no visible text and no tool calls — advance the streak.
        if visible or tool_calls:
            self._consecutive_thinking_turns = 0
            self._thinking_warned = False
            return
        if think_text:
            self._consecutive_thinking_turns += 1
            loop_max = self._cfg.thinking_loop_max_turns
            if (
                self._cfg.thinking_loop_enabled
                and loop_max > 0
                and self._consecutive_thinking_turns >= loop_max
                and not self._thinking_warned
            ):
                self._thinking_warned = True
                context_messages.append(
                    {
                        "role": "user",
                        "content": REASONING_LOOP.render(),
                    }
                )
                self._emit(
                    {
                        "type": "status",
                        "text": "⚠️ detected thinking loop — nudging model to answer directly",
                    }
                )
        else:
            self._consecutive_thinking_turns = 0
            self._thinking_warned = False

    def _is_truncated_response(self, response_meta, visible, think_text):
        """Detect a response cut off by the token limit before it finished.

        Primary signal: ``finish_reason == "length"``. Fallback for local servers
        (e.g. llama.cpp) that omit finish metadata entirely: nothing visible was
        produced but reasoning was streamed — the model ran out of tokens
        mid-thought. A normal short answer always has visible content, so it
        never matches.

        Args:
            response_meta: The trace metadata dict from ``_stream_response``.
            visible: The visible (non-reasoning) text from this turn.
            think_text: The reasoning text from this turn (empty if none).
        """
        finish_reason = (response_meta or {}).get("finish_reason")
        if finish_reason == "length":
            return True
        if finish_reason in (None, "") and not visible and think_text:
            return True
        return False

    def inject_say_missing(self, context_messages):
        """Inject a ``Say: Missing`` system directive (System Directives for Assistant).

        Called when the user runs the ``say`` builtin but the external ``say``
        (tts-say) module is unavailable. Teaches the model to help with
        installation from the project README on the next turn.

        Args:
            context_messages: The mutable message list to append the directive to.
        """
        msg = {
            "role": "user",
            "content": SAY_MISSING.render(),
        }
        msg["_tokens"] = count_message_tokens(msg)
        context_messages.append(msg)

    def _get_summ_agent(self):
        """Resolve the LLM used by density-layer compaction (couches 1-3).

        Returns ``(client, model, provider)``. When ``context.summ_model`` is
        not configured, falls back to the active orchestrator agent (Phase 5
        decision: out-of-the-box before the Phase 7 wizard). A dedicated model
        builds a lazy, cached client via the same provider resolution path as
        ``Agent.__init__`` / ``traces.cmd`` regen. ``None`` client/model means
        "no LLM available": compressors fall back to their deterministic paths.
        """
        summ_model = getattr(self._cfg, "summ_model", None)
        if not summ_model:
            agent = self._active_agent
            if agent is None:
                agent = self.agents.get("orchestrator")
            if agent is None:
                return None, None, None
            if self._is_debug():
                sys.stderr.write(
                    "[DEBUG] summ_model not configured, using orchestrator agent\n"
                )
            return agent.client, agent.model_name, agent.provider
        if self._summ_client is None:
            try:
                model_cfg = dict(self._cfg.get_model_config(summ_model))
                model_cfg.setdefault("id", summ_model)
                model_cfg.setdefault("provider", "ollama")
                self._summ_model_id = model_cfg["id"]
                provider = get_provider(model_cfg["provider"])
                provider_cfg = self._cfg.get_provider_config(model_cfg["provider"])
                self._summ_client = provider.create_client(
                    provider_cfg.get("endpoint", "http://localhost:11434/v1"),
                    provider_cfg.get("credential", "ollama"),
                )
                self._summ_provider = provider
            except Exception as e:
                if self._is_debug():
                    sys.stderr.write(f"[DEBUG] _get_summ_agent failed: {e}\n")
                # Fall back to the orchestrator agent for this request only.
                return self._summ_client, getattr(self, "_summ_model_id", None), None
        return (
            self._summ_client,
            getattr(self, "_summ_model_id", None),
            self._summ_provider,
        )

# TODO(poluted_history): do not inject directive messages into the history DB inside _manage_context (poluted_history.md issue).
    def _manage_context(self, run_messages, context_messages, agent):
        # Defensive: ensure config values are valid
        threshold = float(self._cfg.compaction_threshold or 0.8)
        # Use config limit or a generous 64k default.
        # We no longer hard-cap at 32k to allow modern large-context models.
        effective_limit = int(agent.context_length or 64000)
        # Reserve a minimum output budget so the model always has room to respond.
        # The input must never consume more than (context_length - output_reserve).
        output_reserve = max(4096, int(agent.max_tokens or 4096))
        context_limit = min(
            int(effective_limit * threshold), effective_limit - output_reserve
        )

        current_tokens = count_messages_tokens(run_messages)
        if current_tokens > context_limit:
            self._emit(
                {
                    "type": "status",
                    "text": "Context is nearly full — compacting older messages to keep the conversation going…",
                }
            )
            # Defensive: ensure window params are valid integers
            window_first = int(self._cfg.sliding_window_first or 2)
            window_last = int(self._cfg.sliding_window_last or 8)
            self._compact_context(
                context_messages,
                context_limit,
                window_first,
                window_last,
            )
            # Rebuild run_messages (compaction shaped context_messages in place).
            # Preserve *all* lead system messages: the first is the system
            # prompt, and later ones include the dynamic_env block appended by
            # chat() after context_messages was built (so it is absent from
            # context_messages and must be kept from run_messages here).
            system_msgs = [m for m in run_messages if m.get("role") == "system"]
            run_messages.clear()
            run_messages.extend(system_msgs)
            run_messages.extend([m for m in context_messages if m["role"] != "system"])
            # System-protocol compaction notification (System Directives for Assistant): tell
            # the model the context was compacted and that the user is still
            # waiting. Role `user` for provider compatibility; the "Assistant:
            # System:" prefix marks it as a directive. Compaction defensively
            # copies kept messages, so detect/amend by content rather than
            # object identity: amend the most recent existing directive if one
            # is present, otherwise inject a fresh one. Runs before the hard
            # safety net below so its tokens are counted in the budget check.
            after_tokens = count_messages_tokens(run_messages)
            freed = max(0, current_tokens - after_tokens)
            pct_before = round(current_tokens / effective_limit * 100) if effective_limit else 0
            pct_after = round(after_tokens / effective_limit * 100) if effective_limit else 0
            _marker = f"\n{COMPACTION_MARKER}"
            _directive_prefixes = tuple(d.prefix for d in AMENDABLE)
            pending = getattr(self, "_pending_notif_msg", None)
            if isinstance(pending, dict) and _marker not in pending.get("content", ""):
                pending["content"] += _marker
            _amend_target = None
            for _m in context_messages:
                _c = _m.get("content", "") if isinstance(_m, dict) else ""
                if _c.startswith(_directive_prefixes):
                    _amend_target = _m
            if _amend_target is not None and _marker not in _amend_target["content"]:
                _amend_target["content"] += _marker
            elif _amend_target is None:
                notif_msg = {
                    "role": "user",
                    "content": context_compacted(effective_limit, pct_before, pct_after, freed).render(),
                }
                notif_msg["_tokens"] = count_message_tokens(notif_msg)
                context_messages.append(notif_msg)
                run_messages.append(notif_msg)
            self._pending_notif_msg = None
            # Hard safety net: if compaction still left us over the limit,
            # drop oldest non-system messages until we fit.
            while count_messages_tokens(run_messages) > context_limit:
                non_system = [
                    i for i, m in enumerate(run_messages) if m.get("role") != "system"
                ]
                if not non_system:
                    break
                oldest_idx = non_system[0]
                run_messages.pop(oldest_idx)
        # Couche 3 rolling summary: injected as a user-role directive right
        # after the lead system prompt — providers accept at most one system
        # message (first), so the summary must not be a trailing system block.
        # The "Assistant: System:" prefix marks it as a directive (System Directives
        # for Assistant); its distinct "Summary:" header keeps the amend scan from
        # treating it as a compaction notification. It lives outside the
        # compaction branch so a summary produced earlier is re-injected on
        # every subsequent turn that does not trigger compaction (updated in
        # place if already present, keeping its stable position KV-cache friendly).
        if self._rolling_summary:
            _summary_directive = context_summary(self._rolling_summary)
            summary_block = None
            for m in run_messages:
                c = m.get("content", "") if isinstance(m, dict) else ""
                if c.startswith(_summary_directive.prefix):
                    m["content"] = _summary_directive.render()
                    summary_block = m
                    break
            if summary_block is None:
                summary_block = {
                    "role": "user",
                    "content": _summary_directive.render(),
                }
                insert_at = next(
                    (i for i, m in enumerate(run_messages) if m.get("role") != "system"),
                    len(run_messages),
                )
                run_messages.insert(insert_at, summary_block)
            summary_block["_tokens"] = count_message_tokens(summary_block)
        # Re-token-count after compaction + summary injection.
        for m in run_messages:
            if "_tokens" not in m:
                m["_tokens"] = count_message_tokens(m)

    def force_compact(self, context_messages, layer=None):
        """Manually compact the conversation context (``context`` builtin).

        Runs the density-layer compaction on demand. ``layer`` forces every
        round except the newest to at least that density layer; ``None`` uses
        the configured layers (full compaction). Returns a small report dict
        with token counts before/after.
        """
        agent = self._active_agent or self.agents.get("orchestrator")
        if agent is None:
            return {"ok": False, "message": "No active agent to compact against"}
        # Mirror _manage_context budget computation exactly.
        threshold = float(self._cfg.compaction_threshold or 0.8)
        effective_limit = int(agent.context_length or 64000)
        output_reserve = max(4096, int(agent.max_tokens or 4096))
        context_limit = min(int(effective_limit * threshold), effective_limit - output_reserve)
        window_first = int(self._cfg.sliding_window_first or 2)
        window_last = int(self._cfg.sliding_window_last or 8)

        before = count_messages_tokens(context_messages)
        self._compact_context(
            context_messages,
            context_limit,
            window_first,
            window_last,
            force_layer=layer,
            force=True,
        )
        # Manual compaction (the ``context`` builtin) emits no subsequent
        # ``response_done``; a dedicated ``compaction_done`` event lets the
        # shell stop the Rich Live spinner that the final "Context compacted"
        # status event started, with no re-log/re-speak side effects.
        self._emit({"type": "compaction_done"})
        after = count_messages_tokens(context_messages)
        if getattr(self, "_interrupted", False):
            self._compacted_since_interrupt = True
        return {
            "ok": True,
            "before_tokens": before,
            "after_tokens": after,
            "tokens_freed": max(0, before - after),
            "pct_before": round(before / effective_limit * 100) if effective_limit else 0,
            "pct_after": round(after / effective_limit * 100) if effective_limit else 0,
        }

    def _process_tool_calls(self, tool_calls, context_messages):
        handoff_target = None
        for t in tool_calls:
            fn_name = t.function.name
            if fn_name.startswith("transfer_to_"):
                target = fn_name.replace("transfer_to_", "")
                if target not in self.agents:
                    # Model asked to hand off to an agent that does not exist
                    # (hallucinated or stale transfer_to_* tool). Answer with a
                    # tool error so the model self-corrects instead of crashing
                    # the whole turn with ValueError.
                    error_msg = {
                        "role": "tool",
                        "tool_call_id": t.id,
                        "name": fn_name,
                        "content": (
                            f"Error: Agent {target!r} not found. "
                            f"Available agents: {', '.join(sorted(self.agents))}."
                        ),
                    }
                    error_msg["_tokens"] = count_message_tokens(error_msg)
                    context_messages.append(error_msg)
                    continue
                self._emit({"type": "status", "text": f"Handing off to {target}..."})
                self._active_handoff_call_id = t.id
                self._handoff_context_len = len(context_messages)
                handoff_target = target
                continue

            if fn_name in TOOL_REGISTRY:
                try:
                    cmd_display = ""
                    _t0 = time.monotonic()
                    _pending_box_open = False
                    args = {}
                    try:
                        args = json.loads(t.function.arguments)
                    except json.JSONDecodeError:
                        # LLM may generate malformed JSON (e.g., unescaped newlines
                        # in multi-line code strings). Try to recover the code by
                        # extracting the "code" key value from the raw arguments.
                        raw = t.function.arguments
                        # Look for "code": "..." pattern, handling escaped newlines
                        import re as _re

                        code_match = _re.search(
                            r'"code"\s*:\s*"(.+?)"', raw, _re.DOTALL
                        )
                        if code_match:
                            # Unescape JSON string: \n -> newline, \t -> tab, etc.
                            try:
                                args = {
                                    "code": code_match.group(1)
                                    .encode()
                                    .decode("unicode_escape")
                                }
                            except Exception:
                                args = {"code": code_match.group(1)}
                        else:
                            # Try without quotes around value
                            code_match2 = _re.search(
                                r'"code"\s*:\s*(.+?)(?:,|\s*$)', raw, _re.DOTALL
                            )
                            if code_match2:
                                args = {"code": code_match2.group(1).strip().strip('"')}

                    cmd_display = self._get_tool_display_name(fn_name, args)
                    self._emit(
                        {
                            "type": "tool_command",
                            "tool": fn_name,
                            "command": cmd_display,
                            "args": args,
                        }
                    )
                    _pending_box_open = True

                    fn = TOOL_REGISTRY[fn_name]["fn"]
                    # Only tools that declare them (execute) receive the SIGINT
                    # pipe FDs; passing them blindly breaks every other tool
                    # with a TypeError.
                    extra_kwargs = {}
                    _params = inspect.signature(fn).parameters
                    if "sigint_pipe_r" in _params or "sigint_pipe_w" in _params:
                        # Get signal pipe FDs for interrupting blocking operations (Python 3.14+)
                        sigint_pipe_r = -1
                        sigint_pipe_w = None
                        try:
                            from assistant.shell.core.interface.user.prompt.toolkit import shell as _shell_mod

                            if (
                                hasattr(_shell_mod, "_sigint_pipe_r")
                                and _shell_mod._sigint_pipe_r >= 0
                            ):
                                sigint_pipe_r = _shell_mod._sigint_pipe_r
                            if (
                                hasattr(_shell_mod, "_sigint_pipe_w")
                                and _shell_mod._sigint_pipe_w >= 0
                            ):
                                sigint_pipe_w = _shell_mod._sigint_pipe_w
                        except Exception:
                            pass
                        extra_kwargs["sigint_pipe_r"] = sigint_pipe_r
                        if "sigint_pipe_w" in _params:
                            extra_kwargs["sigint_pipe_w"] = sigint_pipe_w

                    _t0 = time.monotonic()
                    res = fn(args, **extra_kwargs)
                    _wall = time.monotonic() - _t0
                except KeyboardInterrupt as ke:
                    # The shell still shows this tool's pending box (started by
                    # the ``tool_command`` event above). Close it as an error
                    # box — "Aborted by <user>" — instead of letting the
                    # spinner vanish, then re-raise so the parent loop cleans up.
                    if _pending_box_open:
                        self._emit(
                            {
                                "type": "tool_output",
                                "output": f"Aborted by {_abort_actor()}",
                                "is_error": True,
                                "wall": round(time.monotonic() - _t0, 3),
                            }
                        )
                    raise ke

                # Check for abort after tool execution
                if self._abort_event.is_set():
                    return None

                # Structured display payload (e.g. search_conversation rows)
                # rides the event for the shell; it never enters tool_msg, so
                # the LLM context stays the flat ``content`` string.
                # Compute the output ONCE, shared by the model context and the
                # user display (issue #10: they must always be the same).
                content = res["content"] or ""
                display_output = content
                compressed = False
                if content:
                    bound = getattr(self._cfg, "max_tool_output_in_context", None)
                    if not bound:
                        try:
                            from assistant.config import get_config

                            bound = get_config().max_tool_output_in_context
                        except Exception:
                            bound = 0
                    if bound and len(content) > bound:
                        from assistant.compress import compress_tool_output

                        display_output = compress_tool_output(
                            content,
                            command=cmd_display if fn_name == "execute" else fn_name,
                            limit=bound,
                        )
                        compressed = True

                # Search tools inject a structured result object into the
                # session (__conversation__ / __memory__); surface that to the
                # surface that to the model so it can refine/display them via the execute tool. The
                # hint rides both the display output and (when compressed) the
                # restored full output.
                result_kind = res.get("result_kind")
                if result_kind == "conversation":
                    hint = CONVERSATION_SEARCH_HINT
                elif result_kind == "memory":
                    hint = MEMORY_SEARCH_HINT
                else:
                    hint = ""
                if hint:
                    display_output += hint

                event = {
                    "type": "tool_output",
                    "command": cmd_display,
                    "tool": fn_name,
                    "output": display_output,
                    "is_error": res["is_error"],
                    "wall": round(_wall, 3),
                    "artifact": len(display_output or ""),
                }
                if res.get("results") is not None:
                    event["results"] = res["results"]
                if res.get("result_kind"):
                    event["result_kind"] = res["result_kind"]
                self._emit(event)

                tool_msg = {
                    "role": "tool",
                    "tool_call_id": t.id,
                    "name": fn_name,
                    "content": display_output,
                }
                if compressed:
                    tool_msg["_full_output"] = content + hint
                    tool_msg["_compressed"] = True
                # Optimization: populate cache immediately
                tool_msg["_tokens"] = count_message_tokens(tool_msg)
                context_messages.append(tool_msg)
            else:
                error_msg = {
                    "role": "tool",
                    "tool_call_id": t.id,
                    "name": fn_name,
                    "content": f"Error: Tool {fn_name} not found.",
                }
                error_msg["_tokens"] = count_message_tokens(error_msg)
                context_messages.append(error_msg)
        return handoff_target

    def _get_tool_display_name(self, name, args):
        """Return the user-facing display text for a tool call.

        Always shows the tool's primary argument value (when given) so the
        input box never repeats the ``tool_name(...)`` wrapper the title
        already provides. Falls back to the bare tool name when no argument
        is meaningful.
        """
        if name == "execute":
            return args.get("code", "")
        if name == "web_search":
            return args.get("query", "") or name
        if name == "memory_search":
            return args.get("query", "") or name
        if name == "memory_add":
            return args.get("text", "") or name
        if name == "cmd_search":
            return args.get("query", "") or name
        if name == "search_conversation":
            return args.get("query", "") or name
        return name

    def _handle_handoff_return(self, agent_name, response, context_messages, agent_id):
        _is_debug = self._is_debug()
        if _is_debug:
            sys.stderr.write(
                f"[DEBUG] _handle_handoff_return called: agent_name={agent_name}, response={repr(response[:100]) if response else 'empty'}\n"
            )

        # Emit the sub-agent's response to the UI so it gets displayed
        if response:
            self._emit({"type": "response_stream", "text": response})
            self._emit({"type": "response_done"})

        self._emit(
            {
                "type": "status",
                "text": f"[{agent_name}] Done, returning to orchestrator...",
            }
        )
        if hasattr(self, "_handoff_context_len"):
            # Truncate inner tool turns to keep context clean
            keep_len = getattr(self, "_handoff_context_len")
            # But we must keep the initial handoff call
            context_messages[:] = context_messages[:keep_len]

        tool_call_id = getattr(self, "_active_handoff_call_id", "unknown")
        context_messages.append(
            {
                "role": "tool",
                "tool_call_id": tool_call_id,
                "name": f"transfer_to_{agent_id}",
                "content": f"[Sub-agent '{agent_name}' response]:\n{response}",
            }
        )

    @staticmethod
    def _clean_message_for_storage(m):
        """Restore full tool outputs and drop private context-only keys."""
        if not isinstance(m, dict):
            return m
        m = dict(m)
        if m.get("_full_output") is not None:
            m["content"] = m.pop("_full_output")
        if m.get("_full_reasoning") is not None:
            m["reasoning"] = m.pop("_full_reasoning")
        m.pop("_compressed", None)
        m.pop("_tokens", None)
        # §5 "New Prompt" framing wraps raw user input in protocol text.
        # Persist history the raw input, never the wrapper (avoids leaking the
        # "User: Event: New Prompt:" directive into trace + memory stores).
        if m.get("role") == "user" and is_new_prompt_event(m.get("content", "")):
            m["content"] = extract_new_prompt_input(m.get("content", ""))
        return m
    def _persistable_message(self, m):
        """Whether a message belongs in the persisted trace.

        The system prompt (role "system") and kernel directives (role "user"
        carrying the "Assistant: System:" prefix) must NOT be written to the
        persisted history: the system prompt is a constant, and directives are
        injected mid-conversation only for the model (providers accept a single
        leading system message, so they cannot be role "system" mid-stream).
        They stay in the in-memory conversation but are stripped from trace
        records so they never leak into replayed history.
        """
        if m.get("role") == "system":
            return False
        if m.get("role") == "user" and str(m.get("content", "")).startswith(
            DIRECTIVE_PREFIX
        ):
            return False
        return True

    def _record_step(self, agent, kwargs, run_messages, response_meta, tool_results):
        """Record one API-call step in the SQLite trace store.

        Replaces the v1 JSONL ``_log_interaction`` (unwired in Phase 0): each
        LLM call inside ``chat()`` writes a single ``Step`` row. Tool messages
        keep their full output here (``_full_output`` restored) while the
        private context-only keys (``_compressed``, ``_tokens``) are stripped
        from both ``messages`` and ``tool_results``.
        """
        try:
            from assistant.traces.schema import Step, classify_execution

            if not self._traces_ok or not self._conversation_id:
                return

            # Trace fidelity: restore full tool outputs and drop private keys.
            # Persisted history must not carry the system prompt or kernel
            # directives — they live only in the in-memory conversation.
            stored_messages = [
                self._clean_message_for_storage(m)
                for m in run_messages
                if self._persistable_message(m)
            ]

            user_msg = None
            for m in reversed(stored_messages):
                if m.get("role") == "user":
                    user_msg = m
                    break

            tool_calls = response_meta.get("tool_calls") or []
            fn_name = ""
            if tool_calls:
                fn_name = tool_calls[0]["function"]["name"]
            execution = classify_execution(fn_name, bool(tool_calls))

            # Restricted response envelope for export: never store
            # content/reasoning/tool_calls here (they live in Step.assistant).
            step_response_meta = {
                "id": response_meta.get("id"),
                "model": response_meta.get("model"),
                "finish_reason": response_meta.get("finish_reason"),
                "temperature": kwargs.get("temperature"),
            }

            self._step_counter += 1
            step = Step(
                conversation_id=self._conversation_id,
                step=self._step_counter,
                created_at=datetime.datetime.now().isoformat(timespec="seconds"),
                model=kwargs.get("model") or (agent.model_name if agent else None),
                execution=execution.value,
                status="aborted" if self._abort_event.is_set() else "ok",
                user_msg=user_msg,
                assistant={
                    "content": response_meta.get("content") or "",
                    "reasoning": response_meta.get("reasoning") or "",
                    "tool_calls": tool_calls,
                },
                tool_results=[
                    tr
                    for tr in tool_results
                    if self._persistable_message(tr)
                ],
                tokens=response_meta.get("usage"),
                messages=stored_messages,
                tools=kwargs.get("tools"),
                response_meta=step_response_meta,
            )
            trace_store.record_step(step)
            # XSH.history is the canonical history struct: mirror the step
            # into the xonsh history (best-effort, never breaks the loop). For
            # shell-failure routings a trigger is set and the command itself is
            # already recorded by the shell's own _append_history — mirroring
            # here would duplicate it, so skip the mirror for those.
            if not getattr(self, "_nlp_trigger", None):
                try:
                    from assistant.history import append_step

                    append_step(step)
                except Exception:
                    if self._is_debug():
                        sys.stderr.write("[DEBUG] history mirror failed\n")
        except Exception as e:
            if self._is_debug():
                sys.stderr.write(f"[DEBUG] _record_step failed: {e}\n")

    def _compact_context(
        self,
        context_messages: List[Dict[str, Any]],
        context_limit: int,
        window_first: int,
        window_last: int,
        force_layer: Optional[int] = None,
        force: bool = False,
    ) -> dict:
        """Compress context by density layers (0=full, 1=compressed, 2=skeleton, 3=rolling).

        Phase 5: recent rounds stay at full precision, middle rounds get
        thinking/tool compression, older rounds collapse to skeletons, and the
        oldest rounds feed a rolling LLM summary (stored on
        ``self._rolling_summary`` and injected as a user-role directive by
        ``_manage_context``). Only ``context_messages`` is shaped here; the
        trace snapshot in ``chat`` is never mutated.

        Manual compaction (the ``context`` builtin): ``force_layer`` raises
        every round except the newest to at least that density layer, and
        ``force`` bypasses the size gate so even small contexts are compacted.
        """
        # Defensive: ensure window params are valid integers (compat fallback)
        try:
            window_first = int(window_first) if window_first is not None else 0
        except (TypeError, ValueError):
            window_first = 0
        try:
            window_last = int(window_last) if window_last is not None else 0
        except (TypeError, ValueError):
            window_last = 0

        total_messages = len(context_messages)
        try:
            window_sum = window_first + window_last
        except TypeError:
            window_sum = 10
        if not force and total_messages <= window_sum:
            return {"dropped": 0, "message": "Not enough messages to compact"}

        # 1. Keep the first system message as the anchor; the compressible work
        # only ever happens on the non-system slice (system is never mutated).
        system_msgs = [m for m in context_messages if m.get("role") == "system"]
        non_system = [m for m in context_messages if m.get("role") != "system"]
        anchor = system_msgs[0] if system_msgs else None

        # 2. Group by assistant rounds. Each span contains exactly one assistant
        #    message (plus its leading user + trailing tool/user messages).
        assistant_idx = [
            i for i, m in enumerate(non_system) if m.get("role") == "assistant"
        ]
        if not assistant_idx:
            return {"dropped": 0, "message": "No assistant rounds to compact"}

        spans = []
        prev = 0
        # Each round ends just before the next assistant message so it includes
        # its trailing tool results (plan: un round = assistant + tool results
        # qui suivent, jusqu'au prochain message assistant).
        next_starts = assistant_idx[1:]
        for aidx in next_starts:
            spans.append((prev, aidx))
            prev = aidx
        # Final round spans from the last assistant to the end (tools included).
        spans.append((prev, len(non_system)))

        # 3. Layer assignment counts (N full / M compressed / P skeleton).
        # Read the raw config first so an explicit ``{}`` or 0/0/0 is recognized
        # as invalid (legacy sliding-window fallback), while an absent key still
        # resolves to the defaults via the Config property.
        raw_ctx = getattr(self._cfg, "raw", None)
        if isinstance(raw_ctx, dict):
            layers_raw = (raw_ctx.get("context") or {}).get("compaction_layers")
        else:
            layers_raw = None
        if layers_raw is None:
            layers_raw = getattr(self._cfg, "compaction_layers", None)
        if not isinstance(layers_raw, dict) or not layers_raw:
            layers_raw = {}
        try:
            n_full = max(0, int(layers_raw.get("full", 3) or 0))
        except (TypeError, ValueError):
            n_full = 3
        try:
            m_comp = max(0, int(layers_raw.get("compressed", 4) or 0))
        except (TypeError, ValueError):
            m_comp = 4
        try:
            p_skel = max(0, int(layers_raw.get("skeleton", 5) or 0))
        except (TypeError, ValueError):
            p_skel = 5

        # Invalid/empty config -> old sliding window behavior (retro-compat).
        if n_full == 0 and m_comp == 0 and p_skel == 0:
            return self._sliding_window_compact(
                context_messages, window_first, window_last
            )

        k = len(spans)
        layer_of = [3] * k
        for i in range(k - n_full, k):
            if 0 <= i < k:
                layer_of[i] = 0
        for i in range(k - n_full - m_comp, k - n_full):
            if 0 <= i < k:
                layer_of[i] = 1
        for i in range(k - n_full - m_comp - p_skel, k - n_full - m_comp):
            if 0 <= i < k:
                layer_of[i] = 2

        # Manual compaction (``context`` builtin): force every round except the
        # newest to at least the requested density layer (newest stays full).
        if force_layer is not None:
            try:
                forced = int(force_layer)
            except (TypeError, ValueError):
                forced = 0
            for i in range(k - 1):
                layer_of[i] = max(layer_of[i], forced)

        use_summ = bool(getattr(self._cfg, "use_summarization", True))
        summ_client, summ_model, _ = self._get_summ_agent()
        # Validate the tool-output budget once here, so _compact_layer1_round can
        # use it directly (a bogus config value disables compression cleanly).
        tool_bound = getattr(self._cfg, "max_tool_output_in_context", None)
        try:
            tool_bound = int(tool_bound) if tool_bound else 0
        except (TypeError, ValueError):
            if self._is_debug():
                sys.stderr.write(
                    "[DEBUG] invalid max_tool_output_in_context, disabling\n"
                )
            tool_bound = 0

        out_segments = []
        layer_counts = {0: 0, 1: 0, 2: 0, 3: 0}
        dropped_total = 0
        llm_unreachable_emitted = False

        for si, (start, end) in enumerate(spans):
            seg = non_system[start:end]
            layer = layer_of[si]
            layer_counts[layer] += 1
            if layer == 0:
                out_segments.append([dict(m) for m in seg])
            elif layer == 1:
                # Progress status so the UI doesn't look frozen during the
                # in-thread, non-streaming compression call.
                self._emit(
                    {
                        "type": "status",
                        "text": f"Tidying up detailed reasoning in older turns… ({si + 1}/{len(spans)})",
                    }
                )
                out_segments.append(
                    self._compact_layer1_round(seg, summ_client, summ_model, tool_bound)
                )
            elif layer == 2:
                self._emit(
                    {
                        "type": "status",
                        "text": f"Collapsing older turns into brief summaries… ({si + 1}/{len(spans)})",
                    }
                )
                out_segments.append(self._skeleton_round(seg, summ_client, summ_model))
            # layer 3 rounds are collected separately below.

        # 4. Couche 3: the oldest rounds -> rolling summary or naive window.
        prologue = [anchor] + [m for seg in out_segments for m in seg]
        prologue_tokens = count_messages_tokens([m for m in prologue if m])
        summary = False
        layer3_msg_count = sum(
            end - start for si, (start, end) in enumerate(spans) if layer_of[si] == 3
        )

        if layer3_msg_count > 0:
            oldest = [
                non_system[start:end]
                for si, (start, end) in enumerate(spans)
                if layer_of[si] == 3
            ]
            if not use_summ:
                # Naive sliding-window fallback on the oldest remaining rounds.
                flattened = [m for seg in oldest for m in seg]
                out_segments.append(self._naive_window_segment(flattened))
                dropped_total += layer3_msg_count
            elif prologue_tokens > context_limit or force:
                new_summary = None
                degradation_status = {
                    "type": "status",
                    "text": "Compaction LLM unreachable — using a fast built-in heuristic instead",
                }
                reported = {"sent": llm_unreachable_emitted}

                def _report_llm_failure():
                    if not reported["sent"]:
                        self._emit(degradation_status)
                        reported["sent"] = True

                self._emit(
                    {
                        "type": "status",
                        "text": "Summarizing the earliest part of the conversation…",
                    }
                )
                try:
                    from assistant.compress import summarize_oldest

                    new_summary = summarize_oldest(
                        oldest,
                        self._rolling_summary,
                        llm_client=summ_client,
                        model=summ_model,
                        on_llm_failure=_report_llm_failure,
                    )
                except Exception as e:
                    if self._is_debug():
                        sys.stderr.write(f"[DEBUG] summarize_oldest failed: {e}\n")
                    new_summary = None
                if not summ_client:
                    # No summary client at all: the deterministic fallback
                    # stands. Surface the degradation (single emission).
                    _report_llm_failure()
                if new_summary and new_summary != self._rolling_summary:
                    self._rolling_summary = new_summary
                summary = True
                dropped_total += layer3_msg_count
            else:
                # Budget is fine after layers 0-2: keep the oldest rounds intact.
                for seg in oldest:
                    out_segments.append([dict(m) for m in seg])

        # Phase 5 (F3): when a compaction run leaves nothing for layer 3
        # (layer3_msg_count == 0), every older round was absorbed into layers
        # 0-2, so any prior rolling summary is obsolete — purge it. This only
        # ever fires when a compaction has actually been performed.
        if layer3_msg_count == 0:
            self._rolling_summary = ""

        # 8. Rebuild context_messages: anchor + ordered segments.
        new_context = []
        if anchor is not None:
            new_context.append(anchor)
        new_context.extend(m for seg in out_segments for m in seg)
        context_messages.clear()
        context_messages.extend(new_context)

        self._emit(
            {
                "type": "status",
                "text": f"Context compacted — {dropped_total} older messages condensed to free up space",
            }
        )
        return {
            "dropped": dropped_total,
            "layers": layer_counts,
            "summary": summary,
        }

    def _sliding_window_compact(
        self,
        context_messages: List[Dict[str, Any]],
        window_first: int,
        window_last: int,
    ) -> dict:
        """Legacy naive sliding-window fallback (retro-compatible)."""
        total_messages = len(context_messages)
        window_sum = window_first + window_last
        if total_messages <= window_sum:
            return {"dropped": 0, "message": "Not enough messages to compact"}
        first_part = context_messages[:window_first]
        middle_part = (
            context_messages[window_first:-window_last]
            if window_last > 0
            else context_messages[window_first:]
        )
        last_part = context_messages[-window_last:] if window_last > 0 else []
        middle_content = ""
        for msg in middle_part:
            role = msg.get("role", "unknown")
            content = msg.get("content", "")
            if content:
                middle_content += f"[{role}]: {content[:100]}... "
        summarize_msg = (
            f"[Compacted {len(middle_part)} previous message(s). Topics covered: "
            f"{middle_content[:200] if middle_content else 'general conversation'}]"
        )
        new_context = (
            first_part + [{"role": "user", "content": summarize_msg}] + last_part
        )
        context_messages.clear()
        context_messages.extend(new_context)
        return {"dropped": len(middle_part)}

    def _compact_layer1_round(
        self,
        seg: List[Dict[str, Any]],
        summ_client,
        summ_model,
        tool_bound,
    ) -> list:
        """Couche 1: compress thinking + oversized tool outputs for one round."""
        from assistant.compress import (
            compress_think,
            compress_tool_output,
            heuristic_think,
        )

        out = []
        for m in seg:
            m = dict(m)
            role = m.get("role")
            if role == "assistant":
                reasoning = m.get("reasoning")
                if reasoning:
                    m["_full_reasoning"] = reasoning
                    try:
                        m["reasoning"] = compress_think(
                            reasoning, llm_client=summ_client, model=summ_model
                        )
                    except Exception:
                        m["reasoning"] = heuristic_think(reasoning)
            elif role == "tool" and m.get("content") and tool_bound:
                content = m.get("content")
                if len(content) > tool_bound:
                    try:
                        name = m.get("name") or ""
                        m["content"] = compress_tool_output(
                            content, command=name, limit=tool_bound
                        )
                        m["_compressed"] = True
                    except Exception:
                        pass
            out.append(m)
        return out

    def _skeleton_round(self, seg: list, layer_client, summ_model) -> list:
        """Couche 2: collapse a round to user intent + assistant skeleton."""
        from assistant.compress import compress_skeleton_round

        user_msg = next((m for m in seg if m.get("role") == "user"), None)
        assistant_msg = next((m for m in seg if m.get("role") == "assistant"), None)
        tool_results = [m for m in seg if m.get("role") == "tool"]
        try:
            skeleton = compress_skeleton_round(
                user_msg,
                assistant_msg,
                tool_results,
                layer_client,
                summ_model,
            )
        except Exception:
            skeleton = {"content": "Conclusion: no explicit conclusion"}
        out = []
        if user_msg is not None:
            out.append(dict(user_msg))
        out.append({"role": "assistant", "content": skeleton["content"]})
        return out

    def _naive_window_segment(self, msgs: list) -> list:
        """Collapse a batch of messages into one user-role 'topics' message.

        Role ``user`` (not ``system``): providers accept at most one system
        message, first; the "Compacted ... Topics covered" text is already
        self-describing for the model.
        """
        middle_content = ""
        for msg in msgs:
            role = msg.get("role", "unknown")
            content = msg.get("content", "")
            if content:
                middle_content += f"[{role}]: {content[:100]}... "
        summarize_msg = (
            f"[Compacted {len(msgs)} previous message(s). Topics covered: "
            f"{middle_content[:200] if middle_content else 'general conversation'}]"
        )
        return [{"role": "user", "content": summarize_msg}]


def query_agent(user_input: str, user_id: str) -> str:
    orch = Orchestrator()
    try:
        messages = orch.chat(user_input, user_id)
        return messages[-1]["content"] if messages else ""
    except Exception as e:
        raise e
