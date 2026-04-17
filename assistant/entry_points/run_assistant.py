import signal
import sys


def _handle_sigint(signum, frame):
    """Handle SIGINT during import by exiting immediately."""
    sys.exit(130)


signal.signal(signal.SIGINT, _handle_sigint)

from assistant.main import main


def run():
    try:
        exit_code = main()
        sys.exit(exit_code)
    except SystemExit as e:
        sys.exit(e.code if e.code is not None else 0)


if __name__ == "__main__":
    run()
