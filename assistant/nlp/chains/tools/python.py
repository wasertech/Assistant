from langchain.tools import Tool, BaseTool
# from langchain.utilities import PythonREPL

from xonsh.built_ins import XSH

#python_repl = PythonREPL()

class PythonTool(BaseTool):
    name = "Python"
    description = "useful when you need to use logic in your answer. Input must be valid python code. You should always use print to output what you need to see."
    
    def _run(self, input: str, **kwargs):
        return XSH.shell.shell.pyexec(input)
    
    async def _arun(self):
        pass

python = PythonTool()

def get_tool():
    return [
        Tool(
            name="Python",
            func=python.run,
            description="useful when you need to use logic in your answer. Input must be valid python code. You should always use print to output what you need to see."
            )
        ]