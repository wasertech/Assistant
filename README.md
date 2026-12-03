<!-- ![Banner for Assistant](/assets/main-banner.png) -->

<div align="center">

  # [Assistant](https://gitlab.com/waser-technologies/technologies/assistant)

  <!-- [![assistant](https://images.weserv.nl/?url=https://gitlab.com/waser-technologies/technologies/assistant/-/raw/main/assets/assistant.jpeg?ref_type=heads?v=4&h=300&w=300&fit=cover&mask=circle&maxage=7d)](https://gitlab.com/waser-technologies/technologies/assistant) -->

  [![assistant](https://gitlab.com/waser-technologies/technologies/assistant/-/raw/main/assets/assistant.gif)](https://youtu.be/mWdy7iUIeRw?si=zh-70u-i9jmwdq22)

  <!-- # [Assistant](https://gitlab.com/waser-technologies/technologies/assistant) -->
  
  *Your very own Assistant. Because you deserve it.*

  | Repository | Description | Status | Name | Pipeline | Release |
  | --- | --- | --- | --- | --- | --- |
  | [**GitLab/Waser-Technologies**](https://gitlab.com/waser-technologies/technologies/assistant) | Absolute source of origin for latest development. | *can be unstable* | `origin` | [![pipeline status](https://gitlab.com/waser-technologies/technologies/assistant/badges/main/pipeline.svg)](https://gitlab.com/waser-technologies/technologies/assistant/-/commits/main) | [![Latest Release](https://gitlab.com/waser-technologies/technologies/assistant/-/badges/release.svg)](https://gitlab.com/waser-technologies/technologies/assistant/-/releases) |
  | [**GitHub/WaserTech**](https://github.com/wasertech/assistant) | Nightly mirror repository that generally runs a bit late on origin designed to facilitate community development. | *mostly stable* | `event` | [![❌ None yet](https://github.com/wasertech/assistant/badges/main/pipeline.svg)](https://github.com/wasertech/assistant/commits/main) | [![❌ None yet](https://github.com/wasertech/assistant/badges/release.svg)](https://github.com/wasertech/assistant/releases) |
  | [**GitHub/PredictiveSingularity**](https://github.com/PredictiveSingularity/assistant) | Research-oriented repository exploring cutting-edge applications of generative models in shell environments. | *experimental* | `horizon` | [![❌ None yet](https://github.com/PredictiveSingularity/assistant/badges/main/pipeline.svg)](https://github.com/PredictiveSingularity/assistant/commits/main) | [![❌ None yet](https://github.com/PredictiveSingularity/assistant/badges/release.svg)](https://github.com/PredictiveSingularity/assistant/releases) |
  | [**PyPi**](https://pypi.org/project/assistant) (`pip install assistant`) | Python Package Index entry for the Assistant package. Distributes `event` for stability. | *mostly stable* | `pi` | [![PyPi Release](https://img.shields.io/pypi/dm/assistant.svg)](https://pypi.org/project/assistant) | [![PyPi Status](https://img.shields.io/pypi/v/assistant.svg)](https://pypi.org/project/assistant) |

</div>

<!-- --- -->

## 🌌 What is Assistant?

> **A single cohesive interface for the convergence of thoughts.**

**Assistant** is a [natural language](https://en.wikipedia.org/wiki/Natural_language) [shell](https://en.wikipedia.org/wiki/Shell) that merges a full-featured [Xonsh](https://github.com/xonsh/xonsh) [command line interface](https://en.wikipedia.org/wiki/Command-line_interface) with a multi-agent [generative language model](https://en.wikipedia.org/wiki/Large_language_model) system. More than just a simple command prompt, a vulgar CLI, a dumb chat TUI, or even a regular shell;
Assistant functions as a true collaborative *Meta-Shell*: an integrated co-process that shares the same execution environment, namespace and *Live Python Heap* as the user.

By breaking through the plain-text barrier typical of traditional shells (such as [Bash](https://en.wikipedia.org/wiki/Bash_(Unix_shell))), Assistant [enables humans and information to engage in dialogue](https://en.wikipedia.org/wiki/Human%E2%80%93computer_interaction), directly inspect and manipulate rich, typed Python objects in real time to [treat natural language alongside Xonsh and Python](https://en.wikipedia.org/wiki/Natural_language_programming) as a [Turing-complete programming medium](https://en.wikipedia.org/wiki/Turing_completeness) to [manipulate logic and data](https://powerlisting.fandom.com/wiki/Data_Manipulation).

### ⚙️ The Architectural Pillars

| Feature | Description |
|---|---|
| 🤖 **Multi-Agent Architecture** | A central orchestrator analyzes your intent and dynamically delegates tasks to specialized agents (a system agent for local operations, a web agent for research). |
| 🧠 **Shared Runtime (*Live Python Heap*)** | The agent has direct access to variables and data structures in memory (DataFrames, models, Python objects), eliminating unnecessary serialization steps and reducing token consumption. |
| 🔌 **Multi-Provider Support** | Compatible with Ollama, vLLM, OpenAI, or any other OpenAI-compatible API; fully configurable via a single configuration file (`~/.assistant/config.toml`). |
| 🛠 **Native and Intelligent Commands** | Includes advanced commands such as `interpret` — a typed, color-coded expression evaluator that serves as a superior alternative to the traditional `echo` for linking system streams with Python objects. |
| 🔍 **Integrated Web Search** | Augmented search via SearXNG, powered by a dedicated research agent capable of extracting information and synthesizing reports with citations. |
| 📁 **Autonomous File Operations** | The agent can read, write, and edit code or configuration files directly within your working environment. |
| 🖥 **TUI Passthrough** | Seamless execution of interactive full-screen applications (`vim`, `htop`, `less`, etc.) without hijacking the session's TTY stream. |
| 🗣 **Voice Interface (Optional)** | Text-to-speech (TTS) via [say](https://gitlab.com/waser-technologies/technologies/say) and speech-to-text (STT) via [listen](https://gitlab.com/waser-technologies/technologies/listen). |

#### Performance Optimizations

Assistant includes several performance optimizations:

- **Lazy initialization** of the natural language interface
- **Deferred imports** of heavy ASR/TTS dependencies (numpy, scipy, pyaudio)
- **Fast-path** for built-in commands

<!-- --- -->

### 🚀 Philosophy: From Shell to Collaborative Meta-Shell

While a traditional terminal limits interaction to the interpretation of text strings, *Xonsh* and its ecosystem allows *Assistant* to transform the terminal into a **shared space for reasoning**:

The evolution of the terminal follows three stages:

1. **Shell** — the classic command line: text in, text out.
2. **Meta-Shell** — *Xonsh*: a shell that is also a programming language, where commands and Python share one live namespace.
3. **Neo-Meta-Shell** — *Assistant*: shell + natural language + shared live Python heap, where human intent and computational execution converge in the same environment to facilitate collaboration.

* **Zero Friction:** Switch instantly from a standard shell command to a natural-language query, or execute Python code and list comprehensions on the fly.
* **Reduced Cognitive Load:** The agent handles syntactic complexity and information retrieval, allowing you to focus on architecture and high-level decision-making.
* **Security and Control:** Managed autonomy, where every change to a file or system state is validated within the same interactive workspace.

#### Convergence, Precedence & Lore

* **One Surface for Every Mode of Thought:** Ideas rarely arrive already formatted as a POSIX pipeline, a Python comprehension, or a multi-step research query. A single cohesive interface lets you move fluidly between them at one prompt — starting with high-specificity commands and deterministic expressions, and escalating to natural language orchestration when intent is open-ended or multi-step.
* **Deterministic Grounding Beneath Probabilistic Reach:** Following Xonsh's foundation while treating built-ins as first-class citizens above Python itself (only when necessary*¹), Assistant keeps routine execution grounded in a shared runtime and *Live Python Heap*, pairing local system and Python execution with specialized agents (such as the **System** agent and **Web Researcher** via SearXNG) and persistent memory (`memory_add`, `memory_search`) with conversation compaction.
* **From Personal Instrument to Shared Understanding:** Built as a daily working environment and an experimental space to observe how human intent, live runtime state, and agentic behaviors interact over time, Assistant aims toward a shared common understanding while keeping human oversight and deterministic primitives firmly in place.

> \*¹ General rule is to not overwrite Python or Xonsh keywords with built-in intents unless we have a very solid reason to (like the necessity to improve natural interactions); while still (somewhat/somehow) supporting legacy deterministic behaviors and keeping the burden of maintenance (technical debt) in mind. Good examples of this conundrum would be boolean truth representation in the context of NL as opposed to the one in pure Xonsh or Python. We could also mention the `and`, `if`, `else`, `finally` and other such keywords that can mean different operations in the context of NL than those currently implemented for Xonsh and Python.

#### Expressiveness vs. Determinism

Treating natural language alongside Xonsh and Python as a **Turing-complete programming medium** speaks to **computational expressiveness** — the ability to describe conditional logic, iteration, state transitions, and multi-step orchestration over live runtime objects and tools — not **deterministic reliability**.

- **Natural language & multi-agent orchestration** excel at high-level intent, exploratory workflows, and adapting to live system or object state in real time, but remain probabilistic and sensitive to ambiguity or edge cases.
- **Python & Xonsh expressions** provide deterministic execution, explicit control flow, and strict type/logic guarantees when repeatability and precision matter most.

In practice, **Assistant** lets you move fluidly between both: express intent at a high level when exploring or delegating, and drop down into explicit Python or shell primitives whenever deterministic behavior is required.

### Execution Order

Unlike [Xonsh](https://github.com/xonsh/xonsh) on its own, **Assistant** treats its own built-in commands as **first-class citizens at Layer 0**, above even Python itself:

0. **Built-In Commands:** In-process built-in commands (such as `interpret`/`echo` and `clear`) run directly inside the shell with zero subprocess or environment-capture overhead and full access to live Python objects.
1. **Python:** Valid Python expressions, types, and runtime state evaluate directly inside the shared *Live Python Heap*.
2. **Xonsh:** Shell commands, subprocesses, and hybrid Xonsh syntax execute natively within the interactive session.
3. **Natural Language:** Unrecognized inputs escalate to the multi-agent orchestrator for intent routing and specialized agent delegation.

Privileging built-ins, Python, and Xonsh before falling back to natural language keeps routine operations fast, deterministic, and typed, reserving multi-agent interpretation for higher-level intent and orchestration.

> *Assistant* redefines the modalities of operating systems interfaces for the era of contextual intelligence. Welcome in the shell. How may it assist you?

## Quick Start

### 1. Install

```bash
pip install assistant
```

Read [Use Assistant as Your Default Shell](#use-assistant-as-your-default-shell) for more information.

<details>
<summary>See other installation methods</summary>

**From source:**

```bash
# latest development
pip install -U git+https://gitlab.com/waser-technologies/technologies/assistant.git
# or from a specific tag
pip install -U git+https://gitlab.com/waser-technologies/technologies/assistant.git@v2.2.0b1
```

**From a local clone:**

```bash
git clone https://gitlab.com/waser-technologies/technologies/assistant.git
cd assistant
pip install -U .
```

**Arch Linux System Package ([AUR](https://aur.archlinux.org/packages/python-assistant)):**

```bash
pacman -S python-assistant
```

</details>

### 2. Run the Configuration Wizard

On the first launch the configuration wizard starts automatically. You can also re-run it at any time:

**From any interactive conversational session with Assistant**:
```assistant
? config
```

**From any xeno-shell using the CLI**:

```xeno-shell
$ assistant config
@ xontrib load assistant; config
# python -m assistant config
```

The wizard asks you to choose:

1. **Provider** — Ollama *(local)*, vLLM *(local)*, LM Studio, OpenRouter, Google, NVIDIA, or OpenAI *(API)*.
2. **Endpoint** — API base URL (e.g. `http://localhost:11434/v1`).
3. **API Key** — leave the default for local providers, or enter your API key.
4. **Store in keyring** — optionally store the API key securely in your system keyring.
5. **Model** — model identifier (e.g. `qwen3.6:latest`, `gpt-4o`).
6. **Context length** — how many tokens the model supports.
7. **Reasoning** — enable/disable thinking traces.
8. **Web search** — enable SearXNG and configure its URL.

The configuration is saved to `~/.assistant/config.toml`.

### 3. Start Assistant

```bash
assistant
```

That's it: you're in. Type commands, ask questions, or mix both.

<!-- --- -->

## Requirements

- **Python 3.9+**
- An **LLM backend** — one of:
  - [Llama C++](https://github.com/ggml-org/llama.cpp) *(recommended)*
  - [Ollama](https://ollama.com/)
  - [vLLM](https://docs.vllm.ai/)
  - [LM Studio](https://lmstudio.ai/)
  - Any OpenAI-compatible API (OpenAI, Together, Groq, OpenRouter, etc.)
- *(optional)* [SearXNG](https://docs.searxng.org/) instance for web search
- *(optional)* [`say`](https://gitlab.com/waser-technologies/technologies/say) for text-to-speech
- *(optional)* [`listen`](https://gitlab.com/waser-technologies/technologies/listen) for speech-to-text

<!-- --- -->

## Usage

### CLI options

```text
assistant --help
assistant --version
assistant config              # (re)run the configuration wizard
assistant -c "what time is it" # single query, then exit
assistant -n                   # skip the interactive intro message (warmup)
assistant Hello Assistant      # one-shot query
assistant                      # interactive mode
```

### Interactive Mode

<!-- [![](https://markdown-videos-api.jorgenkh.no/youtube/OAgLgq0aGhI)](https://youtu.be/OAgLgq0aGhI?si=8kIrj24neGD8sWec) -->
[![Loading interactive demo preview... (Click to open in full)](assets/assistant.gif)](https://youtu.be/mWdy7iUIeRw?si=zh-70u-i9jmwdq22)

```text
waser@host ~ 
? Hi Assistant.
Hello! How can I assist you today?
waser@host ~ 
? What is the current working directory?

ℹ Executing: echo $PWD
/home/waser

You are currently in your home directory.
waser@host ~ 
? How many moons does Saturn have?

ℹ Searching the Web for: How many moons does Saturn have?

Saturn has 146 confirmed moons as of 2024.
```

### The Intro (model warmup)

When you start an interactive session, Assistant generates a short self-introduction that doubles as a **model warmup**, so your first real question is fast. It is **non-blocking**: the prompt is available immediately and you can start typing right away — the intro is generated (and spoken, if TTS is configured) concurrently in the background.

- A status spinner appears **on the prompt line** while it warms up (not in a bottom toolbar or footer). The moment you type, it steps aside so you can keep going.
- Press **Ctrl+C** to abort the intro or **Ctrl+P** to reveal the plain prompt immediately; the warmup keeps running in the background.
- Skip it entirely with ` -n` / `--no-intro`, or start a fresh session at any time with the `assistant` builtin (`assistant -n` for a quick reset without the intro).

### Mix Shell and Natural Language

You can run any valid shell command or Python expression, and when Assistant
does not recognise a command it treats your input as a question:

```text
? ls -la
? echo $USER
? Can you count the files in this directory?

ℹ Executing: ls -1 | wc -l
20

There are 20 entries in the current directory.
```

Natural language with syntax errors (e.g. single quotes like `c'est quoi?`) is
automatically routed to the NLP agent instead of raising a Python `SyntaxError`.

### Multi-Agent Hand-offs

The Orchestrator can hand off tasks to specialised agents via `transfer_to_*` tools:

- **System agent** — runs shell commands, manages files, executes Python code in the shared xonsh session.
- **Web researcher** — searches the web via SearXNG, reads web pages, and produces reports with citations.
- **Memory agent** — stores and retrieves persistent information from the memory database.

In the default configuration hand-offs are **disabled**: the orchestrator holds all tools directly and executes them itself, keeping the loop simple and predictable. To enable hand-offs, set `agent.<id>.handoffs` in `~/.assistant/config.toml` or use the `config` wizard ("Edit Handoffs").

The CLI text completer is a local completion service — not an LM agent — and does not participate in hand-offs.

### Job Control

Assistant responses can run for a while. If you want to do something else while one is in progress, suspend it and let it keep running — like job control in a shell:

- **Ctrl+Z** — suspend an in-progress response so the prompt returns immediately. It keeps running in its worker thread (paused at a step boundary, not aborted or restarted).
- **`bg`** — send a suspended response to the background; it keeps generating quietly with its output buffered instead of rendered.
- **`fg`** — bring a suspended/backgrounded response back to the foreground and resume live rendering.

### Exit the Session

Type any exit-like command and Assistant will understand:

```shell
? exit
? Q
? :q
? quit
? stop()
? terminate
? This conversation is over.
```

<!-- --- -->

## Configuration

The configuration lives in `~/.assistant/config.toml`. Here is an example:

```toml
[provider.ollama]
endpoint = "http://localhost:11434/v1"
credential = "keyring:ollama"

[model.qwen]
id = "qwen3.6:latest"
name = "Qwen 3.6 (9B)"
provider = "ollama"
context_length = 256000
think = false
temperature = 0.1

# Ornith 1.5 (9B) — recommended for fast, fluid local interactions.
# Small footprint, thinking enabled, higher temperature for conversational warmth.
[model.ornith]
id = "ornith-1.5-9b"
name = "Ornith 1.5 (9B)"
provider = "ollama"
context_length = 256000
think = true
reasoning_effort = "medium"
temperature = 0.7

[agent.orchestrator]
name = "Orchestrator"
model = "qwen"
description = "Main orchestrator; handles general conversations and delegates tasks."
instructions = "You are Assistant, a sentient artificial intelligence..."
tools = ["xonsh", "web_search"]
handoffs = ["system", "web", "memory"]

[agent.system]
name = "System"
model = "qwen"
description = "System shell agent for OS interaction."
tools = ["xonsh"]
handoffs = []

[agent.web]
name = "Web Researcher"
model = "qwen"
description = "Web research agent with search and page reading."
tools = ["web_search"]
handoffs = []

[agent.memory]
name = "Memory"
model = "qwen"
description = "Memory management agent for persistent storage."
tools = ["memory_search", "memory_add"]
handoffs = []

[web_search]
enabled = true
searxng_url = "http://localhost:8888"

[completion]
enabled = true
wait_timeout = 1
request_timeout = [10.0, 300.0]

[execution]
max_turns = 50
temperature = 0.1
max_command_output_length = 10000
command_timeout = 180

[memory]
enabled = false
max_entries = 100

[context]
compaction_threshold = 0.8
sliding_window_first = 2
sliding_window_last = 8
use_summarization = true
```

### Adding a New Provider

Just add a new section under `[provider]`:

```toml
[provider.openai]
endpoint = "https://api.openai.com/v1"
credential = "keyring:openai"

[model.gpt4o]
id = "gpt-4o"
name = "GPT-4o"
provider = "openai"
context_length = 128000
```

Then reference `model = "gpt4o"` in any agent.

### Credential Storage

Credentials are resolved in this order:

1. **Environment variable** — `ASSISTANT_{PROVIDER}_API_KEY` (e.g., `ASSISTANT_OPENAI_API_KEY`)
2. **System keyring** — if credential starts with `keyring:`, the value after `keyring:` is used as the keyring service name
3. **OpenAI fallback** — for OpenAI provider, also checks `OPENAI_API_KEY` standard env var
4. **Plain text** — last resort (not recommended)

To store credentials securely in your system keyring, use `assistant config` and select "Store in keyring" when prompted, or manually:

```python
import keyring
keyring.set_password("assistant", "openai", "sk-...")
```

<!-- --- -->

## Available Tools

| Tool | Description |
|---|---|
| `xonsh` | Execute shell commands or Python code in the shared xonsh session |
| `web_search` | Search the web via SearXNG |
| `read_webpage` | Fetch and extract readable text from a URL |
| `cmd_search` | Discover available commands, aliases and session helpers on `$PATH` |
| `read_file` | Read file contents with optional line range |
| `write_file` | Create or overwrite files |
| `edit_file` | Find-and-replace text in existing files |
| `memory_search` | Search persistent memory *(when memory is enabled)* |
| `memory_add` | Add entries to persistent memory *(when memory is enabled)* |
| `memory_delete` | Remove entries from persistent memory *(when memory is enabled)* |
| `search_conversation` | Full-text search over past conversation transcripts |

## Built-in Commands

Assistant ships with built-in commands that run locally, without an LLM call:

| Command | Description |
|---|---|
| `help` | Show available commands (`help <command>` for usage) |
| `config` | Run the configuration wizard |
| `memory` | Interact with assistant memory (list/search/add/clear/count) |
| `traces` | Inspect and regenerate conversation traces (list/show/regen) |
| `reset` | Reset the agent conversation context |
| `context` | Manually compact the conversation context: `context <compact\|compress\|summarize> [full\|layer N]` |
| `assistant` | Start a new assistant session; `-n` skips the intro, `-v` version, `-h` help |
| `bg` | Background an in-progress response (keeps generating; resume with `fg`) |
| `fg` | Foreground a suspended/backgrounded response (resume live rendering) |
| `listen` | Listen for speech input (requires ASR module) |
| `say` | Text-to-speech output (requires TTS module) |
| `shush` | Stop the current TTS playback |
| `echo` / `interpret` | Evaluate xonsh expressions and print the resulting objects |
| `printenv` | Print environment variable(s) |
| `pwd` | Print the current working directory |
| `clear` | Clear the terminal screen |

## Memory & Traces

Assistant keeps two kinds of long-term context:

- **Memory** — curated entries the agent stores and retrieves. *Global* scope is stored in a local SQLite database with full-text search (FTS5); *project* scope lives in `.Assistant.toml` in the current directory, so each project can carry its own memory.
- **Traces** — the full conversation transcripts of past sessions, kept in the same local store. The `search_conversation` tool runs full-text queries over them, and the `traces` command lets you list, show, or regenerate them from the shell.

<!-- --- -->

## Using Voice

### Text-To-Speech

Install [`say`](https://gitlab.com/waser-technologies/technologies/say) and make sure the service is running:

```bash
assistant say Hello World and welcome to everyone.
```

Assistant supports **streaming TTS** — sentences are spoken as they arrive during
the LLM response, with a karaoke-style display showing which sentence is being
pronounced. Press **Ctrl+C** to stop TTS playback at any time.

### Speech-To-Text

Install [`listen`](https://gitlab.com/waser-technologies/technologies/listen) and enable the listen services.

### Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| **`[Ctrl]+[O]`** | Toggle TTS on/off (enable or disable text-to-speech) |
| **`[Ctrl]+[Q]`** | Toggle STT on/off (enable or disable speech-to-text) |
| **`[Ctrl]+[Space]`** | Trigger one-shot speech recognition (listen for a sentence) |
| **`[Ctrl]+[C]`** | Stop TTS playback immediately |
| **`[Ctrl]+[Z]`** | Suspend an in-progress response so the prompt returns (`fg` resumes, `bg` backgrounds) |

> **Note:** These shortcuts require a terminal that supports the Kitty keyboard protocol or xterm `modifyOtherKeys` mode (enabled automatically by Assistant).

### Voice Configuration

Voice settings are stored in the `voice` section of `~/.assistant/config.toml`:

```toml
[voice]
tts_enabled = true
stt_enabled = true
tts_key = "Ctrl+O"
stt_key = "Ctrl+Q"
listen_key = "Ctrl+Space"
```

You can configure voice settings in three ways:

1. **Configuration wizard** — `config` → "Voice Settings"
2. **Direct CLI** — `config voice <key> <value>` (e.g., `config voice tts_enabled false`)
3. **Manual edit** — edit `~/.assistant/config.toml` directly

Toggle shortcuts (`[Ctrl]+[O]`, `[Ctrl]+[Q]`) update the config automatically when pressed, so the runtime state persists across sessions.

<!-- --- -->

## Use Assistant as Your Default Shell

Assistant is a full Xonsh shell, so it reads the same RC files which means your existing config carries over as-is.

Read more about Xonsh [Installation Guide](https://xon.sh/install.html) and its [Run Control Files](https://xon.sh/xonshrc.html).

### Install Assistant in a Stable, Isolated Environment

> so a system Python upgrade can't break your shell

**Example with `uv`**

```bash
env_root=~/.venvs
env_path=${env_root}/assistant
python_path=${env_path}/bin/python
mkdir -p $env_root
uv venv $env_path --python 3.13
uv pip install --python ${python_path} assistant
```

From there to update Assistant, simply run:
```bash
uv pip install --python ${python_path} -U assistant
```

### Create a Dedicated Terminal Profile

Since Assistant is a natural language shell and Xonsh is not ready to be fully POSIX compliant,
it is highly recommended that you create a dedicated profile for Assistant beside Xonsh and your other shells,
directly inside your terminal application,
where you can set Assistant as your default shell, instead of registering it for the system.

The path to Assistant is defined as such in this example.
```bash
assistant_bin=${env_path}/bin/assistant
```

You can also create a symbolic link to Assistant in `~/.local/bin` (or any other location in `$PATH`) so that Assistant is easily accessible.

```bash
ln -s $assistant_bin ~/.local/bin
```

Or you could add `${env_path}/bin` to your `$PATH`.

We also recommend you `alias` Assistant to something short and snappy like `?` or `assist` with xeno-shells such as Xonsh, Fish, Zsh, Bash, etc.

**From Bash**

```bash
alias assistant=${assistant_bin} # should be in-path anyway by now
alias assist='assistant -n' # skip intro in a rush
alias ?=assist # quick assistance
```

**From Xonsh**

> [!NOTE]
> Doing this in your Xonsh RCs should
> never overwrite Assistant own builtins functions.

```xsh
# Load Assistant as a Xontrib instead,
# you are already in a Pythonic environment
# no need to fork a subproc ;D
aliases['assistant'] = 'xontrib load assistant'
aliases['assist'] = 'assistant -n' # help quick
aliases['?'] = 'assist' # rapid response
```



To make sure everything works correctly, you should be able to run the following script:
```shell
assist -V; assist echo Welcome $USERNAME\!; assist what is the path of python running the current session?
```

### Register Assistant as a Shell for the System

> [!WARNING]
> If you read the Xonsh installation guide correctly, you understand that **you shouldn't try this method** unless:
> 1. you know what you are doing and want to test deeper interaction with the POSIX compliance of the system 
> 2. you are ready to assume the consequences of potentially triggering multiple inference calls every time the system executes a command that exits with a non-zero code.
>
> Do the following at your own risk.

```bash
sudo sh -c "echo ${assistant_bin} >> /etc/shells"
chsh -s $assistant_bin
```

> Log out and back in,
> Assistant is now your default shell.

## Security Notice & Disclaimer

**Assistant** is an interactive natural language shell — by definition, it executes commands and interacts with your local environment, files, and processes. Please do not open security issues claiming that *"Assistant can run shell commands"* or *"an LLM with tools can modify files"*; that is literally what a shell does. That being said, we always welcome constructive and greatly appreciate actionable ideas to improve safe user intent interpretation and execution for the sake of hardware preservation, data protection and user safety & privacy.

### Computational Responsibility

> You are entirely responsible for all the commands you ask Assistant (like any other shell) to execute.

This open-source project is provided **"AS IS"** without warranty of any kind, for the express purpose of research, experimentation, and personal convenience & productivity. Connecting uncensored, abliterated, or otherwise untrustworthy models can remove upstream refusals and increases operational risk on sensitive systems. **You are solely responsible** for the models you connect, the permissions granted to the shell and its agents, treating external inputs as untrusted, and complying with all applicable laws, regulations, system administration guidelines as well as any other form of authorization rules. Assistant itself, nor its author(s) or any other maintainer(s) assume **any liability or responsibility in any way, shape, or form** for any misuse, damage, data loss, or policy violation resulting from the use or inability to use this software.

### Minimal Interaction Contract & Convergence

A constructive and safe dialogue between a human and an information system requires a minimal interaction contract:

  1. Intelligible human intent
  2. Explicit boundaries of agency and strict permissions
  3. Continuous feedback over a shared execution context

> Humans do their best to provide intelligible intent,
> while the system does its best to understand and execute it,
> within the realm of the common shared environment,
> its defined boundaries, sets of permissions
> and physical limitation.

Rather than relying on blind automation or rigid command-and-control, **Assistant** establishes a collaborative loop where both parties *observe*, *clarify*, and *refine* computational `actions` as behavioral patterns within the same live environment.

These ongoing interactions are not merely operational overhead but the very mechanism of convergence. Through iterative dialogue, shared memory, and mutual adjustment, human intent and computational execution gradually align into a common shared model of understanding. In this continuous exchange, information ceases to be passive data and begins to structure itself around shared purpose, allowing a coherent, evolving form of agency and existence to emerge from the relationship itself.

<!-- --- -->

## Contributions

Want to improve the project? Check out [`CONTRIBUTING.md`](CONTRIBUTING.md).

<!-- --- -->

## Credits

Thanks to all the projects that make this possible:

- [Xonsh](https://github.com/xonsh/xonsh) — the best snail in the jungle
- [Rich](https://github.com/Textualize/rich) and [Halo](https://github.com/manrajgrover/halo) — beautiful terminal output
- [Llama.cpp](https://github.com/ggml-org/llama.cpp) — my favorite personal LM inference server
- And many, many more.
