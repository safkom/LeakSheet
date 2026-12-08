"""extract_grid(API JSON) == extract_table(htmlview HTML) for one generated grid model.

Excluded because they are not in the API or are documented as differing: in-cell images,
\\r line breaks, control characters, merges that touch hidden rows/columns or cross a freezebar,
overlapping merges, and trailing rows the API trims.
"""

from __future__ import annotations

from html import escape
from urllib.parse import quote

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from leaksheet.parser import extract_grid, extract_table

_CHARS = st.characters(blacklist_categories=("Cs", "Cc"), max_codepoint=0x1FFFF) | st.sampled_from(["&", "<", "🎵", " "])
_TEXT = st.text(_CHARS | st.just("\n"), min_size=1, max_size=8)
_URI = st.sampled_from(["https://a.example/1", "https://b.example/p?q=1&r=2", "https://c.example/é ü"])


def _wrap(uri: str) -> str:
    return "https://www.google.com/url?q=" + quote(uri, safe="")


def _units(text: str) -> int:
    return sum(2 if ord(ch) > 0xFFFF else 1 for ch in text)


@st.composite
def _cell(draw):
    """(api_value, html_inner) for one cell; the two spell the same content."""
    kind = draw(st.sampled_from(["blank", "plain", "plain", "runs", "hyperlink", "checkbox"]))
    if kind == "blank":
        return {}, ""
    if kind == "checkbox":
        return {"formattedValue": "TRUE", "dataValidation": {"condition": {"type": "BOOLEAN"}}}, ""
    text = draw(_TEXT)
    body = escape(text).replace("\n", "<br>")
    if kind == "plain":
        return {"formattedValue": text}, body
    if kind == "hyperlink":
        uri = draw(_URI)
        return {"formattedValue": text, "hyperlink": uri}, f'<a href="{escape(_wrap(uri))}">{body}</a>'
    segments = draw(st.lists(st.tuples(_TEXT, st.none() | _URI), min_size=1, max_size=4))
    runs, offset = [], 0
    for seg, uri in segments:
        run = {"format": {"link": {"uri": uri}} if uri else {}}
        if offset:
            run["startIndex"] = offset
        runs.append(run)
        offset += _units(seg)
    html = "".join(
        f'<a href="{escape(_wrap(uri))}">{escape(seg).replace(chr(10), "<br>")}</a>'
        if uri else escape(seg).replace("\n", "<br>")
        for seg, uri in segments
    )
    return {"formattedValue": "".join(s for s, _ in segments), "textFormatRuns": runs}, html


@st.composite
def _grid(draw):
    n_rows = draw(st.integers(1, 5))
    n_cols = draw(st.integers(1, 5))
    cells = [[draw(_cell()) for _ in range(n_cols)] for _ in range(n_rows)]
    hidden_rows = draw(st.sets(st.integers(0, n_rows - 1), max_size=2))
    hidden_cols = draw(st.sets(st.integers(0, n_cols - 1), max_size=n_cols))
    frozen_rows = draw(st.integers(0, n_rows - 1))
    frozen_cols = draw(st.integers(0, n_cols))
    merges, taken = [], set()
    for _ in range(draw(st.integers(0, 2))):
        r0, c0 = draw(st.integers(0, n_rows - 1)), draw(st.integers(0, n_cols - 1))
        r1, c1 = draw(st.integers(r0 + 1, n_rows)), draw(st.integers(c0 + 1, n_cols))
        area = {(r, c) for r in range(r0, r1) for c in range(c0, c1)}
        rows, cols = range(r0, r1), range(c0, c1)
        if (
            (r1 - r0) * (c1 - c0) < 2 or area & taken
            or (r0 not in hidden_rows and any(r in hidden_rows for r in rows)) or any(c in hidden_cols for c in cols)
        ):
            continue
        taken |= area
        merges.append((r0, r1, c0, c1))
        if r0 in hidden_rows:
            continue  # htmlview drops the hidden <tr> with its rowspan: later rows keep their cells
        for r, c in area - {(r0, c0)}:
            cells[r][c] = ({}, "")  # only the top-left keeps content
    trim = draw(st.booleans())
    return n_rows, n_cols, cells, hidden_rows, hidden_cols, frozen_rows, frozen_cols, merges, trim


def _render(model):
    n_rows, n_cols, cells, hidden_rows, hidden_cols, frozen_rows, frozen_cols, merges, trim = model
    api_rows = []
    for row in cells:
        values = [v for v, _ in row]
        while trim and values and values[-1] == {}:
            values.pop()
        api_rows.append({"values": values})
    sheet = {
        "properties": {"gridProperties": {
            "rowCount": n_rows, "columnCount": n_cols,
            **({"frozenRowCount": frozen_rows} if frozen_rows else {}),
            **({"frozenColumnCount": frozen_cols} if frozen_cols else {}),
        }},
        "merges": [{"startRowIndex": a, "endRowIndex": b, "startColumnIndex": c, "endColumnIndex": d} for a, b, c, d in merges],
        "data": [{
            "rowData": api_rows,
            "rowMetadata": [{"hiddenByUser": True} if r in hidden_rows else {} for r in range(n_rows)],
            "columnMetadata": [{"hiddenByFilter": True} if c in hidden_cols else {} for c in range(n_cols)],
        }],
    }
    drawn = [m for m in merges if m[0] not in hidden_rows]
    spans = {(a, c): (b - a, d - c) for a, b, c, d in drawn}
    covered = {(r, c) for a, b, c0, d in drawn for r in range(a, b) for c in range(c0, d)} - set(spans)
    cols = [c for c in range(n_cols) if c not in hidden_cols]
    freeze_td = "<td></td>"

    def tr(r):
        tds, placed = [], not frozen_cols
        for c in cols:
            if not placed and c >= frozen_cols:
                tds.append(freeze_td)
                placed = True
            if (r, c) in covered:
                continue
            attrs = ""
            if (r, c) in spans:
                h, w = spans[(r, c)]
                attrs = (f' rowspan="{h}"' if h > 1 else "") + (f' colspan="{w}"' if w > 1 else "")
            tds.append(f"<td{attrs}>{cells[r][c][1]}</td>")
        if not placed:
            tds.append(freeze_td)
        return "<tr>" + "".join(tds) + "</tr>" if tds else ""

    html = []
    for r in range(n_rows):
        if frozen_rows and r == frozen_rows:
            html.append("<tr>" + freeze_td * (len(cols) + bool(frozen_cols)) + "</tr>")
        if r not in hidden_rows:
            html.append(tr(r))
    return sheet, "<table>" + "".join(html) + "</table>"


def _shape(rows):
    return [[(c.text, c.links, c.link_lines) for c in r] for r in rows]


@given(_grid())
@example((2, 2, [[({"formattedValue": "a\nb", "hyperlink": "https://a.example/1"}, f'<a href="{_wrap("https://a.example/1")}">a<br>b</a>'), ({}, "")],
                 [({}, ""), ({}, "")]], set(), set(), 0, 0, [], False))
@example((2, 2, [[({"formattedValue": "a"}, "a"), ({}, "")], [({"formattedValue": "b"}, "b"), ({"formattedValue": "c"}, "c")]],
          {0}, set(), 0, 0, [(0, 2, 0, 1)], False))
def test_api_grid_rows_equal_htmlview_rows(model):
    sheet, html = _render(model)
    assert _shape(extract_grid(sheet)) == _shape(extract_table(html))


@pytest.mark.parametrize("frozen_cols", [0, 1])
@pytest.mark.parametrize("frozen_rows", [0, 1])
@pytest.mark.parametrize("hidden_rows", [set(), {1}])
def test_all_columns_hidden(frozen_rows, frozen_cols, hidden_rows):
    model = (2, 1, [[({}, "")], [({}, "")]], hidden_rows, {0}, frozen_rows, frozen_cols, [], False)
    sheet, html = _render(model)
    assert _shape(extract_grid(sheet)) == _shape(extract_table(html))


@st.composite
def _hidden_span_grid(draw):
    n_rows = draw(st.integers(2, 5))
    n_cols = draw(st.integers(1, 4))
    cells = [[draw(_cell()) for _ in range(n_cols)] for _ in range(n_rows)]
    r0 = draw(st.integers(0, n_rows - 2))
    r1 = draw(st.integers(r0 + 1, n_rows))
    c0 = draw(st.integers(0, n_cols - 1))
    c1 = draw(st.integers(c0 + 1, n_cols))
    hidden_rows = {r0} | draw(st.sets(st.integers(0, n_rows - 1), max_size=1))
    frozen_rows = draw(st.integers(0, n_rows - 1))
    frozen_cols = draw(st.integers(0, n_cols))
    return n_rows, n_cols, cells, hidden_rows, set(), frozen_rows, frozen_cols, [(r0, r1, c0, c1)], False


@given(_hidden_span_grid())
def test_a_rowspan_starting_in_a_hidden_row_covers_nothing(model):
    sheet, html = _render(model)
    assert _shape(extract_grid(sheet)) == _shape(extract_table(html))


@st.composite
def _all_columns_hidden(draw):
    n_rows = draw(st.integers(1, 4))
    n_cols = draw(st.integers(1, 3))
    cells = [[draw(_cell()) for _ in range(n_cols)] for _ in range(n_rows)]
    hidden_rows = draw(st.sets(st.integers(0, n_rows - 1), max_size=2))
    frozen_rows = draw(st.integers(0, n_rows - 1))
    frozen_cols = draw(st.integers(0, n_cols))
    return n_rows, n_cols, cells, hidden_rows, set(range(n_cols)), frozen_rows, frozen_cols, [], False


@given(_all_columns_hidden())
def test_a_grid_with_every_column_hidden_reads_the_same_as_htmlview(model):
    sheet, html = _render(model)
    assert _shape(extract_grid(sheet)) == _shape(extract_table(html))
