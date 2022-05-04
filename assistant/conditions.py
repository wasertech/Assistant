#from assistant.environ import ASSISTANT_NLP_HOST, ASSISTANT_NLP_PORT

def is_nlp_server_up():
    try:
        r = requests.get(f"http://{__xonsh__.env.get('ASSISTANT_NLP_HOST')}:{__xonsh__.env.get('ASSISTANT_NLP_PORT')}")
        if r.status_code == 200:
            return True
        else:
            raise Exception()
    except Exception as e:
        return False

def is_action_server_up():
    try:
        r = requests.get(f"http://{__xonsh__.env.get('ASSISTANT_ACTION_HOST')}:{__xonsh__.env.get('ASSISTANT_ACTION_PORT')}")
        if r.status_code == 200:
            return True
        else:
            raise Exception()
    except Exception as e:
        return False

