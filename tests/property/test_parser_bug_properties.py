"""Parser bug classes generalized over generated inputs: link unwrap and split, era headers,
invisible and typographic characters, stats vocabulary and row accounting.

Fixtures are invented; hosts and names are placeholders.
"""

from __future__ import annotations

from urllib.parse import quote

from hypothesis import example, given
from hypothesis import strategies as st

from leaksheet.parser import _cell_links, _Cell, _clean_link, _split_links, parse_sheet

_ALNUM = "abcdefghijklmnopqrstuvwxyz0123456789"
_HEX = "0123456789abcdef"
_SEG = st.text(alphabet=_ALNUM, min_size=1, max_size=12)
_HOSTS = st.sampled_from(["a.example", "b.example", "media.example.org"])

# link unwrap ------------------------------------------------------------------------

_HTTP_TARGET = st.builds(
    lambda host, segs, query: f"https://{host}/" + "/".join(segs) + (f"?x={query}" if query else ""),
    _HOSTS,
    st.lists(_SEG, min_size=1, max_size=3),
    st.one_of(st.just(""), _SEG),
)
_NON_HTTP = st.sampled_from(["ftp://files.example/a", "mailto:someone@example.com", "javascript:void(0)"])
_TAIL = st.sampled_from(["", "&sa=D", "&sa=D&ust=1700000000&usg=AOvVaw0abc", "&sa=U&ved=2ahUKE"])


@st.composite
def _chain(draw, target: st.SearchStrategy[str]):
    """(wrapped, tail): 1-4 wrappers around one target, each level raw or percent-encoded.

    The raw levels cannot hold "&" or "#" (the tail would end the q= value), so a target
    with either is always encoded.
    """
    inner = draw(target)
    depth = draw(st.integers(1, 4))
    levels = draw(st.lists(st.booleans(), min_size=depth, max_size=depth))
    url = inner
    for encoded in reversed(levels):
        raw_ok = "&" not in url and "#" not in url
        url = "https://www.google.com/url?q=" + (quote(url, safe="") if encoded or not raw_ok else url)
    return url, draw(_TAIL), inner


@given(_chain(_HTTP_TARGET))
@example(("https://www.google.com/url?q=https%3A%2F%2Fa.example%2Fx", "&sa=D", "https://a.example/x"))
def test_a_wrapper_chain_unwraps_to_its_target(case):
    wrapped, tail, target = case
    assert _clean_link(wrapped + tail) == target


@given(_chain(_NON_HTTP))
def test_a_wrapper_around_a_non_http_target_cleans_to_empty(case):
    wrapped, tail, _target = case
    assert _clean_link(wrapped + tail) == ""


# several links in one cell ----------------------------------------------------------

_FILE_URL = st.builds(
    lambda host, segs: f"https://{host}/" + "/".join(segs),
    _HOSTS,
    st.lists(_SEG, min_size=1, max_size=3),
)
_HEX_FILE = st.text(alphabet=_HEX, min_size=32, max_size=32).map(lambda i: f"https://pillows.su/f/{i}")
_WRAPPED_FILE = _FILE_URL.map(lambda u: "https://www.google.com/url?q=" + quote(u, safe="") + "&sa=D")
# A raw q= payload keeps its tracking tail, which must not split off as a second link.
_RAW_WRAPPED_FILE = _FILE_URL.map(lambda u: "https://www.google.com/url?q=" + u + "&sa=D&ust=1700000000")
_LINK_FORMS = st.one_of(_FILE_URL, _HEX_FILE, _WRAPPED_FILE, _RAW_WRAPPED_FILE)
# "" glues the next URL onto the previous one; every form ends in an alphanumeric character.
_SEPARATOR = st.sampled_from([" ", "\n", "\t", "%20", "%0A", "  \n ", ""])
_RAW_SEPARATOR = st.sampled_from([" ", "\n", "\t", "  \n "])


@st.composite
def _cell_urls(draw):
    """(cell text, the one link per URL it should yield, in order).

    A plain URL after a wrapper is split only at raw whitespace: an encoded or glued
    separator there is the wrapper's own tail by design (docs/decisions.md::parser.py::_split_links).
    """
    urls = draw(st.lists(_LINK_FORMS, min_size=1, max_size=5))
    text, kept = urls[0], []
    for prev, url in zip(urls, urls[1:], strict=False):
        after_wrapper = prev.startswith("https://www.google.com/url") and not url.startswith("https://www.google.com/url")
        separator = draw(_RAW_SEPARATOR if after_wrapper else _SEPARATOR)
        # A glued URL the next one extends is an abandoned paste, dropped by design.
        kept.append(separator != "" or not url.startswith(prev))
        text += separator + url
    return text, list(dict.fromkeys(_clean_link(u) for u, keep in zip(urls, [*kept, True], strict=True) if keep))


@given(_cell_urls())
@example(("https://a.example/x https://a.example/x", ["https://a.example/x"]))
@example(("https://a.example/0https://a.example/0/0", ["https://a.example/0/0"]))
@example(("https://a.example/0 https://a.example/0/0", ["https://a.example/0", "https://a.example/0/0"]))
def test_several_urls_in_one_cell_split_to_one_link_each_in_order(case):
    text, expected = case
    assert _split_links(text) == expected


_PUNCT = st.sampled_from(["", ".", ",", ")"])


_PUNCT = st.sampled_from(["", ".", ",", ")"])


@st.composite
def _same_file_pair(draw):
    """(href, typed text): two URLs for one file, in different forms the parser must fold."""
    if draw(st.booleans()):
        fid = draw(st.text(alphabet=_HEX, min_size=32, max_size=32))
        href = f"https://pillows.su/f/{fid}"
        typed = draw(st.sampled_from([
            href, f"https://www.pillows.su/f/{fid}", f"https://pillowcase.su/f/{fid}", f"{href}junk",
        ]))
    else:
        pid = draw(st.text(alphabet=_ALNUM, min_size=8, max_size=8))
        href = f"https://pixeldrain.com/u/{pid}"
        typed = draw(st.sampled_from([href, f"https://pixeldrain.com/api/file/{pid}"]))
    return href, typed


@given(_same_file_pair(), _PUNCT, st.booleans())
def test_a_typed_url_for_a_held_file_is_not_a_second_link(pair, punct, wrapped_href):
    href, typed = pair
    shown = "https://www.google.com/url?q=" + quote(href, safe="") + "&sa=D" if wrapped_href else href
    cell = _Cell(text=f"see {typed}{punct}", links=[shown])
    assert _cell_links(cell) == [href]



# era headers ------------------------------------------------------------------------

_ERA_POOL = ["Glass Era", "Moon Tape", "Harbor Sessions", "Velvet Years", "Paper Crown"]
_TITLE_POOL = ["Sunrise", "Nightfall", "Glass House", "Low Tide", "Wire Song"]
_HEADER = ["Era", "Name", "Notes", "Length", "Leak Date", "Available", "Quality", "Link(s)"]


def _tr(*values: str) -> str:
    return "<tr>" + "".join(f"<td>{v}</td>" for v in values) + "</tr>"


def _song(era_cell: str, title: str) -> str:
    return _tr(era_cell, title, "", "3:14", "", "", "", "")


def _stats_header(name: str) -> str:
    return _tr("2 Full", name, "", "", "", "", "", "")


@st.composite
def _tagged_tables(draw):
    """Version-tagged single-line headings ("Moon Tape [V1]"), repeated and mixed with stats eras.

    Stats eras keep distinct names: two real stats blocks with one name are two eras by design.
    """
    rows, stats_used = [], set()
    for _ in range(draw(st.integers(1, 6))):
        base = draw(st.sampled_from(_ERA_POOL))
        if draw(st.booleans()):
            label = f"{base} {draw(st.sampled_from(['[V1]', '[V2]', '[V3]']))}"
            rows.append(_tr("", label, "", "", "", "", "", ""))
            rows.append(_song(label, draw(st.sampled_from(_TITLE_POOL))))
        elif base not in stats_used:
            stats_used.add(base)
            rows.append(_stats_header(base))
            rows.append(_song(base, draw(st.sampled_from(_TITLE_POOL))))
    return "<table>" + _tr(*_HEADER) + "".join(rows) + "</table>"


@given(_tagged_tables())
def test_repeated_era_headings_never_create_a_numbered_duplicate(case):
    table = case
    names = [era.name for era in parse_sheet(table, "Synth Artist").eras]
    assert len(names) == len(set(names))
    # Input names carry no parentheses, so a "(n)" suffix can only come from a duplicate era.
    assert not [n for n in names if n and n.endswith(")") and "(" in n], names


@given(
    st.lists(st.sampled_from(_ERA_POOL), unique=True, min_size=1, max_size=4),
    st.lists(st.sampled_from(_TITLE_POOL + ["Ember", "Quartz", "Rivet", "Saltline"]), unique=True, min_size=1, max_size=8),
)
def test_a_song_row_naming_an_existing_era_lands_in_that_era(era_names, titles):
    rows = []
    for k, name in enumerate(era_names):
        rows.append(_stats_header(name))
        for title in titles[k::len(era_names)]:
            rows.append(_song(name, title))
    table = "<table>" + _tr(*_HEADER) + "".join(rows) + "</table>"
    eras = {era.name: {s.base_name for s in era.songs} for era in parse_sheet(table, "Synth Artist").eras}
    for k, name in enumerate(era_names):
        assert set(titles[k::len(era_names)]) <= eras.get(name, set()), (name, eras)


_FOOTER_WORDS = ["changelog", "total links", "trackerhub", "update notes", "file hosting", "editor comments"]


@given(
    st.sampled_from(_FOOTER_WORDS),
    st.sampled_from(["leaked via the ", "beat idea for ", "from the ", "posted in "]),
    st.sampled_from([" drop", " notes", " thread"]),
)
def test_a_footer_keyword_mid_line_is_prose_not_a_footer(keyword, lead, tail):
    from leaksheet.parser import _is_tracker_footer

    assert not _is_tracker_footer([_Cell(text=f"{lead}{keyword}{tail}")])
    assert _is_tracker_footer([_Cell(text=f"\U0001F517 {keyword}")])


# invisible and typographic characters ----------------------------------------------

_INVISIBLE = ["​", "‌", "‎", "‏", "⁠", "﻿"]
_WORD = st.text(alphabet=st.characters(whitelist_categories=("Lu", "Ll")), min_size=1, max_size=8)


def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from _strings(k)
            yield from _strings(v)
    elif isinstance(obj, list | tuple):
        for v in obj:
            yield from _strings(v)


@given(
    st.lists(
        st.tuples(_WORD, st.lists(st.sampled_from(_INVISIBLE), min_size=1, max_size=3), st.booleans()),
        min_size=1, max_size=4,
    )
)
def test_invisible_characters_never_survive_in_wire_strings(rows):
    # The name cell holds only invisible characters on some rows: that row still counts.
    body = []
    for n, (word, invisible, name_only_invisible) in enumerate(rows):
        marks = "".join(invisible)
        name = marks if name_only_invisible else f"{marks}Moon {word}{marks}"
        body.append(f"<tr><td>Glass Era</td><td>{name}</td><td>note {n}{marks}</td><td>3:14</td>"
                    f"<td></td><td></td><td></td><td></td></tr>")
    table = ("<table><tr><td>Era</td><td>Name</td><td>Notes</td><td>Length</td><td>Leak Date</td>"
             "<td>Available</td><td>Quality</td><td>Link(s)</td></tr>"
             "<tr><td>2 Full</td><td>Glass Era</td><td></td><td></td><td></td><td></td><td></td><td></td></tr>"
             + "".join(body) + "</table>")
    from leaksheet.parser import parse_sheet

    artist = parse_sheet(table, "Synth Artist")
    for text in _strings(artist.dict()):
        assert not any(ch in text for ch in _INVISIBLE), repr(text)
    # Every row carries notes, so every row is kept, including the invisible-named ones.
    assert sum(len(song.versions) for era in artist.eras for song in era.songs) == len(rows)


_TYPO_PAIRS = [("'", "’"), ("'", "‘"), ('"', "“"), ('"', "”"), ("-", "–"), ("-", "—")]


@given(_WORD, st.sampled_from(_TYPO_PAIRS), st.booleans())
def test_typographic_variants_share_a_song_key(word, pair, sandwiched):
    from leaksheet.parser import _song_match_key

    ascii_mark, typo = pair
    plain = f"{word}{ascii_mark}{word}" if sandwiched else f"{word}{ascii_mark}"
    fancy = plain.replace(ascii_mark, typo)
    assert _song_match_key(fancy) == _song_match_key(plain)
    assert _song_match_key(_song_match_key(fancy)) == _song_match_key(fancy)


@given(st.sampled_from(["⭐", "💎", "✨", "🏆", "🏅", "🥇", "🥈", "🥉"]), _WORD)
def test_an_emoji_badge_prefix_is_dropped_and_read_as_the_badge(emoji, word):
    from leaksheet.models import extract_badge

    badge, rest = extract_badge(f"{emoji} {word}")
    assert badge is not None
    assert rest == word


# stats vocabulary -------------------------------------------------------------------

_STATUS_LABELS = [("Lost", "Losts"), ("Leak", "Leaks"), ("Snippet", "Snippets"), ("Partial", "Partials"),
                  ("Track", "Tracks"), ("Song", "Songs")]
_RELEASE_LABELS = [("Album", "Albums"), ("Single", "Singles"), ("Remix", "Remixes"), ("Loosie", "Loosies"),
                   ("Intro", "Intros"), ("Interlude", "Interludes"), ("Outro", "Outros"), ("Skit", "Skits"),
                   ("Demo", "Demos"), ("Throwaway", "Throwaways"), ("Session", "Sessions"),
                   ("Original", "Originals"), ("Instrumental", "Instrumentals"), ("Acapella", "Acapellas"),
                   ("Feature", "Features"), ("Music Video", "Music Videos")]
_COUNT = st.integers(0, 999)
_SPACE = st.sampled_from([" ", "  ", "\t"])


@given(_COUNT, _SPACE, st.sampled_from(_STATUS_LABELS), st.booleans())
def test_singular_and_plural_status_labels_classify_alike(n, sep, labels, plural):
    from leaksheet.parser import era_stats_match

    label = labels[1] if plural else labels[0]
    assert era_stats_match(f"{n}{sep}{label}")


@given(_COUNT, _SPACE, st.sampled_from(_RELEASE_LABELS), st.booleans())
def test_singular_and_plural_release_labels_classify_alike(n, sep, labels, plural):
    from leaksheet.parser import _DISCOGRAPHY_STATS_PATTERN, era_stats_match

    label = labels[1] if plural else labels[0]
    assert _DISCOGRAPHY_STATS_PATTERN.search(f"{n}{sep}{label}")
    # Release counts need two pairs; the second pair is fixed so only the label varies.
    assert era_stats_match(f"{n}{sep}{label}{sep}7 Loosies")


@given(_COUNT)
def test_a_total_links_count_is_never_an_era_stat(n):
    from leaksheet.parser import era_stats_match

    assert not era_stats_match(f"{n} Total Links")


# row accounting --------------------------------------------------------------------

_BODY_TEMPLATES = {
    "era": _stats_header("Glass Era"),
    "song": _song("Glass Era", "Sunrise"),
    "other_song": _song("Glass Era", "Low Tide"),
    "footer": _tr("3 Total Links", "", "", "", "", "", "", ""),
    "blank": _tr("", "", "", "", "", "", "", ""),
}


@given(st.lists(st.sampled_from(sorted(_BODY_TEMPLATES)), max_size=20))
def test_row_accounting_counts_every_body_row_including_duplicates(kinds):
    body = [_BODY_TEMPLATES[k] for k in kinds]
    table = "<table>" + _tr(*_HEADER) + "".join(body) + "</table>"
    m = parse_sheet(table, "Synth Artist").parse_metadata
    assert m.total_rows == len(kinds)
    # other_rows is clamped at zero, so the sum check alone would hide an over-count.
    assert m.song_rows + m.skipped_rows + m.footer_rows <= m.total_rows, m
    assert m.song_rows + m.skipped_rows + m.footer_rows + m.other_rows == m.total_rows, m


@given(st.lists(st.sampled_from(["Zeta", "Crew Ident", "Mood Board", "Vibe", "Hue Code", "Orbit Tag"]),
                min_size=1, max_size=3, unique=True))
def test_a_non_alias_header_column_is_reported_as_dropped(labels):
    extra_head = "".join(f"<td>{label}</td>" for label in labels)
    extra_cells = "<td>value</td>" * len(labels)
    table = (
        "<table><tr>" + "".join(f"<td>{c}</td>" for c in _HEADER) + extra_head + "</tr>"
        + "<tr><td>2 Full</td><td>Glass Era</td><td></td><td></td><td></td><td></td><td></td><td></td>"
        + extra_cells + "</tr>"
        + "<tr><td>Glass Era</td><td>Sunrise</td><td></td><td>3:14</td><td></td><td></td><td></td><td></td>"
        + extra_cells + "</tr></table>"
    )
    dropped = parse_sheet(table, "Synth Artist").parse_metadata.dropped_columns
    assert set(labels) <= set(dropped), dropped


@given(st.integers(1, 12), st.sampled_from(["3:14", "2:50"]))
def test_identical_misc_rows_each_become_an_entry_with_a_distinct_position(count, length):
    from leaksheet.parser import parse_misc_tab

    row = _tr("Glass Era", "Beat 1", "", length, "", "", "", "")
    table = "<table>" + _tr(*_HEADER) + _tr("Stems", "Glass Era", "", "", "", "", "", "") + row * count + "</table>"
    entries = parse_misc_tab(table, "misc", ["Glass Era"])
    assert len(entries) == count
    assert sorted(e.row_index for e in entries) == list(range(count))


@given(st.sampled_from(["Yes", "No", "yes", "NO", "", "Maybe"]))
def test_a_streaming_column_value_reaches_the_version(value):
    row = _tr("Glass Era", "Sunrise", "", "3:14", "", "Full", "", "", value)
    table = ("<table>" + _tr(*_HEADER, "Streaming") + _tr("2 Full", "Glass Era", "", "", "", "", "", "", "")
             + row + "</table>")
    artist = parse_sheet(table, "Synth Artist")
    assert "Streaming" not in artist.parse_metadata.dropped_columns
    flags = [v.streaming for era in artist.eras for song in era.songs for v in song.versions]
    assert flags == [{"yes": True, "no": False}.get(value.strip().lower())]


@st.composite
def _interleaved_tags(draw):
    """Eras "Moon Tape [V1]", "Moon Tape [V2]"... then song rows whose Era cell repeats a tag."""
    tags = draw(st.lists(st.sampled_from(["[V1]", "[V2]", "[V3]"]), min_size=2, max_size=3, unique=True))
    labels = [f"Moon Tape {tag}" for tag in tags]
    rows = [_stats_header(label) for label in labels]
    expected = {}
    order = draw(st.lists(st.integers(0, len(labels) - 1), min_size=1, max_size=8))
    for i, k in enumerate(order):
        title = f"Glass Note {i}"
        rows.append(_song(labels[k], title))
        expected[title] = labels[k]
    return "<table>" + _tr(*_HEADER) + "".join(rows) + "</table>", expected


@given(_interleaved_tags())
def test_a_version_tagged_row_lands_in_the_era_carrying_its_tag(case):
    table, expected = case
    eras = {era.name: {song.base_name for song in era.songs} for era in parse_sheet(table, "Synth Artist").eras}
    for title, label in expected.items():
        assert title in eras.get(label, set()), (title, label, eras)
