import os
import requests
import json
import builtins
import subprocess

try:
    from assistant.agent import Orchestrator
    from assistant.config import get_config
except ImportError as e:
    Orchestrator = None
    print(f"Warning: Failed to import Orchestrator: {e}")


def _get_console():
    """Lazy-load Rich Console only when needed for error display."""
    from rich.console import Console

    return Console()


class AgentClient:
    """
    Client for interacting with the Assistant Agent Service.
    Automatically falls back to local Orchestrator if the service is unreachable.
    """

    def __init__(self, host="0.0.0.0", port=5068, is_intro=False):
        self.service_url = f"http://{host}:{port}/api/v1"
        self._orchestrator = None
        self.context = []
        self._host = host
        self._port = port
        self._service_available = None
        self._is_intro = is_intro

    @property
    def orchestrator(self):
        if self._orchestrator is None:
            if self._service_available is None:
                self._check_service()
            if not self._service_available:
                if Orchestrator:
                    try:
                        self._orchestrator = Orchestrator(is_intro=self._is_intro)
                    except Exception as e:
                        _get_console().print(
                            f"[bold red]Failed to load Orchestrator fallback: {e}[/bold red]"
                        )
                else:
                    _get_console().print(
                        "[bold red]Failed to load Orchestrator fallback (ImportError)![/bold red]"
                    )
        return self._orchestrator

    def _check_service(self):
        try:
            r = requests.get(f"http://{self._host}:{self._port}/health", timeout=1)
            self._service_available = r and r.status_code == 200
            if self._service_available:
                _get_console().print(
                    f"[dim]Connected to Assistant Service at {self.service_url}[/dim]"
                )
        except requests.exceptions.RequestException:
            self._service_available = False

    def chat(self, message: str, user_id: str = "anonymous", on_event=None, trigger=None, interpreted=None) -> str:
        if self.orchestrator:
            try:
                self.context = self.orchestrator.chat(
                    user_input=message,
                    user_id=user_id,
                    context_messages=self.context,
                    on_event=on_event,
                    trigger=trigger,
                    interpreted=interpreted,
                )
                if self.context and isinstance(self.context, list):
                    if isinstance(self.context[-1], dict):
                        if self.context[-1].get("role") == "assistant":
                            return self.context[-1].get("content", "")

                raise Exception(f"Invalid context format: {self.context}")
            except Exception as e:
                raise e
        else:
            try:
                payload = {
                    "message": message,
                    "user_id": user_id,
                    "context": self.context,
                }
                r = requests.post(f"{self.service_url}/chat", json=payload)
                if r.status_code == 200:
                    data = r.json()
                    self.context = data.get("context", [])
                    return data.get("message", "")
                else:
                    raise Exception(f"Error from service: {r.status_code} {r.text}")
            except Exception as e:
                raise e
                # return f"Connection error: {e}"

    def reset(self):
        self.context = []

    def abort(self):
        """Abort any ongoing request by resetting the orchestrator."""
        if self._orchestrator and hasattr(self._orchestrator, "abort"):
            self._orchestrator.abort()
        # Force fresh orchestrator on next call
        self._orchestrator = None
        self.context = []

    def clear_context(self):
        """Clear context and create a new session with compaction."""
        if self.orchestrator and hasattr(self.orchestrator, "reset_session"):
            self.orchestrator.reset_session(context_messages=self.context)
        self.context = []
