from prompt_toolkit.completion import WordCompleter

from assistant.vocabulary import Vocabulary

vocab_list = Vocabulary().word_list

word_completer = WordCompleter(
	vocab_list,
	ignore_case=True,
)