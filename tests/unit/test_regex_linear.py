"""Every module-level regex in leaksheet/ stays linear on hostile 32 KB input.

Spreadsheet cells, page titles and tab names are attacker-controlled and
uncapped, so one super-linear pattern is a CPU denial of service. This walks
all compiled patterns instead of pinning them one at a time, so a new
quadratic pattern fails here the day it is added.
"""
import importlib
import os
import re
import time

import pytest

# mutmut routes every call through a trampoline: timing there measures the instrumentation.
pytestmark = pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="timed under mutmut")

MODULES = ["leaksheet.config", "leaksheet.models", "leaksheet.parser", "leaksheet.fetcher", "leaksheet.streaming", "leaksheet.api"]
UNITS = [
    "1", "1 ", " ", "\n", "a\n", "(", "((", "[", "a ", "a,", "&", "-", "/", " /",
    "feat. ", "prod. ", "down ", "fix ", "Samples a's 'x ", '{name:"',
    "x and y ", "x feat y ",
]
SIZE = 32 * 1024
BUDGET_S = 0.1

# Used only with .match() at a known position, never .search(): timing them
# with .search would measure a call the code never makes.
ANCHORED = {"_OG_QUOTED_NAME_PATTERN", "_SAMPLE_POSSESSIVE_PATTERN"}


def _patterns():
    for mod_name in MODULES:
        mod = importlib.import_module(mod_name)
        for name, value in vars(mod).items():
            items = list(value.values()) if isinstance(value, dict) else value if isinstance(value, (list, tuple)) else [value]
            for item in items:
                for pat in (item if isinstance(item, tuple) else (item,)):
                    if isinstance(pat, re.Pattern):
                        yield pytest.param(name, pat, id=f"{mod_name}.{name}")


@pytest.mark.parametrize("name,pattern", list(_patterns()))
def test_pattern_is_linear(name, pattern):
    run = pattern.match if name in ANCHORED else pattern.search
    for unit in UNITS:
        text = (unit * (SIZE // len(unit) + 1))[:SIZE]
        # The "\n!" tail: a `.+$` without DOTALL rescans a long line that ends
        # before a newline, from every start.
        for probe in (text, "a" + text + "!", text + "\n!"):
            start = time.perf_counter()
            run(probe)
            elapsed = time.perf_counter() - start
            assert elapsed < BUDGET_S, f"{name} took {elapsed:.2f}s on {unit!r} x {SIZE}"


def _link_cell(hrefs=800, typed=400):
    from leaksheet.parser import _Cell

    def hexid(n):
        return f"{n * 2654435761 % 2**128:032x}"
    links = [f"https://pillows.su/f/{hexid(n)}" for n in range(hrefs)]
    text = " ".join(f"https://pillows.su/f/{hexid(hrefs + n)}" for n in range(typed))
    return _Cell(text, links=links)


def _hot_calls():
    from leaksheet import fetcher, models, parser

    return [
        ("extract_samples", models.extract_samples, "Samples a's 'x " * 2200),
        ("extract_samples_quoted", models.extract_samples, 'Samples "a" by b, ' * 1800),
        ("parse_song_credits", models.parse_song_credits, "(" * SIZE),
        ("clean_sample_artist", models._clean_sample_artist, "x" + " " * SIZE + "y"),
        ("parse_era_stats", models.parse_era_stats, "1" * SIZE),
        ("infer_artist_name", fetcher._infer_artist_name, "a" + " " * SIZE + "x"),
        ("clean_tab_name", fetcher._clean_tab_name, "a" + " " * SIZE + "x"),
        ("cell_links", parser._cell_links, _link_cell()),
        ("text_links", lambda cell: parser._text_links(cell, cell.links), _link_cell()),
    ]


@pytest.mark.parametrize("label,func,arg", [pytest.param(*c, id=c[0]) for c in _hot_calls()])
def test_hot_function_is_linear(label, func, arg):
    start = time.perf_counter()
    func(arg)
    assert time.perf_counter() - start < 2 * BUDGET_S, label
