"""Text-to-speech builtins: ``say`` and ``shush``.

Moved into ``assistant.shell.core.builtin.util``. ``_log_output`` is imported
lazily inside :func:`synthesize_speech` to avoid a circular import
(``assistant.shell.core.builtin.util`` imports this package at module load time).
"""

# TODO(say): alias `dit` to `say`, i.e dit bonjour

from xonsh.built_ins import XSH


def synthesize_speech(args, stdin=None):
    """Say something.
    Ask `say -h` to display the help menu."""
    from assistant.shell.core.builtin.util import _log_output

    shell = XSH.shell.shell
    if args is None:
        args = []
    if args:
        if args[0] in ("-h", "--help"):
            output = """# Help for the `say` command
```text
Usage: `say [OPTIONS]... [STRING]...`
Say something.

Options:

stop: stop speaking
```
"""
            _log_output(shell, output)
            return (0, None)
        elif args[0] == "stop":
            shell.stop_speaking()
            _log_output(shell, "stop")
            return (0, None)
        else:
            text = " ".join(args)
            if not (hasattr(shell, "kernel_interface") and shell.kernel_interface.is_tts):
                shell.log_say_missing(text)
                return (0, None)
            shell.say(text)
            _log_output(shell, text)
            return (0, None)
    else:
        _log_output(shell, "Usage: `say [OPTIONS]... [STRING]...`")
        return 1


SHUSH_HELP = """Usage: shush
Stop the current TTS playback immediately."""


def stop_speaking(args, stdin=None):
    """Stop the current TTS playback immediately."""
    if args and args[0] in ("-h", "--help"):
        print(SHUSH_HELP)
        return 0
    shell = XSH.shell.shell
    if shell is not None and hasattr(shell, "stop_speaking"):
        shell.stop_speaking()
    return 0
