"""Assistant: System: Shell: Interface: User

The user interface for the shell to interact with the system inside Assistant.

Unified user interface guidles

Show the prompt imediatly at launch.
? (prompt_end) means waiting for user input.
! is used to denote work in progress.
Active spinner means working.
The spinner is the cursor so:
1. everthing on the left of (or before) the spinner/cursor is considered (stdout, stderr, reasoning, response).
2. everything on the right (or after) is considered a status update (either last current streamed line - 10 tokens or so to be changed in config/envvar)

"""

# TODO(ui): Put machine interface for the shell here
# TODO(ui): Describe this module with triple quotes. Ask locutors.
# TODO(ui): Implement user interface