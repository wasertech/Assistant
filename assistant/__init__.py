#from xonsh.main import setup
import os

__version__="2.0.0a2"

USERNAME = os.environ.get("USER", 'root')
HOME = os.environ.get('HOME', f'/home/{USERNAME}' if USERNAME != 'root' else '/root')
ASSISTANT_PATH = f"{HOME}/.assistant" if USERNAME != "root" else "/usr/share/assistant"
LANG = os.environ.get('LANG', "en_EN.UTF-8")
try:
    I18N, L10N = (x for x in LANG.split(".")[0].split("_"))
except ValueError:
    I18N, L10N = ("en", "EN")
LANGUAGE = f"{I18N} ({L10N})"
LANGUAGE_CODE = f"{I18N}_{L10N}"

default_service = {
    'model': "wasertech/assistant-dolphin-2.2.1-mistral-7b-e1-awq",
    'tokenizer': "wasertech/assistant-dolphin-2.2.1-mistral-7b-e1-awq",
    'host': "0.0.0.0",
    'port': 5085,
    'dtype': "half",
    'quantization': "awq",
    'max_length': 8_192,
    'llm_required_memory': 8_000, # 8GB
    'emmbed_required_memory': 500, # 500MB
}