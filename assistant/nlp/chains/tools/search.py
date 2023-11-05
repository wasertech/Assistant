from langchain.tools import Tool, BaseTool, DuckDuckGoSearchRun

from xonsh.built_ins import XSH
from rich.markdown import Markdown

class SearchTool(BaseTool):
    name = "Search"
    description = "useful when you need more context to answer a question; you should use targeted search terms"
    engine = DuckDuckGoSearchRun()
    
    def _run(self, input: str, **kwargs):
        try:
            shell = XSH.shell.shell
            shell.kernel_interface.spinner.info(f"Searching the Web for: {input}")
            # TODO: get answer here and print it and return it instead.
            output = self.engine.run(input)
#             if output:
#                 shell.log_response(Markdown(f"""```text
# {output}
# ```"""))
        except Exception as e:
            print(f"Searching the Web for: {input}")
            output = self.engine.run(input)
            # TODO: get answer here and print it and return it instead.
            # if output:
            #     print(output)
        return output or ""
    
    async def _arun(self):
        pass

def get_tool():
    search = SearchTool()
    return [
            Tool(
                name="Search",
                func=search.run,
                description="useful when you need more context to answer a question; you should use targeted search terms"
                ),
            ]