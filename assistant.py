#!/usr/bin/env python
__version__=1.6
HEADLINE="""


    ___              _      __              __ 
   /   |  __________(_)____/ /_____ _____  / /_
  / /| | / ___/ ___/ / ___/ __/ __ `/ __ \/ __/
 / ___ |(__  |__  ) (__  ) /_/ /_/ / / / / /_  
/_/  |_/____/____/_/____/\__/\__,_/_/ /_/\__/  
"""

import tqdm

import threading
import os
import pickle
import time
import logging
import random
import json
import socket

from prompt_toolkit import PromptSession
from prompt_toolkit.application import get_app
from prompt_toolkit.formatted_text import (
    HTML,
    fragment_list_width,
    merge_formatted_text,
    to_formatted_text,
)
from prompt_toolkit.styles import Style
from prompt_toolkit import print_formatted_text, HTML
from prompt_toolkit.completion import FuzzyWordCompleter
from prompt_toolkit.shortcuts import CompleteStyle, set_title, clear, confirm
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
from prompt_toolkit.history import FileHistory
from datetime import datetime

wxh = os.get_terminal_size()

WIDTH = int( wxh.columns )
HEIGTH = int( wxh.lines )
CONV = []

AGENT_NAME = "Assistant"
GREETINGS = "Hi!"
USERNAME = os.environ.get('USERNAME', 'Unknown')
LOGNAME = os.environ.get('LOGNAME', 'anymus')
HOME = "/home/%s" % USERNAME
PWD = os.environ.get('PWD', HOME)

I18N, L10N = (x for x in os.environ.get('LANG', "en_EN.UTF-8").split(".")[0].split("_"))

HISTORY_FILEPATH = HOME + "/.history"

STYLE=Style.from_dict(
    {
        "username": "#aaaaaa bold",
        "path": "#ffffff bold",
        #"branch": "bg:#666666",
        #"branch exclamation-mark": "#ff0000",
        #"env": "bg:#666666 bold",
        #"left-part": "bg:#444444",
        #"right-part": "bg:#444444",
        #"padding": "bg:#444444",
        "wallet": "#0476D0"
    }
)

def now():
    return datetime.now()

def load_history():
    try:
        with open(HISTORY_FILEPATH, 'rb') as f:
            history = pickle.load(f)
            f.close()
            return history
    except Exception as e:
        return []

def dump_history(history):
    with open(HISTORY_FILEPATH, 'wb') as f:
        pickle.dump(history, f)
        f.close()

def get_last_timestamp_from(history):
    if history != []:
        last_converstation = history[-1]
        if last_converstation:
            last_utterance = last_converstation[-1]
            if last_utterance:
                last_timestamp = last_utterance.get('timestamp')
                return last_timestamp
    
    last_timestamp = None
    return last_timestamp

def no_current_conversation_from(history):
    number_of_minutes_afterwhich_the_last_conversation_is_no_longer_the_current_one_anymore = 3
    last_timestamp = get_last_timestamp_from(history)
    if last_timestamp != None:
        n = now()
        if ( ( n - last_timestamp ).total_seconds() / 60.0 ) < number_of_minutes_afterwhich_the_last_conversation_is_no_longer_the_current_one_anymore:
            return False
    return True

def get_current_conversation_from(history):
    if no_current_conversation_from(history):
        is_created = True
        current_conversation = []
    else:
        is_created = False
        current_conversation = history[-1]
    return current_conversation, is_created

def save_conversation(conversation, history, is_created=True):
    if is_created:
        history.append(conversation)
    else:
        history[-1] = conversation
    dump_history(history)

def journalize(utterance, timestamp=None, character="assistant", context=dict(os.environ)):
    try:
        if timestamp == None:
            timestamp = now()
        
        journal_entry = {
            'timestamp': timestamp,
            'utterance': utterance,
            'character': character,
            'context': context
        }
        history = load_history() # [ #this is a list of all conversations
        current_conversation, is_created = get_current_conversation_from(history) # [ #this is a list of utterances inside a conversation
        current_conversation.append(journal_entry)
        CONV.append(journal_entry)
        save_conversation(current_conversation, history, is_created=is_created)
    except Exception as e:
        print("Error in journalize")
        print(e)

def fetch_conv_from_history():
    history = load_history() # [ #this is a list of all conversations
    current_conversation, is_created = get_current_conversation_from(history) # [ #this is a list of utterances inside a conversation
    return current_conversation

def centered(string_lines):
    total_width = WIDTH #get_app().output.get_size().columns
    centered_string_lines = ""

    for l in string_lines.split("\n"):
        centered_string_lines += l.center(total_width) + "\n"
 
    return centered_string_lines

def right_aligned(string_lines):
    total_width = WIDTH #get_app().output.get_size().columns
    centered_string_lines = ""

    for l in string_lines.split("\n"):
        centered_string_lines += l.rjust(int(total_width)) + "\n"
 
    return centered_string_lines

def print_banner():
    clear
    for l in HEADLINE.split("\n"):
        print(centered(l), end="")
    print("\n")

def user_say(utterance):
    to_print = "\t%s" % utterance
    print("")
    print_formatted_text(HTML('<grey>'+ to_print + '</grey>'))
    CONV.append(to_print)

def agent_say(utterance):
    to_print = "\t%s\n" % "\n\n \t".join(utterance.split('\n'))
    print("")
    print_formatted_text(HTML('<orange>'+ to_print + '</orange>'))
    CONV.append(to_print)

def print_history():
    print_banner()
    utterances = fetch_conv_from_history()
    for u in utterances:
        if u.get('character') == "assistant":
            if u.get('utterance'):
                agent_say(u.get('utterance'))
        else:
            if u.get('utterance'):
                user_say(u.get('utterance'))

def get_prompt() -> HTML:
    """
    Build the prompt dynamically every time its rendered.
    """
    keybar = HTML(
        "<darkgrey>        [Q]uit | You can now type something</darkgrey>"
    )
    left_part = HTML(
        "<left-part>"
        "<env>          %s</env> "
        "<path>%s</path>"
        "</left-part>"
    ) % ("", PWD.replace("/home/%s" % USERNAME, " "),)
    right_part = HTML(
        "<right-part> "
        #"<branch> \uF489 <exclamation-mark>\uE20E</exclamation-mark> </branch> "
        " <wallet>\uF219  %s</wallet> "
        " <username>%s        </username> "
        "</right-part>"
    ) % ("0.00", USERNAME)

    used_width = sum(
        [
            fragment_list_width(to_formatted_text(left_part)),
            fragment_list_width(to_formatted_text(right_part)),
        ]
    )

    total_width = WIDTH
    padding_size = total_width - used_width

    padding = HTML("<padding>%s</padding>") % (" " * padding_size,)
    
    return merge_formatted_text([keybar, "\n", left_part, padding, right_part, "\n", "        "])


def prompt() -> str:
    try:
        set_title(AGENT_NAME)

        history = FileHistory(filename=HOME+"/.assistant/history.pkl")

        session = PromptSession(
            history=history,
            auto_suggest=AutoSuggestFromHistory(),
            enable_history_search=True,
            enable_system_prompt=True,
            style=STYLE
        )

        completer_list = []
        completer_meta_dict = {}
        intent_map = {}


        completer = FuzzyWordCompleter(
            completer_list,
            meta_dict=completer_meta_dict,
            #ignore_case=True,
        )

        
    except Exception as e:
        print("/!\ Exception code : 1")
        raise e

    try:
        return session.prompt(
                get_prompt,
                refresh_interval=2,
                completer=completer,
                complete_style=CompleteStyle.READLINE_LIKE
            )
    except KeyboardInterrupt:
        # Ctrl-C pressed. Try again.
        return

    except Exception as e:
        print("/!\ Exception code : 2")
        raise e

def main(ARGS):
    try:
        if ARGS.host:
            HOST = ARGS.host
        if ARGS.port:
            PORT = ARGS.port
        if ARGS.interactive:
            # > assistant -i [ ]
            _interactive = True
        else:
            _interactive = False

        if ARGS.version:
            _text = [
                "Vous utilisez Assistant version " + str(__version__) + ".",
            ]
            _show_version = True
            _enable_interpretation = True
            _disable_interpretation = False
            _no_newline = False
            for _t in _text:
                print(_t)
            
            return __version__

        elif ARGS.command:
            # > assistant [ -c 'command' ]
            # add command to history
            journalize(ARGS.command, character=LOGNAME)
            # answer command
            
        elif ARGS.standard_input:
            # > echo "command" | assistant -s
            print("Standard input is not yet accepted")
        elif ARGS.script2exec:
            # > assistant ( [ script [ args ... ] ] | [ COMMAND [...] ] )
            # if script is valid script?
                # answer script with arguments
            # else
                # answer script with arguments as command
            pass
        else:
            # > assistant
            # Start an interactive assistant session
            print_banner()
            #agent_say(GREETINGS)
            try:
                while True:
                    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    s.connect((HOST, PORT))
                    query = prompt()
                    journalize(query, character=USERNAME)
                    if query in ['clear', 'cls', 'clear all', 'clear screen']:
                        history = load_history()
                        conversation = []
                        save_conversation(conversation, history, is_created=False)
                        clear()
                        print_banner()
                    elif query not in ['stop', 'exit', 'quit', 'q', 'Q', None]:
                        #user_say(query)
                        req = {
                            'query': str(query),
                            'lang':'en',
                            'spoken': False,
                            'credential': "anymous"
                            }
                        req_b = json.dumps(req).encode('utf-8', 'ignore')
                        s.send(req_b)
                        r = json.loads(s.recv(1024))
                        s.close()
                        response = r.get('answer', None)
                        if response:
                            journalize(response, character="assistant")
                            agent_say(response)
                    else:
                        return
            
            except KeyboardInterrupt as q:
                return
            
            except Exception as e:
                print("Error while interactive session")
                raise e
            

    except Exception as err:
        print("Error in main")
        raise err


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description="Bash? Never eared of it.")

    parser.add_argument('-c', '--command', type=str, help="Give assistant a command")
    parser.add_argument('-H', '--host', type=str, help="Answer server address", default="localhost")
    parser.add_argument('-p', '--port', type=int, help="Answer server port", default=15555)
    parser.add_argument('-i', '--interactive', action="store_true", help="Start an interactive assistant session")
    parser.add_argument('-s', '--standard-input', action="store_true", help="Force assistant to read commands from the standard input. If the -s flag is not present and an argument is given, the first argument is taken to be the pathname of a script to execute")
    parser.add_argument('-v', '--version', action='store_true', help="output version information and exit")
    
    # This is really what we need.
    parser.add_argument('script2exec', type=str, help="Tell assistant to run a script with arguments, if first parameter is not a valid script execute as command with arguments", nargs="*")

    ARGS = parser.parse_args()
    try:
        main(ARGS)
    except KeyboardInterrupt:
        exit
