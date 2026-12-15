from __future__ import annotations

from html import escape

from hypothesis import example, given
from hypothesis import strategies as st

from leaksheet.parser import parse_sheet
from tests.conftest import HEADER, tr

_ERAS = ["Debut Era", "Second Wave", "Lost Tapes", "Vault"]
_TITLES = ["Sunrise", "Nightfall [V1]", "Nightfall [V2]", "Echoes (feat. Nova)", "Glass House", "Untitled", "Sunrise (prod. Kilo)", "☀"]
_FREE = st.text(st.characters(blacklist_categories=("Cs", "Cc")), max_size=10)
_PICK = st.sampled_from
_LINKS = _PICK(["", '<a href="https://pillows.su/f/abc">x</a>', '<a href="https://a.example/1">y</a>'])


@st.composite
def _row(draw):
    kind = draw(_PICK(["era", "song", "song", "song", "section", "blank", "footer", "junk"]))
    era = draw(_PICK(_ERAS))
    if kind == "era":
        stats = draw(_PICK(["1 Full", "2 Full 1 Snippet", "3 Total", "5 Unavailable"]))
        return tr(stats, escape(era), "", "", "", "", "", "")
    if kind == "song":
        era_cell = draw(_PICK([era, era, "", escape(draw(_FREE))]))
        title = escape(draw(_PICK(_TITLES))).replace("\n", "<br>")
        return tr(era_cell, title, escape(draw(_FREE)), draw(_PICK(["", "3:14", "2:50"])),
                      draw(_PICK(["", "2019-01-01"])), draw(_PICK(["", "Full", "Snippet", "Partial"])),
                      draw(_PICK(["", "High Quality", "CD Quality"])), draw(_LINKS))
    if kind == "section":
        return tr("", draw(_PICK(["Features", "Collaborations", "Unavailable", "Loosies"])), "", "", "", "", "", "")
    if kind == "blank":
        return tr(*[""] * 8)
    if kind == "footer":
        return tr(draw(_PICK(["3 Total Links", "Changelog", "Guidelines", "Total Songs"])), "", "", "", "", "", "", "")
    return tr(*[escape(draw(_FREE)) for _ in range(8)])


_TABLE = st.lists(_row(), max_size=25).map(
    lambda rows: "<table>" + tr(*HEADER) + "".join(rows) + "</table>"
)


@given(_TABLE)
@example("<table>" + tr(*HEADER) + tr("2 Full", "Debut Era", "", "", "", "", "", "")
         + tr("Debut Era", "Sunrise", "", "3:14", "", "", "", "") + "</table>")
@example("")
def test_parse_sheet_invariants(html):
    artist = parse_sheet(html, "Synth Artist")
    m = artist.parse_metadata
    assert m.song_rows + m.skipped_rows + m.footer_rows + m.other_rows == m.total_rows
    for era in artist.eras:
        keys = [s.song_key for s in era.songs if s.song_key]
        assert len(keys) == len(set(keys)), era.name
        for song in era.songs:
            assert all(v.name for v in song.versions)


def test_the_era_and_song_example_yields_one_song():
    html = ("<table>" + tr(*HEADER) + tr("2 Full", "Debut Era", "", "", "", "", "", "")
            + tr("Debut Era", "Sunrise", "", "3:14", "", "", "", "") + "</table>")
    assert [len(e.songs) for e in parse_sheet(html, "Synth Artist").eras] == [1]
