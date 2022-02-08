#!/usr/bin/env python
import os
import pickle
import shlex, subprocess
import json, toml
from sys import stdin, stdout
import socket
import psutil

from logging import disable
from typing import Any, Callable, List, Optional, Tuple, TypeVar
from prompt_toolkit.application import current as get_app
from prompt_toolkit.widgets import (
	Button,
	Dialog,
	Label,
	MenuContainer,
	MenuItem,
	# SearchToolbar,
	TextArea,
	RadioList
)
from prompt_toolkit.styles import Style
from prompt_toolkit.layout.menus import CompletionsMenu
from prompt_toolkit.layout.layout import Layout
from prompt_toolkit.layout.dimension import D
from prompt_toolkit.layout.controls import FormattedTextControl, BufferControl
from prompt_toolkit import prompt
from prompt_toolkit.layout.containers import (
	#ConditionalContainer,
	Float,
	HSplit,
	# VSplit,
	Window,
	# WindowAlign,
)
from prompt_toolkit.layout import ScrollablePane, Margin, scrollable_pane
from prompt_toolkit.key_binding.bindings.focus import focus_next, focus_previous
from prompt_toolkit.completion import WordCompleter
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.filters import Condition, has_selection
from prompt_toolkit.completion import PathCompleter
from prompt_toolkit.application.current import get_app
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.application import Application
from prompt_toolkit.formatted_text.html import HTML
from prompt_toolkit.shortcuts import clear, dialogs, set_title
from prompt_toolkit.shortcuts import radiolist_dialog
from prompt_toolkit.formatted_text import AnyFormattedText
from asyncio import Future, ensure_future
from datetime import datetime
from halo import Halo

_T = TypeVar("_T")

HEADLINE = """


    ___              _      __              __ 
   /   |  __________(_)____/ /_____ _____  / /_
  / /| | / ___/ ___/ / ___/ __/ __ `/ __ \/ __/
 / ___ |(__  |__  ) (__  ) /_/ /_/ / / / / /_  
/_/  |_/____/____/_/____/\__/\__,_/_/ /_/\__/  
"""
KEYBOARD_ICON = ""
KEYBOARD_ICON_ACTIVE = "<orange>%s</orange>" % KEYBOARD_ICON
MIC_ICON = ""
MIC_ICON_ACTIVE = "<orange>%s</orange>" % ""
SPEAK_ICON = "遼"
SPEAK_ICON_ACTIVE = "<orange>%s</orange>" % "ﰝ"
EXIT_ICON = ""
SLEEP_ICON = "⏾"
SHUTDOWN_ICON = ""
REBOOT_ICON = "ﰇ"
SETTINGS_ICON = ""
INFO_ICON = ""
HELP_ICON = "ﬤ"
MANUAL_ICON = ""
FOLDER_ICON = ""
FOLDERS_ICON = ""
FILE_ICON = ""
FILES_ICON = ""
TEXT_FILE_ICON = ""
IMAGE_FILE_ICON = ""
SOUND_FILE_ICON = ""
ARCHIVE_FILE_ICON = ""
HIDDEN_FILE_ICON = "﬒"
HOME_ICON = ""

try:
	wxh = os.get_terminal_size()
	is_terminal_simated = False
	WIDTH = int(wxh.columns)
	HEIGTH = int(wxh.lines)
except OSError as ose:
	wxh = None
	is_terminal_simated = True
	WIDTH = 0
	HEIGTH = 0

USERNAME = os.environ.get('USERNAME', 'Unknown')
LOGNAME = os.environ.get('LOGNAME', 'anymus')
HOME = "/home/%s" % USERNAME
PWD = os.environ.get('PWD', HOME)
ASSISTANT_PATH = HOME + "/.assistant"
SETTINGS_PATH = ASSISTANT_PATH + "/settings.tml"
I18N, L10N = (x for x in os.environ.get('LANG', "en_EN.UTF-8").split(".")[0].split("_"))

HISTORY_FILEPATH = HOME + "/.history"

CONV = []

PROC = subprocess.Popen(['/usr/bin/xonsh'], stdin=subprocess.PIPE, stdout=subprocess.PIPE)

def interpret_command(command: str, process, is_spoken=False, host_address="localhost", host_port=15555):
	spinner = Halo(spinner='dots')
	spinner.start()
	p_stderr, p_stdout = process.communicate(command.encode('utf-8', 'ignore'))
	if not p_stderr: # This mean command is either valid python or shell
		spinner.stop()
		process.kill()
		return p_stdout
	else: # Let's ask the answer server
		s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
		s.connect((host_address, host_port))
		req = {
			'query': command,
			'lang': I18N,
			'spoken': is_spoken,
			'credential': LOGNAME
		}
		req_b = json.dumps(req).encode('utf-8', 'ignore')
		s.send(req_b)
		r = json.loads(s.recv(1024))
		s.close()
		spinner.stop()
		response = r.get('answer', None)
		return response
	return None

class ApplicationState:
	"""
	Application state.
	For the simplicity, we store this as a global, but better would be to
	instantiate this as an object and pass at around.
	"""
	current_path = None
	active_menu_state = None
	active_menu_data = None

	def __init__(self, *args, **kwargs) -> None:
		self.current_path = kwargs.get('current_path')
		self.active_menu_state = kwargs.get('active_menu_state')
		self.active_menu_data = kwargs.get('active_menu_data')	

_ApplicationState = ApplicationState(current_path=PWD)

word_completer = WordCompleter(
	[
		"Bonjour",
		"Quelle",
		"Quel",
		"heure",
		"est",
		"es",
		"il",
		"ilusion",
		"immature",
		"jour",
		"sommes",
		"nous",
		"je",
		"tu",
		"vous",
		"ils",
		"internet",
	],
	ignore_case=True,
)


class TextInputDialog:
	def __init__(self, title="", label_text="", completer=None):
		self.future = Future()

		def accept_text(buf):
			get_app().layout.focus(ok_button)
			buf.complete_state = None
			return True

		def accept():
			self.future.set_result(self.text_area.text)

		def cancel():
			self.future.set_result(None)

		self.text_area = TextArea(
			completer=completer,
			multiline=False,
			width=D(preferred=40),
			accept_handler=accept_text,
		)

		ok_button = Button(text="OK", handler=accept)
		cancel_button = Button(text="Cancel", handler=cancel)

		self.dialog = Dialog(
			title=title,
			body=HSplit([Label(text=label_text), self.text_area]),
			buttons=[cancel_button, ok_button],
			width=D(preferred=80),
			modal=True,
		)

	def __pt_container__(self):
		return self.dialog


class RatioListDialog:
	def __init__(self, title: AnyFormattedText = "", text: AnyFormattedText = "", values: Optional[List[Tuple[_T, AnyFormattedText]]] = None):

		self.future = Future()

		if values is None:
			values = []

		self.radio_list = RadioList(values)
		self.radio_list.open_character = "["
		self.radio_list.close_character = "]"

		def set_done():
			self.future.set_result(self.radio_list.current_value)

		ok_button = Button(text="OK", handler=(lambda: set_done()))
		cancel_button = Button(text="Close", handler=(lambda: set_done()))

		self.dialog = Dialog(
			title=title,
			body=HSplit([Label(text=text, dont_extend_height=True),
						self.radio_list], padding=1),
			buttons=[cancel_button, ok_button],
			width=D(preferred=80),
			modal=True
		)

	def __pt_container__(self):
		return self.dialog


class MessageDialog:
	def __init__(self, title, text):
		self.future = Future()

		def set_done():
			self.future.set_result(None)

		ok_button = Button(text="OK", handler=(lambda: set_done()))

		self.dialog = Dialog(
			title=title,
			body=HSplit([Label(text=text)]),
			buttons=[ok_button],
			width=D(preferred=80),
			modal=True,
		)

	def __pt_container__(self):
		return self.dialog


# Global key bindings.
bindings = KeyBindings()
bindings.add("tab")(focus_next)
bindings.add("s-tab")(focus_previous)


@bindings.add("c-a")
def _(event):
	"Focus menu."
	event.app.layout.focus(root_container.window)


@bindings.add("c-c")
@bindings.add("c-q")
def _(event):
	"Quit when [Control] + ([Q] or [C]) is pressed."
	PROC.kill()
	event.app.exit()


@bindings.add('escape')
def _(event):
	"Focus text input buffer on esc"
	event.app.layout.focus(buffWindow)

# @bindings.add('space')
# def _(event):
#    " Reset selection. "
#    event.current_buffer.start_selection()

@Condition
def buffer_has_focus():
	if not _ApplicationState.active_menu_state and get_app().layout.buffer_has_focus:
		return True
	return False

@bindings.add('c-m', filter=buffer_has_focus)  # [Enter]
def _(event):
	" Those keys play multiple roles trought the UI. "
	#if not _ApplicationState.active_menu_state and event.app.layout.buffer_has_focus:
	data = event.app.layout.current_buffer.text
	#history.append( Window( FormattedTextControl( text="\n".join( [str(data)] ) ) ) )
	journalize(data, character=LOGNAME)
	response = interpret_command(data, process=PROC)
	journalize(response)
	event.app.layout.current_buffer.reset(append_to_history=True)


def do_exit():
	get_app().exit()


def do_about():
	show_message("About this Assistant",
				"Assistant version %s.\nCreated with love by Danny Waser." % "a1.0.8")


def do_settings():
	show_message("Settings", "Sorry but settings are not yet implemented.")


def do_personnalities():
	show_message("Active roles", "\n".join(
		["[Personnality] | {Role}", "[Assistant] as {Assistant}"]))


def do_conversation(conversation):
	show_message("Conversation du 15 sept. 21", "CxID")


def do_history():
	history_list = load_history()
	dialog_ratio_values = []
	for c in history_list:
		t = ('CxID', "Conversation du 15 sept. 21")
		dialog_ratio_values.append(t)

	content = HTML("Select a conversation")
	selected_conversation = show_single_choice(
		title="History",
		text=content,
		values=dialog_ratio_values
	)
	if selected_conversation:
		_ApplicationState.active_menu_state = "data.history.conversation:%s" % selected_conversation


def do_manual():
	show_message("Manual", "This is a boring manual.")

def do_shortcuts():
	kbshortcuts_txt = HTML("[Tab] -> Focus next element\n[Ctrl] + [A] -> Open menu\n[Ctrl] + ([Q] or [C]) -> Quit\n[S] + [Enter] -> Open menu")
	show_message("Keyboard Shortcuts", kbshortcuts_txt)

def do_how_help():
	show_message("How can I help?", "Ask me anything, I'll help you. Promise.")


def do_open_data():
	do_open_nautilus_location("/home/%s/.assistant" % USERNAME)


def do_show_abspath():
	show_message("Absolute Path", PWD)


def do_open_nautilus_location(location: str):
	p = subprocess.Popen(["/usr/bin/nautilus", location],
						stdout=subprocess.PIPE)
	# p.communicate()
	return True


def do_open_location():
	return do_open_nautilus_location(PWD)


def show_message(title, text):
	async def coroutine():
		dialog = MessageDialog(title, text)
		await show_dialog_as_float(dialog)

	ensure_future(coroutine())


def show_single_choice(title, text, values):
	results = None

	async def coroutine():
		dialog = RatioListDialog(title, text, values)

		await show_dialog_as_float(dialog)

		_ApplicationState.active_menu_data = dialog
	ensure_future(coroutine())


def centered(string_lines):
	total_width = WIDTH  # get_app().output.get_size().columns
	centered_string_lines = ""

	for l in string_lines.split("\n"):
		centered_string_lines += l.center(total_width) + "\n"

	return centered_string_lines


async def show_dialog_as_float(dialog):
	"Coroutine."
	float_ = Float(content=dialog)
	root_container.floats.insert(0, float_)

	app = get_app()

	focused_before = app.layout.current_window
	app.layout.focus(dialog)
	result = await dialog.future
	app.layout.focus(focused_before)

	if float_ in root_container.floats:
		root_container.floats.remove(float_)

	if _ApplicationState.active_menu_state and _ApplicationState.active_menu_state.split(":")[0] == "data.history.conversation":
		show_message("Conversation du 15 sept. 21", "CxID: %s" %
					str(_ApplicationState.active_menu_state.split(":")[1]))
		_ApplicationState.active_menu_state = None

	return result

buff = Buffer(
	completer=word_completer,
	complete_while_typing=True,
	name="Input Buffer",
)
buffWindow = scrollable_pane.ScrollablePane(
	Window(
		BufferControl(
			buffer=buff
		),
		dont_extend_height=True,
		height=1,
		style="class:right",
	),
	height=1,
	show_scrollbar=False
)


def agent_print(text):
	return FormattedTextControl(
		text=text + "\n",
		style="class:orange",
		focusable=False
	)


def user_print(text):
	return FormattedTextControl(
		text=text + "\n",
		style="class:grey",
		focusable=False
	)


def get_window(to_print):
	return Window(to_print, dont_extend_height=True)


def now():
	return datetime.now()


def load_history():
	try:
		with open(HISTORY_FILEPATH, 'rb') as f:
			history = pickle.load(f)
			f.close()
			return history
	except Exception as e:
		return []


def dump_history(history):
	with open(HISTORY_FILEPATH, 'wb') as f:
		pickle.dump(history, f)
		f.close()


def save_conversation(conversation, history, is_created=True):
	if is_created:
		history.append(conversation)
	else:
		history[-1] = conversation
	dump_history(history)


def journalize(utterance, timestamp=None, character="assistant", context=dict(os.environ)):
	try:
		if timestamp == None:
			timestamp = now()

		journal_entry = {
			'timestamp': timestamp,
			'utterance': utterance,
			'character': character,
			'context': context
		}
		history = load_history()  # [ #this is a list of all conversations
		current_conversation, is_created = get_current_conversation_from(
			history)  # [ #this is a list of utterances inside a conversation
		current_conversation.append(journal_entry)
		CONV.append(journal_entry)
		save_conversation(current_conversation, history, is_created=is_created)
	except Exception as e:
		print("Error in journalize")
		print(e)


def get_last_timestamp_from(history):
	if history != []:
		last_converstation = history[-1]
		if last_converstation:
			last_utterance = last_converstation[-1]
			if last_utterance:
				last_timestamp = last_utterance.get('timestamp')
				return last_timestamp

	last_timestamp = None
	return last_timestamp


def no_current_conversation_from(history):
	number_of_minutes_afterwhich_the_last_conversation_is_no_longer_the_current_one_anymore = 3
	last_timestamp = get_last_timestamp_from(history)
	if last_timestamp != None:
		n = now()
		if ((n - last_timestamp).total_seconds() / 60.0) < number_of_minutes_afterwhich_the_last_conversation_is_no_longer_the_current_one_anymore:
			return False
	return True


def get_current_conversation_from(history):
	if no_current_conversation_from(history):
		is_created = True
		current_conversation = []
	else:
		is_created = False
		current_conversation = history[-1]
	return current_conversation, is_created


def fetch_conv_from_history():
	history = load_history()  # [ #this is a list of all conversations
	current_conversation, is_created = get_current_conversation_from(
		history)  # [ #this is a list of utterances inside a conversation
	return current_conversation


def get_ftext_banner_and_history():
	banner = "\n".join(
		centered("<orange>" + HEADLINE + "</orange>").split("\n"))
	current_conv_from_history = fetch_conv_from_history()

	stext = banner + "\n"
	if current_conv_from_history:
		for c in current_conv_from_history:
			if c.get('character') == "assistant":
				stext += ("<orange>%s</orange>" % c.get('utterance')) + "\n"
			else:
				stext += ("<grey>%s</grey>" % c.get('utterance')) + "\n"
	else:
		stext += ("<orange>%s</orange>" %
				"Bonjour, comment allez-vous?") + "\n"

	return HTML(stext)


def is_in_dir(CWD, DIR):
	return os.path.commonprefix([CWD, DIR]) == DIR


def is_in_home_dir(CWD):
	home = os.path.abspath("/home/" + USERNAME)
	return is_in_dir(CWD, home)


def display_dir(CWD):
	icon = None
	if not is_in_home_dir(CWD):
		icon = FOLDERS_ICON
		dir_to_display = str(icon) + " /" + os.path.basename(CWD)
		if os.path.isdir(CWD):
			dir_to_display += "/"
		elif os.path.isfile(CWD):
			icon = FILE_ICON
			dir_to_display = str(icon) + "  " + os.path.basename(CWD)
	else:
		icon = HOME_ICON
		dir_to_display = str(icon + " ")
	return dir_to_display


def display_parent_dir(CWD):
	if is_in_home_dir(CWD):
		name = display_dir(CWD)
	else:
		cwp = os.path.dirname(CWD)
		name = display_dir(cwp)
	return name


scrollable_content = ScrollablePane(
	Window(
		FormattedTextControl(
			text=get_ftext_banner_and_history,
			focusable=False
		)
	),
	keep_cursor_visible=True,
	keep_focused_window_visible=True,
)

body = HSplit(
	[
		scrollable_content,
		Window(FormattedTextControl(text=HTML("<grey>%s  %s  %s | %s</grey>" %
			(KEYBOARD_ICON_ACTIVE, MIC_ICON, SPEAK_ICON, "Type something"))), height=1),
		buffWindow,
		Window(FormattedTextControl(text=centered(
			"[Tab] or [Ctrl] + [A] to open menu | [Ctrl] + [Q] or [Ctrl] + [C] to quit")), height=1, style="bg:#FF7600 #000000")
	]
)

root_container = MenuContainer(
	body=body,
	menu_items=[
		MenuItem(
			"[Assistant]",
			children=[
				MenuItem(INFO_ICON + " About", handler=do_about),
				MenuItem(SETTINGS_ICON + " Settings", handler=do_settings),
				MenuItem("-", disabled=True),
				MenuItem(EXIT_ICON + " Quit", handler=do_exit),
				MenuItem(SLEEP_ICON + " Sleep", handler=do_exit),
				MenuItem(SHUTDOWN_ICON + " Shutdown", handler=do_exit),
				MenuItem(REBOOT_ICON + " Reboot", handler=do_exit),
			],
		),
		MenuItem(
			"[" + display_parent_dir(PWD) + "]",
			children=[
				MenuItem("Open PWD", handler=do_open_location),
				MenuItem("Show Full Path", handler=do_show_abspath),
				MenuItem("-", disabled=True),
				MenuItem("Crawl to parent (..)"),
				MenuItem(display_dir(PWD), children=[MenuItem(display_dir(
					d), handler=do_open_location) for d in os.listdir(PWD)])
			]
		),
		MenuItem(
			"[Roles]",
			children=[
				MenuItem("Active Roles", handler=do_personnalities),
				MenuItem("Manage Personnalities", handler=do_personnalities)
			]
		),
		MenuItem(
			"[Data]",
			children=[
				MenuItem("History", handler=do_history),
				MenuItem("Domains"),
				MenuItem("Intents"),
				MenuItem("Replies"),
				MenuItem("Stories"),
				MenuItem("Rules"),
				MenuItem("-", disabled=True),
				MenuItem("Open Data Folder", handler=do_open_data)
			]
		),
		MenuItem(
			"[Models]",
			children=[
				MenuItem("Start training"),
				MenuItem("Select models")
			]
		),
		MenuItem(
			"[Help]",
			children=[
				MenuItem(MANUAL_ICON + " Manual", handler=do_manual),
				MenuItem(HELP_ICON + " How can my Assistant help me?",
						handler=do_how_help),
				MenuItem("Keyboard Shortcuts", do_shortcuts)
			]
		)
	],
	floats=[
		Float(
			xcursor=True,
			ycursor=True,
			content=CompletionsMenu(max_height=3, scroll_offset=1),
		),
	],
	key_bindings=bindings
)

style = Style.from_dict(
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

layout = Layout(root_container, focused_element=buffWindow)

application = Application(
	layout=layout,
	style=style,
	mouse_support=True,
	full_screen=True,
	refresh_interval=1
)


def run():
	set_title("Assistant")
	application.run()


if __name__ == "__main__":
	run()
