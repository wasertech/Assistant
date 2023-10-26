import attr
import asyncio
import builtins
import requests
import random
import warnings

from xonsh.built_ins import XSH
from rich.console import Console
from rich.markdown import Markdown
from halo import Halo

from assistant.nlp.chains.session import SessionAssistant
from assistant.nlp.chains.callback_handlers import InputOutputAsyncCallbackHandler


# Filter out DeprecationWarning messages
warnings.filterwarnings("ignore", category=DeprecationWarning)

@attr.s(auto_attribs=True, frozen=True)
class PredictReturn:
    success: bool
    unparse: str = None
    error_message: str = None

class AssistantInterface():
    host="localhost"
    port="5085"
    interface = None
    models_path = None

    def __init__(self, host=host, port=port, verbose=False, callbacks=[], **kwargs):
        self.host = host
        self.port = port
        self.spinner = Halo(spinner='dots13')
        self.set_assistant(verbose=verbose, callbacks=callbacks)

    def set_assistant(self, verbose=False, callbacks=[]):
        self.session_assistant = SessionAssistant(temperature=0.0, max_tokens=1000, verbose=verbose, callbacks=callbacks) #, callbacks=[InputOutputAsyncCallbackHandler()])

    def is_nlp_server_up(self):
        try:
            r = requests.get(f"http://{self.host}:{self.port}")
            if r.status_code == 200:
                return True
            else:
                raise Exception("NLP Server is not up.")
        except (requests.ConnectionError, Exception) as e:
            return False
    
    def assistant(self, query):
        try:
            if self.is_nlp_server_up():
                self.spinner.start()
                return self.session_assistant(query)
            else:
                return None
        except requests.exceptions.ConnectionError:
            return None
        finally:
            self.spinner.stop()
    
    def get_intro(self):
        prompt_into = f"Assistant?"
        return self.assistant(prompt_into)

