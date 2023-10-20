import requests
import json

from typing import List
from prompt_toolkit.completion import Completion, Completer
from prompt_toolkit.document import Document

class AssistantCompleter(Completer):

	def format_query(self, query):
		formatted_query = f"""<s>[INST] {query}"""

		return formatted_query
	
	def send_request(self, query, host="localhost", port="5085", n: int = 5, max_tokens: int = 16, stream: bool = False, stop: List[str] | None = ["[/INST]", "</s>"]):
		try:
			headers = {'User-Agent': 'completer'}
			payload = { 
				'prompt': query,
				'use_beam_search': True,
				'n': 5,
				'temperature': 0,
				"max_tokens": max_tokens,
				"stream": stream,
				"stop": stop
				}
			r = requests.post(f"http://{host}:{port}/generate", json=payload, headers=headers)
			if r.status_code == 200:
				rj =  r.json() # json.loads(r.content)
				if rj:
					return self.format_completions(rj.get('text', []))
			else:
				raise Exception(r)
		except (ConnectionError) as e:
			return []
		except Exception as e:
			raise e
			return []

	def format_completion(self, completion: str):
		
		formatted_completion = completion
		formatted_completion = formatted_completion.split("</s>")[0]
		formatted_completion = formatted_completion.split("[/INST]")[0]
		formatted_completion = formatted_completion.strip()
		return formatted_completion

	def format_completions(self, completions: List[str]):
		return [self.format_completion(completion) for completion in completions]

	def predict_next_words(self, current_words, host="localhost", port="5085"):
		query = self.format_query(current_words)
		return self.send_request(query, host, port)

	def get_completions(self, document, complete_event):
		word_before_cursor = document.get_word_before_cursor()
		for word in self.predict_next_words(word_before_cursor):
			yield Completion(word, -len(word_before_cursor))


# word_completer = AssistantCompleter()