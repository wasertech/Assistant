from asyncio.tasks import wait
import os, glob
import sys
import pickle
import yaml
import toml
import json
import csv
import subprocess #psutil
import time
import re
import random
import requests

from pathlib import Path
from halo import Halo
from tqdm import tqdm
from prompt_toolkit.shortcuts import clear, radiolist_dialog, set_title, input_dialog, yes_no_dialog
from prompt_toolkit.styles import Style
from prompt_toolkit.formatted_text.html import HTML
from pydub import AudioSegment
from pydub.playback import play

try:
	from listen import mic
	from listen.STT import utils
except ImportError as e:
	explanation="""
	Install listen using pip:\n
	pip install git+https://gitlab.com/waser-technologies/technologies/pyaudio.git git+https://gitlab.com/waser-technologies/technologies/listen.git\n
	And start the server and wait for the models to load.
	python -m listen.STT.as_service
	You can now retry once you have given access to your microphone.
	"""
	raise ImportError(explanation)

I18N, L10N = utils.I18N, utils.L10N
HOME = os.environ.get('HOME')
USERNAME = utils.USERNAME
ASSISTANT_PATH = utils.ASSISTANT_PATH
STT_SETTINGS_PATH = utils.CONFIG_PATH 
STT_SETTINGS = utils.get_config_or_default()
TRAINER_PATH = os.environ.get('TRAINER_PATH', f"{HOME}/.trainer") if USERNAME != "root" else "/usr/share/trainer"
STYLE = Style.from_dict(
	{
		"window.border": "#FF7600",
		"menu-bar": "bg:#FF7600 #000000",
		"menu-bar.selected-item": "bg:#FFA900 #000000",
		"menu": "bg:#FF7600 #000000",
		"menu.border": "#aaaaaa",
		"window.border shadow": "#52006A",
		"focused  button": "bg:#52006A #FFA900 noinherit",
		# Styling for Dialog widgets.
		"button-bar": "bg:#52006A",
		"status": "bg:#FF7600",
		"shadow": "bg:#52006A",
		'dialog': 'bg:#52006A',
		'dialog frame.label': 'bg:#FF7600 #000000',
		'dialog.body':  'bg:#FF7600 #000000',
		'dialog shadow': 'bg:#52006A',
	}
)

# HISTORY_FILEPATH = HOME + "/.history"

# def load_history():
# 	try:
# 		with open(HISTORY_FILEPATH, 'rb') as f:
# 			history = pickle.load(f)
# 			f.close()
# 			return history
# 	except Exception as e:
# 		return []


def wait_till_ready_to_speak(text: str):
	v = radiolist_dialog(
		values=[
			("rec", "Start recording"),
			("next", "Next utterance"),
		],
		title="Manager:Assistant:Export:STT",
		text=f"Say: {text}",
		cancel_text="Quit",
		ok_text="Confirm",
		style=STYLE
	).run()
	print(f"{USERNAME}: {v if v else 'Quit -> Manager:Assistant:Export:STT'}")
	return v


def is_sentence_admissible_for_stt_training(sentence: str):
	explanation = """
Explanation:
    Determine if the above sentence can be used for training.
    Conditions for rejecting this sentence:
    -    [] Ortograph is incorrect
    -    [] Grammar is incorrect
    -    [] Syntax is incorrect
    -    [] You fear this sentence will hinder training results
    -    [] This sentence does not meet the requirements to be used for training
    If one of those is true, reject this sentence.
    Conditions for this sentence to be used for training:
    -    [] Must not meet any condition to be rejectable
    -    [] Must be pronounceable
    -    [] You agree it could be used either:
            -    in written form in the language model,
            -    or as a transcription of speech in the test set
    All of the above condition must be true for this sentence to be admissible for training.
    Otherwise reject the sentence."""
	v = radiolist_dialog(
		values=[
			("reject", "Flag for rejection"),
			("accept", "Accept for training"),
		],
		title="Manager:Assistant:Export:STT",
		text=f"Sentence: {sentence} {explanation}",
		cancel_text="Quit",
		ok_text="Confirm",
		style=STYLE
	).run()
	print(f"{USERNAME}: {v if v else 'Quit -> Manager:Assistant:Export:STT'}")

	return v

def user_wants_verified_from_answers():
	return yes_no_dialog(
			"Manager:Assistant:Export:STT ? Data Import",
			"Assistant: Do you want to import sentences from our repo of most verified sentences?\n\n{i}: It seams you have not verified any sentence yet.\n   : Importing your jumpstart data is a good idea to spend less time validating sentences.\n\n\n{i}: Checkout the ~/.trainer/helpers directory to see availible data.",
			yes_text="Yes, data shall be imported",
			no_text="No, start from the ground up",
			style=STYLE
		).run()

def user_wants_to_share_reviews():
	return not yes_no_dialog(
			"Manager:Assistant:Export:STT ? Data Export",
			"Assistant: Do you want to share the sentences you verified to our repo?\n\n{i}: It can make it easier next time.\n   : Exporting your data is a good idea to spend less time validating sentences.\n\n\n<a>: https://github.com/wasertech/verified_sentences_stt",
			yes_text="No, don't share my work",
			no_text="Yes, please make it easier next time",
			style=STYLE
		).run()

# def ask_for_github_username(default_value=USERNAME):
# 	return input_dialog(
# 		"Manager:Assistant:Export:STT  ? GitHub Username",
# 		"Assistant: What is your GitHub username?\n\n{i}: Create a free account if you don't have one.\n<a>: https://github.com/join\n",
# 		ok_text="Confirm",
# 		cancel_text="Cancel",
# 		style=STYLE,
# 		default=default_value
# 		).run() or default_value

# def ask_for_github_token():
# 	return input_dialog(
# 		"Manager:Assistant:Export:STT  ? GitHub Access Token",
# 		"Assistant: What is your GitHub Access Token?\n\n{i}: Create a free token if you don't have one.\n<a>: https://github.com/settings/tokens\n",
# 		ok_text="Confirm",
# 		cancel_text="Cancel",
# 		style=STYLE,
# 		).run()

# def ask_for_github_url(default_value="api.github.com"):
# 	return input_dialog(
# 		"Manager:Assistant:Export:STT  ? GitHub API",
# 		"Assistant: What is your GitHub API?\n\n{i}: Either api.github.com (by default) or yourdomain.github.com.\n\n",
# 		ok_text="Confirm",
# 		cancel_text="Cancel",
# 		style=STYLE,
# 		default=default_value
# 		).run() or default_value

# def export_history_stt():
# 	history = load_history()
# 	for c in history:
# 		for u in c:
# 			if u.get('character') != "assistant":
# 				print("Please say:")
# 				utter = u.get('utterance')
# 				print(f"{utter if utter else 'Nothing'}")
# 				if utter and len(utter) > 3:
# 					kp = wait_till_ready_to_speak(utter)
# 					if kp:
# 						if str(kp) == 'rec':
# 							print("recording...")
# 						elif str(kp) == 'next':
# 							print("next.")
# 						else:
# 							print("What?")
# 					else:
# 						return

def set_is_speech_recognition_enabled(is_speech_recognition_enabled: bool):
	fr = open(STT_SETTINGS_PATH, 'r')
	STT_SETTINGS = toml.load(fr)
	fr.close()

	STT_SETTINGS['stt']['is_allowed'] = is_speech_recognition_enabled

	fw = open(STT_SETTINGS_PATH, 'w')
	toml.dump(STT_SETTINGS, fw)
	fw.close()

def read_yaml(yaml_filepath):
	#print(f"Checking {yaml_filepath} for intents")
	with open(yaml_filepath, 'r') as yf:
		yml = yaml.load(yf, Loader=yaml.SafeLoader)
		yf.close()
		return yml
	return None

def read_toml(toml_filepath):
	if os.path.isfile(toml_filepath):
		with open(toml_filepath, 'r') as tf:
			tml = toml.load(tf)
			tf.close()
			return tml
	return None

def save_toml(data, file_path):
	with open(file_path, 'w') as tf:
		toml.dump(data, tf)

def get_nlu_or_none(filepath):
	y = read_yaml(filepath)
	if y:
		n = y.get('nlu', None)
		if n:
			#print(f"Found intent(s) in {filepath}")
			return n
	return None

def load_pickle(filepath, or_else=None):
	if os.path.isfile(filepath):
		with open(filepath, 'rb') as f:
			p = pickle.load(f)
			f.close()
			if p:
				return p
	return or_else

def save_pickle(data, filepath):
	with open(filepath, 'wb') as f:
		pickle.dump(data, f)
		f.close()
	return

def read_json(file_path):
	with open(file_path, 'r') as f:
		return json.load(f)

def save_json(data, file_path):
	with open(file_path, 'w') as f:
		json.dump(data, f)

def download_most_verified_answers(reviews_path=f"{TRAINER_PATH}/STT/helpers/data/reviews.toml"):
	posix_path = Path(reviews_path).parent.as_posix()
	os.system(f"git clone 'https://github.com/wasertech/verified_sentences_stt.git' '{posix_path}' ")
	return reviews_path

def export_verified_intent_examples_to_toml(answers_path):
	bad_apples = [
		"no don\"t want this",
		"[",
		"]",
		# Add more if needed.
		# ""
	]
	answers = read_toml(answers_path) or {}
	verified_intents_examples = load_verified_intents_examples()
	for sentence, vote in verified_intents_examples.items():
		if sentence in bad_apples:
			continue

		try:
			answers[sentence]['true' if vote == True else 'false']+=1
		except KeyError:
			if not answers.get(sentence, False):
				answers[sentence] = {
					'true': 1 if vote == True else 0,
					'false': 1 if vote == False else 0
				}
	os.system(f"cd '{Path(answers_path).parent.as_posix()}' ; git branch develop && git switch develop")
	save_toml(answers, answers_path)
	os.system(f"cd '{Path(answers_path).parent.as_posix()}' ; git add reviews.toml; git commit -m '{USERNAME} has voted' ")

def create_pull_request(local_git_repo_path):
	source = "wasertech/verified_sentences_stt"
	body = f'''
	Assistant: {USERNAME} has authorized me to pull this request.
	'''
	# # POST request API PULL PR
	# pr = repo.create_pull(title=f"{USERNAME} has valided new sentences.", body=body, head="develop", base="main")
	# return pr
	title = f"{USERNAME} has valided new sentences."
	os.system(f"cd {local_git_repo_path} && gh pr create --title '{title}' --body '{body}' ")

def gh_auth_login():
	return os.system("gh auth login")
	
def export_answers():
	# clone verified answer
	answers_path = download_most_verified_answers()
	# export_to_toml to replace clone answers
	export_verified_intent_examples_to_toml(answers_path)
	# push pr
	gh_auth_login()
	create_pull_request(Path(answers_path).parent.as_posix())

def upload_verified_answers():
	export_answers()

def import_reviews(reviews_path):
	# import reviews_path as toml
	reviews = read_toml(reviews_path)
	for sentence, votes in reviews.items():
		false_votecount = votes.get('false', 0)
		true_votecount = votes.get('true', 0)
		if true_votecount + false_votecount < 1:
			# No vote on this sentence yet.
			continue
		elif true_votecount > false_votecount:
			save_verification(sentence)
		elif false_votecount > true_votecount:
			save_verification(sentence, reject=True)
		else:
			# Tie or error dont save this sentence
			continue
	
	return load_pickle(verified_sentences_path, or_else={})

def get_verified_from_reviews(verified_sentences_path):
	# git clone tmp pole repo if exists
	reviews_path = download_most_verified_answers()
	
	return import_reviews(reviews_path)

def load_verified_intents_examples():
	verified_sentences_path = f"{TRAINER_PATH}/STT/helpers/.stt.verified.management"
	empty = {}
	if os.path.isfile(verified_sentences_path):
		ex = load_pickle(verified_sentences_path, or_else=empty)
		return ex
	elif user_wants_verified_from_reviews():
		return get_verified_from_reviews(verified_sentences_path)
		
	return empty

def get_loaded_entities():
	en = load_pickle(f"{TRAINER_PATH}/STT/helpers/.stt.entites.management", or_else={})
	return en

def load_transcribed_intents_examples():
	inex = load_pickle(f"{TRAINER_PATH}/STT/helpers/.stt.export.testset.management", or_else={})
	return inex

def load_domains_lm():
	lm = load_pickle(f"{TRAINER_PATH}/STT/helpers/.stt.export.lm.management", or_else={})
	return lm

def load_test_set():
	ts = load_transcribed_intents_examples()
	return ts

def load_domains_lm():
	lm = load_pickle(f"{TRAINER_PATH}/STT/helpers/.stt.export.lm.management", or_else={})
	return lm

def set_transcribed_intents_examples(transcribed_intents_examples):
	save_pickle(transcribed_intents_examples, f"{TRAINER_PATH}/STT/helpers/.stt.export.testset.management")

def set_verified_intents_examples(verified_intents_examples):
	save_pickle(verified_intents_examples, f"{TRAINER_PATH}/STT/helpers/.stt.verified.management")

def set_loaded_entites(loaded_entites):
	save_pickle(loaded_entites, f"{TRAINER_PATH}/STT/helpers/.stt.entites.management")

def set_test_set(test_set):
	set_transcribed_intents_examples(test_set)

def set_domains_lm(lm):
	save_pickle(lm, f"{TRAINER_PATH}/STT/helpers/.stt.export.lm.management")

def load_entities():
	loaded_entites = get_loaded_entities()	
	return loaded_entites

def save_entity_example(entity_type, entity_example, context):
	loaded_entites = get_loaded_entities()
	loaded_entity_type = loaded_entites.get(entity_type, {})
	loaded_entity_examples = loaded_entity_type.get('examples', [])
	loaded_entity_context = loaded_entity_type.get('context', [])
	
	if context not in loaded_entity_context:
		if not loaded_entity_type:
			loaded_entites[entity_type] = {}
		if not loaded_entity_examples:
			loaded_entites[entity_type]['examples'] = []
		loaded_entites[entity_type]['examples'].append(entity_example)
		if not loaded_entity_context:
			loaded_entites[entity_type]['context'] = []
		loaded_entites[entity_type]['context'].append(context)
		set_loaded_entites(loaded_entites)

def get_nlu_examples():
	intents_examples = []
	data_path = f"{ASSISTANT_PATH}/data/{I18N}/NLU"
	nlu_path = f"{data_path}/nlu"
	Path(nlu_path).mkdir(parents=True, exist_ok=True)
	nlu_files = glob.glob(nlu_path + "/*/*.yml", recursive=True)
	for f in nlu_files:
		nlu = get_nlu_or_none(f)
		if nlu:
			for i in nlu:
				e = i.get('examples', None)
				if e:
					_e = e.replace("- ", ",")
					_e = _e.replace("\n", "")
					_e = _e.split(",")
					if _e:
						for u in _e:
							if not any([
								u.startswith(":"),
								u.startswith("/"),
								u.startswith("."),
								u.startswith("?"),
								u.startswith("!")
							]):
								intents_examples.append(u)
								for matched_entity in re.finditer(
									r'\[([a-zàâçéèêëîïôûùüÿñæœ .-]+)\]\([a-zàâçéèêëîïôûùüÿñæœ .-]+\)',
									u
								):
									# sentence has entity
									matched_entity_raw = matched_entity.group()
									matched_entity_type = re.findall(r'\(([a-zàâçéèêëîïôûùüÿñæœ .-_]+)\)', matched_entity_raw)[0]
									matched_entity_example = re.findall(r'\[([a-zàâçéèêëîïôûùüÿñæœ .-_]+)\]', matched_entity_raw)[0]
									save_entity_example(matched_entity_type, matched_entity_example, u)
								
	return intents_examples

def load_intent_and_entites():
	intents_examples = get_nlu_examples()
	entities = load_entities()
	return (intents_examples, entities)

def expanded_intents_examples():
	intents_examples, entities = load_intent_and_entites()

	expanded_intents_examples = intents_examples
	
	for entity_type, entity_dict in entities.items():
		entity_context = entity_dict.get('context', [])
		entity_examples = entity_dict.get('examples', [])
		for context in entity_context:
			_context = []
			for entity_example in entity_examples:
				_c = context.replace(f"[{entity_example}]({entity_type})", entity_example)
				if _c not in _context:
					_context.append(_c)
			if _context not in expanded_intents_examples:
				expanded_intents_examples.extend(context)
	
	return expanded_intents_examples

def load_intents():
	return expanded_intents_examples()

def get_latest_wav(wpd):
	wav_files = glob.glob(f"{wpd}/*.wav")
	latest_wav_file = max(wav_files, key=os.path.getctime)
	return latest_wav_file

def play_wav(wav_file_path):
	_wav = AudioSegment.from_wav(file=wav_file_path)
	play(_wav)

def record_wav(txt_to_rec):
	print(f"{USERNAME}: Record Example -> Manager:Assistant:Export:STT")
	sr_path = f"{TRAINER_PATH}/STT/extracted/data/Assistant"
	_last_modified = os.path.getmtime(sr_path)
	last_modified = _last_modified
	set_is_speech_recognition_enabled(True)
	print("Start Listening -> Manager:Assistant:Export:STT")
	source = mic.Microphone(save_wav=sr_path)
	print("\n")
	print(f"Say: '{txt_to_rec}' now.")
	transcription = source.transcribe()
	while last_modified == _last_modified:
		last_modified = os.path.getmtime(sr_path)
	set_is_speech_recognition_enabled(False)
	last_wav_path = get_latest_wav(sr_path)
	return last_wav_path

def is_speech_correct(wav_path, transcript):
	print(f"Manager:Assistant:Export:STT ? \'{transcript}\'")
	v = radiolist_dialog(
		values=[
			("play", "Replay audio"),
			("accept", "Accept audio & Save transcription"),
			("rec", "Discard & Record again"),
		],
		title=f"Manager:Assistant:Export:STT ? '{transcript}'",
		text=f"Speech path: {wav_path}\n\nTranscript: {transcript}\n\n\n(?): Does the recorded audio is match the transcription?\n\n\nAssistant: What would you like to do?",
		cancel_text="Quit",
		ok_text="Decide",
		style=STYLE
	).run()
	print(f"{USERNAME}: {v.capitalize() if v else 'Quit'} -> Manager:Assistant:Export:STT")
	return v

def get_file_byte_size(file):
	stat_cmd = ["stat", "-c%s", file]
	p = subprocess.Popen(stat_cmd, stdout=subprocess.PIPE)
	r = p.communicate()
	if r[1] == None: # no errors
		return r[0].decode('UTF8', 'ignore').replace("\n", "")
	#stat -c%s "$f"

def update_csv(csv_path, audio_path, transcription):
	size = get_file_byte_size(audio_path)
	with open(csv_path,'a') as fd:
		row = [str(audio_path.split("/")[-1]), size, transcription]
		writer = csv.writer(fd)
		writer.writerow(row)
		fd.close()

def save_transcription(transcription, wav_path, skip=False):
	sr_path = f"{TRAINER_PATH}/STT/extracted/data/Assistant"
	if not skip:
		update_csv(f"{sr_path}/train_test.csv", wav_path, transcription)
	# save in pickle
	transcribed_intents_examples = load_transcribed_intents_examples()
	transcribed_intents_examples[f'{transcription}'] = wav_path
	set_transcribed_intents_examples(transcribed_intents_examples)

def save_verification(transcript, reject=False):
	accepted = not reject
	verified_intents_examples = load_verified_intents_examples()
	verified_intents_examples[f'{transcript}'] = accepted
	set_verified_intents_examples(verified_intents_examples)

def _format_for_training(s: str):
	s = s.lower()

	s = s.replace("\n", "")
	s = s.replace(".", "")
	s = s.replace(",", "")
	s = s.replace(":", "")
	s = s.replace(";", "")
	s = s.replace("!", "")
	s = s.replace("?", "")
	
	s = s.replace("$", " dollars ")
	s = s.replace("€", " euros ")
	s = s.replace("£", " livres sterling ")

	s = s.replace("_", " ")
	s = s.replace("-", " ")
	s = s.replace("\'", " ")

	s = s.replace("  ", " ")

	return s

def verify_intents_examples():
	intents = load_intents()

	verified_intents_examples = load_verified_intents_examples()

	for i in intents:
		i = _format_for_training(i)
		if len(i) >= 2 and verified_intents_examples.get(i, None) == None:
			print(f"Manager:Assistant:Export:STT ? \'{i}\'")
			kp = is_sentence_admissible_for_stt_training(i)
			if kp:
				c = str(kp)
				if c == 'accept':
					save_verification(i)
					print(f"Transcript Saved -> Manager:Assistant:Export:STT")
				elif c == 'reject':
					save_verification(i, reject=True)
					print(f"{USERNAME}: Reject Sentence -> Manager:Assistant:Export:STT")
				else:
					return "Interpution -> Manager:Assistant:Export:STT"
			else:
				return "Interpution -> Manager:Assistant:Export:STT"
		elif not i:
			pass #print(f"Manager:Assistant:Export:STT -> intent is invalid because null ")
		elif verified_intents_examples.get(i, None) != None:
			print(f"Manager:Assistant:Export:STT -> \'{i}\' is already verified ")
		else:
			save_verification(i, reject=True)
			print(f"Manager:Assistant:Export:STT -> \'{i}\' is invalid because too short ")

	# Share reviews?
	if user_wants_to_share_reviews():
		upload_verified_answers()
	
	return load_verified_intents_examples()

def load_expanded_intents_examples():
	vie = verify_intents_examples()
	if type(vie) == str:
		raise Exception(vie) #User exited the manager
	elif type(vie) != dict:
		raise Exception(f"Verified Intent: {vie}") # We have not recieved a complete list of verify intents examples
	
	# We have recieved a complete list of verify intents examples
	print("Manager:Assistant:Export:STT -> NLU Data Report")
	v, t = 0, 0
	for k, d in vie.items():
		if d:
			v+=1
		else:
			t+=1
	r = float( v / (t + v) )
	print(f"Manager:Assistant:Export:STT -> Validated {v} ({str(round(r*100, ndigits=2))}%) sentences from NLU data")
	return vie

def get_testset_size(test_set):
	return len(test_set)

def get_lm_size(lm):
	return len(lm)

def get_dataset_statistic(test_set, lm):
	_ts = get_testset_size(test_set)
	_lm = get_lm_size(lm)
	_sum = _ts + _lm
	if _sum > 0:
		return _ts, _lm, _sum, float(_ts/_sum)
	else:
		return _ts, _lm, _sum, 0

def test_set_size_delta(test_set, lm, max_percent=0.1, min_unit=10):
	ts_size, lm_size, _total, _ratio = get_dataset_statistic(test_set, lm)
	#print(f"Assistant: You have a test set of size {ts_size} and a language model of size {lm_size} ({round(_ratio*100, ndigits=2)}%)")
	if _total < min_unit:
		return min_unit - _total
	elif _ratio < max_percent:
		return max_percent - _ratio
	else:
		return True

def add_to_test_set(to_add, test_set, lm):
	test_set.append(to_add)
	return (test_set, lm)

def add_random_sentence_to_test_set(sentence_pool, lm, test_set):
	if lm:
		i = random.choice(sentence_pool)
		from_lm_to_ts = lm.pop(i)
		test_set, lm = add_to_test_set(from_lm_to_ts, test_set, lm)
	return (lm, test_set)

def split_stt_data(data):
	print("{data=}")

	domains_language_model = load_domains_lm()

	print(f"{domains_language_model=}")

	domains_test_set = load_transcribed_intents_examples()

	print(f"{domains_test_set=}")
	
	#TODO: pick one random example per intent instead
	while test_set_size_delta(domains_test_set, domains_language_model) != 0.:
		domains_language_model, domains_test_set = add_random_sentence_to_test_set(data, domains_language_model, domains_test_set)
	
	print(f"{domains_language_model=}")
	print(f"{domains_test_set=}")

	return (domains_language_model, domains_test_set)

def record_testset(domains_test_set):
	for sentence_to_record in domains_test_set:
		kp = wait_till_ready_to_speak(sentence_to_record)
		if kp:
			c = str(kp)
			if c == 'rec':
				while c == 'rec':
					w = record_wav(sentence_to_record)
					c = 'play'
					while c == 'play':
						if c == 'play':
							play_wav(w)
						c = is_speech_correct(w, sentence_to_record)
					if c == 'rec': # if user wants to discard recorded audio and record again
						os.remove(w)
						print(f"WavAudio Removed -> Manager:Assistant:Export:STT")
				if c == 'accept':
						save_transcription(sentence_to_record, w)
						print(f"Transcript Saved -> Manager:Assistant:Export:STT")
			elif c == 'next':
				print(f"{USERNAME}: Skip Example -> Manager:Assistant:Export:STT")
				save_transcription(sentence_to_record, "Skipped", skip=True)
			else:
				return "Interpution -> Manager:Assistant:Export:STT"
		else:
			return "Interpution -> Manager:Assistant:Export:STT"

def export_intents_stt():
	print("Manager:Assistant:Export:STT -> Exporting intents")

	print("Manager:Assistant:Export:STT -> Preparing data")

	intent_examples = load_expanded_intents_examples()
	
	data = []
	
	for x, d in intent_examples.items():
		if d == True:
			data.append(x)
	
	domains_language_model, domains_test_set = split_stt_data(data)

	test_set_size, lm_size, total_data, data_ratio = get_dataset_statistic(domains_test_set, domains_language_model)

	print(f"Manager:Assistant:Export:STT -> Language Model: {lm_size} sentences ({(1. - data_ratio)*100}%)")
	print(f"Manager:Assistant:Export:STT -> Test Set: {test_set_size} sentences ({data_ratio*100}%)")
	print("\n")
	print(f"Manager:Assistant:Export:STT -> Language Model Data Ready for Importation%)")
	print("\n")
	print(f"Manager:Assistant:Export:STT -> Recording Test Set%)")
	print(record_testset(domains_test_set) or "You have successfully recorded your test set -> Manager:Assistant:Export:STT")

	return "Achieved -> Manager:Assistant:Export:STT"

def load_settings():
	with open(STT_SETTINGS_PATH, 'r') as f:
		STT_SETTINGS = toml.load(f)
		f.close()
		return STT_SETTINGS

def get_is_speech_recognition_enabled():
	STT_SETTINGS = load_settings()
	if STT_SETTINGS.get('stt', False):
		return STT_SETTINGS['stt'].get('is_allowed', False)
	return False

def checkIfServiceEnabled(servicePath):
	if os.path.isfile(servicePath):
		return True
	return False

def checkIfServiceIsOK(host="localhost", port="5063"):
	r = requests.get(f'http://{host}:{port}')
	return r.ok

def get_speech_recognition_auth():
	# check for sr service
	is_proc = checkIfServiceEnabled(f'{HOME}/.config/systemd/user/default.target.wants/listen.service') or checkIfServiceIsOK()
	is_service = checkIfServiceIsOK()
	if not any([is_proc, is_service]):
		print("SR Services down -> Manager:Assistant:Export:STT")
		print("In order to export NLU data to STT, Manager needs access to the mic array.")
		print("Start Speech Recognition Services using:")
		print("")
		print("[  systemctl --user enable --now listen  ]")
		print("")
		return any(is_proc, is_service)
	# check for auth
	is_speech_recognition_enabled = get_is_speech_recognition_enabled()
	# if not auth, last chance
	if not is_speech_recognition_enabled and any([is_proc, is_service]):
		auth = not yes_no_dialog(
			"Manager:Assistant:Export:STT ? [Mic]",
			"Assistant: Would you grant me access to the microphone array?\n\n(?): How the microphone's data is going to be used?\n\n[!]: Your voice will be recorded and stored alongside the transcription.\n{i}: This data is only availible to you. You can use your data however you see fit.\n\n\n{i}: Checkout the ~/.trainer/STT/extracted/data/Assistant directory to see availible data.",
			yes_text="Deny",
			no_text="Grant",
			style=STYLE
		).run() #the not is there so that deny is the default
	elif is_speech_recognition_enabled and any([is_proc, is_service]):
		auth = True
		print("Access Mic Authorized -> Manager:Assistant:Export:STT")
	else:
		print("Unkown Error -> Manager:Assistant:Export:STT")
		auth = False
	return auth

def this_requires_sr():
	speech_recognition_auth = get_speech_recognition_auth()
	if not speech_recognition_auth:
		print( "Invalid Auth for Mic -> Manager:Assistant:Export:STT" )
		return False
	print( "Granted Auth for Mic -> Manager:Assistant:Export:STT" )
	return True

def export_nlu_stt():
	# This requires speech recognition services
	if not this_requires_sr():
		print("Interuption -> Manager:Assistant:Export:STT")
		return

	print(export_intents_stt())

def main(ARGS):

	set_title("Manager:Assistant")

	clear()

	print("Welcome to Data Manager for Assistant.")

	if ARGS.sync_all or (
		not ARGS.ex_stt
		and not ARGS.ex_tts
		and not ARGS.im_stt
		and not ARGS.im_tts
	):
		print("\n")
		print("Synchronizing all data.")
		sync_all_flag = True
	else:
		sync_all_flag = False

	if ARGS.ex_stt or sync_all_flag:
		print("\n") #clear()
		print("Exporting NLU data to STT.")
		set_title("Manager:Assistant:Export:STT")
		export_nlu_stt()

	if ARGS.ex_tts or sync_all_flag:
		print("\n") #clear()
		print("Exporting NLU data to TTS.")
		set_title("Manager:Assistant:Export:TTS")

	if ARGS.im_stt or sync_all_flag:
		print("\n") #clear()
		print("Importing STT data to NLU.")
		set_title("Manager:Assistant:Import:STT")

	if ARGS.im_tts or sync_all_flag:
		print("\n") #clear()
		print("Importing TTS data to NLU.")
		set_title("Manager:Assistant:Import:TTS")
	
	print("\n") #clear()
	print("There is nothing left to do.")
	print("Check out outputed logs above to get more info.")
	
	set_title("Manager:Assistant")
	print("")
	if USERNAME and sync_all_flag:
		print(f"Manager:Assistant -> Contratulate {USERNAME.capitalize()}")

	print("Achieved -> Manager:Assistant")
	sys.exit(0)

if __name__ == '__main__':
	import argparse
	parser = argparse.ArgumentParser(description="Data manager for assistant")


	# Sync data
	parser.add_argument('-a', '--sync_all', action="store_true", help="sync all your data")

	# Data exporter
	parser.add_argument('-S', '--ex_stt', action="store_true", help="export your data to STT")
	parser.add_argument('-T', '--ex_tts', action="store_true", help="export your data to TTS")

	# Data importer
	parser.add_argument('-s', '--im_stt', action="store_true", help="import data from STT")
	parser.add_argument('-t', '--im_tts', action="store_true", help="import data from TTS")

	ARGS = parser.parse_args()
	try:
		main(ARGS)
	except KeyboardInterrupt:
		print(f"{USERNAME}: \'[Ctrl] + [C]\' as Keyboard Interupt -> Manager:Assistant")
		sys.exit(1)
