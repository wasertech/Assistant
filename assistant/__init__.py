#from xonsh.main import setup
import os

__version__="1.0.0b1"

USERNAME = os.environ.get("USERNAME", 'root')
HOME = os.environ.get('HOME', f'/home/{USERNAME}' if USERNAME != 'root' else '/root')
ASSISTANT_PATH = f"{HOME}/.assistant" if USERNAME != "root" else "/usr/share/assistant"
LANG = os.environ.get('LANG', "en_EN.UTF-8")
I18N, L10N = (x for x in LANG.split(".")[0].split("_"))

#setup()

#del setup
