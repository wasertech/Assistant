from halo import Halo

from assistant.execer import _convert_to_xonsh_subproc_string, execute
#from assistant.environ import *
from assistant.conditions import is_nlp_server_up, is_action_server_up
#from assistant.shell import AssistantShell
#from assistant.history import History

class AgentRasaInterface():
    
    interface = None
    models_path = None
    #history = None
    #env = None
    #vocuabulary = None

    #shell = None

    def __init__(self, model_path, **kwargs):
        if is_nlp_server_up() and is_action_server_up():
            self.interface = self.interpret_nlp_using_server
        else:
            #self.interface = self.interpret_nlp_using_agent # this would require RASA and Py3.8
            self.interface = self.interpret_nlp_using_falback
        self.models_path = model_path
        #self.history = History(HISTORY_FILEPATH)
        #self.env = None
        #self.vocuabulary = None
        #self.shell = AssistantShell()
    
    def interpret_nlp_using_falback(self, question: str):
        return "Assistant: Sorry, I can\'t reach the NLP services.\nEnable them by typing the folowing command:\n`systemctl enable --now rasa.[LANG] rasa.actions`"

    def interpret_nlp_using_server(self, question: str):
        response = None
        if question:    
            headers = {'content-type': 'application/json'}
            payload = { 'message': str(question), 'sender': "user" }
            #jsonData = json.dumps(payload)
            #print("\t[\tSending Question to the Server\t]")
            r = requests.post(f"http://{ASSISTANT_NLP_HOST}:{ASSISTANT_NLP_PORT}/webhooks/rest/webhook", json=payload, headers=headers)
            if r.status_code == 200:
                rj = r.json()
                if rj:
                    #print("\t[\tGot Response from the Server\t]")
                    response = rj[0].get('text', None)
                    #if response != None:
                        #print("Answer : " + str(response))
                else:
                    #print(rj)
                    pass
            else:
                #print(r.text)
                pass
        return response

    def interpret_nlp(self, command: str):
        #response = None

        return self.interface(command)
        
        #self.history.journalize(command, character=LOGNAME)
        #if response:
        #    self.history.journalize(response)