#! /usr/bin/env python3.8
from xonsh import main as xmain
from xonsh.main import XonshMode
from xonsh.platform import HAS_PYGMENTS, ON_WINDOWS
from xonsh.jobs import ignore_sigtstp
from xonsh.events import events
from xonsh.tools import display_error_message, print_color, to_bool_or_int
from xonsh.codecache import run_code_with_cache, run_script_with_cache
#from prompt_toolkit.shortcuts import set_title
#from prompt_toolkit.filters import Condition, has_selection

import os, sys
import signal
#from xonsh.built_ins import XonshSession, load_builtins as XSH
from assistant.ptk_shell import shell
import argparse

#from assistant.application import AssistantInteractiveApplication
from assistant.history import XonshJsonHistory

HEADLINE = """


    ___              _      __              __ 
   /   |  __________(_)____/ /_____ _____  / /_
  / /| | / ___/ ___/ / ___/ __/ __ `/ __ \/ __/
 / ___ |(__  |__  ) (__  ) /_/ /_/ / / / / /_  
/_/  |_/____/____/_/____/\__/\__,_/_/ /_/\__/  
"""

def main(argv=None):
    #xmain.setup()
    #print(builtins.__xonsh__.shell)
    args = xmain.premain(argv)
    __xonsh__.shell.shell = shell.AssistantShell(execer=__xonsh__.shell.execer, ctx=__xonsh__.shell.ctx)
    sys.exit(main_assistant(args))
    #realshell = builtins.__xonsh__.shell
    #import aish.shell
    #return main_aish(args)
    ##except Exception as err:
    ##    _failback_to_other_shells(args, err)


def main_assistant(args):
    """Main entry point for assistant; replaces xonsh.main.main_xonsh"""
    if not ON_WINDOWS:
        def func_sig_ttin_ttou(n, f):
            pass
        signal.signal(signal.SIGTTIN, func_sig_ttin_ttou)
        signal.signal(signal.SIGTTOU, func_sig_ttin_ttou)

    events.on_post_init.fire()

    env = __xonsh__.env
    shell = __xonsh__.shell
    
    env['XONSH_CAPTURE_ALWAYS'] = True
    env['XONSH_STORE_STDOUT'] = True
    env['XONSH_HISTORY_BACKEND'] = XonshJsonHistory

    env['USERNAME'] = env.get('USERNAME', os.environ.get('USERNAME', 'Unknown'))
    env['LOGNAME'] = env.get('LOGNAME', os.environ.get('LOGNAME', 'anymus'))
    env['HOME'] = "/home/%s" % env.get('USERNAME')
    env['PWD'] = os.environ.get('PWD', env.get('HOME'))
    env['ASSISTANT_PATH'] = env.get('HOME') + "/.assistant"
    env['SETTINGS_PATH'] = env.get('ASSISTANT_PATH')[0] + "/settings.tml"
    env['I18N'], env['L10N'] = (x for x in env.get('LANG', os.environ.get('LANG', "en_EN.UTF-8")).split(".")[0].split("_"))
    env['ASSISTANT_NLP_HOST'] = env.get('ASSISTANT_NLP_HOST', os.environ.get('ASSISTANT_NLP_HOST', 'localhost'))
    env['ASSISTANT_NLP_PORT'] = env.get('ASSISTANT_NLP_PORT', os.environ.get('ASSISTANT_NLP_PORT', '5005'))
    env['ASSISTANT_ACTION_HOST'] = env.get('ASSISTANT_ACTION_HOST', os.environ.get('ASSISTANT_ACTION_HOST', 'localhost'))
    env['ASSISTANT_ACTION_PORT'] = env.get('ASSISTANT_ACTION_PORT', os.environ.get('ASSISTANT_ACTION_PORT', '5055'))
    #env['XONSH_DATA_DIR'] = os.environ.get('XONSH_DATA_DIR', f'{HOME}/.local/share/xonsh')
    
    history = __xonsh__.history

    exit_code = 0

    #if shell and not env["XONSH_INTERACTIVE"]:
        #shell.ctx.update({"exit": sys.exit})

    # store a sys.exc_info() tuple to record any exception that might occur in the user code that we are about to execute
    # if this does not change, no exceptions were thrown. Otherwise, print a traceback that does not expose xonsh internals
    exc_info = None, None, None
    
    try:
        if args.mode == XonshMode.interactive:
            # enter the shell
            
            try:
                wxh = os.get_terminal_size()
                env['is_terminal_simated'] = False
                env["XONSH_INTERACTIVE"] = True # Setted again here because it is possible to call main_assistant() without calling premain(), namely in the tests.
                env['WIDTH'] = int(wxh.columns)
                env['HEIGTH'] = int(wxh.lines)
            except OSError as ose:
                print("You asked for an interactive session, yet your terminal has no size according to your OS:")
                raise ose
                exit(ose.exit_code)
            
            ignore_sigtstp()
            # if (
            #       env['XONSH_INTERACTIVE'] 
            #       and not any(os.path.isfile(i) for i in env['XONSHRC'])
            #       and not any(os.path.isdir(i) for i in env["XONSHRC_DIR"])
            #    ):
            #    pass
            #    print_welcome_screen()
            events.on_pre_cmdloop.fire()
            try:
                shell.shell.cmdloop()
                # set_title("Assistant")
                # app = AssistantInteractiveApplication(
                #     full_screen=True,
                #     mouse_support=True
                #     )
                
                # from assistant import bindings
                
                # @Condition
                # def buffer_has_focus():
                #     if not app.state.active_menu_state and app.layout.buffer_has_focus:
                #         return True
                #     return False

                # @bindings.bindings.add('c-m', filter=buffer_has_focus)  # [Enter]
                # def _(event):
                #     " Those keys play multiple roles trought the UI. "

                #     prompt_buffer = event.app.layout.current_buffer

                #     data = prompt_buffer.text

                #     shell.interpret_command(data)
                    
                #     prompt_buffer.reset(append_to_history=True)

                # app.run()
            finally:
                events.on_post_cmdloop.fire()
        elif args.mode == XonshMode.single_command:
            # run a single command and exit
            run_code_with_cache(args.command.lstrip(), shell.execer, glb=shell.ctx, mode='single')
            if history is not None and history.last_cmd_rtn is not None:
                exit_code = history.last_cmd_rtn
        elif args.mode == XonshMode.script_from_file:
            # run a script contained in a file
            path = os.path.abspath(os.path.expanduser(args.file))
            if os.path.isfile(path):
                sys.argv = [args.file] + args.args
                env['ARGS'] = sys.argv[:]  # $ARGS is not sys.argv
                env['XONSH_SOURCE'] = path
                shell.ctx.update({'__file__': args.file, '__name__': '__main__'})
                exc_info = run_script_with_cache(args.file, shell.execer, glb=shell.ctx,
                                      loc=None, mode='exec')
            else:
            # interpret as command instead
            #    print('xonsh: {0}: No such file or directory.'.format(args.file))
                command = f"{str(args.file)} {' '.join(args.args)}"
                exc_info = run_code_with_cache(command, shell.execer, glb=shell.ctx, loc=None,
                                mode='exec')
        elif args.mode == XonshMode.script_from_stdin:
            # run a script given on stdin
            code = sys.stdin.read()
            exc_info = run_code_with_cache(code, shell.execer, glb=shell.ctx, loc=None,
                                mode='exec')
    except SyntaxError:
        exit_code = 1
        debug_level = env.get("XONSH_DEBUG", 0)
        if debug_level == 0:
            # print error without tracktrace
            display_error_message(sys.exc_info())
        else:
            # pass error to finally clause
            exc_info = sys.exc_info()
    finally:
        if exc_info != (None, None, None):
            err_type, err, _ = exc_info
            if err_type is SystemExit:
                raise err
            else:
                traceback.print_exception(*exc_info)
                exit_code = 1
        events.on_exit.fire()
        xmain.postmain(args)
    return exit_code


def setup(
    ctx=None,
    shell_type="none",
    env=(("RAISE_SUBPROC_ERROR", True),),
    aliases=(),
    xontribs=(),
    threadable_predictors=(),
):
    """Starts up a new xonsh shell. Calling this in function in another
    packages ``__init__.py`` will allow xonsh to be fully used in the
    package in headless or headed mode. This function is primarily indended to
    make starting up xonsh for 3rd party packages easier.
    Here is example of using this at the top of an ``__init__.py``::
        from xonsh.main import setup
        setup()
        del setup
    Parameters
    ----------
    ctx : dict-like or None, optional
        The xonsh context to start with. If None, an empty dictionary
        is provided.
    shell_type : str, optional
        The type of shell to start. By default this is 'none', indicating
        we should start in headless mode.
    env : dict-like, optional
        Environment to update the current environment with after the shell
        has been initialized.
    aliases : dict-like, optional
        Aliases to add after the shell has been initialized.
    xontribs : iterable of str, optional
        Xontrib names to load.
    threadable_predictors : dict-like, optional
        Threadable predictors to start up with. These overide the defaults.
    """
    ctx = {} if ctx is None else ctx
    # setup xonsh ctx and execer
    if not hasattr(builtins, "__xonsh__"):
        execer = Execer(filename="<stdin>")
        __xonsh__.load(ctx=ctx, execer=execer)
        __xonsh__.shell = shell.AssistantShell(execer, ctx=ctx, shell_type=shell_type)
    __xonsh__.env.update(env)
    install_import_hooks(__xonsh__.execer)
    __xonsh__.aliases.update(aliases)
    if xontribs:
        xontribs_load(xontribs)
    tp = XSH.commands_cache.threadable_predictors
    tp.update(threadable_predictors)
