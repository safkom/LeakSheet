
from __future__ import annotations

import pytest
from pydantic import BaseModel

from leaksheet.models import (
    Artist,
    Badge,
    Era,
    Section,
    Song,
    SongVersion,
    _clean_sample_artist,
    split_alt_aliases,
    _with_excluded,
    extract_og_filenames,
    extract_samples,
    parse_era_stats,
    parse_song_credits,
    parse_timeline,
    parse_tracker_stats,
    slugify,
    strip_og_filename_lines,
    version_sort_key,
)


def test_song_dict_surfaces_badge_and_primary_version_fields():
    song = Song(
        base_name="Synth Song",
        versions=[
            SongVersion(
                name="Synth Song", badge=Badge.WANTED, available_length="Full",
                quality="High Quality", track_length="3:14", leak_date="2020-01-02",
                file_date="2019-12-31",
            ),
            SongVersion(name="Synth Song", badge=Badge.GRAIL),
        ],
    )
    d = song.dict()
    assert d["badge"] == "grail"
    assert (d["available_length"], d["quality"], d["track_length"]) == ("Full", "High Quality", "3:14")
    assert (d["leak_date"], d["file_date"]) == ("2020-01-02", "2019-12-31")


@pytest.mark.parametrize(
    ("model", "field"),
    [(Era(name="E", sections=[Section(songs=[Song(base_name="S")])]), "sections"),
     (Artist(name="A", slug="a", eras=[Era(name="E")]), "eras")],
)
def test_rebuilt_children_are_excluded_from_the_native_dump(monkeypatch, model, field):
    seen: list[object] = []
    original = BaseModel.model_dump

    def spy(self, **kwargs):
        if type(self) is type(model):
            seen.append(kwargs.get("exclude"))
        return original(self, **kwargs)

    monkeypatch.setattr(BaseModel, "model_dump", spy)
    model.dict()
    assert seen == [{field}]


def test_with_excluded_merges_every_exclude_shape_without_mutating_input():
    assert _with_excluded({}, "x")["exclude"] == {"x"}
    assert _with_excluded({"exclude": {"a"}}, "x")["exclude"] == {"a", "x"}
    assert _with_excluded({"exclude": {"a": True}}, "x")["exclude"] == {"a": True, "x": True}
    assert _with_excluded({"exclude": ["a"]}, "x")["exclude"] == {"a", "x"}
    original = {"exclude": {"a"}}
    _with_excluded(original, "x")
    assert original == {"exclude": {"a"}}


def test_slugify_drops_punctuation_and_collapses_separators():
    assert slugify("Hello, World!") == "hello-world"
    assert slugify("a - b") == "a-b"
    assert slugify("-a-") == "a"


def test_version_sort_key_unnumbered_family_sorts_as_number_zero():
    assert version_sort_key("Demo", 5) == (1, 0, 5)
    assert version_sort_key("Demo 7", 5) == (1, 7, 5)


def test_parse_timeline_skips_blank_lines_and_empty_events():
    events = parse_timeline("(2016) First\n\n(2017) Second\n(2018)\n( ) Orphan")
    assert [(e.date, e.event) for e in events] == [("2016", "First"), ("2017", "Second")]


def test_era_stats_every_label_variant():
    plain = parse_era_stats("3 OG Files\n4 Full\n5 Tagged\n6 Partial\n7 Snippets\n8 Stem Bounces\n9 Unavailable\n18 Total")
    assert (plain.og_files, plain.full, plain.tagged, plain.partial) == (3, 4, 5, 6)
    assert (plain.snippets, plain.stem_bounces, plain.unavailable, plain.stated_total) == (7, 8, 9, 18)
    singular = parse_era_stats("1 OG File\n2 Snippet(s)\n3 Stem Bounce(s)")
    assert (singular.og_files, singular.snippets, singular.stem_bounces) == (1, 2, 3)
    assert parse_era_stats("5 Snippet(").snippets == 5
    assert parse_era_stats("").og_files == 0


def test_stat_labels_collapse_inner_whitespace():
    assert parse_tracker_stats("616 Total   Links", "", "", "").total_links == 616


def test_tracker_stats_empty_cells_are_all_zero():
    assert parse_tracker_stats("", "", "", "").model_dump() == dict.fromkeys(
        parse_tracker_stats("", "", "", "").model_dump(), 0
    )


def test_tracker_stats_plural_labels():
    s = parse_tracker_stats(
        "11 Total Links\n12 Missing Links\n13 Sources Needed\n14 Not Available",
        "21 Lossless\n22 CD Quality\n23 High Quality\n24 Low Quality\n25 Recordings\n26 Not Available",
        "31 Total Full\n32 OG Files\n33 Stem Bounces\n34 Full\n35 Tagged\n36 Partial\n37 Snippets\n38 Unavailable",
        "41 Best Of\n42 Special\n43 Grails\n44 Wanted\n45 Worst Of",
    )
    assert s.model_dump() == {
        "total_links": 11, "missing_links": 12, "sources_needed": 13, "not_available_links": 14,
        "lossless": 21, "cd_quality": 22, "high_quality": 23, "low_quality": 24,
        "recordings": 25, "not_available_quality": 26,
        "total_full": 31, "og_files": 32, "stem_bounces": 33, "full": 34, "tagged": 35,
        "partial": 36, "snippets": 37, "unavailable": 38,
        "best_of": 41, "special": 42, "grails": 43, "wanted": 44, "worst_of": 45,
    }


def test_tracker_stats_singular_and_misspelled_labels():
    s = parse_tracker_stats(
        "11 Total Link\n12 Missing Link\n14 Not Avaliable",
        "25 Recording\n26 Not Avaliable",
        "32 OG File\n33 Stem Bounce\n37 Snippet",
        "43 Grail",
    )
    assert (s.total_links, s.missing_links, s.not_available_links) == (11, 12, 14)
    assert (s.recordings, s.not_available_quality) == (25, 26)
    assert (s.og_files, s.stem_bounces, s.snippets, s.grails) == (32, 33, 37, 43)
    assert parse_tracker_stats("14 Not Available", "26 Not Available", "", "").not_available_links == 14


def test_split_alt_aliases_splits_short_parts_too():
    assert split_alt_aliases("abc, def") == ["abc", "def"]
    assert split_alt_aliases("ab, cde") == ["ab", "cde"]


def test_unbracketed_credit_tail_keeps_a_nested_closer_and_trims_separators():
    assert parse_song_credits("T\n(Alt) prod. A (B) C)").producers == "A (B) C"
    assert parse_song_credits("T\n(Alt) prod. A &").producers == "A"
    assert parse_song_credits("T\n(Alt) prod. Xan").producers == "Xan"


def test_empty_credit_values_are_not_recorded():
    assert parse_song_credits("T\n(Alt) prod.").producers is None
    c = parse_song_credits("Song (prod.)")
    assert (c.title, c.producers) == ("Song", None)


def test_bare_credit_line_keeps_trailing_capital_x():
    assert parse_song_credits("T\nProd.by DJ MAX").producers == "DJ MAX"


def test_alt_title_made_of_x_is_kept():
    assert parse_song_credits("T\nX").alt_titles == ["X"]


def test_nested_group_flattens_only_when_both_halves_are_credits():
    c = parse_song_credits("Song\n(Some Title (feat. B))")
    assert c.alt_titles == ["Some Title (feat. B)"]
    assert c.featuring is None


def test_joined_credit_drops_a_name_contained_in_a_longer_value():
    assert parse_song_credits("T (prod. A) (prod. A)").producers == "A"
    assert parse_song_credits("T (prod. A) (prod. A & B)").producers == "A & B"


def test_og_filename_separators_and_prose():
    assert extract_og_filenames("OG Filename - foo.mp3") == ["foo.mp3"]
    assert extract_og_filenames("OG Filename: Track X") == ["Track X"]
    assert extract_og_filenames("OG Filenames are unknown") == []
    assert extract_og_filenames('OG Filename: "a.mp3" is the name') == ["a.mp3"]


def test_og_continuation_reaches_the_last_line_and_trims_trailing_space():
    assert extract_og_filenames("OG Filename: foo &") == ["foo"]
    assert extract_og_filenames("OG Filename: a &\nb") == ["a", "b"]
    assert extract_og_filenames('OG Filename: "foo & "\nbar') == ["foo", "bar"]


def test_og_continuation_lines_are_stripped_from_notes():
    notes = "intro\nOG Filenames: a &\nb\nafter"
    assert strip_og_filename_lines(notes) == "intro\nafter"


def test_mid_line_quoted_og_filename_is_found_once():
    assert extract_og_filenames('a\nb\nOG Filename: "x.mp3"') == ["x.mp3"]
    assert extract_og_filenames('prose OG Filename: "a.mp3" more\nnext') == ["a.mp3"]
    assert extract_og_filenames('(OG Filename: "q.mp3")') == ["q.mp3"]


def test_clean_sample_artist_trims_separators_and_bounds_length():
    assert _clean_sample_artist("Foo; bar") == "Foo"
    assert _clean_sample_artist("Nova Vale.") == "Nova Vale"
    assert _clean_sample_artist("A. and B") == "A"
    assert _clean_sample_artist("Foo and.") == "Foo"
    assert _clean_sample_artist("Lil X.") == "Lil X"
    assert _clean_sample_artist("Lil X and Bob") == "Lil X"
    assert _clean_sample_artist("a" * 60) == "a" * 60
    assert _clean_sample_artist("a" * 61) is None


def test_sample_without_artist_is_just_the_title():
    assert extract_samples('Samples "Some Song"') == ["Some Song"]


def test_a_title_before_the_lead_in_is_not_a_sample():
    assert extract_samples('"Glass Era" samples "Moon Tape" by Ana Vex') == ["Moon Tape \u2014 Ana Vex"]


def test_every_lead_in_on_a_line_names_its_own_sample():
    assert extract_samples('Samples "Moon Tape". Also samples "Glass Era"') == ["Moon Tape", "Glass Era"]


def test_a_title_on_the_next_line_does_not_hide_a_possessive_sample():
    assert extract_samples("Samples Ana Vex's 'Moon Tape'\nOG name \"Glass Era\"") == ["Moon Tape \u2014 Ana Vex"]


def test_sample_lead_in_gap_limit_is_fifty():
    assert extract_samples("Samples" + " " * 50 + '"Song"') == ["Song"]
    assert extract_samples("Samples" + " " * 51 + '"Song"') == []


def test_sample_follow_up_gap_limit_is_sixty():
    artist = "F" * 54
    fits = extract_samples(f'Samples "A" by {artist}, "B"')
    assert fits == [f"A — {artist}", "B"]
    too_far = extract_samples(f'Samples "A" by {artist}x, "B"')
    assert too_far == [f"A — {artist}x"]


def test_sample_follow_up_conjunction_is_case_insensitive():
    assert extract_samples('Samples "A" AND "B"') == ["A", "B"]


def test_sample_title_length_limit_is_eighty():
    assert extract_samples('Samples "' + "t" * 80 + '"') == ["t" * 80]
    assert extract_samples('Samples "' + "t" * 81 + '"') == []


def test_sample_gap_is_measured_from_the_previous_title():
    a, b = "a" * 30, "b" * 30
    assert extract_samples(f'Samples "{a}", "{b}", "c"') == [a, b, "c"]


def test_sample_enumeration_stops_at_the_end_of_its_line():
    assert extract_samples('Intro\nSamples "A" by X\nOther line "B"') == ["A — X"]
    assert extract_samples('Samples "A" by X\nL2\nL3') == ["A \u2014 X"]
    assert extract_samples('Samples "A"\nSamples "B"') == ["A", "B"]


@pytest.mark.parametrize("tag", ["V" + "1" * 5000, "Demo " + "1" * 5000, "Song " + "1" * 5000, "Mix " + "1" * 5000])
def test_a_version_tag_of_thousands_of_digits_still_sorts(tag):
    from leaksheet.models import version_sort_key

    assert version_sort_key(tag, 3)[2] == 3
