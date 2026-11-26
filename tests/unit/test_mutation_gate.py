"""The mutation ratchet: scores from mutmut's result files, and what counts as a drop."""

import json

from tests.tools.mutation_gate import TOLERANCE, regressions, scores


def _meta(tmp_path, module, codes):
    folder = tmp_path / "leaksheet"
    folder.mkdir(exist_ok=True)
    keys = {f"leaksheet.{module}.x_f__mutmut_{i}": c for i, c in enumerate(codes)}
    (folder / f"{module}.py.meta").write_text(json.dumps({"exit_code_by_key": keys}))


def test_scores_count_kills_timeouts_and_crashes_as_caught(tmp_path):
    # killed, survived, timeout, segfault, not checked, no tests
    _meta(tmp_path, "parser", [1, 0, -24, -11, None, 33])
    assert scores(tmp_path) == {"parser": {"caught": 3, "scored": 5, "score": 60.0}}


def test_a_module_with_nothing_checked_has_no_score(tmp_path):
    _meta(tmp_path, "config", [None, None])
    assert scores(tmp_path) == {}


def test_a_drop_beyond_the_tolerance_is_a_regression():
    base = {"parser": {"score": 80.0}}
    assert regressions({"parser": {"score": 80.0 - TOLERANCE}}, base) == []
    assert regressions({"parser": {"score": 79.0}}, base) == ["parser: 79.0% < baseline 80.0%"]


def test_a_baseline_module_without_results_is_a_regression():
    assert regressions({}, {"models": {"score": 70.0}}) == ["models: no results (was 70.0%)"]
