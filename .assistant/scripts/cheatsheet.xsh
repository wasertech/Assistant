#!/usr/bin/env xonsh
"""Fetch the upstream xonsh cheatsheet and print it to stdout.

Usage:
    ./.assistant/scripts/cheatsheet.xsh                                # print to stdout
    ./.assistant/scripts/cheatsheet.xsh > ./.assistant/xonsh-cheatsheet.md          # refresh local copy
"""
import requests

URL = "https://raw.githubusercontent.com/anki-code/xonsh-cheatsheet/refs/heads/main/README.md"

print(requests.get(URL, timeout=30).text)
