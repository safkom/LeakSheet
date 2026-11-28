"""extract_table: the lxml path and the stdlib _TableExtractor fallback return identical rows."""

from __future__ import annotations

from html import escape
from unittest import mock

from hypothesis import example, given
from hypothesis import strategies as st

from leaksheet import parser

_TEXT = st.text(
    alphabet=st.characters(blacklist_categories=("Cs", "Cc")) | st.sampled_from(["&", "<", ">", '"', "'", " ", "é", "🎵", " "]),
    max_size=12,
)
_HREF = st.sampled_from(["https://a.example/x", "https://www.google.com/url?q=https://b.example/y&sa=D", "/rel", "#frag"])
_SRC = st.sampled_from(["https://i.example/1.png", "//i.example/2.png"])


@st.composite
def _cell_html(draw):
    """One <td> built from text, <br>, <a href> and <img> pieces, entity-escaped."""
    pieces = []
    for kind in draw(st.lists(st.sampled_from(["text", "br", "a", "img"]), max_size=5)):
        if kind == "text":
            pieces.append(escape(draw(_TEXT)))
        elif kind == "br":
            pieces.append("<br>")
        elif kind == "a":
            inner = escape(draw(_TEXT)) + draw(st.sampled_from(["", "<br>"])) + escape(draw(_TEXT))
            pieces.append(f'<a href="{escape(draw(_HREF))}">{inner}</a>')
        else:
            pieces.append(f'<img src="{draw(_SRC)}" alt="{escape(draw(_TEXT))}">')
    span = draw(st.sampled_from(["", ' colspan="2"', ' colspan="3"', ' colspan="x"', ' colspan="0"']))
    return f"<td{span}>{''.join(pieces)}</td>"


_TABLE = st.lists(st.lists(_cell_html(), max_size=4), min_size=1, max_size=4).map(
    lambda rows: "<table><tbody>" + "".join(f"<tr>{''.join(r)}</tr>" for r in rows) + "</tbody></table>"
)


def _shape(rows):
    return [[(c.text, c.links, c.link_lines, c.images) for c in r] for r in rows]


@given(_TABLE)
@example('<table><tr><td>a<br><a href="/x">b<br>c</a><img src="/i.png" alt="z"></td><td colspan="2">&amp;</td></tr></table>')
def test_lxml_and_stdlib_rows_match(html):
    fast = _shape(parser.extract_table(html))
    with mock.patch.object(parser, "_lxml_html", None):
        slow = _shape(parser.extract_table(html))
    assert fast == slow
