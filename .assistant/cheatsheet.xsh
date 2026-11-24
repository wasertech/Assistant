#!/usr/bin/env xonsh
"""Fetch the upstream xonsh cheatsheet and print it to stdout.

Usage:
    ./.assistant/cheatsheet.xsh                                # print to stdout
    ./.assistant/cheatsheet.xsh > xonsh-cheatsheet.md          # refresh local copy
"""
import requests

URL = "https://raw.githubusercontent.com/anki-code/xonsh-cheatsheet/refs/heads/main/README.md"

print(requests.get(URL, timeout=30).text)
