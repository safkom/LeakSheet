import ast
import subprocess
import sys
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[2] / "leaksheet"


def _borrowed_private_names(source: str) -> list[str]:
    tree = ast.parse(source)
    borrowed, found = set(), []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            borrowed |= {a.asname or "leaksheet" for a in node.names if a.name.split(".")[0] == "leaksheet"}
        elif isinstance(node, ast.ImportFrom) and (node.level or (node.module or "").split(".")[0] == "leaksheet"):
            borrowed |= {a.asname or a.name for a in node.names}
            found += [f"{node.lineno}: {a.name}" for a in node.names if a.name.startswith("_")]
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr.startswith("_") and not node.attr.startswith("__"):
            if ast.unparse(node.value).split(".")[0] in borrowed:
                found.append(f"{node.lineno}: {ast.unparse(node)}")
    return found


@pytest.mark.parametrize("source", [
    "from leaksheet.covers import _x",
    "from .covers import _x",
    "from leaksheet import covers\ncovers._x()",
    "from leaksheet import covers as c\nc._x()",
    "from . import covers\ncovers._x()",
    "import leaksheet.covers\nleaksheet.covers._x()",
    "import leaksheet.covers as c\nc._x()",
])
def test_every_way_to_borrow_is_seen(source):
    assert len(_borrowed_private_names(source)) == 1


def test_no_module_borrows_a_private_name():
    found = [f"{path.name}:{name}" for path in sorted(PACKAGE.glob("*.py")) for name in _borrowed_private_names(path.read_text())]
    assert found == [], "drop the underscore of a name that another module needs, or move the code: " + ", ".join(found)


def test_error_reporting_starts_before_the_routes_exist():
    order = "import sys, leaksheet.api; m = list(sys.modules); print(m.index('leaksheet.app_logging'), m.index('leaksheet.covers'))"
    out = subprocess.run([sys.executable, "-c", order], capture_output=True, text=True, check=True, cwd=PACKAGE.parent)
    logging_at, routes_at = map(int, out.stdout.split())
    assert logging_at < routes_at
