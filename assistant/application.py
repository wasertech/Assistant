from prompt_toolkit.application import Application
from prompt_toolkit.layout.layout import Layout
from prompt_toolkit.widgets import MenuContainer
from prompt_toolkit.widgets import MenuItem
from asyncio import Future, ensure_future


from assistant.dialogs import *
from assistant.windows import body, buffer_window
from assistant.floats import float_item_list
from assistant.bindings import bindings
from assistant.styles import style_generator
from assistant.agent import Assistant
#from assistant.environ import *
from assistant.icons import *
from assistant.strformat_utils import *
from assistant import __version__


class ApplicationState:
	"""
	Application state.
	"""
	current_path = None
	active_menu_state = None
	active_menu_data = None

	def __init__(self, *args, **kwargs) -> None:
		self.current_path = kwargs.get('current_path')
		self.active_menu_state = kwargs.get('active_menu_state')
		self.active_menu_data = kwargs.get('active_menu_data')

class AssistantInteractiveApplication(Application):

	def __init__(self, **kwargs):
		kwargs['full_screen'] = True
		kwargs['mouse_support'] = True

		super().__init__(**kwargs)
		
		self.menu_items_list = [
			MenuItem(
				"[Assistant]",
				children=[
					MenuItem(INFO_ICON + " About", handler=self.do_about),
					MenuItem(SETTINGS_ICON + " Settings", handler=self.do_settings),
					MenuItem("-", disabled=True),
					MenuItem(EXIT_ICON + " Quit", handler=self.do_exit),
					MenuItem(SLEEP_ICON + " Sleep", handler=self.do_exit),
					MenuItem(SHUTDOWN_ICON + " Shutdown", handler=self.do_exit),
					MenuItem(REBOOT_ICON + " Reboot", handler=self.do_exit),
				],
			),
			MenuItem(
				"[" + display_parent_dir(PWD) + "]",
				children=[
					MenuItem("Open PWD", handler=self.do_open_location),
					MenuItem("Show Full Path", handler=self.do_show_abspath),
					MenuItem("-", disabled=True),
					MenuItem("Crawl to parent (..)"),
					MenuItem(display_dir(PWD), children=[MenuItem(display_dir(
						d), handler=self.do_open_location) for d in os.listdir(PWD)])
				]
			),
			MenuItem(
				"[Roles]",
				children=[
					MenuItem("Active Roles", handler=self.do_personnalities),
					MenuItem("Manage Personnalities", handler=self.do_personnalities)
				]
			),
			MenuItem(
				"[Data]",
				children=[
					MenuItem("History", handler=self.do_history),
					MenuItem("Domains"),
					MenuItem("Intents"),
					MenuItem("Replies"),
					MenuItem("Stories"),
					MenuItem("Rules"),
					MenuItem("-", disabled=True),
					MenuItem("Open Data Folder", handler=self.do_open_data)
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
					MenuItem(MANUAL_ICON + " Manual", handler=self.do_manual),
					MenuItem(HELP_ICON + " How can my Assistant help me?",
							handler=self.do_how_help),
					MenuItem("Keyboard Shortcuts", self.do_shortcuts)
				]
			)
		]
		self.layout = Layout(container=MenuContainer(body=body, menu_items=self.menu_items_list, floats=float_item_list, key_bindings=bindings), focused_element=buffer_window)
		self.style = style_generator()
		self.state = ApplicationState(**kwargs)
		#self.history = History(HISTORY_FILEPATH)
		#self.agent = Assistant()

		#self.full_screen = True
		#self.mouse_support = True
		#self.refresh_interval = float(1 / 8)

	def do_exit(self):
		self.exit()


	def do_about(self):
		self.show_message("About this Assistant",
					"Assistant version %s.\nCreated with love by Danny Waser." % str(__version__))


	def do_settings(self):
		self.show_message("Settings", "Sorry but settings are not yet implemented.")


	def do_personnalities(self):
		self.show_message("Active roles", "\n".join(
			["[Personnality] | {Role}", "[Assistant] as {Assistant}"]))


	def do_conversation(self, conversation):
		self.show_message("Conversation du 15 sept. 21", "CxID")


	def do_history(self):
		history_list = self.history.load()
		dialog_ratio_values = []
		for c in history_list:
			t = ('CxID', "Conversation du 15 sept. 21")
			dialog_ratio_values.append(t)

		content = HTML("Select a conversation")
		selected_conversation = self.show_single_choice(
			title="History",
			text=content,
			values=dialog_ratio_values
		)
		if selected_conversation:
			self.state.active_menu_state = "data.history.conversation:%s" % selected_conversation


	def do_manual(self):
		self.show_message("Manual", "This is a boring manual.")

	def do_shortcuts(self):
		kbshortcuts = [
			"<b>[Tab]</b> -> Focus next element",
			"<b>[Ctrl] + [A]</b> -> Open menu <i><u>A</u>ssistant</i>",
			"<b>[Ctrl] + ([Q] or [C])</b> -> <u>Q</u>uit",
		]
		kbshortcuts_txt = HTML("\n".join(kbshortcuts))
		self.show_message("Keyboard Shortcuts", kbshortcuts_txt)

	def do_how_help(self):
		self.show_message("How can I help?", "Ask me anything, I'll help you. Promise.")

	def do_open_data(self):
		self.do_open_nautilus_location("/home/%s/.assistant" % USERNAME)

	def do_show_abspath(self):
		self.show_message("Absolute Path", PWD)

	def do_open_nautilus_location(location: str):
		p = subprocess.Popen(["/usr/bin/nautilus", location],
							stdout=subprocess.PIPE)
		# p.communicate()
		return True

	def do_open_location(self):
		return do_open_nautilus_location(PWD)


	def show_message(self, title, text):
		async def coroutine():
			dialog = MessageDialog(title, text)
			await self.show_dialog_as_float(dialog)

		ensure_future(coroutine())


	def show_single_choice(self, title, text, values):
		results = None

		async def coroutine():
			dialog = RatioListDialog(title, text, values)

			await show_dialog_as_float(dialog)

			self.state.active_menu_data = dialog
		ensure_future(coroutine())

	async def show_dialog_as_float(self, dialog):
		"Coroutine."
		float_ = Float(content=dialog)
		self.layout.container.floats.insert(0, float_)
		focused_before = self.layout.current_window
		self.layout.focus(dialog)
		result = await dialog.future
		self.layout.focus(focused_before)

		if float_ in self.layout.container.floats:
			self.layout.container.floats.remove(float_)

		if self.state.active_menu_state and self.state.active_menu_state.split(":")[0] == "data.history.conversation":
			self.show_message("Conversation du 15 sept. 21", "CxID: %s" %
						str(self.state.active_menu_state.split(":")[1]))
			self.state.active_menu_state = None

		return result