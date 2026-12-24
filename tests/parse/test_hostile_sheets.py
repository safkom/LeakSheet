from __future__ import annotations

import html
import os
import time

import pytest

from leaksheet.parser import parse_sheet

CELL_LIMIT = 50_000
BUDGET_S = 3.0
HEADER = ("Era", "Name", "Notes", "Track Length", "File Date", "Leak Date", "Available Length", "Quality", "Link(s)")
ERA = ("1 OG File(s)\n1 Full", "First Light", "", "", "", "", "", "", "")


def _sheet(*rows: tuple[str, ...]) -> str:
    def cell(text: str) -> str:
        return f"<td>{html.escape(text).replace(chr(10), '<br>')}</td>"

    body = "".join(f"<tr>{''.join(map(cell, row))}</tr>" for row in (HEADER, ERA, *rows))
    return f"<html><body><table><tbody>{body}</tbody></table></body></html>"


def _song(name: str = "Paper Lantern", notes: str = "A note", era: str = "First Light", link: str = "") -> tuple[str, ...]:
    return (era, name, notes, "3:02", "Jan 5, 2020", "Jan 9, 2021", "Full", "CD Quality", link)


def _filled(unit: str, opening: str = "", closing: str = "") -> str:
    room = CELL_LIMIT - len(opening) - len(closing)
    return opening + (unit * (room // len(unit))) + closing


def _numbered(pattern: str, count: int, joiner: str) -> str:
    return joiner.join(pattern.format(n) for n in range(count))


CELLS = {
    "aliases": {"name": f"Paper Lantern\n({_numbered('alias {}', 3500, ', ')})"},
    "alias lines": {"name": "Paper Lantern\n" + _numbered("(alias {})", 3500, "\n")},
    "features": {"name": f"Paper Lantern (feat. {_numbered('Guest {}', 3500, ', ')})"},
    "credit groups": {"name": "Paper Lantern " + _numbered("(prod. Maker {})", 2500, " ")},
    "version tags": {"name": "Paper Lantern " + _numbered("[V{}]", 6000, " ")},
    "open brackets": {"name": _filled("(", "Paper Lantern ")},
    "nested brackets": {"name": f"Paper Lantern {'(' * 20_000}{')' * 20_000}"},
    "samples": {"notes": _numbered("Samples 'Song {}' by Singer {}.".replace("{}", "{0}"), 1200, " ")},
    "file names": {"notes": _numbered("OG Filename: take{}.wav", 1800, "\n")},
    "links": {"link": _numbered("https://pillows.su/f/{:032x}", 900, "\n")},
    "long digits": {"name": f"Paper Lantern [V{'1' * 5000}]"},
}


@pytest.fixture
def budget():
    start = time.perf_counter()
    yield
    if "MUTANT_UNDER_TEST" not in os.environ:
        assert time.perf_counter() - start < BUDGET_S


@pytest.mark.parametrize("shape", CELLS)
def test_one_cell_at_the_size_limit_parses_in_seconds(shape, budget):
    artist = parse_sheet(_sheet(_song(**CELLS[shape]), _song("River Stone")), "Nova Vale")
    assert [s.base_name for e in artist.eras for s in e.songs][-1] == "River Stone"


@pytest.mark.parametrize("era", ["Era number {}", "Glass Season part {}", "Era{}"])
def test_thousands_of_eras_parse_in_seconds(era, budget):
    artist = parse_sheet(_sheet(*(_song(f"Song {n}", era=era.format(n)) for n in range(6000))), "Nova Vale")
    assert artist.total_versions == 6000


def test_digits_in_the_stats_cell_do_not_fail_the_parse():
    stats = ("9" * 5000 + " OG File(s)", "Glass Season", "", "", "", "", "", "", "")
    assert parse_sheet(_sheet(_song(), stats, _song("River Stone")), "Nova Vale").total_versions == 2
