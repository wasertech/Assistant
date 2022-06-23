import sys, os
import asyncio
#from man_explain import print_man_page_explan

#print("Preparing shell...")
sys.path.insert(0, os.path.abspath('..'))
from typing import Tuple, Sequence, Optional
from xonsh.ptk_shell.shell import PromptToolkitShell
from xonsh.execer import Execer
from xonsh.tools import XonshError
import builtins
#from assistant.execution_classifier import ExecutionClassifier
from assistant.nlp.rasa_api import AgentRasaInterface
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
from prompt_toolkit.shortcuts import clear
import assistant.execer
from assistant.parser import AssistantParser
from assistant.strformat_utils import get_highlighted_text, get_only_text_in_intervals
from terminaltables import SingleTable
import colorama
import math

builtin_dict = {}
exit_please = ["exit", "quit", ":q", "Q", "q", "exit()", "quit()", "stop", "stop()", "terminate"]

class AssistantShell(PromptToolkitShell):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)

        self.parser = AssistantParser()
        #print("Loading model...")
        #print("(NOTE, this currently super inefficient and takes quite a while.\n"
        #      " It could be optimized a lot).")
        self.language = builtins.__xonsh__.env.get('I18N', "en")
        self.kernel_interface = AgentRasaInterface("/share/assistant/models/NLU/{self.language}")
        #self.exec_classifier = ExecutionClassifier()
        self.exec_function = assistant.execer.execute
        #print("model loaded.")

    def pyexec(self, code):
        # Some very dangerous code here.
        try:
            exec('global __pyexec_global__; __pyexec_global__ = %s' % code)
            global __pyexec_global__
            return f"{__pyexec_global__}\n"
        except (
            SyntaxError,
            OverflowError,
            ValueError,
            NameError,
            Exception
        ) as error:
            return None

    def xexec(self, parsed_code):
        # Some very dangerous code here.
        # try:
        #     execx('global __pyexec_global__; __pyexec_global__ = %s' % code)
        #     global __xexec_global__
        #     return f"{__xexec_global__}\n"
        # except (
        #     XonshError,
        #     SyntaxError,
        #     OverflowError,
        #     ValueError,
        #     NameError,
        #     Exception
        # ) as error:
        return self.exec_function(parsed_code)

    def interpret_command(self, command: str):
        parse = self.parser.parse(command)
        response = None

        #exec_type = self.exec_classifier.classify_string(parse)
        try:
            #if exec_type.run_through_model: # not a valid shell we need nlp server
            if self.kernel_interface.is_nlp_server_up():
                if self.kernel_interface.is_action_server_up():
                    upr = self.kernel_interface.interpret_nlp(command).unparse
                    if upr:
                        response = str(upr) + "\n"
                    else:
                        response = self.pyexec(command) or self.xexec(parse) or None
                else:
                    upr = self.kernel_interface.interpret_nlp(command).unparse
                    if upr:
                        response = "[W] Action Server for NLP is down!\n" + str(upr) + "\n"
                    else:
                        response = f"[W] Action Server for NLP is down!\n{self.pyexec(command) or self.xexec(parse) or ''}\n"
            else:
                response = f"Assistant: Both the NLP and the action server are unreachable.\nType:\n\tsystemctl enable --now rasa.{builtins.__xonsh__.env.get('I18N', 'en')} rasa.actions\nTo enable them.\n{self.pyexec(command) or self.xexec(parse) or ''}"
            #else: # valid xonsh command
            #    ef = self.exec_function(parse)
            #    if not ef.endswith("\n") and command != "clear":
            #        ef = f"{ef}\n"
            #    return ef.replace("\n\n", "\n")
        except Exception as e:
            if builtins.__xonsh__.env.get('DEBUG', False):
                raise e
            else:
                raise e
                response = str(e) + "\n"
        
        return response

    def cmdloop(self, intro=None):
        """Enters a loop that reads and execute input from user."""
        if intro:
            print(intro)
        auto_suggest = AutoSuggestFromHistory()
        while not __xonsh__.exit:
            try:
                line = self.singleline(auto_suggest=auto_suggest)
                #parse = self.parser.parse(line)
                #if parse.was_error:
                #    continue
                if not line:
                    self.emptyline()
                elif line in exit_please:
                    e = self.kernel_interface.nlp_intent_exit()
                    if e:
                        print(e)
                    __xonsh__.exit = True
                    break
                elif line == "clear":
                    clear()
                else:
                    r = self.interpret_command(line)
                    if r and r != "None":
                        print(r, end='')
                #if not line:
                #    self.emptyline()
                #else:
                #    line = self.precmd(line)
                #    self.default(line)
            except (KeyboardInterrupt, SystemExit):
                self.reset_buffer()
                #print('Use allowed "exit words" to leave the shell.', file=sys.stderr)
                #print(exit_please)
            except EOFError:
                if __xonsh__.env.get("IGNOREEOF"):
                    print('Use allowed "exit words" to leave the shell.', file=sys.stderr)
                    print(exit_please)
                else:
                    break


