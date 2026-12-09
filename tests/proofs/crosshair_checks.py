"""Assert-style contracts for CrossHair: `crosshair check --analysis_kind=asserts tests/proofs/crosshair_checks.py`.

Leading asserts are preconditions; asserts after the first other statement are postconditions
(a check made only of asserts would prove nothing). "Confirmed over all paths" proves a
contract for every input the preconditions allow; tests/proofs/test_crosshair.py runs each once as a test.
"""

from __future__ import annotations

from leaksheet.api import _parse_if_none_match, _plan_range
from leaksheet.fetcher import CACHE_COLLAPSE_RATIO, COLLAPSE_GUARD_TTL, SERVE_STALE_TTL, _refuses_collapse

_TB = 1 << 40  # keeps int-to-float products exact; no real file or tracker is this large
# Ages are whole seconds: _refuses_collapse compares age only with two integer TTLs.


def check_range_partial_stays_inside_the_file(first: int, last: int, total: int) -> None:
    assert 0 <= first < _TB and 0 <= last < _TB and 0 < total < _TB
    plan = _plan_range(first, last, None, total)
    if plan.kind == "partial":
        assert 0 <= plan.start <= plan.end < total
        assert plan.start == first and plan.end == min(last, total - 1)
    elif plan.kind == "unsatisfiable":
        assert first >= total
    else:
        assert plan.kind == "full" and last < first


def check_range_open_end_reads_to_the_last_byte(first: int, total: int) -> None:
    assert 0 <= first < _TB and 0 < total < _TB
    plan = _plan_range(first, None, None, total)
    assert (plan.kind, plan.start, plan.end) == (("partial", first, total - 1) if first < total else ("unsatisfiable", 0, None))


def check_range_suffix_ends_at_the_last_byte(n: int, total: int) -> None:
    assert 0 <= n < _TB and 0 <= total < _TB
    plan = _plan_range(None, None, n, total)
    if n == 0 or total == 0:
        assert plan.kind == "unsatisfiable"
    else:
        assert (plan.kind, plan.start, plan.end) == ("partial", max(0, total - n), total - 1)


def check_range_unknown_size_never_promises_a_206(first: int, last: int, n: int) -> None:
    assert 0 <= first < _TB and 0 <= last < _TB and 0 < n < _TB
    kinds = {_plan_range(first, last, None, None).kind, _plan_range(first, None, None, None).kind,
             _plan_range(None, None, n, None).kind}
    assert kinds == {"full"}


def check_collapse_growth_always_writes(new: int, failed: int, tabs: int, age: int, old: int, old_tabs: int) -> None:
    assert 0 < new < _TB and 0 <= old <= new and 0 <= old_tabs <= tabs < _TB and 0 <= failed < 1000 and 0 <= age < 1e9
    refused = _refuses_collapse(new, failed, tabs, age, old, old_tabs)
    assert not refused


def check_collapse_past_the_window_never_prefers_the_old_entry(new: int, failed: int, tabs: int, age: int, old: int, old_tabs: int) -> None:
    assert 0 < new < _TB and 0 <= old < _TB and 0 <= tabs < _TB and 0 <= old_tabs < _TB and 0 <= failed < 1000
    assert SERVE_STALE_TTL < age < 1e9
    refused = _refuses_collapse(new, failed, tabs, age, old, old_tabs)
    assert not refused


def check_collapse_refuses_a_shrink_inside_the_window(new: int, tabs: int, age: int, old: int, old_tabs: int) -> None:
    assert 0 < new < old < _TB and new < old * CACHE_COLLAPSE_RATIO and 0 <= tabs < _TB and 0 <= old_tabs < _TB
    assert 0 <= age <= COLLAPSE_GUARD_TTL
    refused = _refuses_collapse(new, 0, tabs, age, old, old_tabs)
    assert refused


def check_collapse_lost_tabs_refused_only_inside_the_short_window(new: int, failed: int, tabs: int, age: int, old: int, old_tabs: int) -> None:
    assert 0 < old <= new < _TB and 0 < failed < 1000 and 0 <= old_tabs < _TB and 0 <= tabs < old_tabs * CACHE_COLLAPSE_RATIO
    assert 0 <= age < 1e9
    refused = _refuses_collapse(new, failed, tabs, age, old, old_tabs)
    assert refused == (age <= COLLAPSE_GUARD_TTL)


def check_if_none_match_reads_back_every_emitted_tag(tag: str) -> None:
    assert 0 < len(tag) <= 16 and all(c in "0123456789abcdef" for c in tag)
    read = [_parse_if_none_match(h) for h in (f'"{tag}"', f'W/"{tag}"', f'"{tag}", "other"')]
    assert read == [tag] * 3
