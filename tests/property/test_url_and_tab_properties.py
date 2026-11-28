"""fetcher URL and tab-name normalisers are idempotent; content tabs never repeat a gid."""

from __future__ import annotations

from hypothesis import example, given
from hypothesis import strategies as st

from leaksheet.fetcher import _clean_tab_name, _get_content_tabs, _normalize_url

_ID = st.text("abcXYZ019_-", min_size=10, max_size=44)
_TAIL = st.sampled_from(["/edit", "/view", "/htmlview", "/pubhtml", "/edit/", "", "/"])
_QUERY = st.sampled_from(["", "?usp=sharing", "?gid=0", "?gid=123&usp=drive_link", "?foo=bar"])
_FRAG = st.sampled_from(["", "#gid=0", "#gid=77", "#x"])
_SHEETS = st.builds(
    lambda host, pub, sid, tail, q, f: f"https://{host}/spreadsheets/d/{'e/' if pub else ''}{sid}{tail}{q}{f}",
    st.sampled_from(["docs.google.com", "DOCS.google.com"]), st.booleans(), _ID, _TAIL, _QUERY, _FRAG,
)
_GENERIC = st.builds(
    lambda scheme, host, port, path, q, f: f"{scheme}://{host}{port}{path}{q}{f}",
    st.sampled_from(["https", "http", "HTTPS"]),
    st.sampled_from(["a.example", "Tracker.Example.com", "x.example.org"]),
    st.sampled_from(["", ":443", ":80", ":8080"]),
    st.sampled_from(["", "/", "/a/b", "/a%20b/", "/p.html"]),
    st.sampled_from(["", "?a=1", "?a=1&b=2"]),
    _FRAG,
)


@given(_SHEETS | _GENERIC | st.just("docs.google.com/spreadsheets/d/abc1234567/edit"))
@example("https://docs.google.com/spreadsheets/d/e/2PACX-abc123/pubhtml#gid=5")
def test_normalize_url_is_idempotent(url):
    once = _normalize_url(url)
    assert _normalize_url(once) == once


_TAB_NAMES = ["Misc", "Released", "🎨 Art", "Unreleased", "Best Of", "Grails / Wanted", "Edits (WIP)", "Streaming", "Stems [WIP]"]
_NAME = st.sampled_from(_TAB_NAMES) | st.text(max_size=12)


@given(st.text())
@example("  Misc (WIP) ")
@example("A/B  /C")
def test_clean_tab_name_is_idempotent(name):
    assert _clean_tab_name(_clean_tab_name(name)) == _clean_tab_name(name)


@given(st.dictionaries(st.text("0123456789", min_size=1, max_size=4), _NAME, max_size=8))
def test_content_tabs_never_repeat_a_gid(named):
    gids = [gid for gid, _kind, _name in _get_content_tabs(named)]
    assert len(gids) == len(set(gids))
    assert set(gids) <= set(named)
