"""Deterministic, command-aware tool output compression (rtk-like).

If a tool result exceeds the soft context bound, compress it for the model
context instead of naive truncation: keep the useful parts (tail-heavy
commands keep head + tail, JSON gets a structural summary), mark what was
dropped. Storage keeps the full output via ``_record_step`` (trace
fidelity); this module only shapes what the model sees.

Inspired by rtk (Rust Token Killer) but native and command-aware: we know
what command ran, so rules can be specific. No LLM call, no dependency.
"""

from __future__ import annotations

import json
import re

# Commands whose useful content concentrates in the tail (status lines,
# summaries, last entries): keep a smaller head and a larger tail.
_TAIL_HEAVY = {
    "git",
    "ls",
    "find",
    "grep",
    "rg",
    "ag",
    "systemctl",
    "journalctl",
    "make",
    "npm",
    "yarn",
    "pip",
    "pip3",
    "poetry",
    "pytest",
    "cat",
    "tail",
    "head",
    "diff",
    "curl",
    "wget",
    "ps",
    "top",
    "free",
    "df",
}


def _looks_like_json(output: str) -> bool:
    return output.lstrip()[:1] in ("{", "[")


def _json_summary(output: str, limit: int) -> str | None:
    """Structural summary for JSON outputs: item count + first item preview."""
    try:
        data = json.loads(output)
    except (ValueError, TypeError):
        return None
    preview_len = max(200, limit - 120)
    if isinstance(data, list):
        n = len(data)
        if n == 0:
            return "[] (empty JSON list)"
        first = data[0]
        if isinstance(first, (dict, list)):
            preview = json.dumps(first, ensure_ascii=False)[:preview_len]
            return f"JSON list: {n} items. First item: {preview}."
        preview = repr(first)[:preview_len]
        return f"JSON list: {n} items. First: {preview}."
    if isinstance(data, dict):
        preview = json.dumps(data, ensure_ascii=False)[:preview_len]
        return f"JSON object: {preview}."
    return None


def compress_tool_output(
    output: str, command: str | None = None, limit: int = 10000
) -> str:
    """Compress a tool output for the model context if it exceeds ``limit``.

    Deterministic and command-aware:
    - under the limit: unchanged;
    - JSON: structural summary (item count + first item preview);
    - tail-heavy commands (git, ls, find, ...): head + tail, tail favored;
    - generic: balanced head + tail;
    - always marks how many chars were dropped.
    """
    if not output:
        return output
    if len(output) <= limit:
        return output
    original_len = len(output)

    if _looks_like_json(output):
        summary = _json_summary(output, limit)
        if summary is not None:
            return summary

    cmd = (command or "").strip().split(maxsplit=1)[0].lower() if command else ""
    head_ratio = 0.25 if cmd in _TAIL_HEAVY else 0.5

    marker = (
        f"\n...(compressed for context: {original_len - limit} chars dropped, "
        f"original {original_len})...\n"
    )
    avail = max(200, limit - len(marker))
    head_len = max(1, int(avail * head_ratio))
    tail_len = max(1, avail - head_len)
    return output[:head_len] + marker + output[-tail_len:]


# Regex possessive-free sentence splitter (no nltk dependency).
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
# Light noun/verb keyword detector: alphabetic words of length >= 4.
_KEYWORD_RE = re.compile(r"[A-Za-zÀ-ÿ]{4,}")
_STOPWORDS = {
    "this",
    "that",
    "these",
    "those",
    "with",
    "from",
    "into",
    "over",
    "than",
    "then",
    "have",
    "been",
    "were",
    "will",
    "would",
    "could",
    "should",
    "what",
    "when",
    "where",
    "which",
    "there",
    "their",
    "about",
    "after",
    "before",
    "being",
    "while",
    "other",
    "every",
    "first",
    "second",
    "third",
    "still",
    "your",
    "some",
    "more",
    "most",
    "them",
    "they",
    "also",
    "each",
    "such",
}


def _split_sentences(text: str) -> list:
    parts = _SENTENCE_SPLIT_RE.split(text.strip())
    return [p for p in parts if p]


def _keywords(text: str, limit: int = 8) -> list:
    """Extract up to ``limit`` candidate noun/verb keywords from free text."""
    words = _KEYWORD_RE.findall(text)
    out = []
    for w in words:
        low = w.lower()
        if low in _STOPWORDS:
            continue
        if low not in (o.lower() for o in out):
            out.append(w)
        if len(out) >= limit:
            break
    return out


def _llm_summarize(client, model, system, user, timeout: int = 30) -> str | None:
    """Run a single non-streaming completion and return its text content.

    Any failure (timeout, provider error, empty response, missing client)
    returns ``None`` so callers can fall back to the deterministic path.
    ``extract_thinking`` is deliberately ignored: we only read ``content``.
    """
    if client is None or not model:
        return None
    try:
        kwargs = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.0,
            "n": 1,
        }
        # ``client`` exposes OpenAI-style ``chat.completions.create(**kwargs)``
        # (the Ollama HTTPChatClient proxies this) or ``completions.create``.
        target = getattr(client, "chat", None)
        if target is None:
            target = client
        completions = getattr(target, "completions", None)
        if completions is None:
            return None
        # Pass the per-request ``timeout`` explicitly so a slow/unresponsive
        # summarization endpoint can't block compaction for minutes (the session
        # default is a 300s read timeout). HTTPChatClient applies it to the HTTP
        # request and keeps it out of the JSON body.
        response = completions.create(**kwargs, stream=False, timeout=timeout)
        if not getattr(response, "choices", None):
            return None
        message = getattr(response.choices[0], "message", None)
        if message is None:
            return None
        content = getattr(message, "content", None)
        return content if content else None
    except Exception:
        return None


def _truncate(text: str, budget: int) -> str:
    if len(text) <= budget:
        return text
    return text[: budget - 3].rstrip() + "..."


def compress_think(text: str, llm_client=None, model=None) -> str:
    """Couche 1 caveman compression of a thinking/reasoning block.

    Deterministic by default (first + last sentence + keywords); when
    ``llm_client``/``model`` are provided, a dedicated "caveman telegram"
    prompt is attempted first and the heuristic is the fallback. Never raises.
    """
    if not text:
        return ""
    original = len(text)
    if original <= 60:
        return text

    if llm_client is not None and model:
        prompt = (
            "Reduce the following reasoning to a caveman telegram: key words, "
            "verbs and nouns only, no articles, keep the essential conclusion. "
            "Max 40 words.\n\n" + text
        )
        result = _llm_summarize(
            llm_client, model, "You produce terse caveman-style summaries.", prompt
        )
        if result:
            summed = result.strip()
            compressed = f"{_truncate(summed, 200)}\n[think compressed: {original}->{len(summed)}]"
            return compressed
    return heuristic_think(text, original)


def heuristic_think(text: str, original: int = 0) -> str:
    """Deterministic caveman compression shared as the no-LLM fallback."""
    original = original or len(text)
    sentences = _split_sentences(text)
    first = sentences[0].strip() if sentences else text[:60]
    last = sentences[-1].strip() if sentences else ""
    words = _keywords(text)
    key_part = " (" + ", ".join(words) + ")" if words else ""
    body = first + key_part
    if last and last != first:
        body += " ... " + last
    compressed = f"{body}\n[think compressed: {original}->{len(body)}]"
    return compressed


def compress_skeleton_round(
    user_msg,
    assistant_msg,
    tool_results,
    llm_client=None,
    model=None,
) -> dict:
    """Couche 2 skeleton: intent + conclusion, drop reasoning and tool noise.

    Deterministic first; an optional LLM pass tries to refine a single line of
    key facts, otherwise the deterministic version stands. Returns a dict ready
    to become an assistant message ({'content': ...}).
    """
    user_intent = ""
    if isinstance(user_msg, dict):
        user_intent = user_msg.get("content", "")
    user_intent = str(user_intent or "").strip()

    assistant_content = ""
    if isinstance(assistant_msg, dict):
        assistant_content = str(assistant_msg.get("content", "") or "").strip()
    assistant_reasoning = ""
    if isinstance(assistant_msg, dict):
        assistant_reasoning = str(assistant_msg.get("reasoning", "") or "").strip()

    tool_count = len(tool_results) if tool_results else 0
    tool_marker = f" ({tool_count} tool results dropped)" if tool_count else ""

    lines = [ln.strip() for ln in assistant_content.splitlines() if ln.strip()]
    conclusion = ""
    if lines:
        conclusion = lines[0]
        if len(lines) > 1:
            conclusion += " ... " + lines[-1]
        conclusion = _truncate(conclusion, 300)

    if user_intent:
        content = f"Intent: {user_intent}\nConclusion: {conclusion or 'no explicit conclusion'}{tool_marker}"
    else:
        content = f"Conclusion: {conclusion or 'no explicit conclusion'}{tool_marker}"

    if llm_client is not None and model:
        prompt = (
            "Extract the key facts (single line) and a refined one-line "
            "conclusion from this exchange.\n\n"
            f"USER: {user_intent}\nASSISTANT: {assistant_content}\n"
            f"REASONING: {assistant_reasoning}"
        )
        result = _llm_summarize(
            llm_client,
            model,
            "You extract key facts and conclusions from conversations.",
            prompt,
        )
        if result:
            facts = _truncate(result.strip(), 300)
            content = f"Intent: {user_intent}\nKey facts: {facts}{tool_marker}"
    return {"content": content}


def summarize_oldest(
    rounds,
    prev_summary="",
    llm_client=None,
    model=None,
    budget: int = 1000,
    on_llm_failure=None,
) -> str:
    """Couche 3 rolling summary over the oldest rounds.

    Incremental merge: each round is reduced to a skeleton (deterministic or
    LLM-refined), then concatenated with the previous rolling summary and
    truncated to ``budget`` chars. Never raises and never omits the summary.

    ``on_llm_failure`` is an optional callable invoked when an LLM client is
    requested but the completion yields no usable text (mid-flight failure); it
    lets callers surface the degradation while still returning the
    deterministic fallback.
    """
    skeleton_text = []
    for round_msgs in rounds or []:
        user_msg = None
        assistant_msg = None
        tool_results: list = []
        for m in round_msgs:
            role = m.get("role") if isinstance(m, dict) else None
            if role == "user" and user_msg is None:
                user_msg = m
            elif role == "assistant" and assistant_msg is None:
                assistant_msg = m
            elif role == "tool":
                tool_results.append(m)
        if assistant_msg is not None:
            skel = compress_skeleton_round(user_msg, assistant_msg, tool_results)
            skeleton_text.append(skel["content"])

    deterministic = _truncate(
        (prev_summary + "\n" + " | ".join(skeleton_text)).strip(), budget
    )
    if llm_client is not None and model:
        prompt = (
            "Merge these per-turn skeletons into ONE concise rolling summary of "
            "what happened so far. Keep key decisions, actions and open items. "
            f"Max {budget} chars.\n\n" + deterministic
        )
        result = _llm_summarize(
            llm_client,
            model,
            "You produce concise rolling conversation summaries.",
            prompt,
        )
        if result:
            return _truncate(result.strip(), budget)
        if on_llm_failure is not None:
            try:
                on_llm_failure()
            except Exception:
                pass
    return deterministic
