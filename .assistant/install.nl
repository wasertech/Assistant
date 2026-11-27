#!/usr/bin/env assistant -n
"""
This is Assitant installation script written in natural language for it-self.

This script is only provided as an example of natural language implementation in Xonsh.
"""

import requests

print("Installation Wizard for Assitant")

print("Reading the docs...")

readme_url = "https://gitlab.com/waser-technologies/technologies/assistant/-/raw/main/README.md?ref_type=heads"

${...}['README'] = requests.get(readme_url, timeout=30).text # TODO: use cache in /tmp/assistant/README.md

echo ---\nPreparing to install... please wait...\n---

# echo $README 

# TODO: check for interactivity programatically and trigger a proper interactive wizard conversation from python or run `echo install_prompt | assistant` to start a new interactive process if not runing interactive mode.

# install_prompt = f"""{$README=}
# ---

what is the value of $README ?

# Please read the content of the environment variable $README then ask the user if you can install yourself on this system. You need to ask the user if you can install yourself properly on this system. You need to ensure this session is runing interactively to do so or prompt them to rerun this script from one. If you are already installed just say so intead.

# """

# print(f"{install_prompt=}", end="\n---\n")

# print('install_response?'+?(install_prompt), end="\n---\n")