from prompt_toolkit.layout.containers import Float
from prompt_toolkit.layout.menus import CompletionsMenu

float_item_list = [
		Float(
			xcursor=True,
			ycursor=True,
			content=CompletionsMenu(max_height=3, scroll_offset=1),
		),
	]