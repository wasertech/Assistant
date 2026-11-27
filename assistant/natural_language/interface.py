import os

# import attr
import requests
import random
import threading

from assistant import I18N
from xonsh.built_ins import XSH

from halo import Halo

# from assistant.agent import query_agent
from assistant.natural_language.reason import let_me_think_about_it

# Lazy import: ListenInterface is only imported when needed (in set_asr())
# to avoid loading heavy ASR dependencies (numpy, scipy, pyaudio, etc.) at startup
ListenInterface = None
is_listen_interface = False

# Lazy import: SayInterface is only imported when needed (in set_tts())
# to avoid loading TTS dependencies at startup
SayInterface = None
is_say_interface = False


class ModernHalo(Halo):
    _running_lock = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        import threading

        self._running_lock = threading.Lock()

    def start(self, text=None):
        """Starts the spinner on a separate thread."""
        if text is not None:
            self.text = text
        if self._spinner_id is not None:
            return self
        if not (self.enabled and self._check_stream()):
            return self
        self._hide_cursor()

        self._stop_spinner = threading.Event()
        self._spinner_thread = threading.Thread(target=self.render)
        self._spinner_thread.daemon = True
        self._render_frame()
        self._spinner_id = self._spinner_thread.name
        try:
            self._spinner_thread.start()
        except RuntimeError:
            pass
        return self

    def stop(self) -> "ModernHalo":
        with self._running_lock:
            super().stop()
        return self


# @attr.s(auto_attribs=True, frozen=True)
# class PredictReturn:
#     success: bool
#     unparse: str = None
#     error_message: str = None


def get_random_thinking_sentence():
    """
    Returns a random sentence to indicate that the assistant is thinking about a response.
    """
    return random.choice(let_me_think_about_it)


class AssistantInterface:
    nlp_host = "localhost"
    nlp_port = "5085"
    interface = None

    def __init__(
        self,
        nlp_host=nlp_host,
        nlp_port=nlp_port,
        verbose=False,
        callbacks=[],
        **kwargs,
    ):
        self.nlp_host = nlp_host
        self.nlp_port = nlp_port
        self.spinner = ModernHalo(spinner="dots", color="cyan")
        self.set_assistant(verbose=verbose, callbacks=callbacks)
        self.is_asr = self.set_asr()
        self.is_tts = self.set_tts()

    def set_assistant(self, verbose=False, callbacks=[], is_intro=False):
        from assistant.as_client import AgentClient

        self.agent_client = AgentClient(is_intro=is_intro)

    def set_asr(self):
        global is_listen_interface, ListenInterface
        if not is_listen_interface:
            # Lazy import of ListenInterface to avoid heavy ASR deps at startup
            try:
                from assistant.listen.interface import ListenInterface as _LI

                ListenInterface = _LI
                is_listen_interface = True
            except (ModuleNotFoundError, ImportError):
                is_listen_interface = False
                ListenInterface = None
        if not is_listen_interface:
            self.listen_interface = None
            return is_listen_interface
        self.listen_interface = ListenInterface()
        return is_listen_interface

    def set_tts(self):
        global is_say_interface, SayInterface
        if not is_say_interface:
            # Lazy import of SayInterface to avoid TTS deps at startup
            try:
                from assistant.say.interface import SayInterface as _SI

                SayInterface = _SI
                is_say_interface = True
            except (ModuleNotFoundError, ImportError):
                is_say_interface = False
                SayInterface = None
        if not is_say_interface:
            self.say_interface = None
            return False
        try:
            self.say_interface = SayInterface()
            return True
        except Exception:
            self.say_interface = None
            return False

    # def is_ollama_up(self):
    #     # We don't manually check ollama anymore because AgentClient falls back transparently.
    #     return True

    # def is_nlp_server_up(self):
    #     # Keep for backward compatibility
    #     return True

    def assistant(self, query, on_event=None, trigger=None, interpreted=None):
        """Run one NLP turn.

        Args:
            query: The user's input as typed (#1) — never a synthesized compound.
            on_event: Optional streaming-event callback.
            trigger: Why an LLM call is justified (e.g. the shell error, #3).
                Forwarded to ``chat()`` as labeled system context only.
            interpreted: What the shell interpreted/expanded (#2), forwarded to
                ``chat()`` as labeled system context only.
        """
        answer = None
        try:
            answer = self.agent_client.chat(
                query,
                os.environ.get("USER", "anonymous"),
                on_event=on_event,
                trigger=trigger,
                interpreted=interpreted,
            )
        except Exception as e:
            # answer = "An error occured: " + str(e)
            raise e
        return answer or ""

    def follow_up_non_eos(self, on_event=None):
        """Recall the model after a non-EOS final response.

        Sends the NON_EOS_EXIT system directive as the next user message so the
        model finishes its (truncated) answer cleanly. Because ``agent_client``
        keeps persistent context, this is a follow-up of the previous turn — not a
        fresh conversation. Safe to call from a background thread: ``chat()`` only
        installs a SIGINT handler on the main thread and swallows the resulting
        ``ValueError`` elsewhere.
        """
        from assistant.natural_language.kernel.directives import NON_EOS_EXIT

        answer = None
        try:
            answer = self.agent_client.chat(
                NON_EOS_EXIT.render(),
                os.environ.get("USER", "anonymous"),
                on_event=on_event,
            )
        except Exception as e:
            raise e
        return answer or ""

    def route_to_nlp(self, query, on_event=None, display=False):
        """Route query to NLP and return result as Message object.

        Args:
            query: The input string to route to NLP
            on_event: Optional callback for streaming events
            display: If True, print result to stdout (for ?[] mode)

        Returns:
            Message object with spoken, reasoning_tokens, tool_calls, output
        """
        from assistant.natural_language.message import Message

        answer = None
        reasoning = []
        tool_calls = []
        output = None

        try:
            # Get the full response from agent client
            result = self.agent_client.chat(
                query, os.environ.get("USER", "anonymous"), on_event=on_event
            )
            answer = result or ""

            # Try to extract additional data from context if available
            if hasattr(self.agent_client, "context") and self.agent_client.context:
                ctx = self.agent_client.context
                if isinstance(ctx, list) and ctx:
                    # Get reasoning from last assistant message if available
                    for msg in reversed(ctx):
                        if isinstance(msg, dict):
                            if msg.get("role") == "assistant":
                                reasoning = msg.get("reasoning_tokens", [])
                                tool_calls = msg.get("tool_calls", [])
                                break

            msg = Message(
                spoken=answer,
                reasoning_tokens=reasoning,
                tool_calls=tool_calls,
                output=output,
                context=(
                    self.agent_client.context
                    if hasattr(self.agent_client, "context")
                    else []
                ),
            )

            if display and msg.spoken:
                print(msg.spoken)

            return msg
        except Exception as e:
            msg = Message(spoken=f"Error: {e}")
            if display:
                print(msg.spoken)
            return msg

    def get_intro(self, prompt_into="Assistant?", on_event=None):
        """
        Returns the introduction prompt for the assistant using intro mode.
        Intro mode skips memory search, reasoning, and tool calls for a fast warmup.
        """
        try:
            from assistant.agent import Orchestrator

            orch = Orchestrator(on_event=on_event, is_intro=True)
            return orch.chat(
                user_input=prompt_into,
                user_id=os.environ.get("USER", "anonymous"),
                context_messages=[],
            )
        except Exception as e:
            raise e

    def say(self, sentence: str | list[str]):
        if isinstance(sentence, str):
            sentence = sentence.split("\n")
        if self.is_tts:
            self.say_interface.say(sentence)

    def get_random_thinking_sentence(self):
        """
        Returns a random sentence to indicate that the assistant is thinking about a response.
        """
        return get_random_thinking_sentence()
