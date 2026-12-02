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

A = "https://pillows.su/f/Aa11Bb22Cc33"
B = "https://pixeldrain.com/u/Dd44Ee55"
C = "https://pillows.su/f/Ff66Gg77Hh88"
D = "https://pillows.su/f/Ii99Jj00Kk11"
TYPO = "https://pillows.su/f/Aa11Bb22Cc34"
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
