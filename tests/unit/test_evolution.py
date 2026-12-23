from __future__ import annotations

import os
import time
from collections import defaultdict

import pytest

from leaksheet.evolution import link_evolutions
from leaksheet.models import Artist, Era, Section, Song, SongVersion
from leaksheet.parser import song_match_key

PAPER = "Paper Lantern"
GLASS = "Glass Harbor"
TIN = "Tin Roof"
RIVER = "River Stone"


def v(name: str, tag: str | None = None, **fields) -> SongVersion:
    return SongVersion(name=name, version_tag=tag, available_length="Rumored", **fields)


def song(*versions: SongVersion) -> Song:
    name = versions[0].name
    return Song(base_name=name, song_key=song_match_key(name), versions=list(versions))


def linked(*eras: list[Song]) -> Artist:
    artist = Artist(name="A", slug="a", eras=[
        Era(name=f"Era {n}", sections=[Section(songs=songs)]) for n, songs in enumerate(eras, 1)
    ])
    link_evolutions(artist)
    return artist


def groups(*eras: list[Song]) -> list[list[str]]:
    found = defaultdict(list)
    for era in linked(*eras).eras:
        for s in era.songs:
            if s.evolution is not None:
                found[s.evolution] += [f"{x.name} {x.version_tag or '-'}" for x in s.versions]
    return sorted(found.values())


def renamed_song() -> list[list[Song]]:
    return [
        [song(v(PAPER, "V1", alt_titles=[GLASS]), v(PAPER, "V2"))],
        [song(v(GLASS, "V3", alt_titles=[PAPER]))],
    ]


class TestGrouping:
    def test_a_renamed_song_is_one_evolution(self):
        assert groups(*renamed_song()) == [["Paper Lantern V1", "Paper Lantern V2", "Glass Harbor V3"]]

    def test_a_later_song_of_the_same_name_stays_apart(self):
        note = "Not related to the later song of the same name."
        assert groups(
            [song(v(RIVER, "V1", notes=note), v(RIVER, "V2"))],
            [song(v("Moss x River Stone", "V1"), v("Moss x River Stone", "V2"))],
            [song(v(RIVER, "V3-V4"))],
            [song(v("RIVER STONE", "V5"))],
        ) == [
            ["Moss x River Stone V1", "Moss x River Stone V2", "River Stone V3-V4", "RIVER STONE V5"],
            ["River Stone V1", "River Stone V2"],
        ]

    def test_same_title_with_the_same_number_stays_apart(self):
        assert groups([song(v(PAPER, "V1"))], [song(v(PAPER, "V1"))]) == [["Paper Lantern V1"]] * 2

    def test_a_range_covers_its_numbers(self):
        assert groups([song(v(PAPER, "V3-V7"))], [song(v(PAPER, "V5"))]) == [["Paper Lantern V3-V7"], ["Paper Lantern V5"]]

    @pytest.mark.parametrize("tag", ["V3-7", "V3 - V7", "V3-V7, Alt."])
    def test_other_ways_to_write_a_range(self, tag):
        assert len(groups([song(v(PAPER, tag))], [song(v(PAPER, "V5"))])) == 2

    @pytest.mark.parametrize("tag", ["V3-V?", "V3-V??", "V3?", "V3-?"])
    def test_an_open_range_counts_its_first_number(self, tag):
        assert groups([song(v(PAPER, tag))], [song(v(PAPER, "V4"))]) == [[f"Paper Lantern {tag}", "Paper Lantern V4"]]

    def test_a_one_sided_link_continues_the_numbers(self):
        assert groups(
            [song(v(PAPER, "V1"), v(PAPER, "V2"))], [song(v(GLASS, "V3", alt_titles=[PAPER]))],
        ) == [["Paper Lantern V1", "Paper Lantern V2", "Glass Harbor V3"]]

    def test_a_one_sided_link_fills_a_gap(self):
        assert groups(
            [song(v(PAPER, "V1"), v(PAPER, "V3"))], [song(v(GLASS, "V2", alt_titles=[PAPER]))],
        ) == [["Paper Lantern V1", "Paper Lantern V3", "Glass Harbor V2"]]

    def test_a_one_sided_link_over_a_gap_is_refused(self):
        assert groups([song(v(PAPER, "V1"), v(PAPER, "V2"))], [song(v(GLASS, "V9", alt_titles=[PAPER]))]) == []

    def test_a_two_sided_link_may_skip_numbers(self):
        assert groups(
            [song(v(PAPER, "V1", alt_titles=[GLASS]))], [song(v(GLASS, "V9", alt_titles=[PAPER]))],
        ) == [["Paper Lantern V1", "Glass Harbor V9"]]

    def test_the_whole_group_is_checked(self):
        artist = linked(
            [song(v(PAPER, "V1", alt_titles=[GLASS, TIN]), v(PAPER, "V2"))],
            [song(v(GLASS, "V3", alt_titles=[PAPER]))],
            [song(v(TIN, "V3", alt_titles=[PAPER]))],
        )
        assert [s.evolution for era in artist.eras for s in era.songs] == [0, 0, None]

    def test_a_two_sided_link_wins_over_a_closer_one_sided_link(self):
        assert groups(
            [song(v(PAPER, "V1", alt_titles=[GLASS]))],
            [song(v(TIN, "V2", alt_titles=[PAPER])), song(v(GLASS, "V2", alt_titles=[PAPER]))],
        ) == [["Paper Lantern V1", "Glass Harbor V2"]]

    def test_numbers_that_follow_the_eras_win_over_numbers_that_do_not(self):
        artist = linked([song(v(PAPER, "V3"))], [song(v(PAPER, "V2"))], [song(v(PAPER, "V3"))])
        assert [s.evolution for era in artist.eras for s in era.songs] == [0, 1, 1]

    def test_the_closer_numbers_win(self):
        artist = linked([song(v(PAPER, "V1"))], [song(v(PAPER, "V9"))], [song(v(PAPER, "V4"), v(PAPER, "V9"))])
        assert [s.evolution for era in artist.eras for s in era.songs] == [0, 1, 0]

    def test_an_artist_prefix_is_the_same_title(self):
        assert groups([song(v("Duo - Paper Lantern", "V1"))], [song(v(PAPER, "V2"))]) == [
            ["Duo - Paper Lantern V1", "Paper Lantern V2"]
        ]

    def test_a_version_under_its_own_name_counts_as_a_title(self):
        assert groups([song(v(PAPER, "V1"), v(GLASS, "V2"))], [song(v(GLASS, "V3"))]) == [
            ["Paper Lantern V1", "Glass Harbor V2", "Glass Harbor V3"]
        ]

    def test_a_note_about_another_song_does_not_block(self):
        assert groups([song(v(PAPER, "V1", notes='Unrelated to "Rose Gate".'))], [song(v(PAPER, "V2"))]) == [
            ["Paper Lantern V1", "Paper Lantern V2"]
        ]

    @pytest.mark.parametrize("note", [
        "Not related to the later song of the same name.", "unrelated to the V2 song with the same title",
    ])
    @pytest.mark.parametrize("noted", [0, 1])
    def test_a_note_blocks_from_either_side(self, note, noted):
        first, second = [v(PAPER, f"V{n + 1}", notes=note if n == noted else None) for n in range(2)]
        assert len(groups([song(first)], [song(second)])) == 2

    def test_a_noted_song_still_joins_under_another_title(self):
        note = "Not related to the later song of the same name."
        assert groups(
            [song(v(PAPER, "V1", notes=note, alt_titles=[GLASS]))], [song(v(GLASS, "V2", alt_titles=[PAPER]))],
        ) == [["Paper Lantern V1", "Glass Harbor V2"]]

    def test_remixes_join_only_remixes(self):
        artist = linked(
            [song(v(PAPER, "V1")), song(v("Paper Lantern (Remix)", "V2", alt_titles=[PAPER]))],
            [song(v("Paper Lantern (Remix)", "V3"))],
        )
        assert [s.evolution for era in artist.eras for s in era.songs] == [None, 0, 0]

    @pytest.mark.parametrize("name", ["???", "[Unknown Duo Collaborations]", "Unknown Duo Song"])
    def test_unknown_titles_never_join(self, name):
        assert groups([song(v(name, "V1"))], [song(v(name, "V2"))]) == []

    def test_a_two_character_title_still_links(self):
        assert groups([song(v("24", "V1"))], [song(v("24", "V2"))]) == [["24 V1", "24 V2"]]

    def test_a_two_character_alt_title_links_nothing(self):
        assert groups([song(v("24", "V1"))], [song(v(GLASS, "V2", alt_titles=["24"]))]) == []

    def test_a_placeholder_alt_title_links_nothing(self):
        assert groups([song(v(PAPER, "V1", alt_titles=["???"]))], [song(v(GLASS, "V2", alt_titles=["???"]))]) == []

    def test_songs_without_a_shared_title_have_no_id(self):
        artist = linked([song(v(PAPER, "V1")), song(v(GLASS, "V2"))])
        assert [(s.evolution, s.evolution_order) for s in artist.eras[0].songs] == [(None, []), (None, [])]


class TestUnnumberedSongs:
    def test_an_unnumbered_song_joins_the_only_evolution_of_its_title(self):
        assert groups([song(v(PAPER, "V1"))], [song(v(PAPER, "V2"))], [song(v(PAPER))]) == [
            ["Paper Lantern V1", "Paper Lantern V2", "Paper Lantern -"]
        ]

    def test_an_unnumbered_song_between_two_evolutions_stays_apart(self):
        assert len(groups([song(v(PAPER, "V1"))], [song(v(PAPER, "V1"))], [song(v(PAPER))])) == 3

    def test_unnumbered_songs_of_one_title_join(self):
        assert groups([song(v(PAPER))], [song(v(PAPER))]) == [["Paper Lantern -", "Paper Lantern -"]]

    def test_an_alt_title_does_not_join_an_unnumbered_song(self):
        assert groups([song(v(PAPER, "V1"))], [song(v(GLASS, alt_titles=[PAPER]))]) == []

    def test_a_noted_unnumbered_song_stays_apart(self):
        note = "Unrelated to the song of the same name."
        assert len(groups([song(v(PAPER, "V1"))], [song(v(PAPER, notes=note))])) == 2


class TestLimits:
    def test_a_huge_number_is_ignored(self):
        assert groups([song(v(PAPER, "V1-V999999999"))], [song(v(PAPER, "V2"))]) == [
            ["Paper Lantern V1-V999999999", "Paper Lantern V2"]
        ]

    def test_linking_twice_gives_the_same_result(self):
        artist = linked(*renamed_song(), [song(v(TIN))])
        artist.eras[2].songs[0].evolution = 7
        artist.eras[2].songs[0].evolution_order = [3]
        before = [(s.evolution, s.evolution_order) for era in artist.eras[:2] for s in era.songs]
        link_evolutions(artist)
        assert [(s.evolution, s.evolution_order) for era in artist.eras for s in era.songs] == [*before, (None, [])]

    @pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="timed under mutmut")
    @pytest.mark.parametrize("tag", [None, "V1", "V{n}"])
    def test_thousands_of_songs_with_one_title_stay_fast(self, tag):
        songs = [
            song(v("Freestyle Night", tag and tag.format(n=n % 999), alt_titles=["Late Freestyle"])) for n in range(5000)
        ]
        start = time.perf_counter()
        linked(songs)
        assert time.perf_counter() - start < 1.0
