"""Fail when a module's mutation score drops below its committed baseline.

Usage, after `uv run mutmut run`:
    uv run python -m tests.tools.mutation_gate            # compare with the baseline
    uv run python -m tests.tools.mutation_gate --update   # rewrite the baseline

Reads mutmut's per-file results (mutants/leaksheet/*.py.meta).
Why: docs/decisions.md::tests/tools/mutation_gate.py.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from mutmut.stats import status_by_exit_code

ROOT = Path(__file__).resolve().parents[2]
BASELINE = ROOT / "tests" / "mutation_baseline.json"
MUTANTS = ROOT / "mutants"
CAUGHT = frozenset({"killed", "timeout", "segfault", "caught by type check"})
UNSCORED = frozenset({"not checked", "skipped", "check was interrupted by user"})
# Timeouts depend on machine load, so a score may wobble by a mutant or two between runs.
TOLERANCE = 0.5
# Deleted tests shrink `scored` and `caught` together under mutate_only_covered_lines, so the ratio alone hides it.
COUNT_MARGIN = (10, 0.01)


def scores(mutants_dir: Path = MUTANTS) -> dict[str, dict]:
    """Per module: mutants caught, mutants scored, score in percent."""
    out = {}
    for meta in sorted((mutants_dir / "leaksheet").glob("*.py.meta")):
        codes = json.loads(meta.read_text())["exit_code_by_key"].values()
        scored = [s for s in (status_by_exit_code[c] for c in codes) if s not in UNSCORED]
        if scored:
            caught = sum(s in CAUGHT for s in scored)
            out[meta.name.removesuffix(".py.meta")] = {
                "caught": caught, "scored": len(scored), "score": round(100 * caught / len(scored), 1),
            }
    return out


def regressions(current: dict[str, dict], baseline: dict[str, dict]) -> list[str]:
    """One line per baseline module that is missing, scores below baseline - TOLERANCE,
    or loses more scored or caught mutants than COUNT_MARGIN allows."""
    lines = []
    for module, base in sorted(baseline.items()):
        now = current.get(module)
        if now is None:
            lines.append(f"{module}: no results (was {base['score']}%)")
        elif now["score"] < base["score"] - TOLERANCE:
            lines.append(f"{module}: {now['score']}% < baseline {base['score']}%")
        else:
            for key in ("scored", "caught"):
                if base[key] - now[key] > max(COUNT_MARGIN[0], COUNT_MARGIN[1] * base[key]):
                    lines.append(
                        f"{module}: {key} {now[key]} < baseline {base[key]}; "
                        "run --update after a deliberate code removal, else tests were lost"
                    )
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--update", action="store_true", help="write the current scores as the baseline")
    args = parser.parse_args(argv)
    current = scores()
    if not current:
        print("no mutmut results under mutants/leaksheet; run `uv run mutmut run` first")
        return 2
    if args.update:
        BASELINE.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n")
        print(f"baseline written: {len(current)} modules")
        return 0
    for module, now in sorted(current.items()):
        print(f"{module:14} {now['score']:5}%  ({now['caught']}/{now['scored']})")
    failed = regressions(current, json.loads(BASELINE.read_text()))
    for line in failed:
        print("REGRESSION", line)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
