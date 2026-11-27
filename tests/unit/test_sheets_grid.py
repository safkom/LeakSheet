"""extract_grid: a Sheets API v4 sheet becomes the rows extract_table gives for its htmlview.

Each rule here was found by diffing both sources cell by cell on real workbooks
(docs/decisions.md::parser.py::extract_grid). The fixtures are invented.
"""

from __future__ import annotations

import pytest

from leaksheet import parser
from leaksheet.parser import (
    _clean_link,
    _line_breaks_before,
    _utf16_offsets,
    extract_grid,
    extract_table,
    parse_misc_tab,
)


def _sheet(rows, *, cols=3, frozen=0, frozen_cols=0, merges=(), hidden_rows=(), hidden_cols=(), row_count=None):
    grid = {"rowCount": row_count if row_count is not None else len(rows), "columnCount": cols}
    if frozen:
        grid["frozenRowCount"] = frozen
    if frozen_cols:
        grid["frozenColumnCount"] = frozen_cols
    n = grid["rowCount"]
    return {
        "properties": {"sheetId": 7, "title": "Misc", "gridProperties": grid},
        "merges": [
            m if isinstance(m, dict)
            else {"startRowIndex": m[0], "endRowIndex": m[1], "startColumnIndex": m[2], "endColumnIndex": m[3]}
            for m in merges
        ],
        "data": [{
            "rowData": [{"values": [c if isinstance(c, dict) else {"formattedValue": c} for c in r]} for r in rows],
            "rowMetadata": [{"hiddenByUser": True} if i in hidden_rows else {} for i in range(n)],
            "columnMetadata": [{"hiddenByFilter": True} if i in hidden_cols else {} for i in range(cols)],
        }],
    }


def _texts(rows):
    return [[c.text for c in r] for r in rows]


def _links(cell):
    return [_clean_link(link) for link in cell.links]


class TestShape:
    def test_rows_are_padded_to_the_grid(self):
        rows = extract_grid(_sheet([["a"], ["b", "c"]], cols=3, row_count=3))
        assert _texts(rows) == [["a", "", ""], ["b", "c", ""], ["", "", ""]]

    def test_an_empty_row_inside_the_data_is_kept(self):
        sheet = _sheet([["a"], [], ["b"]], cols=1)
        sheet["data"][0]["rowData"][1] = {}
        assert _texts(extract_grid(sheet)) == [["a"], [""], ["b"]]

    def test_frozen_rows_are_followed_by_an_empty_freezebar_row(self):
        rows = extract_grid(_sheet([["Era", "Name"], ["e1", "s1"]], cols=2, frozen=1))
        assert _texts(rows) == [["Era", "Name"], ["", ""], ["e1", "s1"]]

    def test_hidden_rows_and_columns_are_skipped(self):
        rows = extract_grid(_sheet([["a", "x", "b"], ["c", "y", "d"]], hidden_rows={1}, hidden_cols={1}))
        assert _texts(rows) == [["a", "b"]]

    def test_colspan_cells_stay_as_empty_cells(self):
        rows = extract_grid(_sheet([["wide", "", "z"]], merges=[(0, 1, 0, 2)]))
        assert _texts(rows) == [["wide", "", "z"]]

    def test_rowspan_drops_the_covered_cells_of_later_rows(self):
        # htmlview omits the <td>s a rowspan covers, so later cells shift left.
        rows = extract_grid(_sheet([["tall", "a", "b"], ["", "c", "d"]], merges=[(0, 2, 0, 1)]))
        assert _texts(rows) == [["tall", "a", "b"], ["c", "d"]]

    def test_a_row_fully_covered_by_a_rowspan_disappears(self):
        rows = extract_grid(_sheet([["tall", "x"], ["", ""], ["n", "m"]], cols=2, merges=[(0, 2, 0, 2)]))
        assert _texts(rows) == [["tall", "x"], ["n", "m"]]

    def test_a_rowspan_in_a_hidden_row_covers_nothing(self):
        # htmlview drops the hidden <tr> together with the <td rowspan> in it, so later rows are whole.
        rows = extract_grid(_sheet([["tall", "a"], ["c", "d"]], cols=2, merges=[(0, 2, 0, 1)], hidden_rows={0}))
        assert _texts(rows) == [["c", "d"]]


class TestText:
    def test_text_is_stripped(self):
        assert _texts(extract_grid(_sheet([[" Era "]], cols=1))) == [["Era"]]

    def test_carriage_returns_become_line_breaks(self):
        rows = extract_grid(_sheet([["a\r\nb\rc"]], cols=1))
        assert rows[0][0].text == "a\nb\nc"

    def test_control_characters_become_replacement_characters(self):
        rows = extract_grid(_sheet([["Song \x9c and \x1fx\ttab"]], cols=1))
        assert rows[0][0].text == "Song \ufffd and \ufffdx\ttab"


class TestLinks:
    def test_whole_cell_hyperlink_spans_every_line(self):
        cell = {"formattedValue": "https://a.example/1\nLossless Needed", "hyperlink": "https://a.example/1",
                "textFormatRuns": [{"format": {"link": {"uri": "https://a.example/1"}}}, {"startIndex": 19, "format": {}}]}
        c = extract_grid(_sheet([[cell]], cols=1))[0][0]
        assert _links(c) == ["https://a.example/1"]
        assert c.link_lines == [1]

    def test_link_runs_give_one_link_each_with_the_line_it_ends_on(self):
        text = "one\ntwo\nthree"
        cell = {"formattedValue": text, "textFormatRuns": [
            {"format": {"link": {"uri": "https://a.example/1"}}},
            {"startIndex": 3, "format": {}},
            {"startIndex": 8, "format": {"link": {"uri": "https://a.example/3"}}},
        ]}
        c = extract_grid(_sheet([[cell]], cols=1))[0][0]
        assert _links(c) == ["https://a.example/1", "https://a.example/3"]
        assert c.link_lines == [0, 2]

    def test_run_offsets_count_utf16_units(self):
        # Each 🎵 is two UTF-16 units: the linked run ends at unit 4, before the line break.
        text = "🎵🎵\nafter"
        cell = {"formattedValue": text, "textFormatRuns": [
            {"format": {"link": {"uri": "https://a.example/x"}}}, {"startIndex": 4, "format": {}}]}
        c = extract_grid(_sheet([[cell]], cols=1))[0][0]
        assert _links(c) == ["https://a.example/x"]
        assert c.link_lines == [0]

    def test_smart_chip_links_are_links(self):
        cell = {"formattedValue": "see @", "chipRuns": [
            {"startIndex": 4, "chip": {"richLinkProperties": {"uri": "https://drive.example/f"}}}]}
        assert _links(extract_grid(_sheet([[cell]], cols=1))[0][0]) == ["https://drive.example/f"]

    def test_a_stored_google_redirect_link_unwraps_once_like_htmlview(self):
        stored = "https://www.google.com/url?q=https://a.example/x&sa=D"
        cell = {"formattedValue": stored, "hyperlink": stored}
        assert _links(extract_grid(_sheet([[cell]], cols=1))[0][0]) == [stored]


class TestParity:
    HTML = (
        "<table><tr><td>Era</td><td>Name</td><td>Link(s)</td></tr>"
        "<tr><td>Debut Era</td><td>Clip One</td>"
        '<td><a href="https://www.google.com/url?q=https://v.example/1&amp;sa=D">https://v.example/1</a></td></tr>'
        "</table>"
    )

    def test_misc_parse_from_grid_matches_htmlview(self):
        sheet = _sheet([
            ["Era", "Name", "Link(s)"],
            ["Debut Era", "Clip One", {"formattedValue": "https://v.example/1", "hyperlink": "https://v.example/1"}],
        ])
        grid_rows = extract_grid(sheet)
        html_rows = extract_table(self.HTML)
        assert _texts(grid_rows) == _texts(html_rows)
        assert [_links(c) for r in grid_rows for c in r] == [_links(c) for r in html_rows for c in r]
        from_grid = parse_misc_tab(grid_rows, "misc", [])
        from_html = parse_misc_tab(self.HTML, "misc", [])
        assert [e.model_dump() for e in from_grid] == [e.model_dump() for e in from_html]
        assert from_grid


class TestLinearCost:
    # The API hands one cell to the parser on the event-loop's thread pool, GIL held:
    # a quadratic cell stalls every request on the worker.
    def test_a_cell_with_thousands_of_runs_is_linear(self):
        import time

        from leaksheet.parser import _grid_cell

        text = "é" * 40_000
        runs = [{"startIndex": i * 8, "format": {}} for i in range(5_000)]
        links = [{"startIndex": i * 4, "format": {"link": {"uri": f"https://e.x/{i}"}}} for i in range(10_000)]
        cell = {"formattedValue": "x\n" * 20_000, "textFormatRuns": links}
        start = time.perf_counter()
        _grid_cell({"formattedValue": text, "textFormatRuns": runs})
        _grid_cell(cell)
        assert time.perf_counter() - start < 1.0


class TestBounds:
    def test_a_grid_too_large_to_materialize_is_refused(self):
        # An empty 55 x 18,278 tab is a tiny body that would cost ~1M _Cell objects.
        sheet = _sheet([["a"]], cols=18278, row_count=1000)
        with pytest.raises(ValueError):
            extract_grid(sheet)

    def test_a_merge_far_past_the_grid_costs_nothing(self):
        import time

        t0 = time.monotonic()
        rows = extract_grid(_sheet([["a", "b"], ["c", "d"]], cols=2, merges=[(0, 50_000_000, 0, 2)]))
        assert time.monotonic() - t0 < 1
        assert _texts(rows) == [["a", "b"]]


class TestFrozenColumns:
    def test_a_freezebar_cell_follows_the_frozen_columns_of_every_row(self):
        rows = extract_grid(_sheet([["Era", "Name", "x"], ["e1", "s1", "y"]], frozen_cols=1))
        assert _texts(rows) == [["Era", "", "Name", "x"], ["e1", "", "s1", "y"]]

    def test_the_horizontal_freezebar_row_gets_it_too(self):
        rows = extract_grid(_sheet([["a", "b"], ["c", "d"]], cols=2, frozen=1, frozen_cols=1))
        assert _texts(rows) == [["a", "", "b"], ["", "", ""], ["c", "", "d"]]

    def test_a_rowspan_over_a_frozen_column_keeps_the_freezebar_cell(self):
        rows = extract_grid(_sheet([["Alpha", "a", "b"], ["", "c", "d"]], frozen_cols=1, merges=[(0, 2, 0, 1)]))
        assert _texts(rows) == [["Alpha", "", "a", "b"], ["", "c", "d"]]


class TestCheckboxes:
    def test_a_checkbox_renders_no_text(self):
        box = {"formattedValue": "TRUE", "dataValidation": {"condition": {"type": "BOOLEAN"}}}
        assert _texts(extract_grid(_sheet([[box, "TRUE"]], cols=2))) == [["", "TRUE"]]

    def test_other_validations_keep_their_text(self):
        pick = {"formattedValue": "Full", "dataValidation": {"condition": {"type": "ONE_OF_LIST"}}}
        assert _texts(extract_grid(_sheet([[pick]], cols=1))) == [["Full"]]



class TestOmittedFields:
    # The API drops zero-valued fields, so a merge from A1 has no start indexes.
    def test_a_merge_without_start_indexes_starts_at_the_origin(self):
        rows = extract_grid(_sheet([["a", "b", "c"], ["d", "e", "f"], ["g", "h", "i"]],
                                   merges=[{"endRowIndex": 3, "endColumnIndex": 2}]))
        assert _texts(rows) == [["a", "b", "c"], ["f"], ["i"]]

    def test_a_merge_starting_below_the_origin_keeps_its_top_row(self):
        rows = extract_grid(_sheet([["a", "b"], ["c", "d"], ["e", "f"]], cols=2, merges=[(1, 3, 1, 2)]))
        assert _texts(rows) == [["a", "b"], ["c", "d"], ["e"]]

    def test_a_merge_starting_in_a_later_column_leaves_the_columns_before_it(self):
        rows = extract_grid(_sheet([["a", "b", "c"], ["d", "e", "f"]], merges=[(0, 2, 1, 2)]))
        assert _texts(rows) == [["a", "b", "c"], ["d", "f"]]

    def test_a_merge_missing_an_end_index_covers_nothing(self):
        rows = extract_grid(_sheet([["a", "b"], ["c", "d"]], cols=2,
                                   merges=[{"startRowIndex": 0, "endRowIndex": 2},
                                           {"startColumnIndex": 0, "endColumnIndex": 2}]))
        assert _texts(rows) == [["a", "b"], ["c", "d"]]

    def test_a_hidden_row_without_a_start_index_still_hides_the_merge_below_it(self):
        # Row 0 is visible, so the rowspan from row 0 (no startRowIndex) covers the hidden row 1 and row 2.
        rows = extract_grid(_sheet([["a", "b"], ["c", "d"], ["e", "f"]], cols=2, hidden_rows={1},
                                   merges=[{"endRowIndex": 3, "endColumnIndex": 1}]))
        assert _texts(rows) == [["a", "b"], ["f"]]

    def test_a_merge_in_a_hidden_row_does_not_stop_the_merges_after_it(self):
        rows = extract_grid(_sheet([["a", "b"], ["c", "d"], ["e", "f"], ["g", "h"]], cols=2, hidden_rows={1},
                                   merges=[(1, 3, 0, 1), (2, 4, 1, 2)]))
        assert _texts(rows) == [["a", "b"], ["e", "f"], ["g"]]

    def test_a_merge_below_a_hidden_first_row_covers_its_own_rows(self):
        # Only the merge's own first row decides: the hidden row 0 is not the merge's row.
        rows = extract_grid(_sheet([["a", "b"], ["c", "d"], ["e", "f"]], cols=2, hidden_rows={0}, merges=[(1, 3, 0, 1)]))
        assert _texts(rows) == [["c", "d"], ["f"]]

    def test_a_sheet_without_grid_properties_has_no_columns(self):
        sheet = {"properties": {"sheetId": 1}, "data": [{"rowData": [{"values": [{"formattedValue": "a"}]}]}]}
        assert extract_grid(sheet) == []

    def test_a_sheet_without_a_row_count_or_data_has_no_rows(self):
        sheet = {"properties": {"gridProperties": {"columnCount": 2}}, "data": [{}]}
        assert extract_grid(sheet) == []


class TestFreezebarRow:
    def test_the_freezebar_row_ignores_a_merge_that_spans_it(self):
        rows = extract_grid(_sheet([["a", "b"], ["c", "d"], ["e", "f"]], cols=2, frozen=1, merges=[(0, 2, 0, 1)]))
        assert _texts(rows) == [["a", "b"], ["", ""], ["d"], ["e", "f"]]


class TestSizeLimit:
    def test_the_limit_is_on_the_cell_count_and_inclusive(self, monkeypatch):
        monkeypatch.setattr(parser, "_MAX_GRID_CELLS", 6)
        # A body-less grid counts as one row: exactly at the limit is allowed.
        assert extract_grid(_sheet([], cols=6, row_count=0)) == []
        assert extract_grid(_sheet([["a"]], cols=6, row_count=1))
        with pytest.raises(ValueError, match=r"grid of 2 x 6 cells is too large"):
            extract_grid(_sheet([["a"], ["b"]], cols=6, row_count=2))


class TestRunOffsets:
    def test_utf16_offsets_count_only_astral_characters_twice(self):
        # U+FFFF is one unit, U+10000 the first astral character.
        assert _utf16_offsets("a\uffff\U00010000b") == [0, 1, 2, 4, 5]

    def test_line_breaks_count_crlf_once(self):
        assert _line_breaks_before("\n\r\n\r") == [0, 1, 2, 2, 3]

    def test_a_cell_keeps_its_text_next_to_link_runs(self):
        cell = {"formattedValue": " one\ntwo ", "textFormatRuns": [{"format": {"link": {"uri": "https://a.example/1"}}}]}
        assert extract_grid(_sheet([[cell]], cols=1))[0][0].text == "one\ntwo"

    def test_a_link_run_ends_where_the_next_run_starts(self):
        text = "one\ntwo\nthree"
        cell = {"formattedValue": text, "textFormatRuns": [
            {"format": {"link": {"uri": "https://a.example/1"}}},
            {"startIndex": 8, "format": {}},
        ]}
        assert extract_grid(_sheet([[cell]], cols=1))[0][0].link_lines == [2]

    def test_a_run_without_a_start_index_starts_at_zero(self):
        cell = {"formattedValue": "\nab", "textFormatRuns": [
            {"format": {"link": {"uri": "https://a.example/1"}}}, {"format": {}}]}
        assert extract_grid(_sheet([[cell]], cols=1))[0][0].link_lines == [0]

    def test_links_come_out_in_text_order_across_runs_and_chips(self):
        cell = {"formattedValue": "ab@defgh",
                "chipRuns": [{"startIndex": 2, "chip": {"richLinkProperties": {"uri": "https://a.example/chip"}}}],
                "textFormatRuns": [{"format": {}}, {"startIndex": 4, "format": {"link": {"uri": "https://a.example/run"}}}]}
        assert _links(extract_grid(_sheet([[cell]], cols=1))[0][0]) == ["https://a.example/chip", "https://a.example/run"]

    def test_a_run_at_the_start_sorts_before_a_chip_inside_it(self):
        cell = {"formattedValue": "a@cdef",
                "chipRuns": [{"startIndex": 1, "chip": {"richLinkProperties": {"uri": "https://a.example/chip"}}}],
                "textFormatRuns": [{"format": {"link": {"uri": "https://a.example/run"}}}]}
        assert _links(extract_grid(_sheet([[cell]], cols=1))[0][0]) == ["https://a.example/run", "https://a.example/chip"]

    def test_a_chip_without_a_start_index_sits_at_the_start(self):
        cell = {"formattedValue": "a\nb", "chipRuns": [{"chip": {"richLinkProperties": {"uri": "https://a.example/chip"}}}]}
        assert extract_grid(_sheet([[cell]], cols=1))[0][0].link_lines == [0]

    def test_a_chip_is_one_character_wide(self):
        text = "\n@\ny"
        cell = {"formattedValue": text,
                "chipRuns": [{"startIndex": 1, "chip": {"richLinkProperties": {"uri": "https://a.example/chip"}}}]}
        assert extract_grid(_sheet([[cell]], cols=1))[0][0].link_lines == [1]

    def test_a_chip_after_a_line_break_ends_on_its_own_line(self):
        cell = {"formattedValue": "a\nb@", "chipRuns": [
            {"startIndex": 3, "chip": {"richLinkProperties": {"uri": "https://a.example/chip"}}}]}
        assert extract_grid(_sheet([[cell]], cols=1))[0][0].link_lines == [1]

    def test_a_link_is_wrapped_in_a_google_redirect_with_the_uri_fully_encoded(self):
        cell = {"formattedValue": "x", "hyperlink": "https://a.example/p?a=1&b=2"}
        assert extract_grid(_sheet([[cell]], cols=1))[0][0].links == [
            "https://www.google.com/url?q=https%3A%2F%2Fa.example%2Fp%3Fa%3D1%26b%3D2"]
