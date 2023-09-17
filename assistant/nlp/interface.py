import attr
import asyncio
import builtins
import requests
import random

from xonsh.built_ins import XSH
from rich.console import Console
from rich.markdown import Markdown
from halo import Halo

from assistant.nlp.chains.session import SessionAssistant
from assistant.nlp.chains.callback_handlers import InputOutputAsyncCallbackHandler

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

    def __init__(self, host=host, port=port, fallback_model=models_path, **kwargs):
        self.host = host
        self.port = port
        self.session_assistant = SessionAssistant(temperature=0.0, max_tokens=500, verbose=False) #, callbacks=[InputOutputAsyncCallbackHandler()])
        self.spinner = Halo(spinner='dots13')

    def is_nlp_server_up(self):
        try:
            r = requests.get(f"http://{self.host}:{self.port}")
            if r.status_code == 200:
                return True
            else:
                raise Exception()
        except Exception as e:
            return False

    def interpret_nlp_using_fallback(self, query: str):
        return f"""Assistant: Sorry, I can\'t reach the NLP services.\nEnable them by typing the following command:
```shell
systemctl enable --now assistant
```

If you are not using systemd, you can use python directly:
```python
python -m assistant.as_service
```

{XSH.shell.shell.xexec(XSH.shell.shell.parser.parse(query)) if not "None" else ""}
"""

    #async def interpret_nlp_using_agent(self, question: str):
    #    return await self.agent.handle_message(question)

    def interpret_nlp_using_server(self, question: str):
        response = None
        if question:
            headers = {'content-type': 'application/json'}
            payload = { 'message': question, 'sender': "user" }
            r = requests.post(f"http://{self.host}:{self.port}/webhooks/rest/webhook", json=payload, headers=headers)
            if r.status_code == 200:
                rj = r.json()
                if rj:
                    response = "\n".join(x.get('text', "") for x in rj)

        return response
    
    def run(self, query):
        return query if not query else self.session(query)
    
    def load_agent(self, model_path):
        pass

    def assistant(self, query):
        try:
            self.spinner.start()
            return self.session_assistant(query)
        except requests.exceptions.ConnectionError:
            return self.interpret_nlp_using_fallback(query)
        finally:
            self.spinner.stop()
    
    def get_intro(self):
        prompt_into = f"Assistant"
        return self.assistant(prompt_into)

