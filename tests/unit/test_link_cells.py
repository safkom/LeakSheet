"""Link cells: every column that carries links reads hrefs and typed URLs alike, nested
redirect wrappers unwrap, and the Sheets-API grid reads the same as htmlview.
(docs/decisions.md::parser.py::_text_links, ::_clean_link). Fixtures are invented."""

from __future__ import annotations

from html import escape
from urllib.parse import quote

import pytest

from leaksheet.parser import (
    _clean_link,
    _Cell,
    _parse_song_row,
    extract_grid,
    extract_table,
    parse_misc_tab,
)

A = "https://pillows.su/f/" + "a1" * 16
B = "https://pixeldrain.com/u/Dd44Ee55"
C = "https://pillows.su/f/" + "c3" * 16
D = "https://pillows.su/f/" + "d4" * 16
TYPO = A[:-1] + "0"
SHOT = "https://shots.example/i/abc"


def _wrapped(url: str, depth: int) -> str:
    """A stored redirect chain *depth* wrappers deep, the innermost with an encoded ``q%3D``."""
    for i in range(depth):
        url = ("https://www.google.com/url?q%3D" if i == 0 else "https://www.google.com/url?q=") + url
    return url


# name -> (cell lines as (text, href), expected links in order)
CASES = {
    "text only": ([(A, None)], [A]),
    "anchor and extra text url": ([(A, A), (B, None)], [A, B]),
    "text names another file than the href": ([(C, D)], [D, C]),
    "one character typo is not added": ([(TYPO, A)], [A]),
    "same url in text and href": ([(A, A)], [A]),
    "href on a screenshot host, playable url in text": ([(A, SHOT)], [SHOT, A]),
    "wrapper depth 1": ([("see", _wrapped(A, 1))], [A]),
    "wrapper depth 2": ([("see", _wrapped(A, 2))], [A]),
    "wrapper depth 3": ([("see", _wrapped(A, 3))], [A]),
    "wrapper text shows the clean url": ([(A, _wrapped(A, 3))], [A]),
}

# column -> index of the cell under test; the song rows read name 0, notes 1.
INDEX = {"links": 2, "alt_links": 3, "sources only": 2, "sources with links column": 3, "misc": 2}
COLUMNS = list(INDEX)
# No Links column: only what /stream plays is a link, the screenshot stays a source.
PLAYABLE_ONLY = {("sources only", "href on a screenshot host, playable url in text"): [A]}


def _htmlview_cell(lines) -> str:
    parts = []
    for text, href in lines:
        wrapped = "https://www.google.com/url?q=" + quote(href, safe="") + "&amp;sa=D" if href else None
        parts.append(f'<a href="{wrapped}">{escape(text)}</a>' if href else escape(text))
    return "<td>" + "<br>".join(parts) + "</td>"


def _grid_cell(lines) -> dict:
    runs, pos = [], 0
    for t, href in lines:
        runs.append({"startIndex": pos, "format": {"link": {"uri": href}} if href else {}})
        runs.append({"startIndex": pos + len(t), "format": {}})
        pos += len(t) + 1
    return {"formattedValue": "\n".join(t for t, _ in lines), "textFormatRuns": runs}


def _tables(column: str, lines):
    """The same table read through htmlview and through the Sheets API grid."""
    if column == "misc":
        rows = [["Era", "Name", "Link(s)"], ["Debut Era", "Clip", lines]]
    else:
        rows = [["Moon Tape"] + [""] * (INDEX[column] - 1) + [lines]]
    html = "<table>" + "".join(
        "<tr>" + "".join(_htmlview_cell(c) if isinstance(c, list) else f"<td>{c}</td>" for c in r) + "</tr>"
        for r in rows
    ) + "</table>"
    sheet = {
        "properties": {"sheetId": 1, "title": "t", "gridProperties": {"rowCount": len(rows), "columnCount": len(rows[-1])}},
        "data": [{"rowData": [
            {"values": [_grid_cell(c) if isinstance(c, list) else {"formattedValue": c} for c in r]} for r in rows
        ]}],
    }
    return extract_table(html), extract_grid(sheet)


def _read(column: str, rows) -> list[str]:
    if column == "misc":
        entries = parse_misc_tab(rows, "misc", [])
        assert len(entries) == 1
        return entries[0].links
    col_map = {
        "links": {"name": 0, "notes": 1, "links": 2},
        "alt_links": {"name": 0, "notes": 1, "links": 2, "alt_links": 3},
        "sources only": {"name": 0, "notes": 1, "sources": 2},
        "sources with links column": {"name": 0, "notes": 1, "links": 2, "sources": 3},
    }[column]
    v = _parse_song_row(rows[0], col_map)
    return [s.url for s in v.sources] if column == "sources with links column" else v.links


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("column", COLUMNS)
def test_every_link_column_reads_hrefs_and_typed_urls(column, case):
    lines, expected = CASES[case]
    expected = PLAYABLE_ONLY.get((column, case), expected)
    html_rows, grid_rows = _tables(column, lines)
    # htmlview and the API grid read the same links.
    assert _read(column, html_rows) == _read(column, grid_rows) == expected


def test_clean_link_unwraps_nested_wrappers_and_stops():
    assert _clean_link(_wrapped(A, 3)) == A
    deep = _clean_link(_wrapped(A, 12))
    assert deep.startswith("https://www.google.com/url")  # bounded: no endless loop


def test_a_payload_of_another_host_keeps_its_wrapper_text():
    url = "https://web.archive.org/web/2025/https://www.google.com/url?q%3Dhttps://site.test/a"
    assert _clean_link(url) == url


@pytest.mark.parametrize("hyperlinked_column", ["quality", "streaming", "type"])
def test_a_no_audio_row_keeps_a_hyperlink_from_any_other_cell_as_a_source(hyperlinked_column):
    col_map = {"name": 0, "notes": 1, "links": 2, "quality": 3, "streaming": 4, "type": 5}
    row = [_Cell(text="Moon Tape"), _Cell(), _Cell(), _Cell(text="Not Available"), _Cell(), _Cell()]
    row[col_map[hyperlinked_column]] = _Cell(text="Not Available" if hyperlinked_column == "quality" else "x",
                                             links=["https://forum.example/t/1"], link_lines=[0])
    v = _parse_song_row(row, col_map)
    assert [s.url for s in v.sources] == ["https://forum.example/t/1"]
    assert v.links == []


def test_a_name_cell_hyperlink_is_never_a_link_or_source():
    row = [_Cell(text="Moon Tape", links=[A], link_lines=[0]), _Cell(), _Cell(), _Cell(text="Not Available")]
    v = _parse_song_row(row, {"name": 0, "notes": 1, "links": 2, "quality": 3})
    assert v.links == [] and v.sources == []


def test_an_audio_row_ignores_a_hyperlink_in_another_cell():
    row = [_Cell(text="Moon Tape"), _Cell(), _Cell(), _Cell(text="HQ", links=["https://forum.example/t/1"], link_lines=[0])]
    v = _parse_song_row(row, {"name": 0, "notes": 1, "links": 2, "quality": 3})
    assert v.links == [] and v.sources == []


YT = "mN0pQ1rS2tU"
SP_ID = "Zy9Xw8Vu7Ts6Rq5Po4Nm3L"
HEX = "0123456789abcdef0123456789abcdef"

# (href, typed text) naming the same file in another form: the typed URL adds nothing.
SAME_FILE = {
    "youtube watch vs youtu.be with time": (f"https://www.youtube.com/watch?v={YT}", f"https://youtu.be/{YT}?t=42"),
    "youtu.be vs watch": (f"https://youtu.be/{YT}", f"https://www.youtube.com/watch?v={YT}&feature=share"),
    "youtube shorts vs watch": (f"https://youtube.com/shorts/{YT}", f"https://www.youtube.com/watch?v={YT}"),
    "temp host vs imgur.gg": ("https://imgur.gg/f/Ab3dE5g", "https://temp.imgur.gg/f/Ab3dE5g"),
    "i.imgur.gg named file vs imgur.gg": ("https://imgur.gg/f/Ab3dE5g", "https://i.imgur.gg/Ab3dE5g-clip_name.mp4"),
    "pillows alias hosts": (f"https://pillows.su/f/{HEX}", f"https://pillowcase.su/f/{HEX}"),
    "soundcloud path case": ("https://soundcloud.com/Nova-Vale/Moon-Tape", "https://soundcloud.com/nova-vale/moon-tape"),
    "spotify with tracking query": (f"https://open.spotify.com/track/{SP_ID}", f"https://open.spotify.com/track/{SP_ID}?si=abc"),
    "spotify intl path": (f"https://open.spotify.com/track/{SP_ID}", f"https://open.spotify.com/intl-de/track/{SP_ID}"),
    "truncated display": ("https://youtube.com/channel/UCmoonvale12345", "https://youtube.com/channel/UCmoonva"),
}

# typed text one edit from the href's id: a typo, not a second file.
TYPOS = {
    "youtube": (f"https://www.youtube.com/watch?v={YT}", f"https://www.youtube.com/watch?v={YT}A"),
    "youtu.be": (f"https://youtu.be/{YT}", f"https://youtu.be/{YT[:-1]}Z"),
    "spotify": (f"https://open.spotify.com/track/{SP_ID}", f"https://open.spotify.com/track/{SP_ID[:-1]}Z"),
    "pillows": (f"https://pillows.su/f/{HEX}", f"https://pillows.su/f/{HEX[:-1]}e"),
}


def _link_cell(href: str, text: str) -> _Cell:
    return _Cell(text=text, links=["https://www.google.com/url?q=" + quote(href, safe="")], link_lines=[0])


@pytest.mark.parametrize("case", {**SAME_FILE, **{f"typo {k}": v for k, v in TYPOS.items()}})
def test_a_typed_url_for_a_file_the_href_holds_is_not_a_second_link(case):
    href, typed = {**SAME_FILE, **{f"typo {k}": v for k, v in TYPOS.items()}}[case]
    row = [_Cell(text="Moon Tape"), _Cell(), _link_cell(href, typed)]
    assert _parse_song_row(row, {"name": 0, "notes": 1, "links": 2}).links == [href]


@pytest.mark.parametrize("typed", [
    "https://pillows.su/f/c7e6 c345 d1f2",                 # an id split by a space
    "https://pillows.su/f/" + HEX + "Link",                # a word glued on: the id is cut clean
    "https://pixeldrain.com/u/abc",                        # too short for the host's ids
    "https://imgur.gg/f/abc",
])
def test_a_typed_url_on_a_playable_host_needs_that_hosts_id_shape(typed):
    row = [_Cell(text="Moon Tape"), _Cell(), _Cell(text=typed)]
    links = _parse_song_row(row, {"name": 0, "notes": 1, "links": 2}).links
    assert links in ([], [f"https://pillows.su/f/{HEX}"])


def test_a_pipe_ends_a_typed_url():
    row = [_Cell(text="Moon Tape"), _Cell(), _Cell(text=f"https://youtu.be/{YT}|Link")]
    assert _parse_song_row(row, {"name": 0, "notes": 1, "links": 2}).links == [f"https://youtu.be/{YT}"]


def test_a_mirror_host_with_the_same_file_id_is_the_same_file():
    href, typed = f"https://pillows.su/f/{HEX}", f"https://pillows.zip/f/{HEX}"
    row = [_Cell(text="Moon Tape"), _Cell(), _link_cell(href, typed)]
    assert _parse_song_row(row, {"name": 0, "notes": 1, "links": 2}).links == [href]


def test_a_typed_url_is_checked_against_the_hrefs_of_the_whole_row():
    typo = f"https://pillows.su/f/{HEX[:-1]}e"
    row = [_Cell(text="Moon Tape"), _Cell(), _Cell(text=typo), _link_cell(f"https://pillows.su/f/{HEX}", "x")]
    links = _parse_song_row(row, {"name": 0, "notes": 1, "links": 2, "alt_links": 3}).links
    assert links == [f"https://pillows.su/f/{HEX}"]


def test_twitter_and_x_hosts_name_the_same_post():
    href = "https://x.com/nova_vale/status/1234567890123"
    row = [_Cell(text="Moon Tape"), _Cell(), _link_cell(href, href.replace("x.com", "twitter.com"))]
    assert _parse_song_row(row, {"name": 0, "notes": 1, "links": 2}).links == [href]


def _song_links(*cells: _Cell) -> list[str]:
    return _parse_song_row([_Cell(text="Moon Tape"), _Cell(), *cells], {"name": 0, "notes": 1, "links": 2}).links


def test_two_krakenfiles_files_both_stay():
    one, two = "https://krakenfiles.com/view/abcdef1234/file.html", "https://krakenfiles.com/view/zyxwvu9876/file.html"
    assert _song_links(_link_cell(one, two)) == [one, two]
    assert _song_links(_link_cell(one, one.replace("krakenfiles.com", "www.krakenfiles.com"))) == [one]


def test_a_parent_page_typed_next_to_a_track_href_stays():
    track, artist = "https://soundcloud.com/nova-vale/moon-tape", "https://soundcloud.com/nova-vale"
    assert _song_links(_link_cell(track, artist)) == [track, artist]


def test_a_truncated_channel_id_folds_but_a_neighbouring_page_does_not():
    href = "https://youtube.com/channel/UCmoonvale12345abc"
    assert _song_links(_link_cell(href, "https://youtube.com/channel/UCmoonvale")) == [href]
    page, other = "https://site.example/album/moon-tape-1", "https://site.example/album/moon-tape-2"
    assert _song_links(_link_cell(page, other)) == [page, other]


def test_pixeldrain_api_and_u_forms_are_one_file():
    href = "https://pixeldrain.com/u/Ab3dE5gH"
    assert _song_links(_link_cell(href, "https://pixeldrain.com/api/file/Ab3dE5gH")) == [href]


@pytest.mark.parametrize("uid", ["Ab3dE5g", "Ab3dE5gH"])
def test_imgur_ids_of_seven_or_eight_characters_are_kept_whole(uid):
    url = f"https://imgur.gg/f/{uid}"
    assert _song_links(_Cell(text=url)) == [url]


def test_a_pillows_href_with_a_stray_trailing_character_is_still_that_file():
    href, typed = f"https://pillows.su/f/{HEX}6", f"https://pillows.su/f/{HEX}"
    assert _song_links(_link_cell(href, typed)) == [href]


def test_a_post_url_with_tracking_query_is_the_same_post():
    href = "https://x.com/nova_vale/status/1234567890123"
    assert _song_links(_link_cell(href, href.replace("x.com", "twitter.com") + "?s=20&t=abc")) == [href]
