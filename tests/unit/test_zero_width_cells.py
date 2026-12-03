"""Zero-width format characters never reach a cell's text (htmlview and Sheets API paths)."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from leaksheet.parser import extract_grid, extract_table, parse_sheet

_STRIPPED = "​‌‎‏⁠﻿"
_ZWJ_SEQUENCE = "👩‍👩‍👧"


def _html(text: str) -> str:
    return f"<table><tr><td>{text}</td></tr></table>"


def _grid(text: str) -> dict:
    return {"properties": {"gridProperties": {"rowCount": 1, "columnCount": 1}},
            "data": [{"rowData": [{"values": [{"formattedValue": text}]}]}]}


@given(st.text(st.sampled_from([*_STRIPPED, "a", "b", " ", "‍", "👩"]), max_size=20))
def test_no_cell_text_holds_a_stripped_character(text):
    cells = [extract_table(_html(text))[0][0].text, extract_grid(_grid(text))[0][0].text]
    for out in cells:
        assert not set(out) & set(_STRIPPED)
        assert out == out.strip()
        assert out.count("‍") == text.count("‍") or out == ""


def test_a_zero_width_prefixed_producer_matches_its_plain_twin():
    def producers(name):
        html = ("<table><tr><td>Era</td><td>Name</td></tr>"
                f"<tr><td></td><td>{name}</td></tr></table>")
        return [c.text for c in extract_table(html)[1]]
    assert producers("Song<br>(prod. ​nova)") == producers("Song<br>(prod. nova)")


def test_an_emoji_zwj_sequence_survives_extraction_and_parse():
    assert extract_table(_html(_ZWJ_SEQUENCE))[0][0].text == _ZWJ_SEQUENCE
    assert extract_grid(_grid(_ZWJ_SEQUENCE))[0][0].text == _ZWJ_SEQUENCE


def _wire_strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for k, v in node.items():
            yield from _wire_strings(k)
            yield from _wire_strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _wire_strings(v)


def test_no_wire_string_holds_a_stripped_character():
    cells = lambda *v: "<tr>" + "".join(f"<td>{x}</td>" for x in v) + "</tr>"  # noqa: E731
    html = ("<table>" + cells("Era", "Name", "Notes", "Length", "Leak Date", "Available", "Quality", "Link(s)")
            + cells("1 Full", "Moon Tape", "", "", "", "", "", "")
            + cells("Moon Tape", "Glow​<br>(prod. ​nova‎) ⁠", "n‏ote ﻿", "3:‌14",
                    "", "Full", "", "") + "</table>")
    wire = parse_sheet(html, "Synth Artist").model_dump()
    assert not [s for s in _wire_strings(wire) if set(s) & set(_STRIPPED)]
