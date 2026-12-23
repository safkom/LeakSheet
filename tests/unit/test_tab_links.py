from __future__ import annotations

import os
import time

import pytest

from leaksheet.evolution import link_evolutions, link_tab_entries
from leaksheet.models import Artist, Era, MiscEntry, Section, Song, TabSection
from tests.unit.test_evolution import GLASS, PAPER, TIN, song, v


def tracker(eras: dict[str, list[Song]], *tabs: TabSection) -> Artist:
    artist = Artist(name="A", slug="a", tabs=list(tabs), eras=[
        Era(name=name, sections=[Section(songs=songs)]) for name, songs in eras.items()
    ])
    link_evolutions(artist)
    link_tab_entries(artist)
    return artist


def tab(*entries: tuple[str, str], kind: str = "stems", name: str = "Stems") -> TabSection:
    return TabSection(kind=kind, name=name, entries=[
        MiscEntry(name=title, era_name=era, row_index=n, source_tab=kind) for n, (title, era) in enumerate(entries)
    ])


def owners(artist: Artist) -> list[list[int]]:
    songs = [s for era in artist.eras for s in era.songs]
    return [
        [n for n, s in enumerate(songs) if e.evolution is not None and s.evolution == e.evolution]
        for t in artist.tabs for e in t.entries
    ]


def one_song_each() -> dict[str, list[Song]]:
    return {"Era 1": [song(v(PAPER, "V1"))], "Era 2": [song(v(TIN))]}


@pytest.mark.parametrize("name,era,owner", [
    (PAPER, "Era 1", [0]),
    ("PAPER LANTERN", "Era 1", [0]),
    (PAPER, "Era 9", [0]),
    (PAPER, "", [0]),
    ("Paper Lantern [Music Video] [V2]", "Era 1", [0]),
    ("Paper Lantern (Tour Mix)", "Era 1", [0]),
    ("Paper Lantern (Tour Mix", "Era 1", [0]),
    ("Paper Lantern [Stems]", "Era 9", [0]),
    ("(Early) Paper Lantern", "Era 1", [0]),
    ("Paper Lantern\nsecond line\nthird line", "Era 1", [0]),
    ("Paper Lantern\n(second line)", "Era 1", [0]),
    ("Another Name\nPaper Lantern", "Era 1", []),
    ("Ada Fern - Tin Roof", "Era 2", [1]),
    ("Ada Fern - Tin Roof [Acapella]", "Era 2", [1]),
    ("Ada Fern - Tin Roof", "Era 1", []),
    ("Ada Fern - Tin Roof", "", []),
    ("Beat 1", "Era 1", []),
    ("???", "Era 1", []),
    ("[Acapella]", "Era 1", []),
    ("", "Era 1", []),
])
def test_an_entry_finds_the_only_song_with_its_title(name, era, owner):
    assert owners(tracker(one_song_each(), tab((name, era)))) == [owner]


@pytest.mark.parametrize("era,owner", [
    ("Era 1", [0]), ("Era 2", [1]), ("Era 2 [V3]", [1]), ("Era 3", []), ("Era 9", []), ("", []),
])
@pytest.mark.parametrize("name", [PAPER, "Paper Lantern [Stems]", "Ada Fern - Paper Lantern"])
def test_a_shared_title_goes_to_the_song_of_that_era(name, era, owner):
    eras = {"Era 1": [song(v(PAPER, "V1"))], "Era 2": [song(v(PAPER, "V1"))], "Era 3": [song(v(GLASS))]}
    assert owners(tracker(eras, tab((name, era)))) == [owner]


def test_a_song_counts_for_every_era_it_passed_through_under_any_title():
    eras = {
        "Era 1": [song(v(PAPER, "V1", alt_titles=[GLASS]))], "Era 2": [song(v(GLASS, "V2", alt_titles=[PAPER]))],
        "Era 3": [song(v(PAPER, "V1"))],
    }
    assert owners(tracker(eras, tab((PAPER, "Era 2"), ("Ada Fern - Paper Lantern", "Era 2")))) == [[0, 1], [0, 1]]


def test_a_title_shared_twice_in_one_era_is_left_out():
    assert owners(tracker({"Era 1": [song(v(PAPER, "V1")), song(v(PAPER, "V1"))]}, tab((PAPER, "Era 1")))) == [[]]


@pytest.mark.parametrize("title", [PAPER, GLASS])
def test_an_entry_finds_the_whole_evolution_by_any_title_it_has_had(title):
    eras = {
        "Era 1": [song(v(PAPER, "V1", alt_titles=[GLASS]))], "Era 2": [song(v(GLASS, "V2", alt_titles=[PAPER]))],
    }
    assert owners(tracker(eras, tab((title, "Era 1")))) == [[0, 1]]


def test_an_entry_finds_a_song_by_the_title_of_one_version():
    assert owners(tracker({"Era 1": [song(v(PAPER, "V1"), v(GLASS, "V2"))]}, tab((GLASS, "Era 1")))) == [[0]]


def test_an_entry_without_the_artist_finds_a_song_with_one():
    assert owners(tracker({"Era 1": [song(v("Ada Fern - Tin Roof"))]}, tab((TIN, "Era 9")))) == [[0]]


def test_only_the_first_part_of_an_entry_is_the_artist():
    eras = {"Era 1": [song(v("Moon - Side A"))], "Era 2": [song(v("Side A"))]}
    assert owners(tracker(eras, tab(("Duo - Moon - Side A", "Era 1"), ("Duo - Moon - Side A", "Era 2")))) == [[0], []]


def test_an_alt_title_does_not_match():
    assert owners(tracker({"Era 1": [song(v(PAPER, "V1", alt_titles=[GLASS]))]}, tab((GLASS, "Era 1")))) == [[]]


def test_the_name_as_written_wins_over_the_name_without_brackets():
    eras = {"Era 1": [song(v(PAPER)), song(v("Paper Lantern (Remix)"))]}
    assert owners(tracker(eras, tab(("Paper Lantern (Remix)", "Era 1"), (PAPER, "Era 1")))) == [[1], [0]]


def test_an_undecided_title_does_not_fall_through_to_a_looser_reading():
    eras = {
        "Era 1": [song(v("Paper Lantern (Remix)", "V1"))], "Era 2": [song(v("Paper Lantern (Remix)", "V1"))],
        "Era 3": [song(v(PAPER))],
    }
    assert owners(tracker(eras, tab(("Paper Lantern (Remix)", "Era 9")))) == [[]]


@pytest.mark.parametrize("kind,name", [("fakes", "Fakes"), ("other", "🤖 AI Tracks"), ("other", "Songs (AI)")])
def test_fakes_and_ai_tabs_are_not_matched(kind, name):
    assert owners(tracker(one_song_each(), tab((PAPER, "Era 1"), kind=kind, name=name))) == [[]]


@pytest.mark.parametrize("kind", ["misc", "music_videos", "released", "stems", "other"])
def test_every_other_tab_is_matched(kind):
    assert owners(tracker(one_song_each(), tab((PAPER, "Era 1"), kind=kind, name="Rain Edits"))) == [[0]]


def test_tabs_after_a_skipped_one_are_matched():
    tabs = tab((PAPER, "Era 1"), kind="fakes"), tab((PAPER, "Era 1"))
    assert owners(tracker(one_song_each(), *tabs)) == [[], [0]]


def numbers(artist: Artist) -> list[tuple[int | None, list[int]]]:
    return [(s.evolution, s.evolution_order) for era in artist.eras for s in era.songs]


def test_only_lone_songs_that_need_a_number_get_one():
    eras = {
        "Era 1": [song(v(PAPER, "V1")), song(v("Quiet Song")), song(v("River Stone", "V2"), v("River Stone", "V1"))],
        "Era 2": [song(v(PAPER, "V2")), song(v(TIN))],
    }
    assert numbers(tracker(eras, tab((TIN, "Era 2"), (TIN, "Era 2"), (PAPER, "Era 1")))) == [
        (0, [0]), (None, []), (3, [1, 0]), (0, [1]), (5, [0]),
    ]


def test_an_untitled_song_gets_no_number():
    assert numbers(tracker({"Era 1": [song(v("???", "V2"), v("???", "V1"))]}, tab(("???", "Era 1")))) == [(None, [])]


def test_matching_again_gives_the_same_result():
    artist = tracker(one_song_each(), tab((PAPER, "Era 1"), ("Beat 1", "Era 1")))
    first = numbers(artist), owners(artist)
    artist.tabs[0].entries[1].evolution = 7
    link_evolutions(artist)
    link_tab_entries(artist)
    assert (numbers(artist), owners(artist)) == first == ([(0, [0]), (None, [])], [[0], []])


@pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="timed under mutmut")
@pytest.mark.parametrize("name", ["Intro", "Ada Fern - Intro", "((((" * 500, " (" * 1000])
def test_a_title_on_every_row_stays_fast(name):
    songs = [song(v("Intro", "V1")) for _ in range(5000)]
    entries = tab(*[(name, "Era 1")] * 5000)
    start = time.perf_counter()
    tracker({"Era 1": songs}, entries)
    assert time.perf_counter() - start < 2.0


def test_an_unknown_title_behind_an_artist_matches_only_in_full():
    title = "Ada Fern - Unknown Song"
    artist = tracker({"Era 1": [song(v(title))]}, tab(("Unknown Song [Stems]", "Era 1"), (title, "Era 1")))
    assert owners(artist) == [[], [0]]


def test_an_unknown_version_name_matches_nothing():
    artist = tracker({"Era 1": [song(v(TIN, "V1"), v("Unknown Song", "V2"))]}, tab(("Unknown Song [Stems]", "Era 1")))
    assert owners(artist) == [[]]
