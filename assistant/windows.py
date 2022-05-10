import xonsh
from pathlib import Path
from prompt_toolkit.layout.controls import FormattedTextControl, BufferControl
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.layout.scrollable_pane import ScrollablePane
from prompt_toolkit.layout.containers import Window, HSplit
from prompt_toolkit.formatted_text.html import HTML
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
from prompt_toolkit.shortcuts import CompleteStyle

from assistant.completer import word_completer
from assistant.strformat_utils import get_ftext_banner_and_current_conv, centered
from assistant.icons import *
#from assistant.environ import *
from assistant.conditions import is_nlp_server_up, is_action_server_up
from assistant import history 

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

buff = Buffer(
	completer=word_completer,
	complete_while_typing=True,
	name="Input Buffer",
	auto_suggest=AutoSuggestFromHistory(),
	history=history.PtkHistoryFromXonsh(xhistory=history.XonshJsonHistory(sessionid=history.get_current_xh_sessionid(Path(__xonsh__.env['XONSH_DATA_DIR'])))),
	enable_history_search=True,
	)

buffer_window = ScrollablePane(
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

scrollable_content = ScrollablePane(
	Window(
		FormattedTextControl(
			text=get_ftext_banner_and_current_conv,
			focusable=False,
		)
	),
	keep_cursor_visible=True,
	keep_focused_window_visible=True,
)

def get_tip() -> str:
	is_nlp = is_nlp_server_up()
	is_action = is_action_server_up()

	if is_nlp and is_action:
		tip = "Type something"
	elif not is_action and is_nlp:
		tip = "Type <orange>systemctl enable --now rasa.action<orange> to start the action server"
	else:
		tip = f"Type <orange>systemctl enable --now rasa.{I18N}</orange> to start the NLP server"
	
	return str(tip)


def get_statusbar():
	SB_KEYBOARD_ICON = KEYBOARD_ICON_ACTIVE if is_nlp_server_up() else KEYBOARD_ICON
	tip = get_tip()
	_sb = f"<grey>{SB_KEYBOARD_ICON}  {MIC_ICON}  {SPEAK_ICON} | {tip}</grey>"
	return HTML( _sb )

status_bar = Window(
		FormattedTextControl(
			text=get_statusbar
		),
		height=1
	)

body = HSplit(
	[
		scrollable_content,
		status_bar,
		buffer_window,
		Window(FormattedTextControl(text=centered("[Tab] to open menu | [Ctrl] + [Q] or [C] to quit")), height=1, style="bg:#FF7600 #000000")
	],
)