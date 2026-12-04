"""Song identity: decorated titles, placeholders, prefixed titles and hyphens (A7 batch 4).

All names are invented.
"""

from __future__ import annotations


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
        songs = [s for sec in era.sections for s in sec.songs]
        keys = [s.song_key for s in songs if s.song_key]
        assert len(keys) == len(set(keys)), f"{era.name}: shared song_key"
        for key in keys:
            assert not key.endswith(" -")
            assert key.strip("\ufe0f\u200d ")
        for song in songs:
            # An empty key is for placeholders only; residue like "🎖️" from "🎖️ ???" never keys a song.
            assert song.song_key or parser._is_placeholder_name(song.base_name) or not song.base_name.strip()


def test_invariants_over_synthetic_fixtures():
    for fixture in ("main_tab", "travis_style", "era_routing"):
        _assert_identity_invariants(parse_sheet(read_synthetic(fixture), "Synth").eras)


_NAMES = st.sampled_from(
    ["Glass House", "glass house*", "🥈 Glass House", "✨️ Glass House", "Nova - Glass House", "???",
     "🎖️ ???", "Nova - ???", "Untitled*", "[Unknown]", "Unknown [Moon Collaborations]", "Sci-Fi", "Sci Fi", "★", "⁉\ufe0f"]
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


# --- fix round 1 ---

SYMBOL_ONLY = ["✦", "★", "⁉️", "💿", "✂️"]


@pytest.mark.parametrize("symbol", [e for e in EMOJI_TO_BADGE])
def test_badge_emoji_alone_on_the_first_line_still_sets_the_badge(symbol):
    badge, title = extract_badge(f"{symbol}\nMy Song 4 | Starz")
    assert badge is not None and title == "My Song 4 | Starz"


@pytest.mark.parametrize("symbol", SYMBOL_ONLY)
def test_non_badge_symbol_alone_on_the_first_line_stays_the_title(symbol):
    assert extract_badge(f"{symbol}\nMy Song 4 | Starz") == (None, f"{symbol}\nMy Song 4 | Starz")


@pytest.mark.parametrize(
    "title,key", [("☤", "☤"), ("⁉️", "⁉"), ("😐✌️✌️", "😐✌✌"), ("★", "★"), ("👩\u200d🎤", "👩\u200d🎤")]
)
def test_symbol_only_title_keys_by_its_symbols_without_selectors(title, key):
    assert _song_match_key(title) == key
    assert _song_match_key(f"{title} [V2]") == key


def test_symbol_only_versions_group_like_any_identical_title():
    songs = _songs({"name": "☤", "version_tag": "V1"}, {"name": "☤", "version_tag": "V2"}, {"name": "★"})
    assert [(s.song_key, len(s.versions)) for s in songs] == [("☤", 2), ("★", 1)]
    assert songs[0].base_name == "☤"


_SYMBOLS = st.characters(whitelist_categories=("So", "Sk"), min_codepoint=0x2000)


@given(st.lists(_SYMBOLS, min_size=1, max_size=3), st.booleans(), st.sampled_from(["Glass House", "Sci-Fi [V2]"]))
def test_any_leading_symbols_leave_the_bare_title(symbols, selector, title):
    lead = "".join(c + ("️" if selector else "") for c in symbols)
    assert extract_badge(f"{lead} {title}")[1] == title
    assert _song_match_key(f"{lead} {title}") == _song_match_key(title)


def test_two_placeholders_with_different_prefixes_and_one_alt_list_are_one_song():
    songs = _songs(
        {"name": "Nova Vale - ???", "alt_titles": ["Glass House"]},
        {"name": "Kilo Ray - ???", "alt_titles": ["Glass House"]},
    )
    assert len(songs) == 1


def test_prefix_join_needs_a_producer_on_both_sides():
    era = Era(name="E", sections=[Section()])
    index: dict = {}
    for kw in ({"name": "Glass House"}, {"name": "Nova Vale - Glass House"}):
        _add_version_to_era(era, SongVersion(**kw), index)
    _join_prefixed_songs(era)
    assert len(era.sections[0].songs) == 2


@pytest.mark.parametrize("symbol", SYMBOL_ONLY)
def test_symbol_title_with_a_version_tag_keeps_the_symbol_as_its_title(symbol):
    cell = f"{symbol} [V1]\n(prod. Kilo)\n(Glass House)"
    assert extract_badge(cell) == (None, cell)


@pytest.mark.parametrize("symbol", SYMBOL_ONLY)
def test_symbol_title_row_keeps_its_name_and_alt_title(symbol):
    html = (
        "<table><tr><td>Era</td><td>Name</td><td>Notes</td><td>Links</td></tr>"
        "<tr><td>1 Full</td><td>Moon Tape</td><td></td><td></td></tr>"
        f"<tr><td>Moon Tape</td><td>{symbol} [V1]<br>(prod. Kilo)<br>(Glass House)</td><td>n</td><td></td></tr></table>"
    )
    version = parse_sheet(html, "Test").eras[0].songs[0].versions[0]
    assert version.name == symbol and version.alt_titles == ["Glass House"]


def test_a_split_alias_rejoins_against_a_symbol_decorated_title():
    from leaksheet.models import Song
    from leaksheet.parser import _reconcile_title_misreads

    named = Song(base_name="✂️ Hail, Snow & Co", song_key="hail snow & co", versions=[SongVersion(name="x")])
    row = SongVersion(name="Rain [V1]", alt_titles=["The Rain", "Hail", "Snow & Co"])
    other = Song(base_name="Rain", song_key="rain", versions=[row])
    _reconcile_title_misreads([Era(name="E", sections=[Section(songs=[named, other])])])
    assert row.alt_titles == ["The Rain", "Hail, Snow & Co"]


def test_a_prefix_join_lets_a_misread_alias_collab_be_undone_against_the_joined_family():
    from leaksheet.parser import _reconcile_title_misreads

    era = Era(name="E", sections=[Section()])
    index: dict = {}
    for kw in (
        {"name": "Glass House", "producers": "Kilo", "alt_titles": ["With Moon", "Bird"]},
        {"name": "Nova Vale - Glass House [V2]", "producers": "Kilo", "collaboration": "Moon, Bird"},
    ):
        _add_version_to_era(era, SongVersion(**kw), index)
    _join_prefixed_songs(era)
    _reconcile_title_misreads([era])
    row = era.sections[0].songs[0].versions[1]
    assert row.collaboration is None and row.alt_titles == ["With Moon", "Bird"]
