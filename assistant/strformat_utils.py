import os
import colorama
import xonsh

from pathlib import Path
from prompt_toolkit.formatted_text.html import HTML
from typing import Sequence, Tuple

from assistant import history
#from assistant.environ import *
from assistant.icons import *
from assistant.conditions import *

def centered(string_lines):
	total_width = __xonsh__.env.get('WIDTH', 0)  # get_app().output.get_size().columns
	centered_string_lines = ""

	for l in string_lines.split("\n"):
		centered_string_lines += l.center(total_width) + "\n"

	return centered_string_lines

def is_in_dir(CWD, DIR):
	return os.path.commonprefix([CWD, DIR]) == DIR

def is_in_home_dir(CWD, default="~"):
	home = os.path.abspath(default)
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

def get_highlighted_text(
    string: str,
    include_intervals: Sequence[Tuple[int, int]],
    included_exscape = colorama.Fore.BLUE,
    excluded_exscape = colorama.Fore.RESET,
    ending_escape = colorama.Fore.RESET
) -> str:
    """Applies ANSI escape values to highlight text inside certain intervals.
    Args:
        string: The string we wish created a highlighted version of
        include_intervals: A list of (start, end) intervals. Things in the
            interval will be highlighted. For example [(1, 4), (7, 10)] would
            highlight characters [1, 4) and [7, 10)
        included_exscape: The chars to add when starting somethign that is
            in the intervals
        excluded_exscape: The chars to add when starting something outside
            the intervals
        ending_escape: The escape to apply at the end of the string so that way
            the style of the last character won't bleed through
    """
    cur_ind = 0
    out_str_builder = []
    for i, (start, end) in enumerate(include_intervals):
        if start != 0:
            out_str_builder.append(excluded_exscape)
        out_str_builder.append(string[cur_ind:start])
        out_str_builder.append(included_exscape)
        out_str_builder.append(string[start:end])
        cur_ind = end
    if cur_ind != len(string):
        out_str_builder.append(excluded_exscape)
        out_str_builder.append(string[cur_ind:len(string)])
    out_str_builder.append(ending_escape)
    return "".join(out_str_builder)


def get_only_text_in_intervals(
    string: str,
    include_intervals: Sequence[Tuple[int, int]],
    exclude_filler = " "
) -> str:
    """Gets only the parts of string in intervals adding in filler for parts
    not in the intervals
    Args:
        string: The string we wish pull out the parts in the interval
        include_intervals: A list of (start, end) intervals.
        exclude_filler: The char to fill in for parts not in the interval
    """
    cur_ind = 0
    out_str_builder = []
    for i, (start, end) in enumerate(include_intervals):
        out_str_builder.append(exclude_filler * (start - cur_ind))
        out_str_builder.append(string[start:end])
        cur_ind = end
    if cur_ind != len(string):
        out_str_builder.append(exclude_filler * (len(string) - cur_ind))
    return "".join(out_str_builder)

def get_ftext_banner_and_current_conv():
    banner = "\n".join(centered("<orange>" + HEADLINE + "</orange>").split("\n"))
    
    sid = history.get_current_xh_sessionid(Path(__xonsh__.env.get('XONSH_DATA_DIR')))
    current_conv_from_history = history.XonshJsonHistory(sessionid=sid).items()

    stext = banner + "\n"
    
    if not is_nlp_server_up():
        stext += ("<orange>%s</orange>" % "NLP: Could not ping the server.") + "\n"
    elif not is_action_server_up():
        stext += ("<orange>%s</orange>" % "Action: Could not ping the server.") + "\n"

    if current_conv_from_history:
        for c in current_conv_from_history:
            if c.inp:
                stext += ("<grey>%s</grey>" % str(c.inp)) + "\n"
            
            if c.out:
                stext += ("<orange>%s</orange>" % str(c.out)) + "\n"
    else:
        stext += ("<orange>%s</orange>" %
                "Could not fetch our current conversation.") + "\n"

    return HTML(stext)