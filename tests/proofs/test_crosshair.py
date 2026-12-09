"""Every CrossHair contract in crosshair_checks.py, run as a Hypothesis test in the offline gate.

A check's leading asserts are its preconditions: a draw that fails one is discarded, as CrossHair does.
The proof itself is `crosshair check` (nightly); this keeps the contracts from rotting between runs.
"""

from __future__ import annotations

import ast
import inspect
import sys
import typing

import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from leaksheet.fetcher import COLLAPSE_GUARD_TTL, SERVE_STALE_TTL
from tests.proofs import crosshair_checks

_EDGES = [0, 1, 2, COLLAPSE_GUARD_TTL, COLLAPSE_GUARD_TTL + 1, SERVE_STALE_TTL, SERVE_STALE_TTL + 1, (1 << 40) - 1]
_BY_TYPE = {
    int: st.sampled_from(_EDGES) | st.integers(0, 3000),
    float: st.sampled_from([float(e) for e in _EDGES]) | st.floats(0, 2e6),
    str: st.text("0123456789abcdef", min_size=1, max_size=16),
}
_CHECKS = [f for name, f in inspect.getmembers(crosshair_checks, inspect.isfunction) if name.startswith("check_")]


def _precondition_lines(fn) -> set[int]:
    body = ast.parse(inspect.getsource(fn)).body[0].body
    lines, first = set(), inspect.getsourcelines(fn)[1]
    for stmt in body:
        if not isinstance(stmt, ast.Assert):
            break
        lines.update(range(first + stmt.lineno - 1, first + stmt.end_lineno))
    return lines


@pytest.mark.parametrize("check", _CHECKS, ids=lambda f: f.__name__)
def test_contract(check):
    hints = typing.get_type_hints(check)
    params = [p for p in inspect.signature(check).parameters]
    pre = _precondition_lines(check)

    @settings(suppress_health_check=[HealthCheck.filter_too_much, HealthCheck.too_slow])
    @given(st.tuples(*(_BY_TYPE[hints[p]] for p in params)))
    def run(args):
        try:
            check(*args)
        except AssertionError:
            frame = sys.exc_info()[2]
            while frame.tb_next is not None and frame.tb_frame.f_code is not check.__code__:
                frame = frame.tb_next
            assume(not (frame.tb_frame.f_code is check.__code__ and frame.tb_lineno in pre))
            raise

    run()
