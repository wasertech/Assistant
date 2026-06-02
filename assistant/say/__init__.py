import sys
import json
import websockets
import asyncio
import warnings

warnings.filterwarnings("ignore", category=DeprecationWarning, module="pydub")

from assistant import I18N

try:
    from say.TTS import utils as tts_utils
    from say.TTS.as_client import tts, tts_no_queue, split_sentences, playback_engine

    # from num2words import num2words
except (ModuleNotFoundError, ImportError) as e:
    # print(e)
    # print("For Assistant to speak, you need to install the say module.")
    # print("Run the following command:\n```shell\npip install -r tts-say\n```")
    # sys.exit(1)
    raise e

TTS_CONFIG = tts_utils.get_config_or_default()
is_allowed_to_speak = tts_utils.is_allowed_to_speak(TTS_CONFIG)
if not is_allowed_to_speak:
    print("System has not user autorization to speak.")


class TTS:
    def __init__(
        self, host=None, port=None, language=None, speaker=None, style_wav=None
    ):
        self.config = tts_utils.get_config_or_default()
        self.host = self.config.get("host", host)
        self.port = self.config.get("port", port)
        self.language = self.config.get("language", language)
        self.speaker = self.config.get("speaker", speaker)
        self.style_wav = self.config.get("style_wav", style_wav)
        # self.queue = asyncio.Queue(1)
        # self.wait = True
        self.tts = tts
        self.split_sentences = split_sentences
        self.playback_engine = playback_engine

    @property
    def is_allowed_to_speak(self):
        if self.config is None:
            self.config = tts_utils.get_config_or_default()
        return tts_utils.is_allowed_to_speak(self.config)

    # def split_sentences(self, text: str, split_char="|"):
    #     text = text.strip("\n")
    #     text = text.replace(",", f",{split_char}")
    #     text = text.replace(".", f".{split_char}")
    #     text = text.replace("!", f"!{split_char}")
    #     text = text.replace("?", f"?{split_char}")
    #     text = text.replace(":", f":{split_char}")
    #     text = text.replace(";", f";{split_char}")
    #     text = text.replace("\n", f"{split_char}")
    #     return text.split(split_char)

    def say(self, text: list[str] | str):
        if isinstance(text, str):
            text = text.split("\n")
        if not self.is_allowed_to_speak:
            print("\n".join(text))
            return

        chunks = []
        for t in text:
            _t = split_sentences(t)
            for _text in _t:
                try:
                    done_event = asyncio.run(
                        tts(
                            _text,
                            language=(
                                "EN" if I18N.lower() == "en" else I18N.upper()
                            ),
                            speaker=(
                                "af_heart" if I18N.lower() == "en" else "ff_siwis"
                            ),
                            style_wav=f"{self.config['tts']['speaker_wav']}",
                            save_output=False,
                        )
                    )
                    chunks.append({"text": _text, "done_event": done_event})
                except (ConnectionRefusedError, OSError):
                    chunks.append({"text": _text, "done_event": None})
                except Exception as tts_e:
                    raise tts_e

        for chunk in chunks:
            if chunk.get("done_event") is not None:
                try:
                    chunk["done_event"].wait()
                except KeyboardInterrupt:
                    playback_engine.stop()
                    break

    def _get_chunks(self, text: list[str] | str):
        """Generate TTS audio for all text without playing. Returns chunk list.

        Each chunk is a dict with 'text' and 'done_event' keys. Used for background
        generation so the main thread can show animation while audio is generated.
        The done_event is set when that specific chunk finishes playing.
        """
        if isinstance(text, str):
            text = text.split("\n")
        if not self.is_allowed_to_speak:
            return []

        chunks = []
        for t in text:
            _t = split_sentences(t)
            for _text in _t:
                try:
                    done_event = asyncio.run(
                        tts(
                            _text,
                            language=(
                                "EN" if I18N.lower() == "en" else I18N.upper()
                            ),
                            speaker=(
                                "af_heart" if I18N.lower() == "en" else "ff_siwis"
                            ),
                            style_wav=f"{self.config['tts']['speaker_wav']}",
                            save_output=False,
                        )
                    )
                    chunks.append({"text": _text, "done_event": done_event})
                except (ConnectionRefusedError, OSError):
                    chunks.append({"text": _text, "done_event": None})
                except Exception as tts_e:
                    raise tts_e
            if len(text) > 1:
                chunks.append({"text": "\n", "done_event": None})
        return chunks

    def _get_chunks_no_queue(self, text: list[str] | str):
        """Generate TTS audio without adding to playback queue. Returns chunk list.

        Each chunk is a dict with 'text' and 'audio' keys. Used for streaming
        where audio should NOT be played until response_done.
        """
        if isinstance(text, str):
            text = text.split("\n")
        if not self.is_allowed_to_speak:
            return []

        chunks = []
        for t in text:
            _t = split_sentences(t)
            for _text in _t:
                try:
                    wav = asyncio.run(
                        tts_no_queue(
                            _text,
                            language=(
                                "EN" if I18N.lower() == "en" else I18N.upper()
                            ),
                            speaker=(
                                "af_heart" if I18N.lower() == "en" else "ff_siwis"
                            ),
                            style_wav=f"{self.config['tts']['speaker_wav']}",
                        )
                    )
                    if wav is not None:
                        chunks.append({"text": _text, "audio": wav})
                except (ConnectionRefusedError, OSError):
                    chunks.append({"text": _text, "audio": None})
                except Exception as tts_e:
                    raise tts_e
            if len(text) > 1:
                chunks.append({"text": "\n", "audio": None})
        return chunks

    async def asay(self, text: list[str]):
        if isinstance(text, str):
            text = text.split("\n")
        if not self.is_allowed_to_speak:
            print("\n".join(text))
            return

        for t in text:
            _t = split_sentences(t)
            for _text in _t:
                # tts_utils.echo(_text, no_newline=True, flush=True)
                try:
                    await tts(
                        _text,
                        language="EN" if I18N.lower() == "en" else I18N.upper(),
                        speaker="af_heart" if I18N.lower() == "en" else "ff_siwis",
                        style_wav=f"{self.config['tts']['speaker_wav']}",
                        save_output=False,
                    )
                except (ConnectionRefusedError, OSError):
                    pass
                except Exception as tts_e:
                    raise tts_e
            # tts_utils.echo("\n", end="\n", no_newline=False, flush=True)
            while playback_engine.is_playing():
                try:
                    playback_engine.wait_done()
                except KeyboardInterrupt:
                    playback_engine.stop()
                    break
