import sys, os

#from man_explain import print_man_page_explan

#print("Preparing shell...")
sys.path.insert(0, os.path.abspath('..'))
from typing import Tuple, Sequence, Optional
from xonsh.ptk_shell.shell import PromptToolkitShell
from xonsh.execer import Execer
#from xonsh.built_ins import XSH
import builtins
#from ai_kernel.interfacing.shellinterface import Interface
#from ai_common.parsing.ast_components import ObjectChoiceNode
#from ai_common.parsing.stringparser import UnparseResult
from assistant.execution_classifier import ExecutionClassifier
from assistant.nlp.rasa_api import AgentRasaInterface
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
import assistant.execer
from assistant.parser import BashParser
from assistant.strformat_utils import get_highlighted_text, get_only_text_in_intervals
from terminaltables import SingleTable
import colorama
import math

builtin_dict = {}
exit_please = ["exit", "quit", ":q", "Q", "q", "exit()", "quit()", "terminate"]

PROMPT_CONF_THRESHOLD = 0.8


class AssistantShell(PromptToolkitShell):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)

        self.parser = BashParser()
        #print("Loading model...")
        #print("(NOTE, this currently super inefficient and takes quite a while.\n"
        #      " It could be optimized a lot).")
        self.kernel_interface = AgentRasaInterface("/share/assistant/models/NLU/{I18N}")
        self.exec_classifier = ExecutionClassifier()
        self.exec_function = assistant.execer.execute
        #print("model loaded.")

    def interpret_command(self, command: str):
        parse = self.parser.parse(command)
        response = None

        if not parse.was_error:
            exec_type = self.exec_classifier.classify_string(parse)
            try:
                if exec_type.run_through_model: # not a valid shell we need nlp server
                    if self.kernel_interface.is_nlp_server_up():
                        if self.kernel_interface.is_action_server_up():
                            response = self.kernel_interface.interpret_nlp(command)
                        else:
                            response = self.kernel_interface.interpret_nlp(command) or "[W] Action Server for NLP is down"
                    else:
                        response = "[W] NLP Server is down\n[W] Action Server for NLP is down"
                else: # valid xonsh command
                    response = str(self.exec_function(parse))
            except Exception as e:
                if builtins.__xonsh__.env.get('DEBUG', False):
                    raise e
                else:
                    response = str(e)
        else:
            response = "Error while parsing"
        
        return response
        #self.history.journalize(command, character=LOGNAME)
        #if response:
        #    self.history.journalize(response)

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
                if line in exit_please:
                    __xonsh__.exit = True
                    break
                print(self.interpret_command(line))
                #if not line:
                #    self.emptyline()
                #else:
                #    line = self.precmd(line)
                #    self.default(line)
            except (KeyboardInterrupt, SystemExit):
                self.reset_buffer()
            except EOFError:
                if __xonsh__.env.get("IGNOREEOF"):
                    print('Use "exit" to leave the shell.', file=sys.stderr)
                else:
                    break


