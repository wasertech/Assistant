import json
import re

from langchain.agents import AgentOutputParser
from langchain.agents.conversational_chat.prompt import FORMAT_INSTRUCTIONS
from langchain.output_parsers.json import parse_json_markdown as _parse_jsonmd
from langchain.schema import AgentAction, AgentFinish

from json.decoder import JSONDecodeError


def parse_json(json_string: str) -> dict:
    """
    Parse a JSON dict from a string.

    Args:
        json_string: The string.

    Returns:
        The parsed JSON object as a Python dictionary.
    """
    json_str = json_string
    
    # Strip whitespace and newlines from the start and end
    json_str = json_str.strip()

    # handle newlines and other special characters inside the returned value
    # json_str = _custom_parser(json_str)

    # Parse the JSON string into a Python dictionary
    parsed = json.loads(json_str)

    return parsed

class JsonOutputParser(AgentOutputParser):
    def get_format_instructions(self) -> str:
        return FORMAT_INSTRUCTIONS

    def parse(self, text: str) -> AgentAction | AgentFinish:
        _text = self.handle_model_specifics(text)
        # print(_text)
        try:
            # this will work IF the text is a valid JSON with action and action_input
            response = parse_json(_text)
            action, action_input = response["function"], response["parameters"]
            # print(f"Detected Aciton: {action} with input: {action_input}")
            if action.lower().replace(" ", "_") == "final_answer":
                # print("Final Answer:")
                # this means the agent is finished so we call AgentFinish
                return AgentFinish({"output": action_input['answer']}, _text)
            else:
                # print(f"Running action {action} with input {action_input}.")
                # otherwise the agent wants to use an action, so we call AgentAction
                return AgentAction(action, action_input, _text)
        
        except (json.decoder.JSONDecodeError, Exception) as e:
            # print(f"{response=}")
            # print(f"{_text=}")
            return AgentFinish({"output": _text}, str(e) + "\n" + _text)

    def handle_model_specifics(self, model_output: str) -> str:
        """
        Remove special tokens from the given output and perform any necessary pre-processing steps.
        """
        #model_output = model_output.split("\n\n### ")[0]
        # model_output = model_output.split("<s>[INST]")[0]
        # model_output = model_output.split("</s>")[0]
        # model_output = model_output.replace(
        #     "```\n\n```", "```</s> | <s>[INST] This hallucination will be discarded [/INST] ```"
        #     ).split(" | ")[0].removesuffix('<s>')
        # model_output = model_output.split("[/INST]")[0].strip()
        # model_output = model_output.split("[INST]")[0].strip()
        #text = text.replace("""</s>""", "")
        # text = text.replace("\n", '')
        # text = text.replace("\t", '')
        # text = text.replace("\r", '')
        # text = text.replace(" ", '')
        # text = text.replace("```json", '')
        # text = text.replace("```", '')
        # model_output = model_output.strip("\n")
        return model_output.strip("\n").removesuffix("<|im_stop|>")

    @property
    def _type(self) -> str:
        return "conversational_chat"

if __name__ == "__main__":
    text = """```json
{"action": "Final Answer",
 "action_input": "Je suis Assistant, un assistant intelligent. Je suis là pour vous aider avec vos questions et vos besoins. Je suis programmé pour être poli, respectueux et efficace. Je suis à votre disposition pour vous aider dans vos projets et vos activités. Je suis heureux de vous aider dans n'importe quelle situation.",
 "observation": "User has seen this message."                                     
 }
```"""
    response = parse_json_markdown(text)
    action, action_input = response["action"], response["action_input"]
    if response.get("observation"):
        observation = response["observation"]
    else:
        observation = None
    
    print(f"{action=}")
    print(f"{action_input=}")
    print(f"{observation=}")