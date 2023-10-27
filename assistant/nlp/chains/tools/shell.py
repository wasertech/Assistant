import sys
import subprocess
from io import StringIO
from contextlib import redirect_stderr, redirect_stdout 
from langchain.tools import Tool, BaseTool
# from langchain.utilities import BashProcess

from prompt_toolkit.shortcuts import clear
from xonsh.built_ins import XSH

from rich.markdown import Markdown

from assistant.codecache import run_code_with_cache

ASSISTANT = "Assistant"

def exit_shell(tool_input: str | dict,
    verbose: bool | None = None,
    start_color: str | None = "green",
    color: str | None = "green",
    callbacks = None,
    **kwargs):
    #spinner.stop()
    if hasattr(XSH.shell.shell, 'kernel_interface'):
        if hasattr(XSH.shell.shell.kernel_interface, "spinner"):
            XSH.shell.shell.kernel_interface.spinner.info(f"Exiting shell...")
            XSH.shell.shell.kernel_interface.spinner.stop()
    if tool_input and tool_input != "None": XSH.shell.shell.log_response(Markdown(tool_input))
    sys.exit(0)

class ClearScreenTool(BaseTool):
    name = "Clear"
    description = "useful when you need to clear the screen or start a fresh conversation. Don't forget to say something nice."
    
    def _run(self, input: str, **kwargs):
        #spinner.stop()
        try:
            shell = XSH.shell.shell
            if hasattr(shell, 'kernel_interface'):
                if hasattr(shell.kernel_interface, "spinner"):
                    shell.kernel_interface.spinner.info(f"Clearning screen...")
                    shell.kernel_interface.spinner.stop()
            clear()
            if input and input != "None": shell.log_response(Markdown(input))
        except Exception as e:
            print(f"Clearning screen...")
            clear()
            if input and input != "None": print(input)
    
    async def _arun(self):
        #spinner.stop()
        clear()

class ShellTool(BaseTool):
    name = "Shell"
    description = "useful when you need to use the system to achieve something; input must be valid bash code"

    def _run(self, input: str, **kwargs):
        # input_parse = XSH.shell.shell.parser.parse(input)
        try:
            shell = XSH.shell.shell
            shell.kernel_interface.spinner.info(f"Executing shell command: {input}")
            output = []
            with StringIO() as stdout_buf, \
            StringIO() as stderr_buf, \
            redirect_stdout(stdout_buf), \
            redirect_stderr(stderr_buf):
                exc_info = run_code_with_cache(input + "\n", display_filename="<xonsh-stdin>", execer=shell.execer, glb=shell.ctx, mode='single')
                stdout, stderr = stdout_buf.getvalue(), stderr_buf.getvalue()
            if exc_info != (None, None, None):
                output.append(str(exc_info[1]).strip())
            if stdout != "":
                output.append(stdout.strip())
            if stderr != "":
                output.append(stderr.strip())
        except Exception as e:
            # print(str(e).strip())
            output.append(str(e).strip())
        return "\n".join(output) if output != [] else subprocess.run(input, shell=True, capture_output=True).stdout.decode("utf-8")
    
    async def _arun(self):
        #spinner.stop()
        pass

def get_tool():
    # persistent_process = BashProcess(persistent=True)
    shell = ShellTool()
    clear_tool = ClearScreenTool()
    return [
            Tool(
                name="Shell",
                func=shell.run,
                description="useful when you need to use the system to achieve something; input must be valid bash code.",
            ),
            Tool(
                name="Exit",
                func=exit_shell,
                description="useful when you need to exit the shell or stop the conversation, dont forget to tell the user that you can't wait for your next conversation first.",
            ),
            Tool(
                name="Clear",
                func=clear_tool.run,
                description="useful when you need to clear the screen or start a fresh conversation. Don't forget to say something nice.",
            ),
        ]
