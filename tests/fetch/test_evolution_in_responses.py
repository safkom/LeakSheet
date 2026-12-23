from __future__ import annotations

import pytest

from leaksheet import fetcher
from leaksheet.fetcher import async_fetch_and_parse
from leaksheet.models import Artist
from tests.conftest import HEADER, read_synthetic, table

URL = "https://docs.google.com/spreadsheets/d/SYNTH123/htmlview"


def _rows(era: str, name: str) -> list[list[str]]:
    return [
        ["1 Full", era, "", "", "", "", "", ""],
        [era, name, "", "3:00", "Jan 1, 2020", "Full", "CD Quality", '<a href="https://pillows.su/f/aaa">aaa</a>'],
    ]


FIRST = _rows("Debut Era", "Paper Lantern [V1]")
SECOND = _rows("Second Era", "Glass Harbor [V2]\n(Paper Lantern)")


@pytest.fixture
def fetch(workbook_client, patch_sheets_client):
    async def _fetch(tabs: dict[str, str], names: dict[str, str]) -> Artist:
        patch_sheets_client(workbook_client(tabs, tab_names=names))
        return await async_fetch_and_parse(URL, use_cache=False, write_cache=False)

    return _fetch


def _evolutions(artist: Artist) -> dict[str, tuple[int | None, list[int]]]:
    return {s.base_name: (s.evolution, s.evolution_order) for era in artist.eras for s in era.songs}


ONE_EVOLUTION = {"Paper Lantern": (0, [0]), "Glass Harbor": (0, [1])}


async def test_a_parsed_tracker_carries_evolutions(fetch):
    artist = await fetch({"100": table([HEADER, *FIRST, *SECOND])}, {"100": "Unreleased"})
    assert _evolutions(artist) == ONE_EVOLUTION


async def test_a_hub_workbook_links_songs_across_tabs(fetch):
    artist = await fetch(
        {"100": read_synthetic("hub_tab"), "500": table([HEADER, *FIRST]), "600": table([HEADER, *SECOND])},
        {"100": "Main", "500": "Rare & Lost", "600": "Leaks"},
    )
    assert _evolutions(artist) == ONE_EVOLUTION


STEMS = table([
    ["Era", "Name", "Notes", "Length", "Link(s)"],
    ["", "Debut Era", "", "", ""],
    ["Debut Era", "Paper Lantern [Acapella]", "", "3:00", '<a href="https://pillows.su/f/ccc">ccc</a>'],
])
WITH_STEMS = (
    {"100": table([HEADER, *FIRST, *SECOND]), "200": STEMS}, {"100": "Unreleased", "200": "Stems"},
)


def _entry_numbers(artist: Artist) -> list[int | None]:
    return [entry.evolution for tab in artist.tabs for entry in tab.entries]


async def test_a_parsed_tracker_carries_the_songs_of_its_tab_entries(fetch):
    assert _entry_numbers(await fetch(*WITH_STEMS)) == [0]


async def test_failing_tab_matching_keeps_the_evolutions(fetch, monkeypatch, caplog):
    def broken(artist):
        raise RuntimeError("boom")

    monkeypatch.setattr(fetcher, "link_tab_entries", broken)
    artist = await fetch(*WITH_STEMS)
    assert _evolutions(artist) == ONE_EVOLUTION
    assert _entry_numbers(artist) == [None]
    assert [r.levelname for r in caplog.records if r.name == "leaksheet.fetcher" and r.exc_info] == ["ERROR"]


async def test_a_failing_rule_still_serves_the_tracker(fetch, monkeypatch, caplog):
    def broken(artist):
        raise RuntimeError("boom")

    monkeypatch.setattr(fetcher, "link_evolutions", broken)
    artist = await fetch({"100": table([HEADER, *FIRST])}, {"100": "Unreleased"})
    assert _evolutions(artist) == {"Paper Lantern": (None, [])}
    assert [r.levelname for r in caplog.records if r.name == "leaksheet.fetcher" and r.exc_info] == ["ERROR"]
