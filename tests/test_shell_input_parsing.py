import pytest
from assistant.ptk_shell.shell import _is_natural_language

@pytest.mark.parametrize("text, expected", [
    # Natural Language - French
    ("donnes moi des examples de commande unix interactive sur un linux modern.", True),
    ("comment puis-je lister les fichiers?", True),
    ("peux-tu m'aider avec ceci?", True),
    ("explique-moi comment utiliser git pull.", True),
    ("quelle est la date d'aujourd'hui?", True),
    ("ou suis-je?", True),

    # Natural Language - English
    ("give me examples of interactive unix commands on a modern linux.", True),
    ("how can I list files?", True),
    ("can you help me with this?", True),
    ("explain to me how to use git pull.", True),
    ("what is today's date?", True),
    ("where am I?", True),
    ("please install this package", True),

    # Shell Commands
    ("make test", False),
    ("ls -l", False),
    ("git status", False),
    ("python my_script.py", False),
    ("echo hello world", False),
    ("cd /tmp", False),
    ("grep -r 'pattern' .", False),
    ("assistant --version", False), # Assuming 'assistant' itself is a command
    ("ls -l | grep file", False),
    ("sudo apt update", False),
    ("ssh user@host", False),
    ("find . -name '*.txt'", False),
    ("pip install some-package", False),

    # Edge cases / Ambiguous
    ("show me the current directory", True), # Could be interpreted as NL, current behavior should be NL
    ("list files", True), # Could be interpreted as NL
    ("run make test", True), # NL form of asking to run a command
    ("exec ls -l", False), # Explicit exec command
    ("print 'hello'", False), # Python print statement
    ("history", False), # Shell builtin
])
def test_is_natural_language(text, expected):
    assert _is_natural_language(text) == expected
