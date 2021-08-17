# Assistant

Forget your shell. Assistant aims to be your best friend.


## Usage

```zsh
❯ assistant Hello World

My name is Assistant at the moment.

Whould you like my name to be World ?

Just kiddin´.

❯ assistant --help
usage: assistant [-h] [-c COMMAND] [-i] [-s] [-v] [script2exec ...]

Forget your shell, Assistant is now your best friend.

positional arguments:
  script2exec           Tell assistant to run a script with arguments, if first parameter is not a valid script execute as command with arguments

optional arguments:
  -h, --help            show this help message and exit
  -c COMMAND, --command COMMAND
                        Give assistant a command
  -i, --interactive     Start an interactive assistant session
  -s, --standard-input  Force assistant to read commands from the standard input. If the -s flag is not present and an
                        argument is given, the first argument is taken to be the pathname of a script to execute
  -v, --version         output version information and exit
```

## Installation

```zsh
d=$(mktemp -d); cd ${d} && git archive --remote=git@gitlab.com:waser-technologies/technologies/assistant.git HEAD | tar xvf - tools/install.zsh;chmod +x ${d}/tools/install.zsh;zsh ${d}/tools/install.zsh;cd;\rm -rf ${d};echo 'Assistant has been installed. Type assistant --help to get started.'
```

## Structure

### Natural Language Understanding

```yaml
nlu:
- intent: greet
  examples: |
    - Hello
    - Hi there [Sam](name)

- intent: ask_name
  examples: |
    - What is you name
    - How should I call you
    - Name
    - Your name please
    - State your name
    - Identifencation

stories:
- story: greet and ask name
  steps:
  - intent: greet
  - action: utter_greet
  - intent: ask_name
  - action: utter_name

rules:
- rule: Greet user
  steps:
  - intent: greet
  - action: utter_greet
```

### Domain

```yaml
intents:
  - utter_greet
  - utter_ask_help
```

### Responses
```yaml
utter_greet:
  text:
    - 'Hello'
    - 'Hi'
```