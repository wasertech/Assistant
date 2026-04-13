import os
import sys
import builtins
from io import StringIO
from contextlib import redirect_stdout, redirect_stderr

# Ensure builtins.__xonsh__ is properly initialized in a real xonsh session.
# For this test, we assume it's set up by the environment that eventually runs execute_xonsh.
# We will explicitly import necessary xonsh components for clarity if they are used by execute_xonsh directly.
try:
    from xonsh.built_ins import XSH
    # Assuming XSH.env and XSH.ctx are already populated by a higher-level xonsh setup
    # If not, this test will likely fail, but that points to a problem in the xonsh initialization itself.
    # We explicitly assign XSH.env to builtins.__xonsh__.env and XSH.ctx to builtins.__xonsh__.ctx
    # to ensure execute_xonsh finds them.
    if not hasattr(builtins, '__xonsh__'):
        builtins.__xonsh__ = XSH
    else:
        builtins.__xonsh__.env = XSH.env
        builtins.__xonsh__.ctx = XSH.ctx
        builtins.__xonsh__.execer = XSH.execer # Assuming XSH also has an execer

    # Ensure execx is available in builtins
    if not hasattr(builtins, 'execx'):
        from xonsh.built_ins import execx
        builtins.execx = execx

except Exception as e:
    print(f"Error setting up minimal xonsh context for test: {e}", file=sys.stderr)
    # The test will still run, but execute_xonsh might fail if it relies on more
    # of the xonsh environment.
    pass


from assistant.tools import execute_xonsh

test_code_1 = """
mkdir -p ~/Demo
cd ~/Demo
ls
x = 42
print(f"Commande Shell : 'ls' exécuté dans {pwd.strip()}")
print(f"Code Python : x est égal à {x}, et son carré est {x**2}")
"""

# Capture stdout and stderr
stdout_capture = StringIO()
stderr_capture = StringIO()

with redirect_stdout(stdout_capture), redirect_stderr(stderr_capture):
    try:
        result = execute_xonsh({"code": test_code_1})
        print(f"\n--- execute_xonsh Result ---")
        print(f"Content: {result['content']}")
        print(f"Is Error: {result['is_error']}")
    except Exception as e:
        print(f"Exception during execute_xonsh: {e}", file=sys.stderr)

print("\n--- Captured stdout ---")
print(stdout_capture.getvalue())
print("\n--- Captured stderr ---")
print(stderr_capture.getvalue())