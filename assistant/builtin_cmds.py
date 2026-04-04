"""Implements a simple echo command for xonsh."""

from rich.markdown import Markdown
from xonsh.built_ins import XSH
from xonsh.tools import unthreadable

# TODO: fix built in not loaded in assistant shell or command mode


def echo(args, stdin, stdout, stderr, env):
    """A simple echo command."""
    opts = _echo_parse_args(args)
    if opts is None:
        return
    if opts["help"]:
        print(ECHO_HELP, file=stdout)
        return 0
    ender = opts["end"]
    args = map(str, args)
    if opts["escapes"]:
        args = map(lambda x: x.encode().decode("unicode_escape"), args)
    print(*args, end=ender, file=stdout)
    return 0, None


def _echo_parse_args(args):
    out = {"escapes": False, "end": "\n", "help": False}
    if "-e" in args:
        args.remove("-e")
        out["escapes"] = True
    if "-E" in args:
        args.remove("-E")
        out["escapes"] = False
    if "-n" in args:
        args.remove("-n")
        out["end"] = ""
    if "-h" in args or "--help" in args:
        out["help"] = True
    return out


ECHO_HELP = """Usage: echo [OPTIONS]... [STRING]...
Echo the STRING(s) to standard output.
  -n             do not include the trailing newline
  -e             enable interpretation of backslash escapes
  -E             disable interpretation of backslash escapes (default)
  -h  --help     display this message and exit
This version of echo was written in Python for the xonsh project: http://xon.sh
Based on echo from GNU coreutils: http://www.gnu.org/software/coreutils/"""

"""A pwd implementation for xonsh."""
import os


def pwd(args, stdin, stdout, stderr, env):
    """A pwd implementation"""
    e = env["PWD"]
    if "-h" in args or "--help" in args:
        print(PWD_HELP, file=stdout)
        return 0
    if "-P" in args:
        e = os.path.realpath(e)
    print(e, file=stdout)
    return 0, None


PWD_HELP = """Usage: pwd [OPTION]...
Print the full filename of the current working directory.
  -P, --physical   avoid all symlinks
      --help       display this help and exit
This version of pwd was written in Python for the xonsh project: http://xon.sh
Based on pwd from GNU coreutils: http://www.gnu.org/software/coreutils/"""


def assistant_fn(args, stdin=None):
    import subprocess

    response = None
    if args is None:
        response = XSH.shell.shell.kernel_interface.assistant("Assistant?")

    if len(args) >= 1 and (args[0] == "-h" or args[0] == "--help" or args[0] == "help"):
        response = XSH.shell.shell.kernel_interface.assistant("assistant --help")

    if len(args) >= 1 and (args[0] == "version" or args[0] == "--version"):
        response = XSH.shell.shell.kernel_interface.assistant("assistant --version")

        # if len(args) >= 2 and args[0] == "start" and args[1] == "services":
        #     try:
        #         result = subprocess.run(["docker", "compose", "-f", "docker-compose.nvidia.yml", "up", "-d"], capture_output=True, text=True)
        #         if result.returncode == 0:
        #             print("Services started successfully.")
        #         else:
        #             print(f"Failed to start services: {result.stderr}")
        #     except FileNotFoundError:
        #         print("docker compose not found. Please install Docker.")
        # elif len(args) >= 2 and args[0] == "stop" and args[1] == "services":
        #     try:
        #         result = subprocess.run(["docker", "compose", "-f", "docker-compose.nvidia.yml", "down"], capture_output=True, text=True)
        #         if result.returncode == 0:
        #             print("Services stopped successfully.")
        #         else:
        #             print(f"Failed to stop services: {result.stderr}")
        #     except FileNotFoundError:
        #         print("docker compose not found. Please install Docker.")
        # elif len(args) >= 2 and args[0] == "restart" and args[1] == "services":
        #     try:
        #         result = subprocess.run(["docker", "compose", "-f", "docker-compose.nvidia.yml", "restart"], capture_output=True, text=True)
        #         if result.returncode == 0:
        #             print("Services restarted successfully.")
        #         else:
        #             print(f"Failed to restart services: {result.stderr}")
        #     except FileNotFoundError:
        #         print("docker compose not found. Please install Docker.")
        return 0

    if response is None and args is not None:
        response = XSH.shell.shell.kernel_interface.assistant(
            "assistant " + " ".join(args)
        )

    if response:
        print(response)
    return 0


# @unthreadable
def listen_fn(args, stdin=None):
    """Listen for assistant: listen only one sentence by default
    You can type listen to listen for one sentence.
    To listen continuously, type listen start (or stop to stop).
    """
    if args is None:
        args = []
    if args:
        if args[0] == "-h" or args[0] == "--help":
            print("# Help for the `listen` command")
            print("""```text
Usage: `listen [OPTIONS]... [INT]...`
Listen for one sentence by default.
You can type listen to listen for one sentence.
To listen continuously, type `listen start` (or `stop` to stop).
You can also specify the number of sentences to listen for.
```
""")
            return 0

        if not XSH.shell.shell.kernel_interface.is_asr:
            print("# Module Not Found Error")
            print("To speak with Assistant, you need to install the listen module.\n")
            print(
                "Run the following command:\n```shell\npip install -r stt-listen\n```"
            )
            return 0

        if not XSH.shell.shell.kernel_interface.listen_interface.is_asr_server_up():
            print("# Connection Error")
            print("""Could not reach the Automatic Speech Recognition Server.
                  
Please make sure it is up and running and that it is listening on the right port on localhost.
    
To start the server, run the following command (outside of Assistant in a separate process):

```shell
uvicorn listen.Wav2Vec.as_service:app --port 5063
```
""")
            return 0

        try:
            if args[0] == "start":
                try:
                    XSH.shell.shell.start_listening()
                except (KeyboardInterrupt, EOFError):
                    XSH.shell.shell.stop_listening()
                    return 0
                # print("# You can speak now")
                # print("Type `listen stop` to stop.")
                return 0
            elif args[0] == "stop":
                XSH.shell.shell.stop_listening()
                print("# Stopped listening")
                return 0
            else:
                n = int(args[0])
                print(f"Listening for {n} sentences...")
                return 0
        except ValueError:
            print("Usage: `listen [OPTIONS]... [INT]...`")
            return 0
    else:
        shell = XSH.shell.shell
        if not shell.kernel_interface.is_asr:
            print("# Module Not Found Error")
            print("To speak with Assistant, you need to install the listen module.\n")
            print(
                "Run the following command:\n```shell\npip install -r stt-listen\n```"
            )
            return 0
        if not shell.kernel_interface.listen_interface.is_asr_server_up():
            print("# Connection Error")
            print("""Could not reach the Automatic Speech Recognition Server.
                  
Please make sure it is up and running and that it is listening on the right port on localhost.
    
To start the server, run the following command (outside of Assistant in a separate process):

```shell
uvicorn listen.Wav2Vec.as_service:app --port 5063
```
""")
            return 0
        shell.kernel_interface.spinner.text = "Listening..."
        shell.kernel_interface.spinner.start()
        query = shell.kernel_interface.listen_interface.listen()
        shell.kernel_interface.spinner.stop()
        shell.kernel_interface.spinner.info("Stopped listening.")
        if query:
            shell.log_query(Markdown(f"> {query}"))
            answer = shell.kernel_interface.session_assistant(query)
            if answer:
                # shell.log_answer(Markdown(answer))
                shell.say(answer)
            else:
                # shell.log_error(Markdown("Assistant failed to reply."))
                print("Assistant failed to reply.")
        else:
            # shell.log_error(Markdown(f"# Nothing heard\nTranscript: '{query}'"))
            print(f"# Nothing heard\nTranscript: '{query}'")
    return 0


def say_fn(args, stdin=None):
    """say something"""
    if args is None:
        args = []
    if args:
        if args[0] == "-h" or args[0] == "--help":
            print("# Help for the `say` command")
            print("""```text
Usage: `say [OPTIONS]... [STRING]...`
Say something.

Options:

stop: stop speaking
```
""")
            return 0
        elif args[0] == "stop":
            XSH.shell.shell.stop_speaking()
            print("stop")
            return 0
        else:
            XSH.shell.shell.say(" ".join(args))
            return 0
    else:
        print("Usage: `say [OPTIONS]... [STRING]...`")
        return 1


def memory_fn(args, stdin=None):
    """Interact with assistant memory."""
    from assistant.memory import memory

    if args is None:
        args = []

    if not args or args[0] == "list":
        memories = memory.get_all()
        if not memories:
            print("No memories stored.")
        else:
            n = min(len(memories), 10)
            print(f"Last {n} memories (of {len(memories)} total):\n")
            for i, mem in enumerate(memories[-n:], 1):
                # Truncate long memories for display
                display = mem[:120] + "..." if len(mem) > 120 else mem
                print(f"  {i}. {display}\n")
        return 0

    subcmd = args[0]

    if subcmd in ("-h", "--help", "help"):
        print(MEMORY_HELP)
        return 0
    elif subcmd == "search":
        if len(args) < 2:
            print("Usage: memory search <query>")
            return 1
        query = " ".join(args[1:])
        results = memory.search(query=query, limit=5)
        entries = results.get("results", [])
        if not entries:
            print("No matching memories found.")
        else:
            print(f"Found {len(entries)} matching memories:\n")
            for i, entry in enumerate(entries, 1):
                mem = entry.get("memory", "")
                display = mem[:120] + "..." if len(mem) > 120 else mem
                print(f"  {i}. {display}\n")
        return 0
    elif subcmd == "add":
        if len(args) < 2:
            print("Usage: memory add <text>")
            return 1
        text = " ".join(args[1:])
        import json

        filepath = memory.filepath
        try:
            data = json.loads(filepath.read_text())
        except Exception:
            data = []
        data.append(f"user: {text}")
        if len(data) > 100:
            data = data[-100:]
        filepath.write_text(json.dumps(data, indent=2))
        print(f"Memory added: {text}")
        return 0
    elif subcmd == "count":
        print(f"Total memories: {memory.count()}")
        return 0
    elif subcmd == "clear":
        memory.clear()
        print("All memories cleared.")
        return 0
    else:
        print(f"Unknown subcommand: {subcmd}")
        print(MEMORY_HELP)
        return 1


MEMORY_HELP = """Usage: memory [SUBCOMMAND]

Subcommands:
  list           Show recent memories (default)
  search <query> Search memories
  add <text>     Add a memory manually
  count          Show total memory count
  clear          Clear all memories
  help           Show this help"""


def help_fn(args, stdin=None):
    """Show available built-in commands."""
    if args is None:
        args = []

    if args and args[0] in BUILTIN_COMMANDS:
        cmd = BUILTIN_COMMANDS[args[0]]
        print(f"  {args[0]:12s} {cmd['description']}")
        if cmd.get("usage"):
            print(f"\n{cmd['usage']}")
        return 0

    print("Available built-in commands:\n")
    for name, info in BUILTIN_COMMANDS.items():
        print(f"  {name:12s} {info['description']}")
    print("\nType 'help <command>' for detailed usage.")
    print("Natural language queries are processed by the AI agent.")
    return 0


def reset_fn(args, stdin=None):
    """Reset the agent conversation context."""
    try:
        client = XSH.shell.shell.kernel_interface.agent_client
        client.reset()
        print("Conversation context has been reset.")
    except Exception as e:
        print(f"Error resetting context: {e}")
    return 0


BUILTIN_COMMANDS = {
    "help": {
        "fn": help_fn,
        "description": "Show available commands",
        "usage": "Usage: help [command]",
    },
    "memory": {
        "fn": memory_fn,
        "description": "Interact with assistant memory (list/search/add/clear/count)",
        "usage": MEMORY_HELP,
    },
    "reset": {
        "fn": reset_fn,
        "description": "Reset the agent conversation context",
        "usage": "Usage: reset",
    },
    "assistant": {
        "fn": assistant_fn,
        "description": "Direct assistant commands (start/stop/restart services, etc.)",
        "usage": "Usage: assistant [SUBCOMMAND]",
    },
    "listen": {
        "fn": listen_fn,
        "description": "Listen for speech input (requires ASR module)",
        "usage": "Usage: listen [start|stop|INT]",
    },
    "say": {
        "fn": say_fn,
        "description": "Text-to-speech output (requires TTS module)",
        "usage": "Usage: say [stop|STRING...]",
    },
    "exit": {
        "fn": None,
        "description": "Exit the shell",
        "usage": "Usage: exit",
    },
    "clear": {
        "fn": None,
        "description": "Clear the screen",
        "usage": "Usage: clear",
    },
}
