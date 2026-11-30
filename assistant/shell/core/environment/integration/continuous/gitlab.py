"""GitLab @assistant bot: webhook receiver + issue-note reply.

Trigger: ``Note Hook`` (issue notes) or ``Issue Hook`` (opened) events where
the note body contains the ``@assistant`` handle and the author is allowed
(default: ``wasertech``, override with ``ASSISTANT_BOT_AUTHORS``).

The text after each handle is executed through ``assistant <file>`` and the
result is posted as a reply on the issue.

Run:  ``python -m assistant.shell.core.environment.integration.continuous.gitlab``
Env:  ``GITLAB_TOKEN`` (api scope), ``ASSISTANT_BOT_PORT`` (default 8081).
"""

import hmac
import json
import os
from typing import Any, Dict

import requests

try:
    from fastapi import FastAPI, Request
except ImportError as exc:  # pragma: no cover
    raise SystemExit("fastapi is required for the GitLab bot (pip install fastapi uvicorn)") from exc

from .core import execute_commands, format_reply, parse_assistant_commands

DEFAULT_AUTHORS = ["wasertech"]


def _authors() -> list:
    raw = os.environ.get("ASSISTANT_BOT_AUTHORS", "")
    return [a.strip() for a in raw.split(",") if a.strip()] or DEFAULT_AUTHORS


def _token() -> str:
    token = os.environ.get("GITLAB_TOKEN", "")
    if not token:
        raise RuntimeError("GITLAB_TOKEN is not set")
    return token


def _headers() -> Dict[str, str]:
    return {"PRIVATE-TOKEN": _token()}


def handle_event(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Process one GitLab webhook payload; returns a summary dict (for tests/logs)."""
    obj = payload.get("object_attributes", {})
    object_kind = payload.get("object_kind", "")
    if object_kind == "Note Hook" and obj.get("noteable_type") == "Issue":
        body = obj.get("note", "") or ""
        author = (payload.get("user") or {}).get("username", "")
        project_id = payload["project"]["id"]
        issue_iid = obj["noteable_iid"]
    elif object_kind == "Issue Hook" and obj.get("action") == "open":
        body = obj.get("description", "") or ""
        author = (payload.get("user") or {}).get("username", "")
        project_id = payload["project"]["id"]
        issue_iid = obj["iid"]
    else:
        return {"skipped": True, "reason": f"object_kind {object_kind!r} not handled"}

    commands = parse_assistant_commands(body, author=author, allowed_authors=_authors())
    if not commands:
        return {"skipped": True, "reason": "no @assistant command or author not allowed", "project": project_id, "issue": issue_iid}

    workdir = os.environ.get("ASSISTANT_BOT_WORKDIR") or os.getcwd()
    config_path = os.environ.get("ASSISTANT_BOT_CONFIG")
    output, errors, elapsed = execute_commands(commands, workdir=workdir, config_path=config_path)
    reply = format_reply("\n".join(commands), output, errors, elapsed, workdir=workdir)

    base = payload.get("api_base", "https://gitlab.com/api/v4")
    url = f"{base}/projects/{project_id}/issues/{issue_iid}/notes"
    resp = requests.post(url, headers=_headers(), json={"body": reply}, timeout=30)
    resp.raise_for_status()
    return {"posted": True, "project": project_id, "issue": issue_iid, "url": resp.json().get("url")}


app = FastAPI(title="Assistant GitLab Bot")


@app.post("/webhook")
async def webhook(request: Request):
    raw = await request.body()
    secret = os.environ.get("ASSISTANT_BOT_SECRET", "")
    if secret:
        signature = request.headers.get("x-gitlab-token", "")
        if not hmac.compare_digest(signature, secret):
            return {"error": "invalid token"}, 403
    payload = json.loads(raw)
    result = handle_event(payload)
    return result


def main():
    import uvicorn

    port = int(os.environ.get("ASSISTANT_BOT_PORT", "8081"))
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
