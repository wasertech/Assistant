#!/usr/bin/env xonsh
echo Activating virtual env...
source ./.assistant/scripts/activate.xsh
echo Using Python: $(which python)
echo Using Assistant: $(which assistant)
echo Preparing Assistant...

assistant say hello everyone and \
assistant say welcome in the shell
assistant say type control D to exit

# TODO: pass args to assistant here (-n)
# in this case we want 
# to switch the dev venv 
# so well open a subproc in python
assistant -n -i

assistant say you are leaving the shell and \
assistant say goodbye