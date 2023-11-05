import warnings
from langchain.tools import Tool, BaseTool
from langchain.utilities import WikipediaAPIWrapper

from xonsh.built_ins import XSH
from rich.markdown import Markdown

# Filter out the GuessedAtParserWarning warning
warnings.filterwarnings("ignore", category=UserWarning, module='wikipedia')


encyclopedia = WikipediaAPIWrapper()

class WikipediaTool(BaseTool):
    name = "Wikipedia"
    description = "useful when you need to use an encyclopedia to answer a question; input will be used to search on wikipedia"
    

    def _run(self, input: str, **kwargs):
        try:
            shell = XSH.shell.shell
            shell.kernel_interface.spinner.info(f"Searching Wikipedia for: {input}")
            output = encyclopedia.run(f"{input}")
            # TODO: get answer here and print it and return it instead.
            # if output:
            #     shell.log_response(Markdown(output))
        except Exception as e:
            print(f"Searching Wikipedia for: {input}")
            output = encyclopedia.run(input)
            # TODO: get answer here and print it and return it instead.
            # if output:
            #     print(output)
        return output or ""
    
    async def _arun(self):
        pass

def get_tool():
    wiki = WikipediaTool()
    return [
            Tool(
                name="Wikipedia",
                func=wiki.run,
                description="useful when you need to use an encyclopedia to answer a question; input will be used to search on wikipedia"
                )
            ]