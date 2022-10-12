from asyncio.tasks import wait
import os, glob
import pickle
import yaml
import toml
import csv
import subprocess #psutil
import time

from pathlib import Path
from halo import Halo
from tqdm import tqdm
from prompt_toolkit.shortcuts import clear, radiolist_dialog, set_title, yes_no_dialog
from prompt_toolkit.styles import Style
from prompt_toolkit.formatted_text.html import HTML
from pydub import AudioSegment
from pydub.playback import play

I18N, L10N = (x for x in os.environ.get('LANG', "en_EN.UTF-8").split(".")[0].split("_"))
HOME = os.environ.get('HOME')
USERNAME = os.environ.get('USERNAME', 'root')
ASSISTANT_PATH = f"{HOME}/.assistant" if USERNAME != "root" else "/usr/share/assistant"
STT_SETTINGS_PATH = f"{ASSISTANT_PATH}/stt.toml"
STT_TRAINER_PATH = os.environ.get('STT_TRAINER_PATH', f"{HOME}/.trainer") if USERNAME != "root" else "/usr/share/trainer"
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
	fr = open(SETTINGS_PATH, 'r')
	STT_SETTINGS = toml.load(fr)
	fr.close()

	STT_SETTINGS['stt']['is_allowed'] = "true" if is_speech_recognition_enabled == True else "false"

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

def get_nlu_or_none(filepath):
	y = read_yaml(filepath)
	if y:
		n = y.get('nlu', None)
		if n:
			#print(f"Found intent(s) in {filepath}")
			return n
	return None

def load_intents():
	
	intents_examples = []

	data_path = f"{ASSISTANT_PATH}/data/{I18N}/NLU"
	nlu_path = f"{data_path}/nlu"
	Path(nlu_path).mkdir(parents=True, exist_ok=True)
	#print(f"Loading examples from {nlu_path}")
	
	nlu_files = glob.glob(nlu_path + "/*/*.yml", recursive=True)

	#print(f"Found {str( len( nlu_files ) )} YAML files")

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
							if not u.startswith(":") or not u.startswith("/") or not u.startswith(".") or not u.startswith("?") or not u.startswith("!"):
								intents_examples.append(u)

	return intents_examples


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

def load_transcribed_intents_examples():
	ex = load_pickle(f"{STT_TRAINER_PATH}/STT/helpers/.stt.export.mangment", or_else={})
	return ex

def set_transcribed_intents_examples(transcribed_intents_examples):
	save_pickle(transcribed_intents_examples, f"{STT_TRAINER_PATH}/STT/helpers/.stt.export.mangment")

def get_latest_wav(wpd):
	wav_files = glob.glob(f"{wpd}/*.wav")
	latest_wav_file = max(wav_files, key=os.path.getctime)
	return latest_wav_file


def play_wav(wav_file_path):
	_wav = AudioSegment.from_wav(file=wav_file_path)
	play(_wav)

def record_wav(txt_to_rec):
	print(f"{USERNAME}: Record Example -> Manager:Assistant:Export:STT")
	sr_path = f"{STT_TRAINER_PATH}/STT/extracted/data/Assistant"
	_last_modified = os.path.getmtime(sr_path)
	last_modified = _last_modified
	set_is_speech_recognition_enabled(True)
	print("Loading Models -> Manager:Assistant:Export:STT")
	time.sleep(1.5)
	print("\n")
	print(f"Say: '{txt_to_rec}' now.")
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
	sr_path = f"{STT_TRAINER_PATH}/STT/extracted/data/Assistant"
	if not skip:
		update_csv(f"{sr_path}/train-all.csv", wav_path, transcription)
	# save in pickle
	transcribed_intents_examples = load_transcribed_intents_examples()
	transcribed_intents_examples[f'{transcription}'] = wav_path
	set_transcribed_intents_examples(transcribed_intents_examples)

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

def export_intents_stt():
	print("Manager:Assistant:Export:STT -> Exporting intents")

	intents = load_intents()

	transcribed_intents_examples = load_transcribed_intents_examples()

	for i in intents:
		i = _format_for_training(i)
		if len(i) >= 2 and transcribed_intents_examples.get(i, False) == False:
			print(f"Manager:Assistant:Export:STT ? \'{i}\'")
			kp = wait_till_ready_to_speak(i)
			if kp:
				c = str(kp)
				if c == 'rec':
					while c == 'rec':
						w = record_wav(i)
						c = 'play'
						while c == 'play':
							if c == 'play':
								play_wav(w)
							c = is_speech_correct(w, i)
						if c == 'rec': # if user wants to discard recorded audio and record again
							os.remove(w)
							print(f"WavAudio Removed -> Manager:Assistant:Export:STT")
					if c == 'accept':
						save_transcription(i, w)
						print(f"Transcript Saved -> Manager:Assistant:Export:STT")
				elif c == 'next':
					print(f"{USERNAME}: Skip Example -> Manager:Assistant:Export:STT")
					save_transcription(i, "Skipped", skip=True)
				else:
					return "Interpution -> Manager:Assistant:Export:STT"
			else:
				return "Interpution -> Manager:Assistant:Export:STT"
		elif not i:
			pass #print(f"Manager:Assistant:Export:STT -> intent is invalid because null ")
		elif transcribed_intents_examples.get(i, False) != False:
			print(f"Manager:Assistant:Export:STT -> \'{i}\' is already transcribed ")
		else:
			print(f"Manager:Assistant:Export:STT -> \'{i}\' is invalid because too short ")

	return "Achieved -> Manager:Assistant:Export:STT"

def load_settings():
	with open(SETTINGS_PATH, 'r') as f:
		SETTINGS = toml.load(f)
		f.close()
		return SETTINGS

def get_is_speech_recognition_enabled():
	SETTINGS = load_settings()
	return True if SETTINGS['stt'].get('is_allowed', "false").lower() == "true" else False


def checkIfServiceEnabled(servicePath):
	if os.path.isfile(servicePath):
		return True
	return False

def get_speech_recognition_auth():
	# check for sr service
	is_proc = checkIfServiceEnabled(f'{HOME}/.config/systemd/user/default.target.wants/listen.service')
	if not is_proc:
		print("SR Services down -> Manager:Assistant:Export:STT")
		print("In order to export NLU data to STT, Manager needs access to the mic array.")
		print("Start Speech Recognition Services using:")
		print("")
		print("[  systemctl --user enable --now listen  ]")
		print("")
		return is_proc
	# check for auth
	is_speech_recognition_enabled = get_is_speech_recognition_enabled()
	# if not auth, last chance
	if not is_speech_recognition_enabled and is_proc:
		auth = not yes_no_dialog(
			"Manager:Assistant:Export:STT ? [Mic]",
			"Assistant: Would you grant me access to the microphone array?\n\n(?): How the microphone's data is going to be used?\n\n[!]: Your voice is been recorded and stored alongside the transcription.\n{i}: This data is only availible to you. You can use your data however you see fit.\n\n\n{i}: Checkout the ~/.trainer/STT/extracted/data/Assistant directory to see availible data.",
			yes_text="Deny",
			no_text="Grant",
			style=STYLE
		).run() #the not is there so that deny is the default
	elif is_speech_recognition_enabled and is_proc:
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

	#export_history_stt()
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
	exit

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
		exit
