"""Tests for ``optimize_code`` — redundant-import detection in submitted code.

Covers the two no-op patterns the xonsh tool prunes before execution:
- duplicate imports within the same submitted block, and
- imports of a module already bound in the live session context (the
  "cd into the cwd you're already in" no-op).

Plus the safety guarantees: never raises on unparseable input, and never
removes an import that *restores* a name the block rebound.
"""

from assistant.tools import optimize_code


class TestOptimizeCode:
    def test_empty_input_returns_empty(self):
        code, warnings = optimize_code("")
        assert code == ""
        assert warnings == []

    def test_none_input_returns_none(self):
        code, warnings = optimize_code(None)
        assert code is None
        assert warnings == []

    def test_within_block_duplicate_removed(self):
        code = "import os\nimport os\nprint('hi')\n"
        out, warnings = optimize_code(code)
        assert out.count("import os") == 1
        assert "print('hi')" in out
        assert len(warnings) == 1

    def test_within_block_duplicate_keeps_first(self):
        code = "import os\nimport os\nprint(os)\n"
        out, _ = optimize_code(code)
        assert out == "import os\nprint(os)"

    def test_already_in_session_context_removed(self):
        out, warnings = optimize_code("import os", {"os": 1})
        assert out == ""
        assert len(warnings) == 1

    def test_single_line_import_does_not_swallow_statement(self):
        # Regression: removing `import sys` from `import sys; sys.exit(5)`
        # must NOT wipe the shared line.
        out, warnings = optimize_code("import sys; sys.exit(5)", {"sys": 1})
        assert out == "sys.exit(5)"
        assert len(warnings) == 1

    def test_single_line_partial_keeps_remaining_statement(self):
        # Removing an import that shares a line keeps the rest of the line.
        out, _ = optimize_code("import os; print('hi')\n", {"os": 1})
        assert out == "print('hi')"

    def test_import_from_in_session_context_removed(self):
        out, warnings = optimize_code("from os.path import join", {"join": 1})
        assert out == ""
        assert warnings

    def test_unparseable_input_returns_unchanged(self):
        code = 'git commit -m "wip"'
        out, warnings = optimize_code(code)
        assert out == code
        assert warnings == []

    def test_guard_does_not_remove_import_restoring_assigned_name(self):
        # `x = 5` rebinds `x`; `from os import x` restores it — must NOT be pruned.
        code = "x = 5\nfrom os import x\nprint(x)\n"
        out, warnings = optimize_code(code)
        assert out == code
        assert warnings == []

    def test_guard_does_not_remove_when_any_binding_reassigned(self):
        code = "y = 5\nimport os\nprint(os)\n"
        out, warnings = optimize_code(code)
        assert out == code
        assert warnings == []

    def test_partial_removal_keeps_non_redundant_import(self):
        code = "import os\nimport sys\nimport os\nprint(os, sys)\n"
        out, warnings = optimize_code(code, {"os": 1})
        assert "import sys" in out
        assert out.count("import os") == 0
        assert len(warnings) == 2

    def test_no_redundancy_returns_unchanged(self):
        code = "import os\nimport sys\nprint(os, sys)\n"
        out, warnings = optimize_code(code)
        assert out == code
        assert warnings == []

    def test_asname_binding_detected(self):
        # `import os as o` binds `o`; a later `import os as o` duplicates it.
        code = "import os as o\nimport os as o\nprint(o)\n"
        out, warnings = optimize_code(code)
        assert out.count("import os as o") == 1
        assert "print(o)" in out
        assert len(warnings) == 1

    def test_submodule_import_binds_parent(self):
        # `import os.path` binds `os`; an already-imported `os` makes it
        # redundant (importing os already exposes os.path).
        out, warnings = optimize_code("import os.path", {"os": 1})
        assert out == ""
        assert warnings

    def test_submodule_import_kept_without_prior(self):
        code = "import os.path\nprint(os.path)\n"
        out, warnings = optimize_code(code)
        assert out == code
        assert warnings == []

    def test_note_format_mentions_redundancy(self):
        out, warnings = optimize_code("import os", {"os": 1})
        assert out == ""
        assert warnings
        assert "session" in warnings[0].lower()
