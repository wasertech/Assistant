from langchain.tools import Tool, BaseTool
# from langchain.utilities import PythonREPL

from xonsh.built_ins import XSH

from assistant.execer import execute_user_input
from rich.markdown import Markdown

#python_repl = PythonREPL()

class PythonTool(BaseTool):
    name = "Python"
    description = "useful when you need to use logic in your answer. Input must be valid python code."
    
    def _run(self, input: str, **kwargs):
        try:
            shell = XSH.shell.shell
            shell.kernel_interface.spinner.info(f"Executing python command: {input}")
            output = execute_user_input(input)
            if output:
                shell.log_response(Markdown(output))
        except Exception as e:
            print(f"Executing python command: {input}")
            output = execute_user_input(input)
            if output:
                print(output)
                return output
        return output or ""
    
    async def _arun(self):
        pass

python = PythonTool()

def get_tool():
    return [
        Tool(
            name="Python",
            func=python.run,
            description="useful when you need to use logic in your answer. Input must be valid python code."
            )
        ]