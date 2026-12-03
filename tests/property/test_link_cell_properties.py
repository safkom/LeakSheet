"""Every playable-host file id typed in a link cell's text reaches the links."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from leaksheet.parser import _Cell, _parse_song_row

_HEX = st.text(alphabet="0123456789abcdef", min_size=32, max_size=32)
_ALNUM = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
_FILLER = st.sampled_from(["", "see ", "(", "mirror: ", "- "])
_TAIL = st.sampled_from(["", ".", ",", ")", " and more"])
_FORMS = st.one_of(
    _HEX.map(lambda i: ("https://pillows.su/f/" + i, i)),
    _HEX.map(lambda i: ("https://music.froste.lol/song/" + i, i)),
    st.text(alphabet=_ALNUM, min_size=7, max_size=8).map(lambda i: ("https://imgur.gg/f/" + i, i)),
    st.text(alphabet=_ALNUM, min_size=8, max_size=8).map(lambda i: ("https://pixeldrain.com/u/" + i, i)),
    st.text(alphabet=_ALNUM, min_size=10, max_size=10).map(
        lambda i: (f"https://krakenfiles.com/view/{i}/file.html", i)),
)


@given(st.lists(st.tuples(_FILLER, _FORMS, _TAIL), min_size=1, max_size=5, unique_by=lambda t: t[1][1].lower()))
def test_a_typed_playable_id_is_always_a_link(items):
    text = "\n".join(f"{pre}{url}{tail}" for pre, (url, _uid), tail in items)
    row = [_Cell(text="Moon Tape"), _Cell(), _Cell(text=text)]
    links = _parse_song_row(row, {"name": 0, "notes": 1, "links": 2}).links
    for _pre, (_url, uid), _tail in items:
        assert any(uid in link for link in links), (uid, links)
