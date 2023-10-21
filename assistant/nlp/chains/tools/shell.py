import sys
from langchain.tools import Tool, BaseTool
# from langchain.utilities import BashProcess

from prompt_toolkit.shortcuts import clear
from xonsh.built_ins import XSH

from rich.markdown import Markdown

from assistant.execer import user_input_match_builtin_commands, os_system_user_input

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
            output = shell.xexec(input)
            if output:
                shell.log_response(Markdown(output))
        except Exception as e:
            print(f"Executing shell command: {input}")
            output = user_input_match_builtin_commands(input)
            if output:
                print(output)
                return output
            output = os_system_user_input(input)
            if output:
                print(output)
        return output or ""
    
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
