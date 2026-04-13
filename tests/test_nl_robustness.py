from assistant.tools import _is_python_runner, _is_simple_shell_command


def test_classification_logic():
    # Cas qui DOIVENT être identifiés comme Shell
    shell_commands = ["ls", "pwd", "cd ..", "mkdir test_dir", "cat file.txt"]
    for cmd in shell_commands:
        assert _is_simple_shell_command(cmd) is True, f"Failed for shell command: {cmd}"

    # Cas qui DOIVENT être identifiés comme Python/Xonsh (Execer)
    xsh_code = ["$HOME", "p'/tmp'", "import os", "print('hello')", "!(ls)"]
    for code in xsh_code:
        assert (
            _is_simple_shell_command(code) is False
        ), f"Failed for Xonsh/Python code: {code}"

    # Cas qui DOIVENT être identifiés comme Langage Naturel (NL)
    nl_strings = [
        "oui",
        "non",
        "salut",
        "bonjour",
        "Qu'est-ce que tu fais ?",
        "Je ne sais pas encore.",
        "lance `make tests` et corrige les tests",
        "vazy"
    ]
    for nl in nl_strings:
        assert _is_simple_shell_command(nl) is False, f"Failed for NL string: {nl}"


if __name__ == "__main__":
    try:
        test_classification_logic()
        print("Tests passed successfully!")
    except AssertionError as e:
        print(f"Test failed: {e}")
        exit(1)
