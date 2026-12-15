
from __future__ import annotations

import pytest

from leaksheet.models import (
    Badge,
    _credit_pairs,
    _harvest_bare_credit,
    _hoist_nested_credits,
    parse_song_credits,
    _leading_symbol_len,
    _logical_lines,
    _one_paren_group,
    _scan_credit_groups,
    _skip_spaces,
    _split_alt_aliases,
    _split_credit_parts,
    _trim_separators,
    extract_badge,
    paren_groups,
    parse_highlighted_producers,
    parse_timeline,
)


@pytest.mark.parametrize("name,n", [("© Moon", 0), ("ℵ Moon", 0), ("‼ Moon", 2), ("✨ Moon", 2), ("  Moon", 2)])
def test_leading_symbol_len(name, n):
    assert _leading_symbol_len(name) == n


def test_a_stacked_badge_takes_the_highest_priority_not_the_first_alphabetically():
    assert extract_badge("🏆⭐ Moon") == (Badge.GRAIL, "Moon")
    assert extract_badge("🗑️🥇 Moon") == (Badge.WANTED, "Moon")


@pytest.mark.parametrize("body,parts", [
    (" prod. A & Prod. B", ["prod. A & Prod. B"]),
    ("A, prod. B", ["A", "prod. B"]),
    ("feat. A; ref. / feat. X", ["feat. A", "ref. / feat. X"]),
    ("feat. A, B; prod. C", ["feat. A, B", "prod. C"]),
    ("feat. A; prod. B & Prod. C", ["feat. A", "prod. B & Prod. C"]),
    ("prod. A & eng. B", ["prod. A", "eng. B"]),
    ("prod. A, B", ["prod. A, B"]),
])
def test_split_credit_parts(body, parts):
    assert _split_credit_parts(body) == parts


@pytest.mark.parametrize("text,aliases", [
    ("Vol a1,2, Beta", ["Vol a1,2", "Beta"]),
    ("x1,2a, Beta", ["x1,2a", "Beta"]),
    ("A,B", ["A", "B"]),
    ("10,000 Days, Beta", ["10,000 Days", "Beta"]),
    ('"A, B", C', ['"A, B"', "C"]),
    ("Meet The Woo, Vol. 2, Beta", ["Meet The Woo, Vol. 2", "Beta"]),
    ("1, 2, 3", ["1, 2, 3"]),
])
def test_split_alt_aliases(text, aliases):
    assert _split_alt_aliases(text) == aliases


@pytest.mark.parametrize("value,trimmed", [
    (", A", "A"), (",A", "A"), ("A ,", "A"), ("A,", "A"), ("& A", "A"), ("/ A", "A"), ("A &", "A"), ("A /", "A"),
    ("&Vex", "&Vex"), ("Vex&", "Vex&"), ("A/B", "A/B"),
])
def test_trim_separators(value, trimmed):
    assert _trim_separators(value) == trimmed


def test_credit_pairs_continue_only_after_a_slash():
    assert _credit_pairs("prod. xprod. B") == [("producers", "xprod. B")]
    assert _credit_pairs("ref. / feat. X") == [("refs", "X"), ("featuring", "X")]


@pytest.mark.parametrize("line,expected", [
    ("Prod. by A (JPN)", {"producers": ["A (JPN)"]}),
    ("prod. A [live]", {"producers": ["A [live]"]}),
    ("prod. A)", {"producers": ["A"]}),
    ("prod. A]", {"producers": ["A"]}),
    ("prod. A) & B)", {"producers": ["A) & B"]}),
])
def test_harvest_bare_credit(line, expected):
    collected: dict[str, list[str]] = {}
    assert _harvest_bare_credit(line, collected) is True
    assert collected == expected


def test_skip_spaces_stops_at_the_end():
    assert (_skip_spaces("a  ", 1), _skip_spaces("", 0), _skip_spaces("a b", 1)) == (3, 0, 2)


def test_hoisting_a_nested_credit_keeps_the_text_after_it():
    assert _hoist_nested_credits("feat. A (prod. B) x") == "feat. A ; prod. B x"
    assert _hoist_nested_credits("with A (feat. B)(prod. C) (D)") == "with A ; feat. B; prod. C (D)"


def test_a_stray_closer_is_kept_and_the_credit_after_it_still_read():
    credits = parse_song_credits("Moon)x (feat. Nova)")
    assert (credits.title, credits.featuring) == ("Moon)x", "Nova")


@pytest.mark.parametrize("line,left,collected", [
    ("Moon (prod. X)Tape", "Moon Tape", {"producers": ["X"]}),
    ("Moon (x prod. Y)", "Moon (x prod. Y)", {}),
    ("Moon (", "Moon (", {}),
    ("Moon (  ", "Moon (", {}),
    ("Moon ((prod. X)) Tape", "Moon Tape", {"producers": ["X"]}),
    ("Moon ((prod. X) Tape", "Moon Tape", {"producers": ["X"]}),
    ("Moon (Remix) [Live] Tape", "Moon (Remix) [Live] Tape", {}),
    ("Moon (feat. A (prod. B))", "Moon", {"featuring": ["A"], "producers": ["B"]}),
])
def test_scan_credit_groups(line, left, collected):
    out: dict[str, list[str]] = {}
    assert " ".join(_scan_credit_groups(line, out).split()) == left
    assert out == collected


def test_a_dash_ended_line_joins_one_following_line():
    assert _logical_lines("Nova Vale -\nMoon Tape\nGlass") == ["Nova Vale - Moon Tape", "Glass"]


@pytest.mark.parametrize("text,expected", [
    ("(a)", True), ("(a (b) c)", True), ("(a) and (b)", False), ("(a", False), ("a)", False), ("a (b)", False), ("((a)", False),
])
def test_one_paren_group(text, expected):
    assert _one_paren_group(text) is expected


@pytest.mark.parametrize("text,seps,groups", [
    ("(a) (b (c))", "", ["a", "b (c)"]), ("(a) and (b)", "", None), ("(a", "", None), ("", "", None),
    ("(a), (b)", ",", ["a", "b"]), ("(a)(b)", "", ["a", "b"]), ("((a))", "", ["(a)"]), ("(a))", "", None), ("(a)x", "", None),
    ("  (a)  ", "", ["a"]),
])
def test_paren_groups(text, seps, groups):
    assert paren_groups(text, seps) == groups


def test_a_run_of_four_groups_pairs_up_and_an_odd_run_does_not():
    assert [(e.date, e.event) for e in parse_timeline("(2020) (a) (2021) (b)")] == [("2020", "a"), ("2021", "b")]
    assert [(e.date, e.event) for e in parse_timeline("(2020) (a) (2021) (b) (2022)")] == [("2020", "(a) (2021) (b) (2022)")]
    assert [(e.date, e.event) for e in parse_timeline("(2020) () (2021) (b)")] == [("2021", "b")]
    assert [(e.date, e.event) for e in parse_timeline("() (a) (2021) (b)")] == [("2021", "b")]


def test_a_highlighted_producer_named_n_a_is_dropped():
    assert parse_highlighted_producers("Highlighted Producers:\n- Ada\n- N/A\n- ???\n- Bo") == ["Ada", "Bo"]
