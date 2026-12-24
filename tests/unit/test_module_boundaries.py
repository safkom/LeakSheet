import ast
import subprocess
import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[2] / "leaksheet"


def _borrowed_private_names(path: Path) -> list[str]:
    tree = ast.parse(path.read_text())
    modules, found = set(), []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "leaksheet":
            names = {alias.name for alias in node.names}
            modules |= names if node.module == "leaksheet" else set()
            found += [f"{path.name}:{node.lineno}: {name}" for name in names if name.startswith("_")]
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id in modules and node.attr.startswith("_") and not node.attr.startswith("__"):
                found.append(f"{path.name}:{node.lineno}: {node.value.id}.{node.attr}")
    return found


def test_no_module_borrows_a_private_name():
    found = [name for path in sorted(PACKAGE.glob("*.py")) for name in _borrowed_private_names(path)]
    assert found == [], "drop the underscore of a name that another module needs, or move the code: " + ", ".join(found)


def test_error_reporting_starts_before_the_routes_exist():
    order = "import sys, leaksheet.api; m = list(sys.modules); print(m.index('leaksheet.app_logging'), m.index('leaksheet.covers'))"
    out = subprocess.run([sys.executable, "-c", order], capture_output=True, text=True, check=True, cwd=PACKAGE.parent)
    logging_at, routes_at = map(int, out.stdout.split())
    assert logging_at < routes_at
