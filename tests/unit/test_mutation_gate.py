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
    base = {"parser": {"score": 80.0, "scored": 100, "caught": 80}}
    same = {"scored": 100, "caught": 80}
    assert regressions({"parser": {"score": 80.0 - TOLERANCE, **same}}, base) == []
    assert regressions({"parser": {"score": 79.0, **same}}, base) == ["parser: 79.0% < baseline 80.0%"]


def test_a_baseline_module_without_results_is_a_regression():
    assert regressions({}, {"models": {"score": 70.0, "scored": 10, "caught": 7}}) == ["models: no results (was 70.0%)"]


def test_losing_scored_or_caught_mutants_beyond_the_margin_is_a_regression():
    base = {"api": {"score": 80.0, "scored": 2000, "caught": 1600}}
    assert regressions({"api": {"score": 80.0, "scored": 1981, "caught": 1585}}, base) == []
    # 21 lost of 2000 exceeds 1%; the ratio is unchanged, which is the deleted-tests case
    out = regressions({"api": {"score": 80.0, "scored": 1979, "caught": 1584}}, base)
    assert len(out) == 1 and "scored 1979" in out[0] and "--update" in out[0]
    out = regressions({"api": {"score": 80.0, "scored": 1990, "caught": 1583}}, base)
    assert len(out) == 1 and "caught 1583" in out[0]


def test_the_count_margin_is_at_least_ten_for_a_small_module():
    base = {"config": {"score": 90.0, "scored": 50, "caught": 45}}
    assert regressions({"config": {"score": 90.0, "scored": 40, "caught": 36}}, base) == []
    out = regressions({"config": {"score": 90.0, "scored": 39, "caught": 35}}, base)
    assert len(out) == 1 and "scored 39" in out[0]
