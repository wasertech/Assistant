#!/usr/bin/env xonsh
# TODO(dev-env): assert python pip and venv
# TODO(dev-env): check if dev venv exists or create
import shutil

for tool in ("python", "pip"):
    if shutil.which(tool) is None:
        raise SystemExit(f"{tool} is not installed or not in PATH")

if not p'.venv'.exists():
   $[python -m venv ./.venv]

if "loaded" not in $(@thread xontrib list | grep sh):
    $[pip install -U xontrib-sh]
    $[@thread xontrib load sh]

source-bash ./.venv/bin/activate

if shutil.which("assistant") is None:
    $[pip install -e .]

echo "Into a shared common development environment..."