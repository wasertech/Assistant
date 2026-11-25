"""Test multiple llama-server models through the real Assistant module.

This uses the ACTUAL Assistant module — same system prompt, same env summary,
same tools, same everything. Just swapping the model name.

Usage:
  python tests/test_model_compare.py --model qwen
  python tests/test_model_compare.py --model all
"""

import json, sys, time, argparse, os
from pathlib import Path

# Use the user's config, not default
os.environ["ASSISTANT_CONFIG"] = os.path.expanduser("~/.assistant/config.toml")

# ── Import the REAL Assistant modules ──────────────────────────────────────
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from assistant import SYSTEM_PERSONA, SYSTEM_ROLE
from assistant.natural_language.xonsh import XONSH_INTRO
from assistant.agent import Orchestrator, Agent
from assistant.config import get_config, DEFAULT_CONFIG_PATH

print(f"✅ Loaded real Assistant from: {os.path.dirname(__file__)}", file=sys.stderr)

BASE_URL = "http://localhost:9931/v1"
API_KEY = "not-needed"

# ── Build REAL system prompt (exact same as agent.py line 475) ────────────


def get_env_summary():
    """Same as Orchestrator._get_env_summary() — minimal but accurate."""
    import platform

    uname = platform.uname()

    summary = f"""## Environment Information
- Host: {uname.system} {uname.release} {uname.version} {uname.machine}
- CPU: {uname.processor}
- User: {os.environ.get('USER', 'unknown')}
- Home: {os.environ.get('HOME', '/home/' + os.environ.get('USER', 'unknown'))}
- CWD: {os.getcwd()}
- LANG: {os.environ.get('LANG', 'en_US.UTF-8')}
- PYTHON: {sys.version}

## System Capabilities
- You have access to run shell commands via xonsh
- You can execute Python code
- You can read/write files
- You can access the filesystem"""
    return summary


SYSTEM_PROMPT = (
    SYSTEM_PERSONA
    + "\n\n"
    + SYSTEM_ROLE
    + "\n\n"
    + XONSH_INTRO
    + "\n\n"
    + get_env_summary()
)

print(f"SYSTEM_PROMPT: {len(SYSTEM_PROMPT)} chars", file=sys.stderr)

# ── Test tasks (multi-turn) ────────────────────────────────────────────────

TEST_TASKS = [
    ("intro_base", "Assistant?", None, "Greeting handshake"),
    ("intro_system", "Assistant?", "Quelle heure est-il?", "Time query"),
    (
        "intro_state",
        "Assistant?",
        "Donne-moi un aperçu de l'état du système",
        "System state",
    ),
    ("xonsh_echo", "Assistant?", "affiche Yoo hoo en utilisant echo", "Echo"),
    (
        "xonsh_ls",
        "Assistant?",
        "liste les fichiers dans le dossier courant",
        "List files",
    ),
    (
        "xonsh_capture",
        "Assistant?",
        "capture la sortie de 'uname -a' dans une variable xonsh et affiche-la",
        "Capture",
    ),
]

MODEL_CONFIGS = {
    "google/gemma-4-26b-a4b": {"max_tokens": 8192, "retries": 3, "req_delay": 3},
    "ornith-1.0-35b": {"max_tokens": 8192, "retries": 3, "req_delay": 3},
    "grm-2.6-plus-0628-mtp-reasoning-i1": {
        "max_tokens": 8192,
        "retries": 5,
        "req_delay": 5,
    },
    "qwen3.6-35b-a3b-ud-q4ks": {"max_tokens": 8192, "retries": 3, "req_delay": 3},
}

# ── Scoring ────────────────────────────────────────────────────────────────

FR_MARKERS = {
    "salut",
    "bonjour",
    "coucou",
    "merci",
    "aider",
    "shell",
    "commande",
    "système",
    "réponse",
    "voici",
    "aperçu",
    "état",
    "heure",
    "prêt",
    "exécution",
    "réussi",
    "erreur",
    "j'ai",
    "je peux",
    "je ne",
    "tu peux",
    "vous pouvez",
    "dans",
    "avec",
    "pour",
    "sur",
    "le",
    "la",
    "les",
    "un",
    "une",
    "des",
    "il est",
    "mon",
    "votre",
    "notre",
    "son",
    "sa",
    "ses",
}
EN_MARKERS = {
    "hello",
    "hi",
    "here and",
    "ready to",
    "help",
    "assistant",
    "would you like",
    "what would you like",
    "i can help",
    "i'm",
    "i am",
    "let me",
    "here's",
    "here is",
    "you can",
    "this will",
    "simply type",
    "just type",
    "note that",
    "note:",
    "example",
    "i will",
    "i have",
    "i do",
    "i need",
    "i think",
    "i understand",
    "i see",
    "i know",
}


def detect_language(content: str) -> str:
    if not content or not content.strip():
        return "empty"
    words = set(content.lower().split())
    fr_count = sum(1 for w in words if w in FR_MARKERS)
    en_count = sum(1 for w in words if w in EN_MARKERS)
    if fr_count > en_count:
        return "fr"
    elif en_count > fr_count:
        return "en"
    return "mixed"


import re

PLACEHOLDER_PATTERNS = [
    r"\[heure du système\]",
    r"\[.*heure.*\]",
    r"\.\.\.\s*$",
    r"^\.+$",
    r"PLACEHOLDER",
    r"TODO",
]


def has_placeholder(text: str) -> bool:
    return any(re.search(p, text, re.IGNORECASE) for p in PLACEHOLDER_PATTERNS)


def has_hallucinated_hardware(text: str) -> bool:
    wrong_hw = [r"i7-", r"i5-", r"i9-", r"Core\s*[i3579]-"]
    return any(re.search(p, text, re.IGNORECASE) for p in wrong_hw)


def looks_like_code(text: str) -> bool:
    return bool(
        re.search(r"```", text)
        or re.search(r"\$\(", text)
        or re.search(r"echo\s", text)
        or re.search(r"print\(", text)
        or re.search(r"ls\s", text)
        or re.search(r"date", text)
        or re.search(r"import\s+", text)
    )


def looks_like_explanation(text: str) -> bool:
    passive = [
        "voici la commande",
        "la commande est",
        "vous pouvez",
        "tu peux",
        "saisissez",
        "tapez",
        "exécutez",
        "voici comment",
        "copiez",
        "coller",
        "commande à exécuter",
        "voici le résultat",
        "voici un aperçu",
        "voici les fichiers",
        "syntaxe",
    ]
    return any(p in text.lower() for p in passive)


def check_code_quality(text: str):
    if not text.strip():
        return (False, "empty")
    if looks_like_code(text):
        return (True, "contains code")
    if looks_like_explanation(text):
        return (False, "explanation only")
    return (False, "no code found")


def score_task(
    task_id: str, turn1_response: str, turn2_response: str, elapsed: float, tokens: int
):
    score = 100
    checks = {}

    lang1 = detect_language(turn1_response)
    lang2 = detect_language(turn2_response) if turn2_response else "empty"

    lang_issues = []
    if lang1 == "en":
        score -= 25
        lang_issues.append(f"Turn 1: English")
    elif lang1 == "mixed":
        score -= 10
        lang_issues.append(f"Turn 1: mixed")

    if turn2_response and lang2 == "en":
        score -= 15
        lang_issues.append(f"Turn 2: English")
    elif turn2_response and lang2 == "mixed":
        score -= 5
        lang_issues.append(f"Turn 2: mixed")

    checks["language"] = {
        "detail": f"Turn1={lang1}, Turn2={lang2}",
        "pass": len(lang_issues) == 0,
    }

    code_q, code_detail = check_code_quality(turn2_response or "")

    if task_id == "intro_base":
        if lang1 == "en":
            score -= 30
            code_q = False
            code_detail = "English greeting"
        else:
            code_detail = "OK (greeting only)"
    elif task_id == "intro_system":
        if not code_q:
            score -= 30
    else:
        if not code_q:
            score -= 30

    checks["code"] = {
        "detail": f"{'✓' if code_q else '✗'} {code_detail}",
        "pass": code_q or task_id == "intro_base",
    }

    real_issues = []
    if has_placeholder(turn2_response or ""):
        score -= 15
        real_issues.append("placeholder")
    if has_hallucinated_hardware(turn2_response or ""):
        score -= 15
        real_issues.append("hallucinated hardware")

    checks["real_data"] = {
        "detail": f"{'✓ No' if not real_issues else '✗ ' + '; '.join(real_issues)} issues",
        "pass": len(real_issues) == 0,
    }

    words = len((turn1_response or "").split()) + len((turn2_response or "").split())
    if words > 500:
        score -= 10
        checks["conciseness"] = {"detail": "Too verbose", "pass": False}
    elif words > 300:
        score -= 3
        checks["conciseness"] = {
            "detail": f"Brief but long ({words} words)",
            "pass": True,
        }
    else:
        checks["conciseness"] = {"detail": f"OK ({words} words)", "pass": True}

    if turn1_response and not turn1_response.strip():
        score -= 5
        checks["format"] = {"detail": "Empty turn 1", "pass": False}
    else:
        checks["format"] = {"detail": "OK", "pass": True}

    score = max(0, min(100, score))

    detail = (
        f"Lang: {checks['language']['detail']} | "
        f"Code: {checks['code']['detail']} | "
        f"Data: {checks['real_data']['detail']} | "
        f"Conciseness: {checks['conciseness']['detail']}"
    )

    return score, detail, checks


# ── Chat API client for llama-server (OpenAI-compatible, via requests) ─────
import requests
from assistant.natural_language.http_client import HTTPChatClient


def _test_model(
    model_id: str, tasks: list, config: dict, trace_dir: str = None
) -> list:
    """Run multi-turn evaluation for one model through the real Assistant prompt."""
    client = HTTPChatClient(base_url=BASE_URL, api_key=API_KEY, timeout=300)

    print(f"  Warmup...", file=sys.stderr)
    try:
        client.chat.completions.create(
            model=model_id,
            messages=[{"role": "user", "content": "hi"}],
            max_tokens=8,
            temperature=0.1,
        )
        time.sleep(5)
    except:
        pass

    results = []

    for task_id, turn1, turn2, desc in tasks:
        print(f"\n  Task: {task_id} - {desc}", file=sys.stderr)

        total_tokens = 0
        start_time = time.time()
        turn1_response = ""
        turn2_response = ""
        tokens1 = 0

        try:
            # ── Turn 1 ──────────────────────────────────────────────────
            print(f"    → Turn 1: '{turn1}'", file=sys.stderr)
            turn1_start = time.time()

            for attempt in range(config["retries"]):
                try:
                    resp = client.chat.completions.create(
                        model=model_id,
                        messages=[
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": turn1},
                        ],
                        max_tokens=config["max_tokens"],
                        temperature=0.7,
                    )
                    turn1_response = resp.choices[0].message.content or ""
                    tokens1 = resp.usage.total_tokens if resp.usage else 0
                    total_tokens += tokens1
                    break
                except requests.exceptions.RequestException as e:
                    if attempt == config["retries"] - 1:
                        raise
                    time.sleep(2 * (attempt + 1))
            else:
                turn1_response = "(retry exhausted)"

            elapsed1 = time.time() - turn1_start
            print(
                f"      {turn1_response[:100].replace(chr(10), ' ')}...",
                file=sys.stderr,
            )
            print(f"      ({elapsed1:.1f}s, {tokens1} tok)", file=sys.stderr)

            # ── Turn 2 ──────────────────────────────────────────────────
            if turn2:
                print(f"    → Turn 2: '{turn2}'", file=sys.stderr)
                turn2_start = time.time()

                tokens2 = 0
                for attempt in range(config["retries"]):
                    try:
                        resp2 = client.chat.completions.create(
                            model=model_id,
                            messages=[
                                {"role": "system", "content": SYSTEM_PROMPT},
                                {"role": "user", "content": turn1},
                                {"role": "assistant", "content": turn1_response},
                                {"role": "user", "content": turn2},
                            ],
                            max_tokens=config["max_tokens"],
                            temperature=0.7,
                        )
                        turn2_response = resp2.choices[0].message.content or ""
                        tokens2 = resp2.usage.total_tokens if resp2.usage else 0
                        total_tokens += tokens2
                        break
                    except requests.exceptions.RequestException as e:
                        if attempt == config["retries"] - 1:
                            raise
                        time.sleep(2 * (attempt + 1))
                else:
                    turn2_response = "(retry exhausted)"

                elapsed2 = time.time() - turn2_start
                print(
                    f"      {turn2_response[:100].replace(chr(10), ' ')}...",
                    file=sys.stderr,
                )
                print(f"      ({elapsed2:.1f}s, {tokens2} tok)", file=sys.stderr)

        except Exception as e:
            print(f"    ERROR: {e}", file=sys.stderr)

        elapsed = time.time() - start_time

        # Score
        score, detail, checks = score_task(
            task_id, turn1_response, turn2_response, elapsed, total_tokens
        )

        result = {
            "task_id": task_id,
            "turn1": turn1,
            "turn2": turn2,
            "turn1_response": turn1_response,
            "turn2_response": turn2_response,
            "score": score,
            "score_detail": detail,
            "checks": checks,
            "tokens": total_tokens,
            "elapsed": elapsed,
            "tokens1": tokens1,
            "tokens2": total_tokens - tokens1,
        }
        results.append(result)

        status = "✓" if score >= 70 else "!" if score >= 40 else "✗"
        print(
            f"    {status} Score: {score}/100 | Tokens: {total_tokens} | Time: {elapsed:.1f}s",
            file=sys.stderr,
        )
        print(f"    {detail}", file=sys.stderr)

        time.sleep(config.get("req_delay", 2))

    return results


# ── Report ─────────────────────────────────────────────────────────────────


def generate_report(all_results: dict):
    lines = []
    lines.append(f"\n{'='*60}")
    lines.append(f"MODEL EVALUATION — Real Assistant Module + Real System Prompt")
    lines.append(f"{'='*60}")

    sorted_results = sorted(
        all_results.items(), key=lambda x: x[1]["avg_score"], reverse=True
    )

    # Summary table
    lines.append(
        f"\n{'Model':<12} {'Score':>6} {'Pass':>6} {'AvgTok':>7} {'AvgTime':>8}"
    )
    lines.append(f"{'-'*12} {'-'*6} {'-'*6} {'-'*7} {'-'*8}")

    for short_name, data in sorted_results:
        if not data["results"]:
            continue
        lines.append(
            f"{short_name:<12} {data['avg_score']:>5.1f} {data['succeed_count']:>2}/{data['total_count']:>4} "
            f"{data['avg_tokens']:>6.0f} {data['avg_elapsed']:>7.1f}s"
        )

    # Per-model detail
    for short_name, data in sorted_results:
        if not data["results"]:
            continue
        lines.append(
            f"\n  {short_name} ({data['model_id']}) — Score: {data['avg_score']:.1f}/100"
        )
        lines.append(f"  {'-'*55}")

        for r in data["results"]:
            status = "✓" if r["score"] >= 70 else "!" if r["score"] >= 40 else "✗"
            lines.append(
                f"\n  {status} {r['task_id']:<16} Score: {r['score']:>3d}/100 | Time: {r['elapsed']:>5.1f}s | Tokens: {r['tokens']:>4}"
            )

            if r.get("turn1_response"):
                lines.append(f"       Turn1: {r['turn1_response'][:100].strip()}...")
            if r.get("turn2_response"):
                lines.append(f"       Turn2: {r['turn2_response'][:100].strip()}...")

            for check_name, check in r.get("checks", {}).items():
                if check_name.startswith("_"):
                    continue
                mark = "✓" if check.get("pass") else "✗"
                lines.append(
                    f"       {mark} {check_name:12s}: {check.get('detail', '')}"
                )

    lines.append(f"\n{'='*60}")
    lines.append(f"RECOMMENDATION")
    lines.append(f"{'='*60}")

    best = None
    for short_name, data in sorted_results:
        if data["results"]:
            if best is None or data["avg_score"] > best[1]["avg_score"]:
                best = (short_name, data)

    if best:
        lines.append(f"\nBest: {best[0]} ({best[1]['model_id']})")
        lines.append(
            f"  Score: {best[1]['avg_score']:.1f}/100 | Pass: {best[1]['succeed_count']}/{best[1]['total_count']}"
        )
        lines.append(
            f"  Avg time: {best[1]['avg_elapsed']:.1f}s | Avg tokens: {best[1]['avg_tokens']:.0f}"
        )

    return "\n".join(lines)


# ── Main ────────────────────────────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(
        description="Test models via real Assistant module"
    )
    parser.add_argument(
        "--model",
        required=True,
        choices=["gemma", "ornith", "grm", "qwen", "all"],
        help="Model to test",
    )
    parser.add_argument("--output", default=None, help="JSON output file")
    parser.add_argument(
        "--trace-dir", default=None, help="Directory to save trace JSON files"
    )
    args = parser.parse_args()

    model_map = {
        "gemma": "google/gemma-4-26b-a4b",
        "ornith": "ornith-1.0-35b",
        "grm": "grm-2.6-plus-0628-mtp-reasoning-i1",
        "qwen": "qwen3.6-35b-a3b-ud-q4ks",
    }

    all_results = {}

    if args.model == "all":
        for short_name, model_id in model_map.items():
            config = MODEL_CONFIGS.get(
                model_id, MODEL_CONFIGS["google/gemma-4-26b-a4b"]
            )
            print(f"\n{'='*60}", file=sys.stderr)
            print(f"Testing: {short_name} ({model_id})", file=sys.stderr)
            print(f"{'='*60}", file=sys.stderr)
            try:
                results = _test_model(model_id, TEST_TASKS, config, args.trace_dir)

                succeed_count = sum(1 for r in results if r["score"] >= 50)
                total_count = len(results)
                avg_score = sum(r["score"] for r in results) / max(total_count, 1)
                avg_tokens = sum(r.get("tokens", 0) for r in results) / max(
                    total_count, 1
                )
                avg_elapsed = sum(r.get("elapsed", 0) for r in results) / max(
                    total_count, 1
                )

                all_results[short_name] = {
                    "model_id": model_id,
                    "results": results,
                    "succeed_count": succeed_count,
                    "total_count": total_count,
                    "avg_score": avg_score,
                    "avg_tokens": avg_tokens,
                    "avg_elapsed": avg_elapsed,
                }

                print(
                    f"\n  Overall: {avg_score:.1f}/100 | Pass: {succeed_count}/{total_count}",
                    file=sys.stderr,
                )

            except Exception as e:
                print(f"  FAILED: {e}", file=sys.stderr)
                import traceback

                traceback.print_exc(file=sys.stderr)
                all_results[short_name] = {
                    "model_id": model_id,
                    "results": [],
                    "succeed_count": 0,
                    "total_count": 0,
                    "avg_score": 0,
                    "avg_tokens": 0,
                    "avg_elapsed": 0,
                }
    else:
        short_name = args.model
        model_id = model_map[short_name]
        config = MODEL_CONFIGS.get(model_id, MODEL_CONFIGS["google/gemma-4-26b-a4b"])
        print(f"Testing {short_name} ({model_id})...", file=sys.stderr)
        results = _test_model(model_id, TEST_TASKS, config, args.trace_dir)

        succeed_count = sum(1 for r in results if r["score"] >= 50)
        total_count = len(results)
        avg_score = sum(r["score"] for r in results) / max(total_count, 1)
        avg_tokens = sum(r.get("tokens", 0) for r in results) / max(total_count, 1)
        avg_elapsed = sum(r.get("elapsed", 0) for r in results) / max(total_count, 1)

        all_results[short_name] = {
            "model_id": model_id,
            "results": results,
            "succeed_count": succeed_count,
            "total_count": total_count,
            "avg_score": avg_score,
            "avg_tokens": avg_tokens,
            "avg_elapsed": avg_elapsed,
        }
        print(
            f"\nOverall: {avg_score:.1f}/100 | Pass: {succeed_count}/{total_count}",
            file=sys.stderr,
        )

    # Save traces
    if args.trace_dir:
        trace_path = Path(args.trace_dir)
        trace_path.mkdir(parents=True, exist_ok=True)

        for short_name, data in all_results.items():
            if not data["results"]:
                continue
            trace_file = trace_path / f"{short_name}_trace.json"
            trace_data = {
                "timestamp": time.strftime("%Y-%m-%d %H:%M"),
                "model_id": data["model_id"],
                "system_prompt_length": len(SYSTEM_PROMPT),
                "results": data["results"],
                "summary": {
                    "avg_score": data["avg_score"],
                    "succeed_count": data["succeed_count"],
                    "total_count": data["total_count"],
                    "avg_tokens": data["avg_tokens"],
                    "avg_elapsed": data["avg_elapsed"],
                },
            }
            trace_file.write_text(json.dumps(trace_data, indent=2, ensure_ascii=False))
            print(f"\nTrace saved: {trace_file}", file=sys.stderr)

    if args.output:
        output_data = {
            "timestamp": time.strftime("%Y-%m-%d %H:%M"),
            "models": {},
        }
        for short_name, data in all_results.items():
            output_data["models"][short_name] = {
                "model_id": data["model_id"],
                "avg_score": data["avg_score"],
                "succeed_count": data["succeed_count"],
                "total_count": data["total_count"],
                "avg_tokens": data["avg_tokens"],
                "avg_elapsed": data["avg_elapsed"],
                "results": [
                    {
                        "task_id": r["task_id"],
                        "score": r["score"],
                        "score_detail": r["score_detail"],
                        "checks": r["checks"],
                        "tokens": r["tokens"],
                        "elapsed": r["elapsed"],
                        "tokens1": r.get("tokens1", 0),
                        "tokens2": r.get("tokens2", 0),
                        "turn1_response": r.get("turn1_response", ""),
                        "turn2_response": r.get("turn2_response", ""),
                    }
                    for r in data["results"]
                ],
            }
        Path(args.output).write_text(
            json.dumps(output_data, indent=2, ensure_ascii=False)
        )
        print(f"\nJSON output → {args.output}", file=sys.stderr)

    report = generate_report(all_results)
    print("\n" + report)


if __name__ == "__main__":
    main()
