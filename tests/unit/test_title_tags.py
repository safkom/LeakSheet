"""Version tags in titles: tag vocabulary, several tags, bracket lines, alias before a tag (A7 batch 5).

All names are invented.
"""

from __future__ import annotations

import itertools

import pytest
from hypothesis import given
from hypothesis import strategies as st

from leaksheet.models import Era, Section, SongVersion, extract_version_tag, version_sort_key
from leaksheet.parser import _add_version_to_era, _Cell, _parse_song_row, _song_match_key

# Every shape the pattern reads: the older families, the shapes it missed, and the
# descriptive tags the owner counts as version tags (docs/decisions.md::models.py::VERSION_TAG_PATTERN).
OLD_TAGS = ["V1", "v12", "V1-V3", "V2-25", "V1-V?", "V2-V??", "V5-??", "V?", "Alt", "Alt.", "Radio Mix", "Unfinished",
            "Master File", "MASTER", "CD VERSION", "Album", "Clean", "Song 2", "Demo", "Demo 7", "OG File", "Instrumental",
            "Rough Mix", "Final Mix", "Final Mix 2", "Final", "Remix", "Mix B", "Live"]
NEW_TAGS = ["OG", "V3?", "V12??", "V??", "V?-V4", "V3-V5?", "V3-V12?", "Demo 3 - Piano", "Demo 3 / Piano", "Demos", "Demos 2-5",
            "File 2", "Tagged", "PRE-MASTER", "Pre-Master", "Freestyle", "Music Video", "Tour Version", "Tour Mix", "Rehearsal",
            "Promotional Demo", "Sample Clearance Version", "EDM Remix", "Jersey Club", "Rock Style", "Deep Voice"]
TAGS = OLD_TAGS + NEW_TAGS
# Bracketed aliases and labels are names, not versions.
NOT_TAGS = ["AKA: Nova Vale", "The Moon, Pt. 2 Remix", "Mixed: Rich Roe", "Alt Title 1", "Nova Vale cover", "Pt. 2", "1972"]


@pytest.mark.parametrize("tag", TAGS)
def test_every_tag_shape_leaves_a_bracket_free_title(tag):
    assert extract_version_tag(f"Moon Tape [{tag}]") == (tag, "Moon Tape")
    assert extract_version_tag(f"[{tag}] Moon Tape") == (tag, "Moon Tape")
    assert extract_version_tag(f"Moon Tape [{tag}](prod. Zed)") == (tag, "Moon Tape (prod. Zed)")


@pytest.mark.parametrize("label", NOT_TAGS)
def test_bracketed_aliases_stay_in_the_title(label):
    assert extract_version_tag(f"Moon Tape [{label}]") == (None, f"Moon Tape [{label}]")


# One tag per shape family, both orders; the Hypothesis round trip below mixes every tag.
PAIR_TAGS = ["V1", "V2-25", "V3?", "V?-V4", "V3-V5?", "OG", "Demo 3 - Piano", "Demos 2-5", "File 2", "Tagged", "Unfinished",
             "Music Video", "Clean", "Song 2"]


@pytest.mark.parametrize("first,second", list(itertools.permutations(PAIR_TAGS, 2)))
def test_every_pair_of_tags_is_read_in_sheet_order(first, second):
    assert extract_version_tag(f"Moon Tape [{first}] [{second}]") == (f"{first}, {second}", "Moon Tape")


def test_a_tag_pair_keeps_the_text_between_and_around():
    assert extract_version_tag("Moon [V2] Tape [Clean]") == ("V2, Clean", "Moon Tape")
    assert extract_version_tag("Moon [V2](prod. Zed) [Clean]") == ("V2, Clean", "Moon (prod. Zed)")


def test_the_slash_form_reads_both_tags():
    assert extract_version_tag("Moon [V6] / Tape [V3]") == ("V6, V3", "Moon / Tape")


def test_three_tags():
    assert extract_version_tag("Moon [V77] [Clean] [Tagged]") == ("V77, Clean, Tagged", "Moon")


_N = st.integers(0, 99).map(str)
_ANY_TAG = st.one_of(st.sampled_from(TAGS), _N.map(lambda n: f"V{n}"), _N.map(lambda n: f"Demo {n}"))


@given(st.lists(_ANY_TAG, min_size=1, max_size=5), st.sampled_from(["Moon Tape", "Nova", "A B-C"]))
def test_tag_lists_round_trip_through_the_joined_tag(tags, base):
    line = base + " " + " ".join(f"[{t}]" for t in tags)
    assert extract_version_tag(line) == (", ".join(tags), base)


def test_a_joined_tag_still_sorts_by_its_first_recognised_tag_and_totally():
    assert version_sort_key("V5, Clean", 9)[:2] == version_sort_key("V5", 0)[:2]
    assert version_sort_key("Clean, V5", 9)[:2] == version_sort_key("V5", 0)[:2]
    keys = [version_sort_key(t, i) for i, t in enumerate(["V2, Clean", "Clean", "Clean, V1", "Demo 2, Tagged", None])]
    assert len(set(keys)) == len(keys) and sorted(keys) == sorted(reversed(keys))


def _row(text: str) -> SongVersion:
    v = _parse_song_row([_Cell(text=text)], {"name": 0})
    assert v is not None
    return v


@pytest.mark.parametrize("line,tag", [
    ("[Song 2]", "Song 2"), ("[Freestyle]", "Freestyle"), ("[Jersey Club]", "Jersey Club"), ("[Deep Voice]", "Deep Voice"),
    ("[Rock Style]", "Rock Style"), ("[OG]", "OG"), ("[Unfinished] [Jersey Club]", "Unfinished, Jersey Club"),
    ("[Song 2] [Unfinished]", "Song 2, Unfinished"),
])
def test_a_bracket_line_after_the_credits_is_the_version_tag(line, tag):
    v = _row(f"Moon Tape\n(prod. Zed)\n{line}")
    assert (v.name, v.version_tag, v.alt_titles) == ("Moon Tape", tag, [])


def test_a_bracket_line_joins_the_tag_in_the_title():
    v = _row("Moon Tape [V2]\n[Freestyle]")
    assert (v.name, v.version_tag, v.alt_titles) == ("Moon Tape", "V2, Freestyle", [])


@pytest.mark.parametrize("text", [
    "Moon Tape [V2]\n[Unfinished]", "Moon Tape [V2] [Unfinished]", "Moon Tape\n[Song 2] [Unfinished]",
    "Moon Tape [V2]\n(Alias)\n[Unfinished] [Jersey Club]", "Moon Tape\n[Unfinished]",
])
def test_unfinished_is_never_dropped(text):
    assert "Unfinished" in (_row(text).version_tag or "").split(", ")


def test_a_real_bracketed_alias_line_stays_an_alt():
    v = _row("Moon Tape\n[Mixed: Rich Roe]\n[Nova Vale cover]")
    assert (v.version_tag, v.alt_titles) == (None, ["[Mixed: Rich Roe]", "[Nova Vale cover]"])


def _songs(*rows: str):
    era, index = Era(name="E"), {}
    for text in rows:
        _add_version_to_era(era, _row(text), index)
    return [s for sec in era.sections for s in sec.songs]


def test_the_starred_second_song_keeps_its_own_key():
    songs = _songs("Moon Dust\n[Song 1]", "Moon Dust*\n[Song 2]")
    assert [s.song_key for s in songs] == ["moon dust", "moon dust*"]
    assert [s.versions[0].version_tag for s in songs] == ["Song 1", "Song 2"]


def test_og_and_master_file_rows_are_one_song():
    songs = _songs("Take It [OG]", "Take It [Master File]", "Take It [Tagged]")
    assert len(songs) == 1 and len(songs[0].versions) == 3


@pytest.mark.parametrize("a,b", [("Glass House [V?-V4]", "Glass House"), ("Glass House [Demo 3 - Piano]", "Glass House [Demo 4]"),
                                 ("Glass House [V3?]", "Glass House [V3]")])
def test_a_tag_shape_no_longer_splits_the_song(a, b):
    assert len(_songs(a, b)) == 1


# Descriptive tags fill version_tag but stay in the song identity: a music video is not the audio song.
DESCRIPTIVE = ["Music Video", "Tour Version", "Tour Mix", "Rehearsal", "Promotional Demo", "Sample Clearance Version",
               "EDM Remix", "Jersey Club", "Rock Style", "Deep Voice", "Freestyle"]


@pytest.mark.parametrize("tag", DESCRIPTIVE)
def test_a_descriptive_tag_keeps_its_row_a_separate_song(tag):
    plain, tagged = _songs("Glass House", f"Glass House [{tag}]")
    assert plain.song_key == "glass house" and plain.base_name == "Glass House"
    assert tagged.song_key == f"glass house [{tag.lower()}]" and tagged.base_name == f"Glass House [{tag}]"
    v = tagged.versions[0]
    assert (v.name, v.version_tag) == ("Glass House", tag)


@pytest.mark.parametrize("tag", DESCRIPTIVE)
def test_rows_with_one_descriptive_tag_form_one_song(tag):
    songs = _songs(f"Glass House [{tag}]", f"Glass House [{tag}] [V2]", f"Glass House [V3] [{tag}]")
    assert len(songs) == 1 and len(songs[0].versions) == 3


def test_different_descriptive_tags_are_different_songs():
    assert len(_songs("Glass House [Music Video]", "Glass House [Tour Mix]")) == 2


def test_the_song_key_drops_version_tags_but_keeps_descriptive_ones():
    assert _song_match_key("Glass House [V2] [OG]") == "glass house"
    assert _song_match_key("Glass House [Music Video] [V2]") == "glass house [music video]"


def test_a_section_of_music_videos_keeps_its_rows():
    era, index = Era(name="E", sections=[Section(name="Songs")]), {}
    _add_version_to_era(era, _row("Glass House [V1]"), index)
    era.sections.append(Section(name="Music Videos"))
    for text in ("Glass House [Music Video]", "Moon Tape [Music Video]"):
        _add_version_to_era(era, _row(text), index)
    assert [len(sec.songs) for sec in era.sections] == [1, 2]


def _joined(*rows: str):
    from leaksheet.parser import _join_aliased_songs

    era, index = Era(name="E"), {}
    for text in rows:
        _add_version_to_era(era, _row(text), index)
    _join_aliased_songs(era)
    return [s for sec in era.sections for s in sec.songs]


@pytest.mark.parametrize("rows", [
    ["Glass House [V2]\nMoon Tape", "Moon Tape (Glass House) [V3]"],
    ["Moon Tape (Glass House) [V3]", "Glass House [V2]\nMoon Tape"],
    ["Glass House [V2]\nEcho Room\nMoon Tape", "Moon Tape (Echo Room) [V3]"],
    ["Moon Tape (Echo Room) [V3]", "Glass House [V2]\nEcho Room\nMoon Tape"],
])
def test_an_alias_before_the_tag_joins_the_sibling(rows):
    songs = _joined(*rows)
    assert len(songs) == 1 and len(songs[0].versions) == 2
    aliased = next(v for v in songs[0].versions if v.name == "Moon Tape")
    assert aliased.alt_titles[-1] in {"Glass House", "Echo Room"}


def test_a_parenthesis_only_title_joins_the_sibling_alias():
    songs = _joined("Moon Tape [V1]\nGlass House", "(Glass House) [V2]")
    assert len(songs) == 1 and len(songs[0].versions) == 2


def test_a_placeholder_head_still_joins_the_named_sibling():
    songs = _joined("Glass House [V2]", "??? (Glass House) [V3]")
    assert len(songs) == 1 and len(songs[0].versions) == 2


def test_an_artist_prefixed_head_joins_when_the_sibling_alias_lacks_the_prefix():
    songs = _joined("Glass House [V2]\nMoon Tape", "Nova Vale - Moon Tape (Glass House) [V3]")
    assert len(songs) == 1 and len(songs[0].versions) == 2


@pytest.mark.parametrize("rows", [
    ["Moon Tape (Glass House) [V3]"],
    ["Glass House", "Glass House (Nova Remix)", "Glass House (Live)"],
    ["Glass House [V2]", "Moon Tape (Other Room) [V3]"],
    ["Instrumental", "Moon Tape (Instrumental)", "Glass House (Instrumental)"],
    ["Interlude", "Moon Tape (Interlude)", "Glass House (Interlude)"],
    ["Freestyle", "Moon Tape (Freestyle)"],
    # The paren names the sibling but the head is unrelated to it: a generic target, not an alias.
    ["Intro", "Nova Tape (Intro)"],
    ["Outro", "Nova Tape (Outro)", "Glass House (Outro)"],
    ["Glass House [V2]", "Moon Tape (Glass House) [V3]"],
    ["Glass House [V2]\nEcho Room", "Moon Tape (Echo Room) [V3]"],
    ["Moon Tape (Echo Room) [V3]", "Glass House [V2]\nEcho Room"],
    ["Glass House\nNova Remix", "Moon Tape (Nova Remix)"],
    ["Glass House\nNova Remix", "Moon Tape (Nova Remix) [V2]"],
    ["Nova Live", "Moon Tape (Nova Live)"],
    ["Glass House\nNova Bootleg", "Moon Tape (Nova Bootleg)"],
])
def test_a_paren_text_that_names_no_sibling_stays(rows):
    songs = _joined(*rows)
    assert len(songs) == len(rows)
    assert [v.name for s in songs for v in s.versions] == [r.split(" [")[0].split("\n")[0] for r in rows]
