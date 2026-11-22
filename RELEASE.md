# Release Notes — v2.2.3b1

Changes since **v2.2.2b1** (commit `4adb208d`) up to **v2.2.3b1** (commit `ab1baa89`).

## Bug fixes

### Provider errors now show the actual reason (#22)
- `assistant/nlp/http_client.py`: HTTP error responses now carry the provider's response body. Previously a failed request only reported the status line (`400 Client Error: Bad Request for url: ...`); the real cause lives in the body, which is now appended to the raised `HTTPError` (truncated to 500 chars).
- `assistant/nlp/interface.py`: `get_random_sorry_sentence(error=None)` accepts an error message and appends it as `Reason: <error>`.
- `assistant/ptk_shell/shell.py`: both "sorry" paths now pass the exception text (`str(e)`) so the user sees *why* the model could not be reached.

### Compaction: per-request timeout + animated wait
- `assistant/nlp/http_client.py`: `ChatCompletions.create()` accepts a transport-level `timeout` kwarg (like the OpenAI SDK). It is popped before the JSON payload is built so it never leaks into the request body, and applied to the underlying HTTP request for both streaming and non-streaming calls.
- `assistant/compress.py`: `_llm_summarize()` passes its 30 s timeout explicitly per request — a slow/unresponsive summarization endpoint can no longer block compaction for minutes (the session default is a 300 s read timeout).
- `assistant/ptk_shell/shell.py`: new `_StatusTicker` renderable replaces the static Rich `Spinner` in all three status panels. It recomputes its label every Live refresh and counts up elapsed seconds, so a long compaction call visibly "lives" instead of looking frozen.
- `assistant/agent.py`: compaction status messages rewritten to be user-facing (e.g. "Context is nearly full — compacting older messages…", "Compaction LLM unreachable — using a fast built-in heuristic instead").

### `assistant` builtin aligned with the CLI
- `-n` / `--no-intro`: start a new session **without** the self-intro (quick reset, like the CLI's `assistant -n`).
- `-v` / `-V` / `--version`: version flag now matches the CLI (previously only `version` worked).
- Queries typed as `assistant <text>` are routed through `_route_to_nlp()` — the same path as typing the query directly — so the user gets the spinner + streamed panel instead of a raw response dump.
- **Agent tool-call context**: when the agent invokes `assistant` via the xonsh tool, `execute_xonsh` sets an `ASSISTANT_TOOL_CALL` env marker (restored in `finally`). The builtin then starts a proper new session — clears the conversation context — *without* the self-intro, and prints a one-line confirmation that becomes the clean tool result.
- `pwd`: added `-h` alias for `--help` and fixed the help text to list it.

### xonsh 0.25 stdout-dispatcher race guard
- `assistant/tools.py`: `execute_xonsh` now registers its capture buffer with xonsh's `STDOUT_DISPATCHER` (`with ..., STDOUT_DISPATCHER.register(stdout_capture):`) at all exec sites. This fixes a race where alias worker threads globally swap `sys.stdout` to the dispatcher; writes resolving their target inside that window fell back to the import-time-pinned default (the real terminal) and captured output was silently lost.
- `tests/test_tools.py`: deterministic regression test (`test_execute_xonsh_pipe_capture_under_dispatcher_swap`) reproduces the race via a holder thread forcing the swap window open.

## Documentation & assets
- **README**: added a security notice and disclaimer; clarified the risks section for unreliable models; fixed links to external modules; updated built-ins documentation.
- **TODO.md**: refreshed with new entries, including the "neo-meta-shell" vision roadmap (native LM on session traces, online intent adaptation, per-project LoRA adapters, native guardrails).
- **Assets**: new self-presentation GIF (`assets/assistant.gif`) from an interactive v2.2.2 session replaces the old `assistant.jpeg` and `assistant_v2_flashdemo.gif`.

## Tests
New/updated coverage for every fix above: `tests/test_http_client.py`, `tests/test_sorry_sentence.py`, `tests/test_compress.py`, `tests/test_builtin_cmds.py`, `tests/test_tools.py`, `tests/test_join_live.py`, `tests/test_builtin_echo.py`.
