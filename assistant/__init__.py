# from xonsh.main import setup
import os

__version__ = "2.0.0b7"

USERNAME = os.environ.get("USER", "root")
HOME = os.environ.get("HOME", f"/home/{USERNAME}" if USERNAME != "root" else "/root")
ASSISTANT_PATH = f"{HOME}/.assistant" if USERNAME != "root" else "/usr/share/assistant"
LANG = os.environ.get("LANG", "en_EN.UTF-8")
try:
    lang_parts = LANG.split(".")[0].split("_")
    I18N, L10N = lang_parts[0], lang_parts[1] if len(lang_parts) > 1 else "EN"
except (ValueError, IndexError):
    I18N, L10N = ("en", "EN")
LANGUAGE = f"{I18N} ({L10N})"
LANGUAGE_CODE = f"{I18N}_{L10N}"
