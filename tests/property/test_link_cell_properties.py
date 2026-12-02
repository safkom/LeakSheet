"""Every playable-host file id typed in a link cell's text reaches the links."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from leaksheet.parser import _Cell, _parse_song_row

_ID = st.text(alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", min_size=10, max_size=24)
_FILLER = st.sampled_from(["", "see ", "(", "mirror: ", "- "])
_TAIL = st.sampled_from(["", ".", ",", ")", " and more"])
_HOST = st.sampled_from(["https://pillows.su/f/", "https://pixeldrain.com/u/"])


@given(st.lists(st.tuples(_FILLER, _HOST, _ID, _TAIL), min_size=1, max_size=5, unique_by=lambda t: t[2]))
def test_a_typed_playable_id_is_always_a_link(items):
    text = "\n".join(f"{pre}{host}{uid}{tail}" for pre, host, uid, tail in items)
    row = [_Cell(text="Moon Tape"), _Cell(), _Cell(text=text)]
    links = _parse_song_row(row, {"name": 0, "notes": 1, "links": 2}).links
    for _pre, _host_url, uid, _tail in items:
        assert any(link.endswith(uid) for link in links), (uid, links)
