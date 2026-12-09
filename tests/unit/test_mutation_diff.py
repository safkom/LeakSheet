"""tests/tools/mutation_diff.py names functions as mutmut does and maps diff hunks to them."""

from pathlib import Path

from tests.tools import mutation_diff


def test_function_names_follow_mutmut_mangling():
    names = {name for name, _, _ in mutation_diff.mutmut_functions(Path("leaksheet/fetcher.py"))}
    assert {"x__refuses_collapse", "x_content_hash", "xǁPhaseTimerǁ__init__"} <= names


def test_hunks_map_to_new_side_lines_and_deletions_to_their_neighbour(monkeypatch):
    diff = "+++ b/leaksheet/x.py\n@@ -10,2 +12,3 @@\n@@ -40,3 +44,0 @@\n+++ /dev/null\n@@ -1 +0,0 @@\n"
    monkeypatch.setattr(mutation_diff.subprocess, "check_output", lambda args, **kw: "base" if "merge-base" in args else diff)
    assert mutation_diff.changed_lines("main") == {Path("leaksheet/x.py"): {12, 13, 14, 44}}
