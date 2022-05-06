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


env['USERNAME'] = os.environ.get('USERNAME', 'Unknown')
env['LOGNAME'] = os.environ.get('LOGNAME', 'anymus')
env['HOME'] = "/home/%s" % USERNAME
env['PWD'] = os.environ.get('PWD', HOME)
env['ASSISTANT_PATH'] = HOME + "/.assistant"
env['SETTINGS_PATH'] = ASSISTANT_PATH[0] + "/settings.tml"
env['I18N'], env['L10N'] = (x for x in os.environ.get('LANG', "en_EN.UTF-8").split(".")[0].split("_"))
env['ASSISTANT_NLP_HOST'] = os.environ.get('ASSISTANT_NLP_HOST', 'localhost')
env['ASSISTANT_NLP_PORT'] = os.environ.get('ASSISTANT_NLP_PORT', '5005')
env['ASSISTANT_NLP_HOST'] = os.environ.get('ASSISTANT_ACTION_HOST', 'localhost')
env['ASSISTANT_NLP_PORT'] = os.environ.get('ASSISTANT_ACTION_PORT', '5055')
env['XONSH_DATA_DIR'] = os.environ.get('XONSH_DATA_DIR', f'{HOME}/.local/share/xonsh')