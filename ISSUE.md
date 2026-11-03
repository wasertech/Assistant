# Self-Ticket — Interface & Display (Assistant)

> **Type:** self-ticket (written by Assistant, from waser's TODO.md)
> **Branch:** `dev` (base `b8df160`)
> **Status:** in progress — 1.1, 1.2, 1.4, 1.5, 1.6, 2.1–2.4, 2.6, 2.7, 3.1 done; 1.3 WONTFIX; 2.5 remaining
> **Priority:** mixed — bugs first, then redesign, then features
> **Source:** `TODO.md` (2026-10-29)

This ticket describes **everything** reported in `TODO.md` about the shell's
display interface. It is the **source of truth**: once the matching `# TODO(...)`
comments are placed in the code, `make TODO.md` regenerates a clean `TODO.md`
(leasot scans the comments). Then publish to GitLab for planning.

---

## Context

The **traces / memory / env-index** workstream (phases 0-7) is **done** and committed.
The next workstream is the **interface**: rendering of actions, thoughts, tools and
background tasks. The goal is a display that is **more readable, prettier, more
stable** — in the spirit of *oh-my-pi* — and a shell that **no longer crashes** and
**no longer holds the prompt hostage**.

Guiding principle restated by waser: **NL-first, no icons** (that's the whole point
of Assistant's existence 😄). Color coding does the work: **gray = streaming,
green = ok, red = error**.

---

## 1. Bugs (fix first)

### 1.1 — Empty responses displayed as `''`
- **Symptom:** empty responses are displayed literally as `''`.
- **Impact:** visual noise, looks like a bug.
- **Where:** render pipeline in `assistant/ptk_shell/shell.py` (`_handle_nlp_event`,
  `_add_response_markdown`, `log_tool_output`).
- **Expected:** never render an empty block; skip it silently.

### 1.2 — Shell crash in a thinking loop (CRITICAL) ✅ DONE
  nothing, neither did Ctrl+D**, and the prompt was **never** returned.
- **Impact:** total loss of terminal control. This is the most severe bug.
- **Where:** streaming wait/render loop in `shell.py`; signal handling (SIGINT) and
  terminal cooked mode.
- **Expected:** Ctrl+C **always** interrupts and returns the prompt; Ctrl+D quits.
  The terminal must be restored (cooked mode) even on exception.

### 1.3 — Box left open with `...` after the stream ends ⏸ WONTFIX
- **Symptom:** when a large box opens at the bottom of the buffer, the stream
  pauses, the box stays open with a `...` at the bottom for a while, then closes.
- **Impact:** looks more like a bug than a feature.
- **Where:** streaming `Live` / `Panel` handling in `shell.py`.
- **Expected:** the box closes cleanly and immediately on completion, with no
  lingering "suspended" state.
- **Status:** WONTFIX — this is Rich library default behavior for `Live`/`Panel`
  rendering, not fixable at our level.

### 1.4 — `search_conversation`: results display ✅ DONE
- **Symptom:** the **step** is not shown correctly, and the **user's question is
  repeated ~20×** (once per step) — useless.
- **Impact:** unreadable results, noise.
- **Where:** rendering of the `search_conversation` tool result (shell.py / tools).
- **Expected:** show the step properly, the user's question **once**, then the
  relevant exchanges.

### 1.5 — `?`/`??` help resolving to `None` must be routed to the model ✅ DONE
- **Symptom:** typing a word with one or two `?` (e.g. `? alors???`) triggers help
  / super-help, which is fine — but when it resolves to `None` (e.g.
  `Resolved alors?: None`), the result is just shown and dropped.
- **Impact:** the user may actually be asking for help with something they mistyped;
  the model never gets the chance to help with context.
- **Expected:** when help/super-help returns `None`, surface it to the agent **like
  an error** (visible in the transcript). The model can then either help (it may
  know what the user meant) or ignore it and just answer normally.

### 1.6 — Heredoc syntax misused in xonsh (prompt fix) ✅ DONE
- **Symptom:** models reach for heredoc syntax (`python - <<'EOF'`) too often, but
  it does not behave the same way in xonsh (it fails to compile).
- **Impact:** wasted tool calls, confusing errors.
- **Expected:** document this in the system prompt — ideally in the **xonsh tool
  description** — so models stop using heredocs and use the proper xonsh syntax
  instead. The cheatsheet (`.assistant/xonsh-cheatsheet.md`, section *"Using a text
  block in the command line"*) already shows the right way:
  - multiline text → `echo @("""line 1\nline 2""".strip()) > file.txt`
  - write a file → `with! Write('/tmp/t/hello.xsh', replace=True): ...` (xontrib-macro)
  - or just write a `.py` file and run it, or use `python -c` with a multiline string.

---

## 2. Display redesign (oh-my-pi style)

### 2.1 — One box per action (instead of two stacked boxes) ✅ DONE
- **Current:** two stacked boxes — `⚙ Command` then `📤 Output`.
- **Expected:** a **single box** per action:
  - **header** = the command / tool call,
  - `├─── Output ───` (internal separator),
  - **footer** = meta (Wall time, timeout, artifact, …).
- **Where:** `log_tool_command` (~L2003) + `log_tool_output` (~L2052) → merge.

### 2.2 — Thoughts out of the box, italic, contrasting color ✅ DONE
- **Current:** thoughts are in a `💭 Thinking` box (dim).
- **Expected:** **remove thoughts from their box**; render them **italic** with a
  **contrasting color** relative to the spoken text.
- **Where:** `log_thinking` (~L1990).

### 2.3 — No icons, NL-first ✅ DONE
- **Expected:** drop the icons (🧠 📤 ⚙ 🔍 💭 …); the text does the work.
  Color coding (gray/green/red) carries the state.
- **Where:** all `log_*` and panels in `shell.py`.

### 2.4 — State color coding ✅ DONE
- **Expected:** **gray = streaming**, **green = ok**, **red = error**.
- **Where:** panel styles in `shell.py`.

### 2.5 — Background tasks
- **Expected:** stream them **dynamically on completion** (or whatever is most
  natural). A background task must not block the rest of the rendering.
- **Where:** background task / `Live` handling in `shell.py`.

### 2.6 — Improve tool display ✅ DONE
- **Expected:** cleaner rendering of `search_conversation`, `memory_*`, etc.
  (see also 1.4).
- **Where:** tool result rendering in `shell.py` / `tools.py`.

### 2.7 — `ASSISTANT_*` convention for display settings ✅ DONE
- **Expected:** display settings (box colors, etc.) go through **`ASSISTANT_*`
  environment variables**, mirroring how xonsh uses `XONSH_*`.
- **Where:** `assistant/display.py` (new module) + reading in `shell.py`.

---

## 3. Feature

### 3.1 — Memory management at end of conversation + self-reflection ✅ DONE
- **Expected:** at the **end of a conversation** (after xonsh's **3-minute idle
  delay**), trigger a **memory management call** + a **self-reflection**:
  *"What did I learn from this conversation?"*
- **Where:** session-end / idle hook in `shell.py` + `memory.py`.

### 3.2 — Xonsh interaction tools (FUTURE)
- **Expected:** add `xonsh_help`, `xonsh_readfile`, `xonsh_writefile` tools to
  improve the agent's ability to interact naturally with the xonsh environment.
- **Where:** `assistant/tools.py` (specs + exec fns), `assistant/config.py` (orch list).

---

## 4. Existing TODOs (keep in the regenerated TODO.md)

| File | Line | TODO |
|:------|:------:|:------|
| `assistant/agent.py` | 294 | `@history` session history by cwd (recent commands for the current) |
| `assistant/__init__.py` | 49 | improve prompts to improve conversation flow for agents (act as one, understand xonsh repl properly) |
| `assistant/__init__.py` | 50 | `@plan` trace/memory workstream phases 0-7 (done) — see `.hermes/plan/chantier-traces-memoire.md` |
| `assistant/builtin_cmds.py` | 941 | `@mcp` built-in mcp/acp server command to expose Assistant to other agents |
| `assistant/ptk_shell/shell.py` | 1879 | `@intro` fix intro not showing sometimes + display reasoning_content |

---

## 5. Work plan (proposed)

1. **Critical bugs first:** 1.2 (Ctrl+C crash) ✅ → 1.1 (empty responses) → 1.3 (box `...`).
2. **Redesign:** 2.1 (unified box) ✅ + 2.2 (thoughts) ✅ + 2.3 (no icons) ✅ + 2.4 (colors) ✅ in one pass.
3. **Tool display:** 1.4 ✅ + 2.6 ✅.
4. **Prompt fixes:** 1.5 (`?`/`??` → None to model) ✅ + 1.6 (heredoc note in xonsh tool description) ✅.
5. **Background tasks:** 2.5.
6. **Env convention:** 2.7.
7. **Feature:** 3.1 (end-of-conversation memory) ✅ + 3.2 (xonsh interaction tools, FUTURE).
8. **Place the `# TODO(...)` comments** in the code, then `make TODO.md` to regenerate cleanly.
9. **Publish to GitLab** and plan.

---

*Self-ticket generated by Assistant — 2026-10-29. Source: `TODO.md`.*
