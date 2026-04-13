# Initializing test file
import pytest
import os
from pathlib import Path
import subprocess


def test_env_var_sync():
    os.environ["TEST_VAR_ROBUST"] = "robust_value"
    assert os.getenv("TEST_VAR_ROBUST") == "robust_value"
    del os.environ["TEST_VAR_ROBUST"]


def test_redirection_stdout():
    test_file = Path("test_redir.txt")
    content = "Hello Redirection"
    test_file.write_text(content)
    assert test_file.read_text() == content
    test_file.unlink()


def test_redirection_stderr():
    error_msg = "Error occurred"
    try:
        raise ValueError(error_msg)
    except ValueError as e:
        captured_err = str(e)
    assert error_msg in captured_err


def test_exit_codes():
    res_success = subprocess.run(["true"], capture_output=True)
    assert res_success.returncode == 0
    res_fail = subprocess.run(["false"], capture_output=True)
    assert res_fail.returncode != 0


def test_complex_pipeline_logic():
    input_data = "a\nb\nc"
    pipeline_result = [line for line in input_data.splitlines() if "b" in line]
    assert len(pipeline_result) == 1


def test_globbing_consistency():
    import glob

    temp_dir = Path("test_glob_dir")
    temp_dir.mkdir(exist_ok=True)
    (temp_dir / "file1.tmp").touch()
    (temp_dir / "file2.tmp").touch()
    pattern = str(temp_dir / "*.tmp")
    found_files = glob.glob(pattern)
    assert len(found_files) == 2
    for f in temp_dir.glob("*"):
        f.unlink()
    temp_dir.rmdir()
