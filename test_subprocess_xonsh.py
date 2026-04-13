import subprocess
import os

code_to_run = "print('Hello from xonsh!')"
try:
    result = subprocess.run(
        ["xonsh", "-c", code_to_run],
        capture_output=True,
        text=True,
        check=True # Raise an exception for non-zero exit codes
    )
    print("--- Subprocess STDOUT ---")
    print(result.stdout)
    print("--- Subprocess STDERR ---")
    print(result.stderr)
    print(f"--- Subprocess Exit Code: {result.returncode} ---")
except subprocess.CalledProcessError as e:
    print(f"Subprocess failed with exit code {e.returncode}")
    print(f"STDOUT: {e.stdout}")
    print(f"STDERR: {e.stderr}")
except Exception as e:
    print(f"An error occurred: {e}")

# Test with original multi-line code
code_to_run_multi = """
mkdir -p ~/Demo
cd ~/Demo
ls
x = 42
print(f"Commande Shell : 'ls' exécuté dans {os.getcwd().strip()}") # Using os.getcwd() for pwd in standalone test
print(f"Code Python : x est égal à {x}, et son carré est {x**2}")
"""
print("\n--- Testing Multi-line Code ---")
try:
    result_multi = subprocess.run(
        ["xonsh", "-c", code_to_run_multi],
        capture_output=True,
        text=True,
        check=True
    )
    print("--- Multi-line STDOUT ---")
    print(result_multi.stdout)
    print("--- Multi-line STDERR ---")
    print(result_multi.stderr)
    print(f"--- Multi-line Exit Code: {result_multi.returncode} ---")
except subprocess.CalledProcessError as e:
    print(f"Multi-line Subprocess failed with exit code {e.returncode}")
    print(f"STDOUT: {e.stdout}")
    print(f"STDERR: {e.stderr}")
except Exception as e:
    print(f"An error occurred with multi-line code: {e}")
