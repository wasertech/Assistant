#!/usr/bin/env xonsh
import shutil

for tool in ("python", "pip"):
    if shutil.which(tool) is None:
        raise SystemExit(f"{tool} is not installed or not in PATH")

# TODO: check if .venv python module is installed, if not install it

if "loaded" not in $(@thread xontrib list | grep sh):
    echo "Installing and activating the xontrib sh extension..."
    $[pip install -U xontrib-sh]
    $[@thread xontrib load sh]

source-bash ./.venv/bin/activate
