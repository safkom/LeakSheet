"""leaksheet.models: credit parsing never invents text, version ordering is total, slugs are stable."""

from __future__ import annotations

from hypothesis import example, given
from hypothesis import strategies as st

from leaksheet.models import extract_version_tag, parse_song_credits, slugify, version_sort_key

_WORD = st.text(st.characters(blacklist_categories=("Cs", "Cc"), blacklist_characters="[]()"), min_size=1, max_size=8)
_FRAGMENT = st.one_of(
    _WORD,
    st.sampled_from(["(feat. ", "(prod. ", "[prod. ", "(with ", "(ref. ", "(dir. ", "(AKA: ", "(add. ", "(engineer. ", "((prod. ", "(ref. / feat. ", " -", ")", "]", "\n", ", ", " & ", " ", "[V1]", "(", "["]),
)
_RAW = st.lists(_FRAGMENT, max_size=12).map("".join) | st.text(max_size=30)

def _alnum(text: str) -> str:
    return "".join(ch for ch in text.casefold() if ch.isalnum())


@given(_RAW)
@example("Title\n(feat. A, B & C) (prod. D)\n(AKA: Other)")
@example("(prod. A,\nB]")
@example("0(feat. [V1]0")
@example("\n(feat. 0\n(feat. [V1]")  # two unclosed feat groups once came out reversed and glued
@example("(prod. A (JPN\n))\n((prod. B\n(add. C; engineer. D) -\nE")
def test_credits_never_raise_and_invent_no_text(raw):
    # A subsequence of the input's letters and digits, case-insensitively: stripped credit
    # groups glue their neighbours ("0(feat. [V1]0" -> "00") and credits are re-joined with ", ".
    c = parse_song_credits(raw)
    source = _alnum(raw)
    for out in (c.title, c.featuring, c.producers, c.collaboration, c.refs, c.director, c.engineer, *c.alt_titles):
        assert _is_subsequence(_alnum(out or ""), source), (out, raw)


def _is_subsequence(needle: str, hay: str) -> bool:
    it = iter(hay)
    return all(ch in it for ch in needle)


_INDEXED = st.lists(
    st.tuples(st.none() | st.sampled_from(["V1", "v2", "V10", "Demo", "Demo 3", "Song 2", "Mix A", "Final Mix 2", "Alt.", "x"]) | st.text(max_size=6),
              st.integers(0, 50)),
    max_size=12,
    unique_by=lambda t: t[1],
)


@given(_INDEXED)
def test_version_sort_key_is_a_total_order(items):
    key = lambda t: version_sort_key(*t)  # noqa: E731
    assert sorted(items, key=key) == sorted(reversed(items), key=key)
    for a in items:
        for b in items:
            if a is not b:
                assert (key(a) < key(b)) != (key(b) < key(a))  # antisymmetric, no ties on distinct indices
    ordered = sorted(items, key=key)
    assert all(key(x) < key(y) for x, y in zip(ordered, ordered[1:], strict=False))  # transitive along the chain


_N = st.integers(0, 99).map(str)
_TAG = st.one_of(
    _N.map(lambda n: f"V{n}"), _N.map(lambda n: f"v{n}"),
    st.tuples(_N, _N).map(lambda t: f"V{t[0]}-V{t[1]}"), st.tuples(_N, _N).map(lambda t: f"V{t[0]}-{t[1]}"),
    st.tuples(_N, _N).map(lambda t: f"V{t[0]}-V??"), _N.map(lambda n: f"V{n}-??"),
    st.sampled_from(["V?", "Alt", "Alt.", "Radio Mix", "Unfinished", "Master File", "MASTER", "CD VERSION", "Album", "Clean",
                     "OG File", "Instrumental", "Rough Mix", "Final", "Remix", "Mix B", "Live", "Demo"]),
    _N.map(lambda n: f"Song {n}"), _N.map(lambda n: f"Demo {n}"), _N.map(lambda n: f"Final Mix {n}"),
)
_BASE = st.text(st.characters(blacklist_categories=("Cs", "Cc", "Z"), blacklist_characters="[]"), min_size=1, max_size=10)


@given(_BASE, _BASE, _TAG)
@example("Song", "Name", "V1-V3")
def test_version_tag_round_trips(left, right, tag):
    assert extract_version_tag(f"{left} [{tag}]") == (tag, left)
    assert extract_version_tag(f"[{tag}] {right}") == (tag, right)
    assert extract_version_tag(f"{left} [{tag}] {right}") == (tag, f"{left} {right}")
    assert extract_version_tag(left) == (None, left)


@given(st.text())
@example("")
@example("  A_b -- C  ")
def test_slugify_is_idempotent(text):
    assert slugify(slugify(text)) == slugify(text)
