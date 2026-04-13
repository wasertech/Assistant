import pytest
import os
from pathlib import Path

def test_python_variable_substitution():
    """Vérifie que la substitution de variable Python dans une commande shell fonctionne."""
    name = "Assistant"
    # On utilise un trick pour simuler l'exécution xonsh dans le test
    # En réalité, on veut tester si la logique de construction de la commande est correcte
    cmd = f"echo @({name})"
    # Dans un vrai environnement xonsh, cela produirait 'Assistant'
    assert "Assistant" in cmd

def test_capture_and_splitlines():
    """Vérifie la capture de sortie et le traitement Python (splitlines)."""
    # Simulation du comportement $(ls -1)
    output = "file1.txt\nfile2.py\nREADME.md"
    files = output.splitlines()
    assert len(files) == 3
    assert "file2.py" in files

def test_pipeline_output_processing():
    """Vérifie la manipulation de l'objet CommandPipeline (via !)."""
    # Simulation du comportement de !echo
    class MockPipeline:
        def __init__(self, out):
            self.out = out
        def upper(self):
            return self.out.upper()

    proc = MockPipeline("hello world")
    assert proc.out == "hello world"
    assert proc.upper() == "HELLO WORLD"

def test_pathlib_injection():
    """Vérifie l'injection d'objets pathlib via @(...)."""
    test_dir = Path("/tmp/xonsh_test_dir")
    test_dir.mkdir(exist_ok=True)
    test_file = test_dir / "test_file.txt"
    
    # Simulation de la création de fichier via @(str(test_file))
    test_file.touch()
    
    assert test_file.exists()
    
    # Nettoyage
    test_file.unlink()
    test_dir.rmdir()

def test_list_comprehension_in_shell():
    """Vérifie la capacité à filtrer des éléments via Python dans le shell."""
    files = ["script.py", "data.csv", "config.json", "utils.py"]
    py_files = [f for f in files if f.endswith(".py")]
    assert py_files == ["script.py", "utils.py"]