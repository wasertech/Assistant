---
name: tmux-assistant-test
description: Automated testing of the Assistant interactive shell via tmux sessions. Use this skill to launch, test, and verify interactive behavior like Rich Live rendering, prompt_toolkit cycles, NLP routing, and TTS.
---

# Tmux Assistant Interactive Test Skill

Automated testing of the Assistant interactive shell via tmux sessions.
This skill provides commands for launching, testing, and verifying the
Assistant xontrib in a real terminal environment — the only way to truly
validate interactive behavior (Rich Live rendering, prompt_toolkit cycles,
NLP routing, TTS, etc.).

## Why tmux testing?

The `script -q -c` approach captures pseudo-terminal output but cannot
interact with the prompt (no Enter key simulation, no multi-turn dialogue).
tmux provides a real terminal session where we can send keys, capture
pane output, and verify the prompt cycle completes correctly.

## Prerequisites

- `tmux` must be installed (`tmux -V` to check)
- The assistant project must be in `.venv` (activated)
- The xonsh shell must be available

## Session Naming Convention

All tmux sessions use the prefix `assistant_test_` followed by a short
descriptor. Example: `assistant_test_syntax_error`, `assistant_test_nlp_route`.

Always kill any existing session before creating a new one:
```bash
tmux kill-session -t assistant_test_<name> 2>/dev/null
```

## Workflow

### 1. Launch Session

```bash
tmux kill-session -t assistant_test_<name> 2>/dev/null
tmux new-session -d -s assistant_test_<name> -x 200 -y 50
tmux send-keys -t assistant_test_<name> "export PYTHONPATH=/home/waser/Workspace/assistant; source /home/waser/Workspace/assistant/.venv/bin/activate" Enter
tmux send-keys -t assistant_test_<name> "xonsh" Enter
sleep 5
```

### 2. Load Assistant Xontrib

```bash
tmux send-keys -t assistant_test_<name> "xontrib load assistant" Enter
sleep 8
```

### 3. Send Test Input

```bash
tmux send-keys -t assistant_test_<name> "<test input>" Enter
sleep 10
```

Adjust sleep time based on expected response latency (NLP calls take ~3-8s).

### 4. Capture Output

```bash
tmux capture-pane -t assistant_test_<name> -p -S -100
```

The `-S -100` flag captures the last 100 lines. Use `-S -` for all lines.

### 5. Verify Prompt Cycle

The test passes if:
- The prompt `?` appears AFTER the test input (not stuck on the input line)
- The assistant response contains meaningful text (not blank/garbage)
- No SyntaxError message is displayed

The test fails if:
- The prompt `?` does NOT reappear after the input (session is stuck)
- The response is blank or contains only terminal control codes
- A SyntaxError is displayed

### 6. Clean Up

```bash
tmux kill-session -t assistant_test_<name>
```

## Test Patterns

### Syntax Error Routing (single quotes)

Test that natural language with single quotes is routed to NLP:
```bash
tmux send-keys -t assistant_test_syntax "T'es la?" Enter
sleep 10
output=$(tmux capture-pane -t assistant_test_syntax -p -S -100)
# Verify: prompt reappears, no SyntaxError, assistant responds
```

### Command Execution

Test that valid commands still execute:
```bash
tmux send-keys -t assistant_test_cmd "echo hello" Enter
sleep 5
output=$(tmux capture-pane -t assistant_test_cmd -p -S -100)
# Verify: "hello" appears in output
```

### Multi-turn Dialogue

Test conversation flow:
```bash
tmux send-keys -t assistant_test_multi "Bonjour" Enter
sleep 10
tmux send-keys -t assistant_test_multi "Comment ça va?" Enter
sleep 10
output=$(tmux capture-pane -t assistant_test_multi -p -S -200)
# Verify: two assistant responses, prompt reappears after each
```

### DEBUG Mode

For debugging, set `DEBUG=true` before launching:
```bash
tmux send-keys -t assistant_test_debug "export DEBUG=true" Enter
tmux send-keys -t assistant_test_debug "xonsh" Enter
```

Debug output appears in stderr and is captured in the tmux pane.

## Helper Functions

Add these to your shell profile or use inline:

```bash
# Launch a test session
tmux_test_launch() {
    local name="${1:-default}"
    tmux kill-session -t assistant_test_$name 2>/dev/null
    tmux new-session -d -s assistant_test_$name -x 200 -y 50
    tmux send-keys -t assistant_test_$name "export PYTHONPATH=/home/waser/Workspace/assistant; source /home/waser/Workspace/assistant/.venv/bin/activate" Enter
    tmux send-keys -t assistant_test_$name "xonsh" Enter
    sleep 5
}

# Load assistant xontrib
tmux_test_load() {
    local name="${1:-default}"
    tmux send-keys -t assistant_test_$name "xontrib load assistant" Enter
    sleep 8
}

# Send input and wait
tmux_test_input() {
    local name="${1:-default}"
    local input="$2"
    local wait="${3:-10}"
    tmux send-keys -t assistant_test_$name "$input" Enter
    sleep $wait
}

# Capture output
tmux_test_capture() {
    local name="${1:-default}"
    tmux capture-pane -t assistant_test_$name -p -S -100
}

# Kill test session
tmux_test_kill() {
    local name="${1:-default}"
    tmux kill-session -t assistant_test_$name
}

# Full test: launch → load → input → capture → kill
tmux_test_run() {
    local name="${1:-default}"
    local input="$2"
    tmux_test_launch $name
    tmux_test_load $name
    tmux_test_input $name "$input"
    tmux_test_capture $name
    tmux_test_kill $name
}
```

## Example: Full Test Run

```bash
tmux_test_run syntax "T'es la?"
```

This launches a session, loads the xontrib, sends `T'es la?`, captures
the output, and kills the session — all in one command.

## Troubleshooting

### Session stuck (prompt doesn't reappear)

The assistant is hanging after processing input. Check:
1. Is the NLP API responding? (check network, model availability)
2. Is the Rich `Live` context interfering with prompt_toolkit?
3. Check DEBUG output for stack traces

### No response from assistant

The xontrib may not have loaded correctly. Verify:
1. `xontrib load assistant` completed without errors
2. The intro message was displayed
3. Check for ImportError messages in the pane

### Garbage response

The wrong text is being sent to `_route_to_nlp`. Check:
1. `can_compile()` returns correct tuple for the input
2. `carriage_return()` calls `validate_and_handle` (not `newline`)
3. `_push()` receives the correct `line` parameter
4. The xonsh `multiline_carriage_return` handler is NOT present in
   assistant bindings (it should be replaced, not copied)
