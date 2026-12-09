"""fetcher URL and tab-name normalisers are idempotent; content tabs never repeat a gid."""

from __future__ import annotations

from hypothesis import example, given
from hypothesis import strategies as st

from leaksheet.fetcher import (
    _ART_TAB_NAMES,
    _CONTENT_TAB_KINDS,
    _EXCLUDED_TAB_NAMES,
    _UNRELEASED_TAB_NAMES,
    _cache_key,
    _clean_tab_name,
    _excluded_tab_gids,
    _extract_gid_from_url,
    _get_content_tabs,
    _get_unreleased_tab_gid,
    _normalize_url,
    _prioritize_gids,
)
from tests.conftest import build_htmlview_base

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
@example("()[]")
def test_clean_tab_name_is_idempotent(name):
    assert _clean_tab_name(_clean_tab_name(name)) == _clean_tab_name(name)


@given(st.dictionaries(st.text("0123456789", min_size=1, max_size=4), _NAME, max_size=8))
def test_content_tabs_never_repeat_a_gid(named):
    gids = [gid for gid, _kind, _name in _get_content_tabs(named)]
    assert len(gids) == len(set(gids))
    assert set(gids) <= set(named)


# ---------------------------------------------------------------------------
# One sheet, one cache key
# ---------------------------------------------------------------------------

_SPELL = st.builds(
    lambda published, host, user, port, u, sid, tail, q, f, scheme: (
        f"{scheme}://{user}{host}{port}/spreadsheets{u}/d/{'e/' if published else ''}{sid}{tail}{q}{f}",
        published, sid,
    ),
    st.booleans(),
    st.sampled_from(["docs.google.com", "DOCS.Google.COM", "Docs.google.com"]),
    st.sampled_from(["", "me@", "me:pw@"]),
    st.sampled_from(["", ":443"]),
    st.sampled_from(["", "/u/0", "/u/12"]),
    _ID,
    st.sampled_from(["", "/", "/edit", "/edit/", "/htmlview", "/view", "/pubhtml", "/edit?usp=sharing"]),
    st.sampled_from(["", "?usp=sharing", "?gid=5", "?gid=5&usp=drive_link", "?usp=sharing&gid=5", "?foo=bar"]),
    st.sampled_from(["", "#gid=0", "#gid=77", "#x"]),
    st.sampled_from(["https", "HTTPS", "http", "Http"]),
)


@given(_SPELL, _SPELL)
def test_every_spelling_of_one_sheet_shares_one_cache_key(a, b):
    (url_a, published_a, sid), (url_b, published_b, sid_b) = a, b
    if published_a != published_b:
        return  # a published sheet is another resource
    url_b = url_b.replace(sid_b, sid)
    assert _normalize_url(url_a) == _normalize_url(url_b)
    assert _cache_key(_normalize_url(url_a)) == _cache_key(_normalize_url(url_b))


_GID = st.integers(0, 10**9)


@given(_ID, _GID, st.sampled_from(["#gid={}", "?gid={}", "?usp=sharing#gid={}", "?usp=sharing&gid={}", "/edit#gid={}"]))
def test_gid_is_found_wherever_the_url_carries_it(sid, gid, where):
    url = f"https://docs.google.com/spreadsheets/d/{sid}" + where.format(gid)
    assert _extract_gid_from_url(url) == str(gid)
    assert _extract_gid_from_url(f"https://docs.google.com/spreadsheets/d/{sid}/edit?usp=sharing") is None


@given(
    st.sampled_from(["a.example", "Tracker.Example.com"]), st.sampled_from(["", "/", "/p.html", "/a/b"]),
    st.sampled_from(["", "?a=1"]), st.sampled_from(["", "#x"]), st.sampled_from(["", "me@", "me:pw@"]),
    st.sampled_from([("https", ""), ("HTTPS", ":443"), ("http", ":80"), ("HTTP", "")]),
)
def test_non_google_spellings_share_one_key(host, path, query, frag, user, scheme_port):
    scheme, port = scheme_port
    canonical = _normalize_url(f"{scheme.lower()}://{host.lower()}{path}{query}")
    assert _normalize_url(f"{scheme}://{user}{host}{port}{path}{query}{frag}") == canonical
    assert _cache_key(canonical) == _cache_key(_normalize_url(canonical))


# ---------------------------------------------------------------------------
# Tab selection
# ---------------------------------------------------------------------------

# Qualifiers by rank: 0 a newer copy, 1 plain, 2 another qualifier, 3 a stale copy.
_QUALIFIERS = {
    0: ["[NEW]", "(New)", "(Updated)", "(v2)", "(2.0)", "(Latest!)", "(Current)", "(v10)"],
    1: [""],
    2: ["(New Leaks)", "(v1)", "(1.0)", "(WIP)", "(v2.0)"],
    3: ["(Old)", "(Archived)", "[Backup]", "(Do Not Use)", "(Deprecated)"],
}
_MAIN_NAMES = sorted(_UNRELEASED_TAB_NAMES)


@st.composite
def _main_tab_copies(draw):
    base = draw(st.sampled_from(_MAIN_NAMES))
    spellings = [(rank, f"{base} {q}".strip()) for rank, qs in _QUALIFIERS.items() for q in qs]
    chosen = draw(st.lists(st.sampled_from(spellings), min_size=1, max_size=6, unique=True))
    return draw(st.permutations(chosen))


@given(_main_tab_copies(), st.sampled_from(["", "🔥 ", "🎵 "]))
@example([(1, "unreleased"), (0, "unreleased [NEW]")], "")
@example([(3, "unreleased (Old)"), (2, "unreleased (WIP)")], "")
def test_main_tab_is_the_best_ranked_copy_under_any_order(copies, emoji):
    named = {str(100 + i): f"{emoji}{name}" for i, (_rank, name) in enumerate(copies)}
    ranks = {gid: copies[i][0] for i, gid in enumerate(named)}
    chosen = _get_unreleased_tab_gid(named)
    assert ranks[chosen] == min(ranks.values())


@given(_main_tab_copies())
def test_a_unique_best_main_tab_is_independent_of_tab_order(copies):
    best = min(rank for rank, _ in copies)
    winners = [name for rank, name in copies if rank == best]
    if len(winners) != 1:
        return
    named = {str(i): name for i, (_rank, name) in enumerate(copies)}
    assert named[_get_unreleased_tab_gid(named)] == winners[0]


def _kind_names() -> list[frozenset]:
    return [names for names, _kind in _CONTENT_TAB_KINDS]


def test_excluded_names_belong_to_no_other_tab_role():
    others = [_UNRELEASED_TAB_NAMES, _ART_TAB_NAMES, *_kind_names()]
    assert all(not (_EXCLUDED_TAB_NAMES & names) for names in others)


_DECORATION = st.sampled_from(["{}", "🔥 {}", "{} (WIP)", " {} ", "{} [NEW]", "🎨 {} (Old)"])


@given(
    st.lists(st.tuples(st.sampled_from(sorted(_EXCLUDED_TAB_NAMES)), _DECORATION), min_size=1, max_size=4),
    st.lists(st.sampled_from(["Songs A", "Songs B", "Vault", "Main Sheet"]), max_size=3, unique=True),
    st.randoms(use_true_random=False),
)
def test_excluded_tab_never_becomes_the_main_tab(excluded, plain, rnd):
    named = {f"{i}0": deco.format(name) for i, (name, deco) in enumerate(excluded)}
    named.update({f"{i}1": n for i, n in enumerate(plain)})
    gids = list(named)
    rnd.shuffle(gids)
    shuffled = {g: named[g] for g in gids}
    base = build_htmlview_base(shuffled)
    ordered, _art, _unreleased, _content, _named = _prioritize_gids(base, gids)
    barred = _excluded_tab_gids(shuffled) | {g for g, _k, _n in _get_content_tabs(shuffled)}
    assert barred >= {f"{i}0" for i in range(len(excluded))}
    if set(gids) - barred:
        assert not set(ordered) & barred
        assert set(ordered) == set(gids) - barred


_STALE = st.sampled_from(["(Old)", "[OLD]", "(Backup)", "(Archived)", "[Do Not Use]"])
_OTHER_QUALIFIERS = st.lists(st.sampled_from(["(WIP)", "[v2]", "(New)", "(2)", "[Updated]"]), max_size=2)


@given(_STALE, _OTHER_QUALIFIERS, st.integers(0, 2), st.sampled_from(["Unreleased", "Unreleased (WIP)"]), st.booleans())
@example("[OLD]", ["(WIP)"], 0, "Unreleased (WIP)", True)
@example("(Backup)", ["[v2]"], 0, "Unreleased", True)
def test_a_stale_qualifier_anywhere_in_the_stack_never_wins_the_main_tab(stale, others, at, current, stale_first):
    qualifiers = [*others[:at], stale, *others[at:]]
    stale_tab = " ".join(["Unreleased", *qualifiers])
    named = {"1": stale_tab, "2": current} if stale_first else {"1": current, "2": stale_tab}
    assert named[_get_unreleased_tab_gid(named)] == current


@given(st.lists(st.sampled_from(["(WIP)", "(2)", "[Backup copy]"]), min_size=1, max_size=2),
       st.sampled_from(["[NEW]", "(v2)", "[Updated]"]), st.booleans())
@example(["(WIP)"], "[NEW]", True)
def test_a_newer_mark_never_lifts_a_stack_that_holds_another_qualifier_over_the_plain_tab(others, newer, plain_first):
    stack = " ".join(["Unreleased", newer, *others])
    named = {"1": "Unreleased", "2": stack} if plain_first else {"1": stack, "2": "Unreleased"}
    assert named[_get_unreleased_tab_gid(named)] == "Unreleased"
