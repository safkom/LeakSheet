"""Mutation-test only the leaksheet/ functions changed since a base ref.

Usage, before a commit (about 2 minutes plus the changed functions' mutants):
    uv run python -m tests.tools.mutation_diff [--base main]
Fails when the changed functions of a module score below that module's baseline.
Why: docs/decisions.md::tests/tools/mutation_diff.py.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from tests.tools.mutation_gate import BASELINE, CAUGHT, MUTANTS, ROOT, TOLERANCE, UNSCORED, status_by_exit_code

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def changed_lines(base: str) -> dict[Path, set[int]]:
    """{source file: new-side line numbers} of the working tree against merge-base(base, HEAD)."""
    merge_base = subprocess.check_output(["git", "merge-base", base, "HEAD"], cwd=ROOT, text=True).strip()
    diff = subprocess.check_output(["git", "diff", "-U0", merge_base, "--", "leaksheet/*.py"], cwd=ROOT, text=True)
    lines: dict[Path, set[int]] = {}
    path = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = None if line.endswith("/dev/null") else Path(line[6:])
        elif path is not None and (m := _HUNK.match(line)):
            start, count = int(m[1]), int(m[2] or 1)
            # A pure deletion names the line after it: the function it sat in still changed.
            lines.setdefault(path, set()).update(range(start, start + count) if count else {max(start, 1)})
    return lines


def mutmut_functions(path: Path) -> list[tuple[str, int, int]]:
    """(mutmut's mangled name, first line, last line) for each function mutmut mutates in *path*."""
    out = []
    for node in ast.parse((ROOT / path).read_text()).body:  # mutmut mutates top-level functions and methods
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append((f"x_{node.name}", _first_line(node), node.end_lineno))
        elif isinstance(node, ast.ClassDef):
            out += [(f"xǁ{node.name}ǁ{f.name}", _first_line(f), f.end_lineno) for f in node.body
                    if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))]
    return out


def _first_line(node: ast.AST) -> int:
    return min([node.lineno, *(d.lineno for d in getattr(node, "decorator_list", []))])


def changed_functions(base: str) -> tuple[list[str], list[str]]:
    """(mutant globs of the changed functions, notes on changed lines mutmut never mutates)."""
    globs, notes = [], []
    for path, lines in sorted(changed_lines(base).items()):
        module = ".".join(path.with_suffix("").parts)
        spans = mutmut_functions(path)
        source = (ROOT / path).read_text().splitlines()
        hit = {name for name, first, last in spans if any(first <= n <= last for n in lines)}
        outside = sorted(
            n for n in lines
            if n <= len(source) and source[n - 1].strip() and not any(first <= n <= last for _, first, last in spans)
        )
        globs += [f"{module}.{name}__mutmut_*" for name in sorted(hit)]
        if outside:
            shown = ", ".join(map(str, outside[:8])) + (" ..." if len(outside) > 8 else "")
            notes.append(f"{path}: module-level lines {shown} changed; mutmut does not mutate them")
    return globs, notes


def score_changed(globs: list[str]) -> dict[str, dict]:
    """Per module: caught, scored, score and survivors among the mutants of *globs*."""
    pattern = re.compile("|".join(re.escape(g).replace(r"\*", ".*") for g in globs))
    out: dict[str, dict] = {}
    for meta in sorted((MUTANTS / "leaksheet").glob("*.py.meta")):
        for key, code in json.loads(meta.read_text())["exit_code_by_key"].items():
            status = status_by_exit_code[code]
            if not pattern.fullmatch(key) or status in UNSCORED:
                continue
            row = out.setdefault(meta.name.removesuffix(".py.meta"), {"caught": 0, "scored": 0, "survivors": []})
            row["scored"] += 1
            if status in CAUGHT:
                row["caught"] += 1
            else:
                row["survivors"].append(key)
    for row in out.values():
        row["score"] = round(100 * row["caught"] / row["scored"], 1)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default="main", help="compare with merge-base(BASE, HEAD); default main")
    args = parser.parse_args(argv)
    globs, notes = changed_functions(args.base)
    for note in notes:
        print(note)
    if not globs:
        print("no changed function in leaksheet/")
        return 0
    print(f"{len(globs)} changed functions")
    # A warm mutants/ measures coverage on the old mutated copy, so changed files lose results.
    shutil.rmtree(ROOT / MUTANTS.name, ignore_errors=True)
    run = subprocess.run(["mutmut", "run", *globs], cwd=ROOT, capture_output=True, text=True, check=False)
    if run.returncode:
        print(run.stdout[-3000:], run.stderr[-1000:], sep="\n")
        return 2
    current, baseline = score_changed(globs), json.loads(BASELINE.read_text())
    failed = False
    for module, row in sorted(current.items()):
        floor = baseline.get(module, {}).get("score", 0.0) - TOLERANCE
        verdict = "ok" if row["score"] >= floor else "BELOW"
        failed |= verdict == "BELOW"
        print(f"{module:12} {row['score']:5}%  ({row['caught']}/{row['scored']})  module floor {floor:.1f}%  {verdict}")
        for key in row["survivors"]:
            print(f"    survived: {key}   (uv run mutmut show {key})")
    if not current:
        print("no scored mutants: mutmut did not run, or no test covers the changed lines")
        return 2
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
