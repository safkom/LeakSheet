"""Highlight-tab badges against joined, ordered version tags and prefix-joined songs
(docs/decisions.md::parser.py::_badge_target). Names are invented."""
import pytest

from leaksheet.models import MiscEntry, Song, SongVersion
from leaksheet.parser import _badge_target, apply_badge_tabs, parse_sheet
from tests.parse.test_era_headings import _row, _table


def _song(*tags):
    return Song(base_name="Moon Tape", versions=[SongVersion(name="Moon Tape", version_tag=t) for t in tags])


@pytest.mark.parametrize(
    "tags,entry_tag,expected",
    [
        (["V1", "V2, Unfinished", "V3"], "V2", 1),  # one part of a joined tag
        (["V1", "V2, Unfinished", "V3"], "Unfinished", 1),
        (["V1", "V2, Unfinished", "V3"], "V3", 2),
        (["V1", "Music Video, V2"], "V2, Music Video", 1),  # tag order differs
        (["V1", "V2, Music Video"], "Music Video, V2", 1),
        (["V1", "V2, Music Video"], "music video,  v2", 1),  # case and padding
        (["V2", "V2, Unfinished"], "V2, Unfinished", 1),  # the exact set beats a subset match
        (["V2, Unfinished", "V2"], "V2", 1),  # ...and a bare tag beats a superset
        (["V1", "V2, Unfinished"], "V2, Mix", 0),  # a part the song lacks falls back
        (["V1", "V2"], "V9", 0),
        (["V1", "V2"], None, 0),
        (["V1", "V2"], "", 0),
    ],
)
def test_badge_target_compares_tags_as_sets(tags, entry_tag, expected):
    song = _song(*tags)
    assert _badge_target(song, entry_tag) is song.versions[expected]


def _artist():
    return parse_sheet(_table(
        _row("2 Full", "Neon Nights", "(2020) (x)"),
        _row("Neon Nights", "Moon Tape [V1] (prod. Kilo)", "n", "2:10", "Throwaway", "Full", "CD Quality"),
        _row("Neon Nights", "Nova Vale - Moon Tape [V2] (prod. Kilo)", "n", "2:10", "Throwaway", "Full", "CD Quality"),
    ), "S")


@pytest.mark.parametrize(
    "title,expected",
    [
        ("⭐ Nova Vale - Moon Tape [V2]", "V2"),  # the prefixed title, as the song stands after the join
        ("⭐ Nova Vale - Moon Tape", "V2"),  # no tag: the version named so, not the first
        ("⭐ Moon Tape [V1]", "V1"),
        ("⭐ Moon Tape", "V1"),
    ],
)
def test_badge_entry_matches_a_prefix_joined_song(title, expected):
    artist = _artist()
    entry = MiscEntry(era_name="Neon Nights", name=title, source_tab="Best Of")
    assert apply_badge_tabs(artist, [("best_of", [entry])]) == 1
    badged = [v.version_tag for s in artist.eras[0].sections[0].songs for v in s.versions if v.badge is not None]
    assert badged == [expected]
