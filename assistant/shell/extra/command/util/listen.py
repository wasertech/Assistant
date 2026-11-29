"""Assistant: System: Shell: Buil-in for speech-recognition: ``listen``.

Moved into ``assistant.shell.core.builtin.util``. ``_log_output`` is imported
lazily inside :func:`capture_speech_input` to avoid a circular import
(``assistant.shell.core.builtin.util`` imports this package at module load time).
"""

import ctypes
import threading

from xonsh.built_ins import XSH


def capture_speech_input(args, stdin=None):
    """Listen for assistant: listen only one sentence by default
    You can type listen to listen for one sentence.
    To listen continuously, ask `listen start` (or `stop` to stop).
    Ask `listen -h` to display the help menu.
    """
    from assistant.shell.core.builtin.util import _log_output

    shell = XSH.shell.shell
    if args is None:
        args = []
    if args:
        if args[0] in ("-h", "--help"):
            output = """# Help for the `listen` command
```text
Usage: `listen [OPTIONS]... [INT]...`
Listen for one sentence by default.
You can type listen to listen for one sentence.
To listen continuously, type `listen start` (or `stop` to stop).
You can also specify the number of sentences to listen for.
```
"""
            _log_output(shell, output)
            return 0

        if not shell.kernel_interface.is_asr:
            output = """# Module Not Found Error
To speak with Assistant, you need to install the listen module.

Run the following command:
```shell
pip install -r stt-listen
```
"""
            shell.log_error(output)
            return 0

        if not shell.kernel_interface.listen_interface.is_asr_server_up():
            output = """# Connection Error
Could not reach the Automatic Speech Recognition Server.

Please make sure it is up and running and that it is listening on the right port on localhost.

To start the server, run the following command (outside of Assistant in a separate process):

```shell
uvicorn listen.Wav2Vec.as_service:app --port 5063
```
"""
            shell.log_error(output)
            return 0

        try:
            if args[0] == "start":
                shell.start_listening()
                return 0
            elif args[0] == "stop":
                shell.stop_listening()
                _log_output(shell, "Stopped listening.")
                return 0
            else:
                n = int(args[0])
                _log_output(shell, f"Listening for {n} sentences...")
                return 0
        except ValueError:
            _log_output(shell, "Usage: `listen [OPTIONS]... [INT]...`")
            return 0
    else:
        shell.kernel_interface.spinner.start("Preparing to listen...")
        if not shell.kernel_interface.is_asr:
            output = """# Module Not Found Error
To speak with Assistant, you need to install the listen module.

Run the following command:
```shell
pip install -r stt-listen
```
"""
            _log_output(shell, output)
            return 0
        if not shell.kernel_interface.listen_interface.is_asr_server_up():
            output = """# Connection Error
Could not reach the Automatic Speech Recognition Server.

Please make sure it is up and running and that it is listening on the right port on localhost.

To start the server, run the following command (outside of Assistant in a separate process):

```shell
uvicorn listen.Wav2Vec.as_service:app --port 5063
```
"""
            _log_output(shell, output)
            return 0
        # Stop any ongoing TTS before listening
        if shell.is_speaking:
            shell.stop_speaking()
        # Start spinner before listening
        shell.kernel_interface.spinner.start("Listening...")

        # listen() calls asyncio.run() internally which blocks and cannot be
        # interrupted by Ctrl+C. Run it in a thread with a timeout so we can
        # forcibly abort it.
        result = {"query": None, "error": None, "done": False}
        worker_thread = None

        def _listen_worker():
            try:
                query = shell.kernel_interface.listen_interface.listen()
                result["query"] = query
            except Exception as e:
                result["error"] = str(e)
            finally:
                result["done"] = True

        worker_thread = threading.Thread(target=_listen_worker, daemon=True)
        worker_thread.start()
        worker_thread.join(timeout=10)

        # Stop spinner
        shell.kernel_interface.spinner.stop()
        shell.kernel_interface.spinner.info("Stopped listening.")

        if not result["done"]:
            # Thread is still blocked - forcibly abort it
            shell.kernel_interface.listen_interface.stop()
            # Use ctypes to raise KeyboardInterrupt in the target thread
            if worker_thread and worker_thread.ident:
                ctypes.pythonapi.PyThreadState_SetAsyncExc(
                    ctypes.c_long(worker_thread.ident),
                    ctypes.py_object(KeyboardInterrupt),
                )
            print()
            return 0

        if result["error"]:
            _log_output(shell, f"# Error\n{result['error']}")
            return 0

        query = result["query"]
        if query:
            shell.log_query(f"{query}")
            try:
                shell._route_to_nlp(query, XSH.history)
            except Exception as e:
                shell.kernel_interface.spinner.stop()
                shell.log_error(e)
        else:
            _log_output(shell, f"# Nothing heard\nTranscript: '{query}'")
    return 0
