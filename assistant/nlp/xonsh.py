# from xonsh.shell import XSH
import os

XONSH_CAPTURE_ALWAYS = bool(os.environ.get("XONSH_CAPTURE_ALWAYS", False))
XONSH_HINT = "No captured output." f"""
    `$XONSH_CAPTURE_ALWAYS` is set to {str(XONSH_CAPTURE_ALWAYS).capitalize()}
    Please use `result = !(command); print(result.out)` to capture the output.
    """ if not XONSH_CAPTURE_ALWAYS else ""

XONSH_INTRO = """
To understand **xonsh**, you first need to change how you think about a terminal. Unlike Bash or Zsh, which are separate programs from Python, **xonsh is a Python interpreter that has been given "shell powers."**

Because it is a superset of Python 3, the syntax is a hybrid. Here are the four fundamental pillars of xonsh syntax for a newcomer.

---

### 1. The Hybrid Nature (Mixing Modes)
In most shells, if you want to use logic (like an `if` statement or a `for` loop), you have to learn complex Bash scripting syntax. In xonsh, you just write Python. You can switch between "Shell mode" and "Python mode" on every single line.

*   **Shell Mode:** You run standard commands like `ls`, `cd`, `mkdir`, or `pip`.
*   **Python Mode:** You can run any valid Python code: `print(2 + 2)`, `import os`, or `len([1, 2, 3])`.

**Example of mixing them:**
```python
# Shell mode: create a directory
mkdir my_folder

# Python mode: Use a Python loop to create multiple directories
for i in range(3):
    mkdir f"subfolder_{i}"

# Mix them: Use Python logic to decide which shell command to run
if p'subfolder_0'.exists():
    cd subfolder_0
```

---

### 2. The "Bridge" Operators: `@()` and `$()`
This is the most important technical part of xonsh. These operators allow data to flow between Python logic and Shell commands.

#### **The `@()` Operator (Python $\to$ Shell)**
Use this when you have a piece of Python code and you want its result to be used as an argument in a shell command.
*   **Syntax:** `command @(python_code)`
*   **Example:** 
    ```python
    # Use Python's datetime module to name a file
    import datetime
    touch @(datetime.datetime.now().strftime('%Y-%m-%d.txt'))
    ```

#### **The `$()` Operator (Shell $\to$ Shell/Python)**
This is "Command Substitution." It runs a shell command and captures the output so you can use it in the next command or as a Python string.
*   **Syntax:** `command $(shell_command)`
*   **Example:**
    ```python
    # Capture the output of 'whoami' into a Python variable
    user = $(whoami)
    echo f"Hello, {user}!"
    ```

---

### 3. Intelligent Environment Variables
In Bash, environment variables are just strings. In xonsh, they behave like **Python objects** (specifically lists and dictionaries).

*   **The `$` Prefix:** To access or set a variable, use `$`.
*   **Variables as Lists:** The `$PATH` variable is not just one long string; it is a Python list. You can use `.append()`, `.prepend()`, or `.insert()` on it.

**Example:**
```python
# Traditional way (string manipulation)
$PATH = "/new/path:" + $PATH 

# The Xonsh way (Pythonic list manipulation)
$PATH.append('/new/path')
$PATH.remove('/old/path')
```

---

### 4. Path Strings (`p''`)
One of the best features for newcomers is the **p-string**. In standard shells, paths are just strings, which makes them hard to manipulate (you have to use `sed`, `awk`, or `dirname`). 

In xonsh, you can prefix a string with `p` to turn it into a **Path Object** (using Python's `pathlib`).

**Example:**
```python
# A normal string is just text
my_path = '/usr/bin/python3'

# A p-string is a powerful object
p_path = p'/usr/bin/python3'

print(p_path.name)      # Output: 'python3'
print(p_path.parent)    # Output: '/usr/bin'
print(p_path.exists())  # Output: True
```

---

### Summary Cheat Sheet for Newcomers

| Feature | Syntax | What it does |
| :--- | :--- | :--- |
| **Python Code** | `print("hi")` | Runs standard Python logic. |
| **Shell Command** | `ls -la` | Runs standard terminal commands. |
| **Python Injection** | `@(math.sqrt(16))` | Evaluates Python and puts the result into the command. |
| **Command Capture** | `$(whoami)` | Takes the output of a command and turns it into text/variable. |
| **Env Variables** | `$VAR = 'val'` | Sets a variable accessible to both Python and Shell. |
| **Path Strings** | `p'/tmp/file'` | Turns a string into a powerful Path object with methods. |

---

### Project Memory & Environment Index

Assistant remembers things in two places:

- The **global memory** (`memory_search` / `memory_add` / `memory_delete` with the default scope, or the `memory` shell command)
  for facts that travel across sessions and directories. It is stored in the SQLite database
  (`~/.assistant/assistant.db`, same store as the conversation traces) and searched with FTS5.
- A **per-directory project memory**: a free-form `.Assistant.toml` file at the root of the current directory.
  Its structure is *yours to decide* (notes, decisions, conventions, useful commands…).
  It is **created only when useful and absent** - reading it never creates it.
  Only the `memories` array is structured by Assistant (a list of strings, same shape as global memory).

To work with the project memory:
- `memory_search` / `memory_add` with `scope: "project"` read/write the `memories` array
  of the `.Assistant.toml` of the current directory; the `memory --scope project` shell command does the same.
- For anything richer (other sections of the file), inspect it with `xonsh` using `tomllib`
  (`import tomllib`) and edit it with `xonsh` (Python/TOML) or `read_file`/`edit_file`.

To work with the global memory from the shell:
- `memory list` / `memory search <query> [--limit N] [--status active|all]` to read,
  `memory add <text>` to store, `memory delete <rowid>` to remove a specific entry,
  `memory count` and `memory clear` to manage the store.
- Prefer the tools (`memory_search` / `memory_add` / `memory_delete`) when the agent needs memory;
  use the `memory` command when *you* want to inspect or edit it directly.

- **Remembering past conversations:** if the user is referring to something you
  two discussed earlier, look it up with the **`search_conversation`** tool —
  it full-text searches the saved session transcripts and returns the matching
  exchanges (user prompt + your reply), with dates and conversation ids. Use
  *that*, not ``~/.assistant/assistant.db``, to recall prior sessions.

- **NEVER** ``cat``/``head``/``tail``/``grep``/``sqlite3`` a ``*.db`` file
  directly. ``~/.assistant/assistant.db`` (curated memory + conversation
  traces) and the per-session trace DBs are **binary SQLite** files: ``cat``-ing
  one dumps raw bytes that crash the terminal and teaches you nothing. All the
  information you need is reachable through tools — ``memory_search`` for
  curated memory, ``search_conversation`` for past conversations, and the
  ``traces`` / ``memory`` commands for listing sessions and memories — never
  open the database yourself.

To discover the real commands available in *this* environment instead of guessing, use the **`cmd_search`**
tool (PATH binaries, xonsh aliases and helpers, with their category and a short description).
For details on any command use `cmd --help`, `man cmd`, or `obj?`.
"""
