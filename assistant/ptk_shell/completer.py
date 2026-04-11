import os
import threading
import time
from pathlib import Path
from typing import Dict, List

from prompt_toolkit.completion import Completion, Completer
from prompt_toolkit.document import Document


class AssistantCompleter(Completer):
    def __init__(self):
        self._cache: Dict[str, List[str]] = {}
        self._cache_ttl = 30
        self._cache_timestamp: Dict[str, float] = {}
        self._pending: Dict[str, threading.Event] = {}
        self._results: Dict[str, List[str]] = {}
        self._agent = None
        self._agent_lazy = True
        self._completion_enabled: bool = True
        self._max_token: int = 50
        super().__init__()

    def _init_agent(self):
        if self._agent_lazy and self._agent is None:
            try:
                from assistant.agent import Agent
                from assistant.config import get_config

                cfg = get_config()
                self._completion_enabled = cfg.completion_enabled

                agent_cfg = cfg.get_agent_config("completer")
                model_id = agent_cfg.get("model", "qwen")
                model_cfg = cfg.get_model_config(model_id)
                self._max_token = model_cfg.get("max_token", 50)

                self._agent = Agent("completer", cfg)
            except Exception:
                pass

    @property
    def agent(self):
        self._init_agent()
        return self._agent

    def _get_cache_key(self, text: str) -> str:
        return text[-30:] if len(text) > 30 else text

    def _is_cache_valid(self, key: str) -> bool:
        if key not in self._cache:
            return False
        timestamp = self._cache_timestamp.get(key, 0)
        return (time.time() - timestamp) < self._cache_ttl

    def _get_history_completions(self, word: str) -> List[str]:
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

        return completions[:20]

    def _get_local_completions(self, text: str) -> List[str]:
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

        seen = set()
        unique = []
        for c in completions:
            if c not in seen:
                seen.add(c)
                unique.append(c)

        return unique[:20]

    def _get_completions_sync(self, text: str) -> List[str]:
        if not self._completion_enabled:
            return self._get_local_completions(text)

        if not self.agent:
            return self._get_local_completions(text)

        key = self._get_cache_key(text)
        if self._is_cache_valid(key):
            return self._cache.get(key, [])

        if key in self._pending and self._pending.get(key):
            event = self._pending[key]
            event.wait(timeout=0.3)
            return self._results.get(key, [])

        event = threading.Event()
        self._pending[key] = event

        def worker():
            try:
                result = self._fetch_completions(text)
                self._results[key] = result
                self._cache[key] = result
                self._cache_timestamp[key] = time.time()
            except Exception:
                self._results[key] = []
            finally:
                if key in self._pending:
                    del self._pending[key]

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        event.wait(timeout=0.5)
        return self._results.get(key, [])

    def _fetch_completions(self, text: str) -> List[str]:
        if not self.agent:
            return []

        prompt = f"Complete this text with the most likely next word(s). Be very brief. Text: {text}"
        messages = [{"role": "user", "content": prompt}]

        try:
            kwargs = self._agent.provider.build_chat_kwargs(
                model=self._agent.model_name,
                messages=messages,
                temperature=0.3,
                think=False,
                max_tokens=self._max_token,
                tools=None,
            )
            response = self._agent.client.chat.completions.create(**kwargs)
            content = response.choices[0].message.content or ""
            content = content.strip()
            return [content]
        except Exception:
            return []

    def predict_next_words(self, current_words: str) -> List[str]:
        if not current_words or not current_words.strip():
            return []
        return self._get_completions_sync(current_words)

    def get_completions(self, document: Document, complete_event):
        try:
            text_before_cursor = document.text_before_cursor
            word_before_cursor = document.get_word_before_cursor()

            if not text_before_cursor or not text_before_cursor.strip():
                return

            preds = self.predict_next_words(text_before_cursor)

            seen = set()
            for pred in preds:
                if not pred:
                    continue
                pred_clean = pred.split()[0] if pred.split() else pred
                if not pred_clean:
                    continue
                if pred_clean in seen:
                    continue
                seen.add(pred_clean)

                word = word_before_cursor + pred_clean
                meta = "✨" if self._completion_enabled else "📋"
                yield Completion(
                    word, start_position=-len(word_before_cursor), display_meta=meta
                )
        except KeyboardInterrupt as ki:
            raise ki
        except EOFError as eofe:
            raise eofe
        except Exception:
            pass


if __name__ == "__main__":
    from prompt_toolkit import PromptSession

    session = PromptSession()
    completer = AssistantCompleter()
    while True:
        try:
            text = session.prompt(
                ">>> ",
                completer=completer,
                complete_while_typing=True,
                complete_in_thread=True,
            )
            print(f"You entered: {text}")
        except KeyboardInterrupt:
            continue
        except EOFError:
            break
