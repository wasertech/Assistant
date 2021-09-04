#!/usr/bin/env python
from prompt_toolkit.widgets import (
    Button,
    Dialog,
    Label,
    MenuContainer,
    MenuItem,
    #SearchToolbar,
    TextArea
)
from prompt_toolkit.styles import Style
from prompt_toolkit.layout.menus import CompletionsMenu
from prompt_toolkit.layout.layout import Layout
from prompt_toolkit.layout.dimension import D
from prompt_toolkit.layout.controls import FormattedTextControl, BufferControl
from prompt_toolkit import prompt
from prompt_toolkit.layout.containers import (
    #ConditionalContainer,
    ConditionalContainer,
    Float,
    HSplit,
    #VSplit,
    Window,
    #WindowAlign,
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
from asyncio import Future, ensure_future
import datetime
import os
HEADLINE = """


    ___              _      __              __ 
   /   |  __________(_)____/ /_____ _____  / /_
  / /| | / ___/ ___/ / ___/ __/ __ `/ __ \/ __/
 / ___ |(__  |__  ) (__  ) /_/ /_/ / / / / /_  
/_/  |_/____/____/_/____/\__/\__,_/_/ /_/\__/  
"""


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


class ApplicationState:
    """
    Application state.
    For the simplicity, we store this as a global, but better would be to
    instantiate this as an object and pass at around.
    """
    current_path = None


animal_completer = WordCompleter(
    [
        "alligator",
        "ant",
        "ape",
        "bat",
        "bear",
        "beaver",
        "bee",
        "bison",
        "butterfly",
        "cat",
        "chicken",
        "crocodile",
        "dinosaur",
        "dog",
        "dolphin",
        "dove",
        "duck",
        "eagle",
        "elephant",
        "fish",
        "goat",
        "gorilla",
        "kangaroo",
        "leopard",
        "lion",
        "mouse",
        "rabbit",
        "rat",
        "snake",
        "spider",
        "turkey",
        "turtle",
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
            buttons=[ok_button, cancel_button],
            width=D(preferred=80),
            modal=True,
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


@bindings.add("c-c")
def _(event):
    "Focus menu."
    event.app.layout.focus(root_container.window)


@bindings.add("c-q")
def _(event):
    "Quit when control-q is pressed."
    event.app.exit()

@bindings.add('escape')
def _(event):
    "Focus text input buffer on esc"
    event.app.layout.focus(buffWindow)

# @bindings.add('space')
# def _(event):
#    " Reset selection. "
#    event.current_buffer.start_selection()


@bindings.add('c-m')  # [Enter]
def _(event):
    " Reset selection. "
    data = event.app.layout.current_buffer.text
    history.append( Window( FormattedTextControl( text="\n".join( [str(data)] ) ) ) )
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


def show_message(title, text):
    async def coroutine():
        dialog = MessageDialog(title, text)
        await show_dialog_as_float(dialog)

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

    return result

buff = Buffer(completer=animal_completer,
              complete_while_typing=True,
			  name="Input Buffer",
			  )
buffWindow = ScrollablePane(Window(BufferControl(
    buffer=buff), dont_extend_height=True, height=1, style="class:right", ), height=1, show_scrollbar=False)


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

history = [
    get_window(agent_print("\n".join(centered(HEADLINE).split("\n")))),
	get_window(agent_print("Allez-y je vous écoute.")),
    get_window(user_print("Quelle heure est-il?")),
    get_window(agent_print("Il est dix-huit heures trente.")),
]

scrollable_content = ScrollablePane(
	HSplit(history),
)

body = HSplit(
    [
        scrollable_content,
        # Window(height=1, char='─'),
        buffWindow,
		Window( FormattedTextControl(text=centered("[Tab] or [Ctrl] + [C] to open menu | [Ctrl] + [Q] to quit")), height=1, style="bg:#FF7600 #000000")
    ]
)

root_container = MenuContainer(
    body=body,
    menu_items=[
        MenuItem(
            "Assistant",
            children=[
                MenuItem("About", handler=do_about),
                MenuItem("Settings", handler=do_settings),
                #MenuItem("-", disabled=True),
                MenuItem("Exit", handler=do_exit),
            ],
        ),
        MenuItem(
            "Roles",
            children=[
                MenuItem("Active roles", handler=do_personnalities),
                MenuItem("Manage personnalities", handler=do_personnalities)
            ]
        ),
        MenuItem(
            "Data",
            children=[
                MenuItem("Download center"),
                MenuItem("History"),
                MenuItem("Manage Intents & Replies"),
                MenuItem("Open data folder")
            ]
        ),
        MenuItem(
            "Models",
            children=[
                MenuItem("Start training"),
                MenuItem("Select models")
            ]
        ),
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
        "focused  button": "bg:#CD113B #FFA900 noinherit",
        # Styling for Dialog widgets.
        "button-bar": "bg:#CD113B",
        "status": "bg:#FF7600",
        "shadow": "bg:#52006A",
    }
)

layout = Layout(root_container, focused_element=buffWindow)

application = Application(
    layout=layout,
    enable_page_navigation_bindings=True,
    style=style,
    mouse_support=True,
    full_screen=True,
	
)


def run():
    application.run()


if __name__ == "__main__":
    run()
