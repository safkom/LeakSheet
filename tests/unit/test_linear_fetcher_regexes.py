
from __future__ import annotations

import random
import re
import time

import pytest

from leaksheet.fetcher import _clean_tab_name, _infer_artist_name

_OLD_PAREN_STRIP = re.compile(r"\s*[\(\[][^)\]]*[\)\]]\s*$")
_NEW_PAREN_STRIP = re.compile(r"\s*[\(\[][^()\[\]]*[\)\]]\s*$")


def _old_clean_tab_name(name: str) -> str:
    from leaksheet.fetcher import _EMOJI_RE

    clean = _EMOJI_RE.sub(" ", name).strip().lower()
    while (stripped := re.sub(r"[\(\[][^)\]]*[\)\]]\s*$", "", clean).strip()) != clean:
        clean = stripped
    clean = re.sub(r"\s*/\s*", " / ", clean)
    return re.sub(r"\s+", " ", clean).strip()


_ALPHABET = [" ", "a", "Tracker", "-", "PUBLIC", "(x)", "[y]", "()", "[]"]


def _random_titles(n: int = 3000):
    rng = random.Random(20260917)
    for _ in range(n):
        yield "".join(rng.choice(_ALPHABET) for _ in range(rng.randint(0, 10)))


def test_paren_strip_matches_the_old_pattern():
    for name in [
        "Drake Tracker (reup 12.29.25) - Google Drive",
        "Playboi Carti Tracker [Official]",
        "No brackets here",
        "Unclosed (paren",
        "Unclosed [bracket",
        "(((((",
        "[[[[[",
        "(a(a(a(a",
        *_random_titles(),
    ]:
        old = _OLD_PAREN_STRIP.search(name)
        new = _NEW_PAREN_STRIP.search(name)
        assert (old.span() if old else None) == (new.span() if new else None), repr(name)


def test_infer_artist_name_still_strips_trailing_parens():
    assert _infer_artist_name("Drake Tracker (reup 12.29.25) - Google Drive") == "Drake"
    assert _infer_artist_name("Playboi Carti Tracker [Official]") == "Playboi Carti"


@pytest.mark.parametrize(
    ("name", "old_result", "new_result"),
    [
        ("Name (a [b)", "Name", "Name (a"),
        ("Name [a (b]", "Name", "Name [a"),
    ],
)
def test_mismatched_inner_brackets_strip_the_inner_group_now(name, old_result, new_result):
    assert _OLD_PAREN_STRIP.search(name)
    assert name[: _OLD_PAREN_STRIP.search(name).start()].strip() == old_result
    assert _infer_artist_name(name) == new_result


def test_clean_tab_name_matches_the_old_function():
    for name in [
        "🎵 Unreleased (WIP)",
        "Grails / Wanted",
        "Best Of [Official]",
        "No brackets",
        "(((((",
        *_random_titles(),
    ]:
        assert _clean_tab_name(name) == _old_clean_tab_name(name), repr(name)


@pytest.mark.parametrize(
    "hostile",
    [
        "(" * 16_000 + "x",
        "[" * 16_000 + "x",
        "(a" * 16_000,
    ],
)
def test_paren_strip_is_linear_on_hostile_names(hostile):
    start = time.perf_counter()
    _infer_artist_name(hostile)
    assert time.perf_counter() - start < 0.5


@pytest.mark.parametrize(
    "hostile",
    [
        "(" * 16_000 + "x",
        "(a" * 16_000,
    ],
)
def test_clean_tab_name_is_linear_on_hostile_names(hostile):
    start = time.perf_counter()
    _clean_tab_name(hostile)
    assert time.perf_counter() - start < 0.5
