import attr
import asyncio
import builtins
import requests
import random
#from rasa.core.agent import load_agent

@attr.s(auto_attribs=True, frozen=True)
class PredictReturn:
    success: bool
    unparse: str = None
    error_message: str = None

class AgentRasaInterface():
    
    interface = None
    models_path = None


    def __init__(self, model_path, **kwargs):
        if self.is_nlp_server_up():
            self.interface = self.interpret_nlp_using_server
        else:
            #self.interface = self.interpret_nlp_using_agent # this would require RASA and Py3.8
            self.interface = self.interpret_nlp_using_fallback
            #self.models_path = model_path
            #self.agent = load_agent(model_path=self.models_path)

    def is_nlp_server_up(self):
        try:
            r = requests.get(f"http://{builtins.__xonsh__.env.get('ASSISTANT_NLP_HOST', 'localhost')}:{builtins.__xonsh__.env.get('ASSISTANT_NLP_PORT', '5005')}")
            if r.status_code == 200:
                return True
            else:
                raise Exception()
        except Exception as e:
            return False

    def is_action_server_up(self):
        try:
            r = requests.get(f"http://{builtins.__xonsh__.env.get('ASSISTANT_ACTION_HOST', 'localhost')}:{builtins.__xonsh__.env.get('ASSISTANT_ACTION_PORT', '5055')}")
            if r.status_code == 404:
                return True
            else:
                raise Exception()
        except Exception as e:
            return False
    
    def nlp_intent_hello_version(self):
        try:
            r = requests.get(f"http://localhost:5005/")
            if r.status_code == 200:
                return r.text
            else:
                raise Exception(f"{r.status_code}: {r.text}")
        except Exception as e:
            return None
    
    def nlp_intent_hello(self):
        response = None
        headers = {'content-type': 'application/json'}
        m = random.choice([f":n --{builtins.__xonsh__.env.get('I18N', 'en')}", "hello"])
        payload = { 'message': m, 'sender': f"{builtins.__xonsh__.env.get('USERNAME', 'user')}" }
        r = requests.post(f"http://{builtins.__xonsh__.env.get('ASSISTANT_NLP_HOST')}:{builtins.__xonsh__.env.get('ASSISTANT_NLP_PORT')}/webhooks/rest/webhook", json=payload, headers=headers)
        if r.status_code == 200:
            rj = r.json()
            if rj:
                response = rj[0].get('text', None)
            else:
                pass
        else:
            pass
        return response
    
    def nlp_intent_exit(self):
        response = None
        headers = {'content-type': 'application/json'}
        m = random.choice([f":q -{builtins.__xonsh__.env.get('I18N', 'en')}", "bye"])
        payload = { 'message': m, 'sender': f"{builtins.__xonsh__.env.get('USERNAME', 'user')}" }
        r = requests.post(f"http://{builtins.__xonsh__.env.get('ASSISTANT_NLP_HOST')}:{builtins.__xonsh__.env.get('ASSISTANT_NLP_PORT')}/webhooks/rest/webhook", json=payload, headers=headers)
        if r.status_code == 200:
            rj = r.json()
            if rj:
                response = rj[0].get('text', None)
            else:
                pass
        else:
            pass
        return response

    def interpret_nlp_using_fallback(self, question: str):
        return f"Assistant: Sorry, I can\'t reach the NLP services.\nEnable them by typing the folowing command:\n`systemctl enable --now rasa.{builtins.__xonsh__.env.get('I18N')} rasa.actions`"

    #async def interpret_nlp_using_agent(self, question: str):
    #    return await self.agent.handle_message(question)

    def interpret_nlp_using_server(self, question: str):
        response = None
        if question:    
            headers = {'content-type': 'application/json'}
            payload = { 'message': question, 'sender': f"{builtins.__xonsh__.env.get('USERNAME', 'user')}" }
            r = requests.post(f"http://{builtins.__xonsh__.env.get('ASSISTANT_NLP_HOST')}:{builtins.__xonsh__.env.get('ASSISTANT_NLP_PORT')}/webhooks/rest/webhook", json=payload, headers=headers)
            if r.status_code == 200:
                rj = r.json()
                if rj:
                    response = rj[0].get('text', None)
                else:
                    pass
            else:
                pass
        return response

    def interpret_nlp(self, command: str):
        result = self.interface(command)

        if result:
            return PredictReturn(
                success=True,
                unparse=result,
                error_message=None
            )
        else:
            return PredictReturn(
                False,
                None,
                None
            )
