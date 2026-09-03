import warnings
import threading

with warnings.catch_warnings():
    warnings.filterwarnings("ignore", category=DeprecationWarning, module="webrtcvad")
    warnings.filterwarnings("ignore", category=Warning, module="webrtcvad")
    import requests

disclamer = """To speak with Assistant, you need to install the listen module.
Run the following command:
```shell
pip install -r stt-listen
```"""

try:
    from listen import mic
except (ModuleNotFoundError, ImportError) as e:
    e.msg = disclamer
    raise e


class ListenInterface:
    asr_host = "localhost"
    asr_port = "5063"

    def __init__(self, asr_host=asr_host, asr_port=asr_port, **kwargs):
        self.asr_host = asr_host
        self.asr_port = asr_port
        self._current_mic = None
        self._stop_event = threading.Event()

        for k, v in kwargs.items():
            setattr(self, k, v)

    def is_asr_server_up(self):
        try:
            r = requests.get(f"http://{self.asr_host}:{self.asr_port}")
            if r.status_code == 200:
                return True
            else:
                return False
        except (requests.ConnectionError, Exception):
            return False

    def listen(self):
        """Listen for one utterance and return transcript."""
        try:
            source = mic.Microphone()
            self._current_mic = source
            source.record()
            query = source.transcribe_until_silence()
            source.stop_record()
            try:
                if hasattr(source, "vad_audio") and source.vad_audio is not None:
                    if hasattr(source.vad_audio, "pa"):
                        source.vad_audio.pa.terminate()
                    source.vad_audio.destroy()
            except Exception:
                pass
            return query
        except (KeyboardInterrupt, EOFError) as e:
            raise e
        finally:
            self._current_mic = None

    def stop(self):
        """Stop the current listening operation."""
        self._stop_event.set()
        if self._current_mic is not None:
            self._current_mic.stop_listening()
