#from xonsh.built_ins import XSH

import builtins
import subprocess

from xonsh.built_ins import XSH

from assistant.parser import ParseResult


def _convert_to_xonsh_subproc_string(parse : ParseResult):
    out = [[]]
    WORDS_THAT_SHOULD_BE_ALONE = ('|', '>>', '>', '<', '<<', '&&', '||')
    for word in parse.words:
        if word in WORDS_THAT_SHOULD_BE_ALONE:
            out.append(word)
            out.append([])
        else:
            out[-1].append(word)
    
    return out


def execute(command: str):
    try:
        out, err = subprocess.Popen(command.split(), stdout=subprocess.PIPE, stderr=subprocess.PIPE).communicate()
        r = out.decode("utf-8")
        e = err.decode("utf-8")
        if r and not e:
            return str(r)
    except FileNotFoundError:
        return None
    except Exception as e:
        raise e
        return None #f"{e}"
