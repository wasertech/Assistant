"""GitHub @assistant bot: webhook receiver + issue-comment reply.

Trigger: ``issue_comment`` (created) or ``issues`` (opened) events where the
comment body contains the ``@assistant`` handle and the author is allowed
(default: ``wasertech``, override with ``ASSISTANT_BOT_AUTHORS``).

The text after each handle is executed through ``assistant <file>`` and the
result is posted as a reply on the issue.

Run:  ``python -m assistant.shell.core.environment.integration.continuous.github``
Env:  ``GITHUB_TOKEN`` (repo-scoped), ``ASSISTANT_BOT_PORT`` (default 8080).
"""

import hmac
import hashlib
import json
import os
from typing import Any, Dict

import requests

try:
    from fastapi import FastAPI, Request
except ImportError as exc:  # pragma: no cover
    raise SystemExit("fastapi is required for the GitHub bot (pip install fastapi uvicorn)") from exc

from .core import execute_commands, format_reply, parse_assistant_commands

DEFAULT_AUTHORS = ["wasertech"]


def _authors() -> list:
    raw = os.environ.get("ASSISTANT_BOT_AUTHORS", "")
    return [a.strip() for a in raw.split(",") if a.strip()] or DEFAULT_AUTHORS


def _token() -> str:
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        raise RuntimeError("GITHUB_TOKEN is not set")
    return token


def _headers() -> Dict[str, str]:
    return {"Authorization": f"Bearer {_token()}", "Accept": "application/vnd.github+json"}


def handle_event(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Process one GitHub webhook payload; returns a summary dict (for tests/logs)."""
    event = payload.get("x-github-event") or payload.get("event") or ""
    if event == "issue_comment":
        body = payload["comment"]["body"] or ""
        author = payload["comment"]["user"]["login"]
        repo = payload["repository"]["full_name"]
        issue_number = payload["issue"]["number"]
    elif event == "issues" and payload.get("action") == "opened":
        body = payload["issue"]["body"] or ""
        author = payload["issue"]["user"]["login"]
        repo = payload["repository"]["full_name"]
        issue_number = payload["issue"]["number"]
    else:
        return {"skipped": True, "reason": f"event {event!r} not handled"}

    commands = parse_assistant_commands(body, author=author, allowed_authors=_authors())
    if not commands:
        return {"skipped": True, "reason": "no @assistant command or author not allowed", "repo": repo, "issue": issue_number}

    workdir = os.environ.get("ASSISTANT_BOT_WORKDIR") or os.getcwd()
    config_path = os.environ.get("ASSISTANT_BOT_CONFIG")
    output, errors, elapsed = execute_commands(commands, workdir=workdir, config_path=config_path)
    reply = format_reply("\n".join(commands), output, errors, elapsed, workdir=workdir)

    api = payload.get("api_base", "https://api.github.com")
    url = f"{api}/repos/{repo}/issues/{issue_number}/comments"
    resp = requests.post(url, headers=_headers(), json={"body": reply}, timeout=30)
    resp.raise_for_status()
    return {"posted": True, "repo": repo, "issue": issue_number, "url": resp.json().get("html_url")}


app = FastAPI(title="Assistant GitHub Bot")


@app.post("/webhook")
async def webhook(request: Request):
    raw = await request.body()
    secret = os.environ.get("ASSISTANT_BOT_SECRET", "")
    if secret:
        signature = request.headers.get("x-hub-signature-256", "")
        expected = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return {"error": "invalid signature"}, 403
    payload = json.loads(raw)
    payload["x-github-event"] = request.headers.get("x-github-event", "")
    result = handle_event(payload)
    return result


def main():
    import uvicorn

    port = int(os.environ.get("ASSISTANT_BOT_PORT", "8080"))
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
