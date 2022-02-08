# Assistant

Forget your shell. Assistant aims to be your best friend.


## Usage

```zsh
❯ assistant Hello World

My name is Assistant at the moment.

Whould you like my name to be World ?

Just kiddin´.

❯ assistant --help
usage: assistant [-h] [-c COMMAND] [-H HOST] [-p PORT] [-i] [-s] [-v] [-S] [-A] [script2exec ...]

Bash? Never eared of it.

positional arguments:
  script2exec           Tell assistant to run a script with arguments, if first parameter is not a valid script execute as command with arguments

options:
  -h, --help            show this help message and exit
  -c COMMAND, --command COMMAND
                        Give assistant a command
  -H HOST, --host HOST  Answer server address
  -p PORT, --port PORT  Answer server port
  -i, --interactive     Start an interactive assistant session
  -s, --standard-input  Force assistant to read commands from the standard input. If the -s flag is not present and an argument is given, the first argument is taken to be the pathname of a script to execute if valid
  -v, --version         Output version information and exit
  -S, --spoken          This helps Assistant to know that you said any given command rather than typed it.
  -A, --autorize_speech
                        This helps Assistant to know if he's allowed to say the response out loud.
```

## Installation

```zsh
d=$(mktemp -d); cd ${d} && git archive --remote=git@gitlab.com:waser-technologies/technologies/assistant.git HEAD | tar xvf - tools/install.zsh;chmod +x ${d}/tools/install.zsh;zsh ${d}/tools/install.zsh;cd;\rm -rf ${d};echo 'Assistant has been installed. Type assistant --help to get started.'
```