"""Prompt Toolkit completer for Assistant with intelligent debouncing."""

import os
import sys
import threading
import time
from pathlib import Path
from typing import Dict, List

from prompt_toolkit.completion import Completion


def _is_debug() -> bool:
    return os.environ.get("DEBUG", "false").lower() == "true"


class AssistantCompleter:
    """
    Completer wrapper that avoids spamming the provider while keeping UI responsive.

    Strategy:
    1. Use PTK's built-in `complete_in_thread=True` for non-blocking behavior
    2. Implement local debouncing at the completer level to coalesce rapid requests
    3. Cache results with TTL to minimize API calls
    """

    def __init__(self):
        self._cache: Dict[str, List[str]] = {}
        self._cache_ttl = 30  # seconds

        # Debouncing mechanism - prevents spamming provider with rapid calls
        self._debounce_lock = threading.Lock()
        self._pending_request_key: str = None
        self._pending_result: List[str] = []

        self._agent = None
        self._completion_enabled: bool = True
        self._max_token: int = 1
        self._wait_timeout: float = 0.3  # Reduced timeout for better UX
        self._request_timeout: tuple = (10.0, 300.0)

    def _init_agent(self):
        if self._agent is None and self._completion_enabled:
            try:
                from assistant.config import get_config

                cfg = get_config()
                self._completion_enabled = cfg.completion_enabled
                self._wait_timeout = cfg.completion_wait_timeout
                self._request_timeout = cfg.completion_request_timeout

                agent_cfg = cfg.get_agent_config("completer")
                model_id = agent_cfg.get("model", "qwen")
                model_cfg = cfg.get_model_config(model_id)
                self._max_token = model_cfg.get("max_token", 1)

                # Phase 6 guard: prediction must never silently run on the
                # orchestrator's model. When the completer's configured model
                # equals the orchestrator's (e.g. misconfigured config), fall
                # back to the first alternate model key in the config. The
                # fallback is applied to the _agent model at build time (via
                # ``model_override``), not just to max_token. Never raise: a
                # bad config must not break the completer, it simply logs and
                # continues with the fallback (or the configured model when no
                # alternate exists).
                model_override = None
                try:
                    orch_id = cfg.get_agent_config("orchestrator").get("model", "qwen")
                    if model_id == orch_id:
                        other = next(
                            (
                                mid
                                for mid in cfg.merged.get("model", {})
                                if mid not in (None, "", model_id)
                            ),
                            model_id,
                        )
                        if other != model_id:
                            model_override = other
                            model_cfg = cfg.get_model_config(other)
                            self._max_token = model_cfg.get("max_token", 1)
                            if _is_debug():
                                try:
                                    sys.stderr.write(
                                        f"[DEBUG] completer model resolves to "
                                        f"orchestrator model id "
                                        f"({model_id}=={orch_id}); "
                                        f"falling back to {other}\n"
                                    )
                                except Exception:
                                    pass
                except Exception:
                    pass
                from assistant.agent import Agent

                self._agent = Agent("completer", cfg, model_override=model_override)
            except Exception as e:
                print(f"[DEBUG] _init_agent FAILED: {e}")

    @property
    def agent(self):
        if not self._completion_enabled:
            return None
        self._init_agent()
        return self._agent

    def _get_cache_key(self, text: str) -> str:
        """Get cache key from last 30 chars of text."""
        return text[-30:] if len(text) > 30 else text

    def _is_cache_valid(self, key: str) -> bool:
        """Check if cached result is still valid (not expired)."""
        if key not in self._cache:
            return False
        timestamp = self._cache_timestamp.get(key, 0)
        return (time.time() - timestamp) < self._cache_ttl

    def _get_history_completions(self, word: str) -> List[str]:
        """Get completions from command history."""
        history_path = Path.home() / ".assistant_history"
        completions: List[str] = []
        seen = set()

        if history_path.exists():
            try:
                with open(history_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        parts = line.split(maxsplit=1)
                        if len(parts) >= 1:
                            cmd = parts[0]
                            if cmd.startswith(word) and cmd not in seen:
                                seen.add(cmd)
                                completions.append(cmd)
            except Exception:
                pass

        return completions

    def _get_local_completions(self, text: str) -> List[str]:
        """Get local completions from current directory and history."""
        word = text.split()[-1] if text.split() else ""
        if not word:
            return []

        completions = self._get_history_completions(word)

        try:
            cwd = os.getcwd()
            for entry in os.listdir(cwd):
                if entry.startswith(word):
                    completions.append(entry)
        except Exception:
            pass

        # Deduplicate while preserving order
        seen = set()
        unique = []
        for c in completions:
            if c not in seen:
                seen.add(c)
                unique.append(c)

        return unique

    def _should_debounce(self, text: str) -> bool:
        """Check if this request should be debounced."""
        with self._debounce_lock:
            last_time = self._last_request_time.get(text, 0)
            now = time.time()

            # Debounce window - coalesce rapid requests (200ms is fast but effective)
            if now - last_time < 0.2:
                return True

            # Update timestamp for this text
            self._last_request_time[text] = now

        return False

    # Phase 6 (done): xonsh completion suggestions now guide the orchestrator
    # model via ``assistant.envindex._collect_completers`` (CommandsCache/xonsh
    # completers) and a contextual "Suggested completions" block injected at
    # the end of the system prompt (see ``agent._dynamic_env_blocks``). The
    # completer agent here keeps its own dedicated model, never the
    # orchestrator's (see the guard in ``_init_agent``). The per-role wizard
    # exposure is deferred to Phase 7.
    def _get_completions(self, text: str) -> List[str]:
        """Get completions with proper debouncing to avoid provider spam."""

        if not self._completion_enabled or not self.agent:
            return self._get_local_completions(text)

        key = self._get_cache_key(text)

        # Check cache first - fastest path
        if self._is_cache_valid(key):
            return list(self._cache.get(key, []))

        # Debounce rapid requests to avoid spamming provider
        if self._should_debounce(text):
            time.sleep(0.1)  # Small delay before re-checking cache/local completions
            # Re-check after debounce window - might have local matches now
            return self._get_local_completions(text)

        # No cached result and no debounce - fetch from provider
        with self._debounce_lock:
            if self._pending_request_key == key:
                # Request already pending, wait for it to complete
                while not self._pending_result:  # Wait until we have a result
                    time.sleep(0.1)

                return list(self._pending_result)

            # Mark this request as pending and start worker thread
            self._pending_request_key = key
            self._pending_result = []

            def worker():
                try:
                    result = self._fetch_completions(text)

                    with self._debounce_lock:
                        self._pending_result = result

                        # Cache the results for future use
                        if not self._completion_enabled or not self.agent:
                            pass  # Don't cache if settings changed during request
                        else:
                            self._cache[key] = result
                            self._cache_timestamp[key] = time.time()
                except Exception as e:
                    import traceback

                    print(f"[DEBUG] _fetch_completions error: {e}")

            thread = threading.Thread(target=worker, daemon=True)
            thread.start()

        return list(self._pending_result) if self._pending_request_key == key else []

    def _fetch_completions(self, text: str) -> List[str]:
        """Fetch completions from the LLM provider."""
        if not self.agent:
            return []

        try:
            import json as _json

            import requests as _requests

            base_url = self.agent.base_url.rstrip("/")
            # Use the /completions endpoint for text completion (better for single-word prediction)
            if not base_url.endswith("/completions"):
                completions_url = f"{base_url}/completions"

            results = []
            seen = set()

            # Strategy 1: Ask model to output multiple possible next words separated by newlines
            completion_data = {
                "model": self.agent.model_name,
                "prompt": text,
                "temperature": 0.1,
                "max_tokens": 3,
                "n": 3,
                "stop": ["\n", "\n\n", "\n\n\n"],
                "stream": False,
            }

            resp = _requests.post(
                completions_url,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.agent.api_key}",
                },
                data=_json.dumps(completion_data),
                timeout=self._request_timeout,
            )

            if resp.status_code == 200:
                raw_response = resp.json()
                for choice in raw_response.get("choices", []):
                    full_text = (choice.get("text") or "").strip()
                    # Split by newlines and take each line as a potential completion
                    lines = [l.strip() for l in full_text.split("\n") if l.strip()]
                    for word in lines:
                        if word and word.lower() not in seen:
                            results.append(word)
                            seen.add(word.lower())

            return results
        except Exception as e:
            print(f"[DEBUG] _fetch_completions failed: {e}")
            return []

    def get_completions(self, document, complete_event):
        """
        Prompt Toolkit completion interface.

        This is called by PTK's prompt loop and runs in a thread-safe manner.
        The actual heavy lifting (network calls) happens asynchronously via worker threads.
        """
        try:
            text_before_cursor = document.text_before_cursor

            if not text_before_cursor or not text_before_cursor.strip():
                return

            # Get completions - this may block briefly but with debouncing it's usually fast
            preds = self._get_completions(text_before_cursor)

            word_before_cursor = document.get_word_before_cursor() or ""

            seen = set()
            for pred in preds:
                if not pred:
                    continue

                # Get first word only (avoid multi-word completions confusing the UI)
                pred_clean = pred.split()[0] if pred.split() else pred
                # Strip trailing space (xonsh completions often include it)
                pred_clean = pred_clean.rstrip()

                if not pred_clean or pred_clean in seen:
                    continue
                seen.add(pred_clean)

                # The prediction must extend the typed stem (case-insensitive
                # startswith). When the user typed ``rm R``, only ``R*``
                # candidates are valid completions — the LLM's raw output is
                # unfiltered and would otherwise surface ``README.md`` next to
                # ``RELEASE_NOTES_*``.
                if word_before_cursor and not pred_clean.lower().startswith(
                    word_before_cursor.lower()
                ):
                    continue

                # The completion text replaces the typed stem: ``rm R`` +
                # ``README.md`` → ``rm README.md`` (not ``rm R README.md``).
                # ``start_position=-len(word_before_cursor)`` tells PTK to
                # overwrite the stem, so the text must be the full candidate.
                combined_word = pred_clean
                meta = "✨" if self._completion_enabled and self.agent else "📋"

                yield from (
                    Completion(
                        combined_word,
                        start_position=-len(word_before_cursor),
                        display_meta=meta,
                    )
                    for _ in [None]  # Generator wrapper to ensure we yield
                )
        except KeyboardInterrupt:
            raise
        except EOFError:
            raise
        except Exception:
            pass


# Backward compatibility alias
Completer = AssistantCompleter


class Completion(Completion):
    """Backward compatibility - use prompt_toolkit.completion.Completion directly."""

    pass
