"""Input-shape properties for parser bug classes: regex growth, credits, version tags, row order, headers, qualifiers.

Each property generalises one bug shape (hostile runs, wrapped or unclosed credit groups,
version-tag ranges, shuffled rows, header spellings, stacked qualifiers). Names are invented.
"""

from __future__ import annotations

import time

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from leaksheet import fetcher, models, parser
from leaksheet.config import COLUMN_ALIASES
from leaksheet.models import Era, SongVersion, extract_badge, extract_version_tag, parse_song_credits

# ---------------------------------------------------------------------------
# C4 regex growth: doubling a hostile run must cost about 2x, where a quadratic pattern costs 4x.
# Timing cases are parametrised, not @given: each call costs milliseconds.
# ---------------------------------------------------------------------------

FLOOR_S = 0.002  # below this timer noise dominates the ratio
SMALL, BIG = 8 * 1024, 16 * 1024
# Allowed slack over linear: a linear run grows by the size ratio, a quadratic one by its square.
SLACK = 1.5


def _repeat(unit: str, size: int) -> str:
    return (unit * (size // len(unit) + 1))[:size]


def _best_of(run, text: str, repeats: int = 3) -> float:
    best = float("inf")
    for _ in range(repeats):
        start = time.perf_counter()
        run(text)
        best = min(best, time.perf_counter() - start)
    return best


def _assert_linear(run, unit: str, small: int = SMALL, big: int = BIG) -> None:
    t_small = _best_of(run, _repeat(unit, small))
    t_big = _best_of(run, _repeat(unit, big))
    allowed = SLACK * big / small * t_small + FLOOR_S
    assert t_big <= allowed, f"{unit!r}: {t_small * 1e3:.1f} ms at {small}, {t_big * 1e3:.1f} ms at {big}"


_REGEX_TARGETS = {
    "stat_pair_digits": (lambda s: parser._STAT_PAIR_RE.findall(s), ["1", "1 ", "12 "]),
    "compound_quality": (lambda s: parser._COMPOUND_QUALITY_PATTERN.search(s), [" ", " -", "- "]),
    "artist_name_qualifiers": (lambda s: fetcher._infer_artist_name(s), [" ", " Tracker ", "a [", "( "]),
    "tab_name_qualifiers": (lambda s: fetcher._clean_tab_name(s), ["( ", "a / ", "("]),
    "tab_name_inner_spaces": (lambda s: fetcher._clean_tab_name("a" + s + "x"), [" "]),
    "artist_name_inner_spaces": (lambda s: fetcher._infer_artist_name("a" + s + "x"), [" "]),
    "sample_artist_tails": (lambda s: models._clean_sample_artist(s), [" and ", " and x ", " vs ", " feat. "]),
    "samples_leadin": (lambda s: models.extract_samples(s), ["Samples a's 'x ", 'Samples "a" by b, ']),
    "credit_group_inline": (lambda s: parse_song_credits("Moon Tape " + s), ["( ", "(prod. A ", "[prod. A ("]),
    "credit_group_unclosed_lines": (lambda s: parse_song_credits("Moon Tape\n" + s), ["(, \n", "(, "]),
}


@pytest.mark.parametrize(
    ("target", "unit"),
    [pytest.param(name, unit, id=f"{name}-{unit!r}") for name, (_, units) in _REGEX_TARGETS.items() for unit in units],
)
def test_hostile_runs_grow_linearly(target, unit):
    run, _ = _REGEX_TARGETS[target]
    _assert_linear(run, unit)


@pytest.mark.xfail(strict=True, reason="_joined_credit compares every value with every other: quadratic in producer lines")
@pytest.mark.parametrize("unit", ["(prod. Ana Vex\n", "(prod. Ana Vex, \n"])
def test_many_unclosed_credit_lines_grow_linearly(unit):
    _assert_linear(lambda s: parse_song_credits("Moon Tape\n" + s), unit, small=8 * 1024, big=32 * 1024)


# ---------------------------------------------------------------------------
# C5 credits: one credit parses to the same names in every bracket and line form.
# ---------------------------------------------------------------------------

_SONG_TITLES = ["Moon Tape", "Glass Era", "Night Dust", "Ana Song 2"]
_CREDIT_NAMES = ["Ana Vex", "Bo Lin", "Cy Mora", "Dee Null", "Ezra Quill"]
# keyword and the SongCredits field it fills
_CREDIT_KEYWORDS = [
    ("prod. ", "producers"),
    ("produced by ", "producers"),
    ("add. prod. ", "producers"),
    ("co-prod. ", "producers"),
    ("feat. ", "featuring"),
    ("ft. ", "featuring"),
    ("eng. ", "engineer"),
    ("dir. ", "director"),
]


def _credit_forms(title: str, keyword: str, names: list[str]) -> list[str]:
    body = ", ".join(names)
    forms = [
        f"{title} ({keyword}{body})",
        f"{title} [{keyword}{body}]",
        f"{title} ({keyword}{body}",  # unclosed at end of text
        f"{title} [{keyword}{body}",
        f"{title}\n({keyword}{body})",  # group on its own line
        f"{title}\n({keyword}{body}",
    ]
    if keyword.endswith(". ") and not keyword.startswith("dir"):  # "dir." glued to a name: see the xfail below
        forms.append(f"{title} ({keyword.rstrip()}{body})")  # glued "feat.Ana Vex"
    if len(names) > 1:
        forms.append(f"{title} ({keyword}{names[0]},\n{', '.join(names[1:])})")  # wraps after a comma
    return forms


@given(
    st.sampled_from(_SONG_TITLES),
    st.sampled_from(_CREDIT_KEYWORDS),
    st.lists(st.sampled_from(_CREDIT_NAMES), min_size=1, max_size=3, unique=True),
)
def test_credit_forms_parse_to_the_same_names(title, keyword, names):
    text, field = keyword
    reference = parse_song_credits(f"{title} ({text}{', '.join(names)})")
    assert getattr(reference, field) == ", ".join(names)
    for form in _credit_forms(title, text, names):
        parsed = parse_song_credits(form)
        assert parsed == reference, form
        assert parsed.title == title, form


@pytest.mark.xfail(strict=True, reason="'dir.' opens a credit only with a following space, so a wrap or glue after its dot is lost")
@given(
    st.sampled_from(_SONG_TITLES),
    st.sampled_from(_CREDIT_KEYWORDS),
    st.lists(st.sampled_from(_CREDIT_NAMES), min_size=1, max_size=3, unique=True),
    st.booleans(),
)
@example("Moon Tape", ("dir. ", "director"), ["Ana Vex"], True)
@example("Moon Tape", ("dir. ", "director"), ["Ana Vex"], False)
def test_keyword_wrapped_or_glued_after_its_dot_still_credits(title, keyword, names, wrapped):
    text, field = keyword
    joint = "\n" if wrapped else ""
    parsed = parse_song_credits(f"{title} ({text.rstrip()}{joint}{', '.join(names)})")
    assert getattr(parsed, field) == ", ".join(names)


# ---------------------------------------------------------------------------
# C6 version tags: ranges and tag lists read in full, and ordering follows the number.
# ---------------------------------------------------------------------------

_BASE = st.text("abcdefghijklmnop", min_size=1, max_size=8)
_TAG_N = st.integers(0, 99)
_RANGE_TAG = st.one_of(
    st.tuples(_TAG_N, _TAG_N).map(lambda t: f"V{t[0]}-V{t[1]}"),
    st.tuples(_TAG_N, _TAG_N).map(lambda t: f"V{t[0]}-V??"),
    _TAG_N.map(lambda n: f"V{n}-??"),
    _TAG_N.map(lambda n: f"V{n}??"),
)
_SINGLE_TAG = st.one_of(_TAG_N.map(lambda n: f"V{n}"), st.sampled_from(["Alt.", "MASTER", "Demo 3", "Live", "Final Mix 2"]), _RANGE_TAG)


@given(_BASE, _BASE, _SINGLE_TAG, _SINGLE_TAG)
@example("Moon", "Tape", "V2-V??", "Alt.")
def test_every_bracketed_version_tag_is_read_in_sheet_order(left, right, first, second):
    tags = f"{first}, {second}"
    assert extract_version_tag(f"{left} [{first}] [{second}]") == (tags, left)
    assert extract_version_tag(f"{left} [{first}][{second}] {right}") == (tags, f"{left} {right}")


@given(_TAG_N, _TAG_N, st.sampled_from(["V{a}-V??", "V{a}-??", "V{a}-V{b}"]))
def test_version_range_sorts_by_its_first_number(a, b, form):
    tag = form.format(a=a, b=b)
    assert models.version_sort_key(tag, 0)[:2] == (models.version_sort_key(f"V{a}", 0)[0], a)
    if a < b:
        assert models.version_sort_key(tag, 0) < models.version_sort_key(f"V{b}", 0)


# ---------------------------------------------------------------------------
# C7 identity and badges: the grouping and every song's badge ignore row order.
# ---------------------------------------------------------------------------

_IDENTITY_ROWS = [
    "Moon Tape", "moon tape", "MOON TAPE", "Moon Tape [V2]", "⭐ Moon Tape", "🗑️ Moon Tape", "🔥 Moon Tape", "🥈 Moon Tape [V3]",
    "Glass Era", "🎵 Glass Era", "???", "Ana Vex - ???", "[Unknown]", "⁉️", "⁉", "💿", "💿 Glass Era",
]


def _grouping(names: list[str], order: list[int]) -> frozenset:
    era, index = Era(name="E"), {}
    for i in order:
        badge, clean = extract_badge(names[i])
        parser._add_version_to_era(era, SongVersion(name=clean, badge=badge, notes=str(i)), index)
    songs = [song for section in era.sections for song in section.songs]
    return frozenset((frozenset(v.notes for v in song.versions), song.badge) for song in songs)


@given(
    st.lists(st.sampled_from(_IDENTITY_ROWS), min_size=2, max_size=8).flatmap(
        lambda names: st.permutations(range(len(names))).map(lambda order: (names, order))
    )
)
@example((["⭐ Moon Tape", "🗑️ Moon Tape"], [1, 0]))
@example((["🗑️ Moon Tape", "Moon Tape", "⭐ Moon Tape"], [2, 1, 0]))
def test_grouping_and_badges_ignore_row_order(case):
    names, order = case
    assert _grouping(names, order) == _grouping(names, list(range(len(names))))


# ---------------------------------------------------------------------------
# C9 column aliases: every alias reads under case, padding and colon variation.
# ---------------------------------------------------------------------------

# Spellings the header-alias fixes added, with the field each one must map to.
_FIX_SPELLINGS = {
    "Availablitity": "available_length",
    "Available Lenght": "available_length",
    "Available Type": "available_length",
    '"Avaliability!"': "available_length",
    "Track Lenght": "track_length",
    "Song Length": "track_length",
    "Release / Leak Date": "leak_date",
    "Release/Leak Date": "leak_date",
    "Recorded Date": "date_of_recording",
    "Download Link": "links",
    "Download Links": "links",
    "Original YouTube/SoundCloud Link": "links",
    "Notes and Information": "notes",
    "Description / Notes": "notes",
    "Дата cлива": "leak_date",
}
# Keys holding "(" are left out: header matching cuts at the first parenthesis (see the xfail below).
_SPELLINGS = {
    **{key: field for key, field in COLUMN_ALIASES.items() if "(" not in key},
    **_FIX_SPELLINGS,
}
# Parenthesised aliases whose cut-down form does not reach the same field: these can never match.
_DEAD_PAREN_ALIASES = [
    key for key in COLUMN_ALIASES
    if "(" in key and COLUMN_ALIASES.get(key.split("(")[0].strip()) != COLUMN_ALIASES[key]
]
_CASES = [str.lower, str.upper, str.title, lambda s: s]
_PADS = ["", " ", "  "]
_COLONS = ["", ":", " :"]


@given(
    st.sampled_from(sorted(_SPELLINGS)),
    st.sampled_from(_CASES),
    st.sampled_from(_PADS),
    st.sampled_from(_COLONS),
)
def test_alias_maps_under_case_padding_and_colon(spelling, case, pad, colon):
    header = f"{pad}{case(spelling)}{colon}{pad}"
    assert parser._header_cell_column(header) == _SPELLINGS[spelling], header


@given(
    st.sampled_from(sorted(_FIX_SPELLINGS)),
    st.sampled_from(_CASES),
    st.sampled_from(_PADS),
    st.sampled_from(_COLONS),
)
def test_fix_spellings_map_under_case_padding_and_colon(spelling, case, pad, colon):
    header = f"{pad}{case(spelling)}{colon}{pad}"
    assert parser._header_cell_column(header) == _FIX_SPELLINGS[spelling], header


@given(st.lists(st.sampled_from(sorted(_FIX_SPELLINGS)), min_size=1, max_size=6, unique=True))
def test_an_aliased_header_is_never_reported_dropped(spellings):
    row = [parser._Cell(text) for text in spellings]
    col_map = parser.detect_columns(row)
    unknown, _duplicate = parser.detect_dropped_columns(row, col_map)
    for cell in row:
        assert parser._header_label(cell) not in unknown, cell.text


@pytest.mark.xfail(strict=True, reason="header lookup cuts at '(' before the alias map, so 'OG Link(s)' is dropped")
@pytest.mark.parametrize("alias", _DEAD_PAREN_ALIASES)
def test_parenthesised_alias_is_reachable(alias):
    assert parser._header_cell_column(alias) == COLUMN_ALIASES[alias]


# ---------------------------------------------------------------------------
# C20 artist names: stripping is idempotent, a non-blank title never yields a blank name.
# ---------------------------------------------------------------------------

_NAME_PIECES = ["Ana Vex", "Bo", " ", "Cy-Mora", "New ", "Updated ", "Official ", "Tracker", "[", "]", "(", ")", "2.0", "&amp;"]
_QUALIFIERS = [" Tracker", " Tracker [Official]", " Tracker PUBLIC", " Tracker v3", " (reup 12.29.25)", " [Official]", " - Google Drive"]
_SUFFIX_STACK = st.lists(st.sampled_from(fetcher.TITLE_SUFFIXES), min_size=0, max_size=2)


@given(st.lists(st.sampled_from(_NAME_PIECES), min_size=1, max_size=6).map("".join).filter(lambda s: s.strip()))
def test_artist_name_is_never_blank(title):
    assert fetcher._infer_artist_name(title).strip()


@given(st.sampled_from(["Ana Vex", "Bo Lin", "Cy Mora"]), st.sampled_from(_QUALIFIERS))
def test_trailing_qualifier_is_not_part_of_the_artist_name(name, qualifier):
    assert fetcher._infer_artist_name(f"{name}{qualifier}") == name


@given(st.sampled_from(["Ana Vex", "Bo Lin", "Cy Mora"]), st.sampled_from(_QUALIFIERS))
def test_artist_name_keeps_a_new_word_that_starts_the_name(name, qualifier):
    assert fetcher._infer_artist_name(f"New {name}{qualifier}") == f"New {name}"


@pytest.mark.xfail(strict=True, reason="a trailing '(WIP)' hides 'Tracker [Official]' from the qualifier step")
@given(st.sampled_from(["Ana Vex", "Bo Lin", "Cy Mora"]), st.sampled_from(_QUALIFIERS), st.sampled_from(["", " (WIP)"]))
@example("Ana Vex", " Tracker [Official]", " (WIP)")
def test_stacked_artist_qualifiers_are_all_stripped(name, qualifier, extra):
    assert fetcher._infer_artist_name(f"{name}{qualifier}{extra}") == name


@given(st.sampled_from(["Ana Vex", "Bo Lin"]), st.sampled_from(fetcher.TITLE_SUFFIXES))
def test_title_suffix_stripping_is_idempotent_for_one_suffix(name, suffix):
    once = fetcher._strip_title_suffixes(name + suffix)
    assert fetcher._strip_title_suffixes(once) == once


@pytest.mark.xfail(strict=True, reason="_strip_title_suffixes makes one pass: 'X Tracker [Currently in Use] - Google Drive' keeps 'Tracker [...]'")
@given(st.sampled_from(["Ana Vex", "Bo Lin"]), _SUFFIX_STACK)
@example("Ana Vex", [" Tracker [Currently in Use]", " - Google Drive"])
def test_stacked_title_suffixes_are_idempotent(name, suffixes):
    title = name + "".join(suffixes)
    once = fetcher._strip_title_suffixes(title)
    assert fetcher._strip_title_suffixes(once) == once


@given(st.sampled_from(["Moon Tape", "Glass Era"]), st.sampled_from(["(WIP)", "[Old]", "(v2)", "(reup)"]))
def test_tab_qualifier_stripping_is_idempotent(name, qualifier):
    once = fetcher._clean_tab_name(f"{name} {qualifier}")
    assert fetcher._clean_tab_name(once) == once


@pytest.mark.xfail(strict=True, reason="_clean_tab_name strips one trailing qualifier per call: 'Moon (WIP) (v2)' keeps '(wip)'")
@given(st.sampled_from(["Moon Tape", "Glass Era"]), st.sampled_from(["(WIP)", "[Old]", "(v2)"]), st.sampled_from(["(reup)", "[Dup]"]))
def test_stacked_tab_qualifiers_are_all_stripped(name, first, second):
    assert fetcher._clean_tab_name(f"{name} {first} {second}") == name.lower()
