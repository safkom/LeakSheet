from __future__ import annotations

import os
import time
from collections import defaultdict

import pytest

from leaksheet.evolution import MAX_SONGS_PER_TITLE, link_evolutions, read_date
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
    def test_titles_made_of_punctuation_are_not_the_same_song(self):
        assert groups([song(v("...", quality="CD Quality"))], [song(v("!!!", quality="CD Quality"))]) == []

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

    @pytest.mark.parametrize("first,second,joined", [
        ("V1", "V2", True), ("V1", "V3", False), ("V1", "V4", False), ("V4", "V1", False), ("V1-V3", "V4-V6", True), ("V4-V6", "V1-V3", True),
    ])
    def test_a_one_sided_link_between_equal_sides_needs_neighbouring_numbers(self, first, second, joined):
        found = groups([song(v(PAPER, first))], [song(v(GLASS, second, alt_titles=[PAPER]))])
        assert len(found) == joined

    @pytest.mark.parametrize("tags,joined", [
        (["V4"], True), (["V4", "V5"], True), (["V5"], False), (["V5", "V6"], False), (["V4", "V6"], False),
    ])
    def test_the_smaller_side_may_continue_without_a_gap(self, tags, joined):
        found = groups(
            [song(v(PAPER, "V1"), v(PAPER, "V2"), v(PAPER, "V3"))],
            [song(*(v(GLASS, tag, alt_titles=[PAPER]) for tag in tags))],
        )
        assert len(found) == joined

    @pytest.mark.parametrize("small,joined", [("V1", True), ("V4", True), ("V6", True), ("V8", False)])
    @pytest.mark.parametrize("small_first", [True, False])
    def test_the_smaller_side_is_judged_wherever_it_stands(self, small, joined, small_first):
        few = [song(v(GLASS, small, alt_titles=[PAPER]))]
        many = [song(v(PAPER, "V2"), v(PAPER, "V3"), v(PAPER, "V5"))]
        assert len(groups(*((few, many) if small_first else (many, few)))) == joined

    @pytest.mark.parametrize("tag,evolutions", [("v1", 2), ("V1", 2), ("v2", 1)])
    def test_a_lowercase_number_counts(self, tag, evolutions):
        assert len(groups([song(v(PAPER, "v1"))], [song(v(PAPER, tag))])) == evolutions

    def test_one_title_may_skip_numbers(self):
        assert len(groups([song(v(PAPER, "V1"))], [song(v(PAPER, "V9"))])) == 1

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

    def test_the_gap_counts_from_the_end_of_the_lower_song(self):
        artist = linked([song(v(PAPER, "V1"))], [song(v(PAPER, "V1-V5"))], [song(v(PAPER, "V9"))])
        assert [s.evolution for era in artist.eras for s in era.songs] == [0, 1, 1]

    def test_one_era_is_as_good_as_the_next(self):
        artist = linked([song(v(PAPER, "V3")), song(v("PAPER LANTERN", "V2"))], [song(v(PAPER, "V3"))])
        assert [s.evolution for era in artist.eras for s in era.songs] == [0, 0, 1]

    def test_only_the_first_part_of_a_title_is_the_artist(self):
        assert len(groups([song(v("Duo - Moon - Side A", "V1"))], [song(v("Moon - Side A", "V2"))])) == 1
        assert groups([song(v("Duo - Moon - Side A", "V1"))], [song(v("Side A", "V2"))]) == []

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

    def test_a_three_character_alt_title_links(self):
        assert len(groups([song(v("Ivy", "V1"))], [song(v(GLASS, "V2", alt_titles=["Ivy"]))])) == 1

    def test_songs_after_an_unknown_one_still_join(self):
        assert len(groups([song(v("???", "V1")), song(v(PAPER, "V1"))], [song(v(PAPER, "V2"))])) == 1

    def test_a_placeholder_alt_title_links_nothing(self):
        assert groups([song(v(PAPER, "V1", alt_titles=["???"]))], [song(v(GLASS, "V2", alt_titles=["???"]))]) == []

    def test_an_untitled_version_does_not_link_its_song(self):
        assert groups([song(v(PAPER, "V1"), v("Untitled", "V2"))], [song(v(GLASS, "V3"), v("Untitled", "V4"))]) == []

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
    @pytest.mark.parametrize("tag", [None, "V{n}"])
    @pytest.mark.parametrize("extra", [0, 1])
    def test_a_title_shared_by_too_many_songs_links_nothing(self, tag, extra):
        many = [song(v(PAPER, tag and tag.format(n=n + 1))) for n in range(MAX_SONGS_PER_TITLE + extra)]
        assert len(groups(many)) == (len(many) if extra else 1)

    @pytest.mark.parametrize("tag", [None, "V{n}"])
    def test_a_title_past_the_limit_does_not_stop_the_others(self, tag):
        def tagged(n):
            return tag and tag.format(n=n)

        many = [song(v(PAPER, tagged(n + 1))) for n in range(MAX_SONGS_PER_TITLE + 1)]
        many[0].versions[0].alt_titles = [GLASS]
        artist = linked([*many, song(v(TIN, tagged(1)))], [song(v(TIN, tagged(2)))])
        first, second = artist.eras[0].songs[-1], artist.eras[1].songs[0]
        assert first.evolution == second.evolution is not None

    def test_an_overused_title_does_not_hide_a_songs_other_title(self):
        many = [song(v(PAPER, f"V{n + 1}")) for n in range(MAX_SONGS_PER_TITLE + 1)]
        many[0].versions[0].alt_titles = [GLASS, TIN, RIVER]
        partners = [song(v(title, f"V{200 + i}", alt_titles=[PAPER])) for i, title in enumerate((GLASS, TIN, RIVER))]
        artist = linked([*many, *partners])
        first, *_, glass, tin, river = artist.eras[0].songs
        assert first.evolution == glass.evolution == tin.evolution == river.evolution is not None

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


def strip(*eras: list[Song]) -> list[str]:
    placed = {}
    for era in linked(*eras).eras:
        for s in era.songs:
            assert s.evolution == 0
            for version, place in zip(s.versions, s.evolution_order, strict=True):
                assert place not in placed
                placed[place] = version.notes or f"{version.name} {version.version_tag}"
    assert sorted(placed) == list(range(len(placed)))
    return [placed[place] for place in sorted(placed)]


def bare(label: str, **dates) -> SongVersion:
    return v(PAPER, notes=label, **dates)


V1, V2, V3 = "Paper Lantern V1", "Paper Lantern V2", "Paper Lantern V3"


class TestOrder:
    def test_songs_interleave_by_number(self):
        assert strip([
            song(v(PAPER, "V1", alt_titles=[TIN]), v(PAPER, "V3")), song(v(TIN, "V2", alt_titles=[PAPER])),
        ]) == [V1, "Tin Roof V2", V3]

    def test_a_range_sorts_by_its_first_number(self):
        assert strip([song(v(PAPER, "V3"))], [song(v(PAPER, "V1-V2"))]) == ["Paper Lantern V1-V2", V3]

    def test_numbered_demos_of_one_song_keep_their_order(self):
        assert strip(
            [song(v(PAPER, "Demo 1"), v(PAPER, "Demo 2", leak_date="2019"), v(PAPER, "Demo 3", file_date="2016"))],
            [song(v(PAPER, "Demo 4"))],
        ) == [f"Paper Lantern Demo {n}" for n in (1, 2, 3, 4)]

    def test_a_numbered_demo_does_not_move_the_other_versions(self):
        assert strip([
            song(v(PAPER, "Demo 1", leak_date="2020"), v(PAPER, "Demo 2", leak_date="2018"),
                 bare("early", leak_date="2017"), bare("middle", leak_date="2019")),
        ], [song(v(PAPER, "V1"))]) == ["early", "Paper Lantern Demo 1", "middle", "Paper Lantern Demo 2", V1]

    def test_a_plain_demo_sorts_by_date(self):
        assert strip(
            [song(v(PAPER, "Demo", leak_date="2020"), bare("early", leak_date="2017"))], [song(v(PAPER))],
        )[:2] == ["early", "Paper Lantern Demo"]

    def test_equal_numbers_keep_sheet_order(self):
        assert strip([song(v(PAPER, "V1", notes="first"), v(PAPER, "V1", notes="second"))], [song(v(PAPER, "V2"))]) == [
            "first", "second", V2,
        ]

    def test_a_file_date_places_an_unnumbered_version(self):
        assert strip(
            [song(v(PAPER, "V1", file_date="1/1/2020"), v(PAPER, "V2", file_date="3/1/2020"))],
            [song(bare("N", file_date="2/1/2020"))],
        ) == [V1, "N", V2]

    def test_the_newest_file_date_goes_after_the_last_dated_version(self):
        assert strip(
            [song(v(PAPER, "V1", file_date="1/1/2020"), bare("N", file_date="5/1/2020"))], [song(v(PAPER, "V2"))],
        ) == [V1, "N", V2]

    def test_several_dated_versions_go_in_oldest_first(self):
        assert strip(
            [song(v(PAPER, "V1", file_date="1/1/2020"))],
            [song(bare("late", file_date="5/1/2020"), bare("early", file_date="2/1/2020"))],
        ) == [V1, "early", "late"]

    def test_a_late_leak_stays_in_its_era(self):
        assert strip(
            [song(v(PAPER, "V1"), bare("N", leak_date="1/1/2024"))], [song(v(PAPER, "V2", leak_date="1/1/2021"))],
        ) == [V1, "N", V2]

    def test_without_a_dated_number_the_era_decides(self):
        assert strip([song(v(PAPER, "V1"), bare("N", file_date="1/1/2030"))], [song(v(PAPER, "V2"))]) == [V1, "N", V2]

    def test_the_nearest_earlier_era_is_used(self):
        assert strip(
            [song(v(PAPER, "V1"))], [song(v(PAPER, "V2"))], [song(bare("N"))], [song(v(PAPER, "V3"))],
        ) == [V1, V2, "N", V3]

    def test_no_earlier_era_goes_first(self):
        assert strip([song(bare("N"))], [song(v(PAPER, "V1"))]) == ["N", V1]

    def test_one_era_orders_by_leak_date_then_position(self):
        assert strip(
            [song(
                v(PAPER, "V1"), bare("undated"), bare("undated too"),
                bare("March", leak_date="Mar 2021"), bare("January", leak_date="Jan 5, 2021"),
            )],
            [song(v(PAPER, "V2"))],
        ) == [V1, "January", "March", "undated", "undated too", V2]

    def test_one_era_puts_file_dates_before_leak_dates(self):
        assert strip(
            [song(v(PAPER, "V1"), bare("leaked", leak_date="2019"), bare("filed", file_date="2020"))],
            [song(v(PAPER, "V2"))],
        ) == [V1, "filed", "leaked", V2]

    @pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="timed under mutmut")
    def test_thousands_of_versions_stay_fast(self):
        dates = [f"{n % 12 + 1}/{n % 28 + 1}/{2000 + n % 25}" for n in range(6000)]
        eras = [
            [song(*(v(PAPER, "V1", file_date=d) for d in dates))],
            [song(*(v(PAPER, file_date=d) for d in dates), *(v(PAPER, leak_date=d) for d in dates))],
        ]
        start = time.perf_counter()
        linked(*eras)
        assert time.perf_counter() - start < 1.0

    def test_only_unnumbered_versions_order_by_file_date(self):
        assert strip(
            [song(bare("newer", file_date="2022"))], [song(bare("older", file_date="2021"))],
        ) == ["older", "newer"]

    def test_only_unnumbered_versions_without_a_file_date_follow_their_era(self):
        assert strip(
            [song(bare("one", leak_date="2022"))], [song(bare("two", leak_date="2021"))], [song(bare("three"))],
        ) == ["one", "two", "three"]


@pytest.mark.parametrize("text,date", [
    ("1/5/2020", (2020, 1, 5)), ("Jan 5, 2020", (2020, 1, 5)), ("January 5th, 2020", (2020, 1, 5)),
    ("Jan 2020", (2020, 1, 0)), ("September, 2020", (2020, 9, 0)), ("2020", (2020, 0, 0)), ("25/12/2020", (2020, 0, 0)),
    ("12/31/2020", (2020, 12, 31)), ("13/1/2020", (2020, 0, 0)), ("1/32/2020", (2020, 0, 0)), ("0/5/2020", (2020, 0, 0)),
    ("3-14-20", (2020, 3, 14)), ("3/14/20", (2020, 3, 14)), ("3-14-2020", (2020, 3, 14)), ("3-14-99", (1999, 3, 14)),
    ("1/2/69", (2069, 1, 2)), ("1/2/70", (1970, 1, 2)), ("14-3-20", (2020, 0, 0)), ("9/99/99", (1999, 0, 0)),
    ("2020-03-14", (2020, 3, 14)), ("2020-3-4", (2020, 3, 4)), ("2020-13-14", (2020, 0, 0)),
    ("3/14-20", None), ("3-14-200", None), ("13-14-20201", None), ("1-2", None),
    ("Sept. 9 2020", (2020, 9, 9)), ("Summer 2020", (2020, 0, 0)), ("4/2020", (2020, 0, 0)),
    ("N/A", None), ("Info Needed", None), ("12345", None), ("", None), (None, None),
])
def test_read_date(text, date):
    assert read_date(text) == date
