"""Song identity: decorated titles, placeholders, prefixed titles and hyphens (A7 batch 4).

All names are invented.
"""

from __future__ import annotations

import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from leaksheet import parser
from leaksheet.models import EMOJI_TO_BADGE, Badge, Era, Section, SongVersion, extract_badge
from leaksheet.parser import _add_version_to_era, _join_prefixed_songs, _song_match_key, parse_sheet
from tests.conftest import read_synthetic

# Residue symbols that sat in front of titles and split them from a bare sibling.
RESIDUE = ["✨️", "⁉️", "🚮", "✂️", "💿", "🎺", "🔥", "🎵"]
BADGE_FORMS = [e for emoji in EMOJI_TO_BADGE for e in (emoji, emoji.rstrip("️"), emoji.rstrip("️") + "️")]


@pytest.mark.parametrize("symbol", [*RESIDUE, *BADGE_FORMS])
def test_leading_symbol_leaves_the_bare_title_and_key(symbol):
    badge, title = extract_badge(f"{symbol} Moon Tape")
    assert title == "Moon Tape"
    assert _song_match_key(f"{symbol} Moon Tape") == _song_match_key("Moon Tape") == "moon tape"
    expected = {k.rstrip("️"): v for k, v in EMOJI_TO_BADGE.items()}.get(symbol.rstrip("️"))
    assert badge is expected


@pytest.mark.parametrize("symbol", ["🥈", "🥈️", "🎖️", "🎖"])
def test_silver_and_medal_are_wanted(symbol):
    assert extract_badge(f"{symbol} Nova")[0] is Badge.WANTED


def test_a_symbol_only_title_is_kept():
    assert extract_badge("💿") == (None, "💿")


def test_zwj_sequence_inside_the_title_is_untouched():
    name = "Nova 👩‍🎤 Vale"
    assert extract_badge(name)[1] == name


def _songs(*rows: dict) -> list:
    era, index = Era(name="E"), {}
    for kw in rows:
        _add_version_to_era(era, SongVersion(**kw), index)
    return [s for sec in era.sections for s in sec.songs]


PLACEHOLDERS = [
    "???", "????", "Untitled*", "[Unknown]", "[Multiple Unknown]", "Multiple Unknown",
    "Nova Vale - ???", "Nova Vale -", "🎖️ ???", "🎖️ Nova Vale - ???", "Unknown [Moon Collaborations]", "TBA", "[Untitled]*",
]


@pytest.mark.parametrize("name", PLACEHOLDERS)
def test_placeholder_spellings_never_group_by_title(name):
    songs = _songs({"name": name, "producers": "A"}, {"name": name, "producers": "B"})
    assert len(songs) == 2
    assert all(s.song_key == "" for s in songs)


def test_a_titled_song_with_an_artist_prefix_is_not_a_placeholder():
    assert not parser._is_placeholder_name("Nova Vale - Glass House")


def test_placeholder_set_is_pinned():
    # Mirrored by iOS Song.placeholderBaseNames (Models.swift): change both together.
    assert parser._PLACEHOLDER_BASE_NAMES == frozenset(
        {"???", "??", "?", "unknown", "untitled", "tba", "n/a", "multiple unknown"}
    )


class TestPlaceholderWithAlt:
    def test_placeholder_first_then_titled(self):
        songs = _songs({"name": "???", "alt_titles": ["Glass House"]}, {"name": "Glass House [V2]"})
        assert len(songs) == 1 and len(songs[0].versions) == 2
        assert songs[0].base_name == "Glass House"

    def test_titled_first_then_placeholder(self):
        songs = _songs({"name": "Glass House"}, {"name": "???", "alt_titles": ["Glass House"]})
        assert len(songs) == 1 and len(songs[0].versions) == 2

    @pytest.mark.parametrize("alt", ["engineer. Sam Roe", "Engineer Sam Roe", "prod. Sam Roe", "feat. Sam Roe",
                                     "with Sam Roe", "ref. Sam Roe", "GO", "Nova Vale -", "???"])
    def test_credit_or_tiny_alt_never_keys_a_song(self, alt):
        songs = _songs({"name": "???", "alt_titles": [alt]}, {"name": "???", "alt_titles": [alt]})
        assert len(songs) == 2
        assert all(s.song_key == "" for s in songs)

    def test_a_real_alt_after_a_credit_alt_is_the_key(self):
        songs = _songs({"name": "???", "alt_titles": ["prod. Sam Roe", "Glass House"]})
        assert songs[0].song_key == "glass house"


def test_same_unknown_label_rows_stay_two_songs_with_no_alt():
    rows = [{"name": "Unknown [Moon Reference Tracks]", "notes": n} for n in ("a", "b")]
    assert len(_songs(*rows)) == 2


def test_starred_title_stays_a_different_song():
    songs = _songs({"name": "Song 2*", "producers": "A"}, {"name": "Song 1*"}, {"name": "Song 2"})
    assert [s.song_key for s in songs] == ["song 2*", "song 1*", "song 2"]


def test_intra_word_hyphen_folds_but_the_prefix_separator_stays():
    assert _song_match_key("Sci-Fi") == _song_match_key("Sci Fi") == "sci fi"
    assert _song_match_key("Nova Vale - Sci-Fi") == "nova vale - sci fi"


class TestPrefixJoin:
    def _join(self, *rows):
        era = Era(name="E", sections=[Section()])
        index: dict = {}
        for kw in rows:
            _add_version_to_era(era, SongVersion(**kw), index)
        _join_prefixed_songs(era)
        return era.sections[0].songs

    def test_shared_producer_joins(self):
        songs = self._join(
            {"name": "Glass House", "producers": "Kilo & Ray"},
            {"name": "Nova Vale - Glass House [V2]", "producers": "Ray"},
        )
        assert len(songs) == 1 and len(songs[0].versions) == 2
        assert songs[0].song_key == "glass house"

    def test_disjoint_or_missing_producers_stay_split(self):
        for other in ({"producers": "Zed"}, {}):
            songs = self._join(
                {"name": "Glass House", "producers": "Kilo"},
                {"name": "Nova Vale - Glass House", **other},
            )
            assert len(songs) == 2

    def test_no_bare_twin_changes_nothing(self):
        assert len(self._join({"name": "Nova Vale - Glass House", "producers": "Kilo"})) == 1


def _assert_identity_invariants(eras):
    for era in eras:
        keys = [s.song_key for sec in era.sections for s in sec.songs if s.song_key]
        assert len(keys) == len(set(keys)), f"{era.name}: shared song_key"
        for key in keys:
            assert not key.endswith(" -")
            assert not all(unicodedata.category(c) in ("So", "Sk", "Mn", "Cf", "Zs") for c in key)


def test_invariants_over_synthetic_fixtures():
    for fixture in ("main_tab", "travis_style", "era_routing"):
        _assert_identity_invariants(parse_sheet(read_synthetic(fixture), "Synth").eras)


_NAMES = st.sampled_from(
    ["Glass House", "glass house*", "🥈 Glass House", "✨️ Glass House", "Nova - Glass House", "???",
     "🎖️ ???", "Nova - ???", "Untitled*", "[Unknown]", "Unknown [Moon Collaborations]", "Sci-Fi", "Sci Fi"]
)
_ALTS = st.lists(st.sampled_from(["Glass House", "Sci-Fi", "prod. Kilo", "GO", "Moon Bird"]), max_size=2)


@given(st.lists(st.tuples(_NAMES, _ALTS, st.sampled_from(["", "Kilo", "Ray"])), max_size=12))
def test_generated_eras_keep_identity_invariants(rows):
    era = Era(name="E", sections=[Section()])
    index: dict = {}
    for name, alts, producers in rows:
        badge, clean = extract_badge(name)
        _add_version_to_era(
            era, SongVersion(name=clean, badge=badge, alt_titles=alts, producers=producers or None), index
        )
    _join_prefixed_songs(era)
    _assert_identity_invariants([era])
