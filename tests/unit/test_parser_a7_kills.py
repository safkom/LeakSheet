"""Exact-output tables for the A7 parser helpers, so a changed constant, slice or
comparison shows (mutation gate, docs/decisions.md::pyproject.toml::tool.mutmut). Invented data."""

from __future__ import annotations

import pytest

from leaksheet.models import SourceRef
from leaksheet.parser import (
    _add_stray_sources,
    _Cell,
    _is_contact_host,
    _link_key,
    _within_two_edits,
)

PID = "https://pixeldrain.com/api/file/"
HEX = "a" * 32

LINK_KEYS = [
    ("not a url", ("url", "", "", "not a url?")),
    ("https://mobile.twitter.com/a/status/1?s=2", ("url", "x.com", "", "x.com/a/status/1?")),
    ("https://twitter.com/a/status/1?s=2", ("url", "x.com", "", "x.com/a/status/1?")),
    ("https://www.X.com/a/status/1?s=2", ("url", "x.com", "", "x.com/a/status/1?")),
    ("https://Example.com/a/b/?q=1", ("url", "example.com", "", "example.com/a/b?q=1")),
    ("https://example.com/a/b/", ("url", "example.com", "", "example.com/a/b?")),
    ("https://i.imgur.gg/abcdefgh-x-y.mp3", ("play", "", "abcdefgh", "https://imgur.gg/api/file/abcdefgh")),
    ("https://i.imgur.gg/abcdefgh.x.mp3", ("play", "", "abcdefgh", "https://imgur.gg/api/file/abcdefgh")),
    ("https://i.imgur.gg/", ("url", "i.imgur.gg", "", "i.imgur.gg?")),
    # The pixeldrain branch keeps ids the stream resolver cuts or rejects.
    ("https://pixeldrain.com/u/a-b_c.d", ("play", "", "a-b_c.d", PID + "a-b_c.d")),
    ("https://pixeldrain.com/api/file/ab/x", ("play", "", "ab", PID + "ab")),
    ("https://pixeldrain.com/api/file", ("play", "", "", PID)),
    ("https://pixeldrain.com/api/other/ab", ("url", "pixeldrain.com", "", "pixeldrain.com/api/other/ab?")),
    ("https://pixeldrain.com/u", ("url", "pixeldrain.com", "", "pixeldrain.com/u?")),
    ("https://other.com/u/abcd1234", ("url", "other.com", "", "other.com/u/abcd1234?")),
    ("https://pillows.su/f/" + "A" * 32, ("f32", "", HEX, f"f32:{HEX}")),
    ("https://other.com/f/" + HEX + "zz", ("f32", "", HEX, f"f32:{HEX}")),
    ("https://other.com/f/" + "a" * 33, ("f32", "", HEX, f"f32:{HEX}")),
    ("https://other.com/f/" + "a" * 35, ("url", "other.com", "", "other.com/f/" + "a" * 35 + "?")),
    ("https://krakenfiles.com/view/abc123def/file.html",
     ("play", "", "abc123def", "https://krakenfiles.com/view/abc123def/file.html")),
    ("https://drive.google.com/uc?export=download&id=1AbCdEfGh",
     ("play", "", "1AbCdEfGh", "https://drive.google.com/uc?export=download&id=1AbCdEfGh")),
    ("https://youtu.be/abc", ("yt", "", "abc", "yt:abc")),
    ("https://youtu.be/", ("url", "youtu.be", "", "youtu.be?")),
    ("https://youtube.com/watch?v=vid123&t=1", ("yt", "", "vid123", "yt:vid123")),
    ("https://youtube.com/watch", ("url", "youtube.com", "", "youtube.com/watch?")),
    ("https://youtube.com/watch?x=1", ("url", "youtube.com", "", "youtube.com/watch?x=1")),
    ("https://youtube.com/watch/x?v=abc", ("yt", "", "abc", "yt:abc")),
    ("https://example.com/aX", ("url", "example.com", "", "example.com/aX?")),
    ("https://youtube.com/shorts/sid", ("yt", "", "sid", "yt:sid")),
    ("https://youtube.com/shorts", ("url", "youtube.com", "", "youtube.com/shorts?")),
    ("https://youtube.com/other/sid", ("url", "youtube.com", "", "youtube.com/other/sid?")),
    ("https://youtube.com/embed/eid", ("yt", "", "eid", "yt:eid")),
    ("https://youtube.com/channel/UCxyz", ("ytch", "", "UCxyz", "ytch:UCxyz")),
    ("https://youtube.com/channel", ("url", "youtube.com", "", "youtube.com/channel?")),
    ("https://other.com/channel/UC1", ("url", "other.com", "", "other.com/channel/UC1?")),
    ("https://other.com/watch?v=1", ("url", "other.com", "", "other.com/watch?v=1")),
    ("https://other.com/shorts/x", ("url", "other.com", "", "other.com/shorts/x?")),
    ("https://soundcloud.com/Artist/Track/", ("sc", "", "", "sc:/artist/track")),
    ("https://open.spotify.com/intl-de/track/abc?si=1", ("spotify", "track", "abc", "spotify:track/abc")),
    ("https://open.spotify.com/track", ("url", "open.spotify.com", "", "open.spotify.com/track?")),
]


@pytest.mark.parametrize("url,key", LINK_KEYS)
def test_link_key_is_exact(url, key):
    assert _link_key(url) == key


def test_link_key_of_a_gdrive_view_url_and_a_bare_froste_id_name_the_file():
    assert _link_key("https://drive.google.com/file/d/1AbCdEfGhIjK/view")[:3] == ("play", "", "1AbCdEfGhIjK")
    assert _link_key("https://music.froste.lol/song/" + HEX)[0] == "play"


@pytest.mark.parametrize("token,expected", [
    ("pillows.su", True), ("https://pillows.su", True), ("sub.pillows.su", True),
    ("https://discord.gg/abc", True), ("pillows.su/page", False), ("https://pillows.su/page", False),
    ("com", False), ("su", False), ("host.xyz", False), ("localhost", False),
])
def test_is_contact_host(token, expected):
    assert _is_contact_host(token) is expected


@pytest.mark.parametrize("a,b,expected", [
    ("abc", "abc", True), ("abc", "abd", True), ("abc", "xyc", True), ("abc", "xyz", False),
    ("abcd", "abd", True), ("abd", "abcd", True), ("abcd", "ad", True), ("abcd", "a", False),
    ("ab", "abcd", True), ("ab", "abcde", False), ("", "ab", True), ("ab", "", True), ("", "abc", False),
    ("abcdef", "abxdxf", True), ("abcdef", "axxdxf", False), ("abcdef", "bcdefg", True),
    ("abcdef", "abcxyz", False), ("kitten", "sitten", True), ("kitten", "sittin", True), ("kitten", "sittng", False),
    ("abc", "bcd", True), ("abc", "cde", False), ("abcde", "abXcdeY", True), ("abcde", "XabcdeY", True),
    ("abcde", "XabXcdeY", False), ("xyabc", "abd", False), ("xyabc", "abc", True),
])
def test_within_two_edits(a, b, expected):
    assert _within_two_edits(a, b) is expected
    assert _within_two_edits(b, a) is expected


X, Y = "https://proof.example/x", "https://proof.example/y"


def _stray(row, col_map=None, sources=None):
    sources = [] if sources is None else sources
    _add_stray_sources(row, col_map or {"name": 0}, sources)
    return sources


def test_stray_links_take_their_own_line_as_the_label():
    cell = _Cell("Shots\nProof pic  \nsecond view", links=[X, Y], link_lines=[1, 2])
    assert _stray([_Cell("Moon Tape"), cell]) == [SourceRef(label="Proof pic", url=X), SourceRef(label="second view", url=Y)]


def test_a_stray_link_without_a_line_has_no_label():
    cell = _Cell("Shots\nProof", links=[X, Y], link_lines=[0])
    assert _stray([_Cell(), cell]) == [SourceRef(label="Shots", url=X), SourceRef(url=Y)]


@pytest.mark.parametrize("lines", [[5], [2], [-1], []])
def test_a_stray_link_with_a_line_out_of_range_has_no_label(lines):
    assert _stray([_Cell(), _Cell("Shots\nProof", links=[X], link_lines=lines)]) == [SourceRef(url=X)]


def test_a_stray_label_is_its_line_not_a_word():
    cell = _Cell("Proof of leak\nmore", links=[X], link_lines=[0])
    assert _stray([_Cell(), cell])[0].label == "Proof of leak"


def test_stray_links_skip_claimed_columns_and_known_urls():
    row = [_Cell("n", links=[Y], link_lines=[0]), _Cell("a", links=[X], link_lines=[0]), _Cell("b", links=[X], link_lines=[0])]
    sources = _stray(row, {"name": 0}, [SourceRef(url=Y)])
    assert sources == [SourceRef(url=Y), SourceRef(label="a", url=X)]


def _join(*rows: str):
    from leaksheet.models import Era
    from leaksheet.parser import _add_version_to_era, _join_aliased_songs, _parse_song_row

    era, index = Era(name="E"), {}
    for text in rows:
        v = _parse_song_row([_Cell(text=text)], {"name": 0})
        assert v is not None
        _add_version_to_era(era, v, index)
    _join_aliased_songs(era)
    return [s for sec in era.sections for s in sec.songs]


def _names(songs):
    return [[v.name for v in s.versions] for s in songs]


def test_a_song_named_after_itself_is_not_joined_to_itself():
    assert _names(_join("Moon Tape (Glass House)\nGlass House")) == [["Moon Tape (Glass House)"]]


def test_a_descriptor_paren_that_is_also_the_siblings_alias_stays():
    assert len(_join("Glass House\nInstrumental", "Glass House (Instrumental)")) == 2
    assert len(_join("Glass House\nNova Remix", "Glass House (Nova Remix)")) == 2


def test_a_skipped_descriptor_row_does_not_stop_later_joins():
    songs = _join("Glass House [V2]\nMoon Tape", "Nova Remix", "Zed (Nova Remix)", "Moon Tape (Glass House) [V3]")
    assert sorted(len(s.versions) for s in songs) == [1, 1, 2]


def test_a_row_with_an_unrelated_head_does_not_stop_later_joins():
    songs = _join("Glass House [V2]\nMoon Tape", "Other Tape (Glass House)", "Moon Tape (Glass House) [V3]")
    assert sorted(len(s.versions) for s in songs) == [1, 2]


def test_a_prefixed_target_key_still_matches_its_bare_head():
    songs = _join("Nova Vale - Moon Tape\nGlass House", "Moon Tape (Glass House) [V3]")
    assert len(songs) == 1 and len(songs[0].versions) == 2


def test_two_independent_alias_joins_both_happen():
    songs = _join("Glass House [V2]\nMoon Tape", "Echo Room [V2]\nZed Tape", "Moon Tape (Glass House) [V3]", "Zed Tape (Echo Room) [V3]")
    assert sorted(len(s.versions) for s in songs) == [2, 2]


def test_two_different_heads_sharing_one_alias_name_a_descriptor():
    songs = _join("Glass House [V2]\nMoon Tape", "??? (Glass House)", "Moon Tape (Glass House)")
    assert len(songs) == 3


def test_a_join_keeps_the_head_name_and_records_the_alias_once():
    songs = _join("Glass House [V2]\nMoon Tape", "Moon Tape (Glass House)\nGlass House")
    joined = next(v for s in songs for v in s.versions if v.name == "Moon Tape")
    assert joined.alt_titles.count("Glass House") == 1
    songs = _join("Moon Tape [V1]\nGlass House", "(Glass House) [V2]")
    assert [v.alt_titles for v in songs[0].versions if v.name == "Glass House"] == [[]]


# ---- era structure through parse_sheet ----

from leaksheet.models import Era, Section, Song, SongVersion  # noqa: E402
from leaksheet.parser import (  # noqa: E402
    _consolidate_group_labels,
    _exact_name_key,
    _is_availability,
    _join_prefixed_songs,
    _reconcile_title_misreads,
    _song_title,
    extract_grid,
    parse_sheet,
)
from tests.parse.test_era_headings import HEADER, _row, _song  # noqa: E402

NAME_COL_2 = (
    "<table><tr><td>Era</td><td>Notes</td><td>Name</td><td>Track Length</td><td>Type</td>"
    "<td>Available Length</td><td>Quality</td><td>Links</td></tr>{}</table>"
)
NAME_COL_1 = "<table>" + HEADER + "{}</table>"
ERA_COL_1 = (
    "<table><tr><td>#</td><td>Era</td><td>Name</td><td>Notes</td><td>Track Length</td><td>Type</td>"
    "<td>Available Length</td><td>Quality</td></tr>{}</table>"
)


def _walk(template: str, *rows: str):
    artist = parse_sheet(template.format("".join(rows)), "SynthWave")
    return [e.name for e in artist.eras], [n.text for n in artist.notices], artist


def test_a_footer_word_in_the_name_column_is_a_banner_not_an_era_header():
    names, notices, _ = _walk(NAME_COL_2, _row("12 Full", "", "Changelog"), _row("1 Full", "", "Moon Tape"))
    assert (names, notices) == (["Moon Tape"], ["Changelog"])


def test_a_footer_word_beside_the_name_column_still_opens_the_era():
    names, notices, artist = _walk(NAME_COL_2, _row("12 Full", "Changelog", "Moon Tape"), _row("", "", "Low Orbit", "", "", "Full"))
    assert (names, notices) == (["Moon Tape"], [])
    assert artist.eras[0].stats is not None


def test_a_short_footer_banner_row_does_not_read_past_its_cells():
    names, notices, _ = _walk(NAME_COL_2, "<tr><td>Changelog</td><td>x</td></tr>", _row("1 Full", "", "Moon Tape"))
    assert (names, notices) == (["Moon Tape"], ["Changelog", "x"])
    names, notices, _ = _walk(NAME_COL_2, "<tr><td>Changelog</td></tr>", _row("1 Full", "", "Moon Tape"))
    assert (names, notices) == (["Moon Tape"], ["Changelog"])


def test_repeated_footer_banners_make_one_notice_whatever_the_case():
    _, notices, _ = _walk(NAME_COL_2, _row("", "", "Changelog"), _row("", "", "changelog"), _row("", "", "Changelog"),
                          _row("1 Full", "", "Moon Tape"))
    assert notices == ["Changelog"]


def test_a_footer_banner_notice_keeps_its_link_and_is_info():
    banner = '<tr><td>Changelog</td><td><a href="https://example.test/log">see what changed</a></td></tr>'
    _, _, artist = _walk(NAME_COL_2, banner, _row("1 Full", "", "Moon Tape"))
    assert [(n.text, n.link, n.kind) for n in artist.notices] == [
        ("Changelog", None, "info"), ("see what changed", "https://example.test/log", "info")]


NO_NAME_COL = "<table><tr><td>Era</td><td>Notes</td><td>Quality</td></tr>{}</table>"


def test_a_banner_without_a_name_column_reads_the_second_cell_as_the_name():
    era_row = "<tr><td>1 Full</td><td>Moon Tape</td></tr>"
    names, notices, _ = _walk(NO_NAME_COL, "<tr><td>12 Full</td><td>Changelog</td></tr>", era_row)
    assert (names, notices) == (["Moon Tape"], ["Changelog"])
    names, notices, _ = _walk(NO_NAME_COL, "<tr><td>Changelog</td><td>x</td></tr>", era_row)
    assert (names, notices) == (["Moon Tape"], ["Changelog", "x"])


def test_an_unnamed_era_header_takes_the_name_of_its_first_row_once():
    names, _, artist = _walk(NAME_COL_1, _row("2 Full", "(Working Title)"), _song("Neon Nights", "Glass City"),
                             _song("Moon Tape", "Low Orbit"))
    assert names == ["Neon Nights"]
    assert [len(s.versions) for sec in artist.eras[0].sections for s in sec.songs] == [1, 1]


def test_a_sub_heading_is_judged_by_the_era_column_wherever_it_is():
    def song(era, name):
        return _row("", era, name, "A demo.", "2:10", "Throwaway", "Full", "CD Quality")
    names, _, artist = _walk(
        ERA_COL_1,
        _row("2 Full", "", "Neon Nights", "(Jan 1, 2020) (Neon Nights begins)"), song("Neon Nights", "Glass City"),
        _row("", "", "Prism Sessions<br>(with Nova Vale)", "(Jan 1, 2021) (Prism begins)"), song("Neon Nights", "Static Dreams"),
        _row("1 Full", "", "Moon Tape", "(2022) (Moon Tape begins)"), song("Moon Tape", "Low Orbit"),
    )
    assert names == ["Neon Nights", "Moon Tape"]
    assert [s.name for s in artist.eras[0].sections] == ["", "Prism Sessions"]


def test_a_tab_that_is_not_songs_reports_its_rows_and_dropped_columns():
    html = ("<table><tr><td>Heads up</td></tr><tr><td>Available Length</td><td>Quality</td><td>Mystery Col</td></tr>"
            "<tr><td>Full</td><td>CDQ</td><td>x</td></tr><tr><td>Snippet</td><td>LQ</td><td>y</td></tr></table>")
    md = parse_sheet(html, "SynthWave").parse_metadata
    assert (md.total_rows, md.other_rows, md.dropped_columns) == (2, 2, ["Mystery Col"])


def test_a_freezebar_row_keeps_the_cells_a_merge_covers_in_the_row_after_the_header():
    from tests.unit.test_sheets_grid import _sheet, _texts

    rows = extract_grid(_sheet([["a", "b"], ["c", "d"], ["e", "f"]], cols=2, frozen=2, merges=[(0, 2, 0, 1)]))
    assert _texts(rows) == [["a", "b"], ["d"], ["", ""], ["e", "f"]]


def _sec(name, songs=0, notes=None):
    return Section(name=name, notes=notes, songs=[Song(base_name="s", versions=[SongVersion(name="s")])] * songs)


def test_a_label_with_notes_followed_by_another_label_stays_a_section():
    era = Era(name="E", sections=[_sec("Alpha Group", notes="(2020)"), _sec("Beta Group"), _sec("Demos", songs=1)])
    _consolidate_group_labels(era)
    assert [(s.name, s.group, s.notes) for s in era.sections] == [("Alpha Group", None, "(2020)"), ("Demos", "Beta Group", None)]


@pytest.mark.parametrize("name,key", [
    ("Moon,  Tape!\nsecond line", "moon tape"), ("ÉCHO  Room", "echo room"), ("A ’ B", "a b"), ("Glass (House) [V2]", "glass (house) [v2]"),
])
def test_exact_name_key(name, key):
    assert _exact_name_key(name) == key


@pytest.mark.parametrize("val,other,expected", [
    ("Full", False, True), ("Nova's own thing", False, False), ("Nova's own thing", True, True),
    ("https://x.example/full", True, False), ("HTTPS://x.example/full", True, True), ("(2020) full", True, False),
    ("a" * 60, True, True), ("a" * 61, True, False), ("full " + "a" * 55, False, True), ("full " + "a" * 56, False, False),
])
def test_is_availability(val, other, expected):
    assert _is_availability(val, other) is expected


def test_a_line_with_a_tag_and_more_text_stays_an_alias_and_an_empty_one_stays():
    assert _song_title("x", "Moon Tape", ["Glass House [V2]", ""]) == ("Moon Tape", None, ["Glass House [V2]", ""])


def test_reconcile_uses_the_eras_alt_names_and_ignores_a_symbol_only_name():
    def era(name, alt_names, alts):
        v = SongVersion(name="Moon Tape", alt_titles=alts)
        return Era(name=name, alt_names=alt_names, sections=[Section(songs=[Song(base_name="Moon Tape", song_key="moon tape", versions=[v])])])
    joined = era("E", ["Glass Hour, Neon City"], ["Glass Hour", "Neon City"])
    _reconcile_title_misreads([joined])
    assert joined.sections[0].songs[0].versions[0].alt_titles == ["Glass Hour, Neon City"]
    symbols = era("!!", [], ["!!", "??"])
    _reconcile_title_misreads([symbols])
    assert symbols.sections[0].songs[0].versions[0].alt_titles == ["!!", "??"]


def test_a_prefix_splits_at_its_first_separator_only():
    def song(key, producers):
        return Song(base_name=key, song_key=key, versions=[SongVersion(name=key, producers=producers)])
    twin, prefixed = song("moon - tape", "Nova"), song("nova - moon - tape", "Nova")
    era = Era(name="E", sections=[Section(songs=[twin, prefixed])])
    _join_prefixed_songs(era)
    assert [len(s.versions) for s in era.sections[0].songs] == [2]


def test_text_links_report_the_line_of_each_url_and_each_url_once():
    from leaksheet.parser import _text_links
    cell = _Cell("see this and that\nhttps://x.example/a https://x.example/a")
    assert _text_links(cell, []) == [("https://x.example/a", 1)]


def test_typed_urls_lose_trailing_punctuation_and_a_malformed_strict_id():
    from leaksheet.parser import _typed_url
    assert _typed_url("https://example.com/a),") == "https://example.com/a"
    assert _typed_url("https://pillows.su/f/abc") == ""


def test_kept_copy_ignores_short_and_oversized_ids():
    from leaksheet.parser import _is_kept_copy

    def key(uid, canon="other"):
        return ("play", "", uid, canon)
    assert not _is_kept_copy(key("abc", "x"), [key("abcdefgh12")])
    assert not _is_kept_copy(key("a" * 129, "x"), [key("a" * 129)[:3] + ("y",)])
    assert not _is_kept_copy(key("a" * 129, "x"), [key("a" * 200)])
    assert _is_kept_copy(key("a" * 128, "x"), [key("a" * 128)])
    assert not _is_kept_copy(("url", "h", "", "x"), [("url", "h", "", "y")])


def test_a_row_without_a_name_column_uses_the_second_cell_for_an_invisible_name():
    from leaksheet.parser import _parse_song_row
    row = [_Cell("x"), _Cell("\u200e"), _Cell("04:11")]
    version = _parse_song_row(row, {"track_length": 2})
    assert version is not None and version.name == "???"


def test_kept_copy_stops_fuzzy_matching_past_the_cell_budget_but_keeps_exact_and_prefix():
    from leaksheet import parser

    def key(uid):
        return ("play", "", uid, f"play:{uid}")
    held = parser._KeptKeys(key(f"{n:032x}") for n in range(parser._MAX_FUZZY_PER_CELL + 5))
    typo = f"{0:032x}"[:-1] + "z"
    for n in range(parser._MAX_FUZZY_PER_CELL):
        held.holds(key(f"q{n:031x}"))
    assert not held.holds(key(typo))  # a typo of the first held id, no budget left
    assert held.holds(key(f"{3:032x}"[:20]))  # a truncation still matches
    assert held.holds(key(f"{3:032x}"))  # so does the exact id
