"""Header spellings the corpus uses: each maps to its field or is deliberately ignored."""
import pytest

from leaksheet.parser import (
    _MISC_COLUMN_ALIASES,
    _header_cell_column,
    _misc_header_key,
    parse_misc_tab,
    parse_sheet,
)

MAIN = [
    ("Available Type", "available_length"),
    ("Available Lenght", "available_length"),
    ("Availablitity", "available_length"),
    ("Availability", "available_length"),
    ("Availablity", "available_length"),
    ("Track Lenght", "track_length"),
    ("Song Length", "track_length"),
    ("Release / Leak Date", "leak_date"),
    ("Release/Leak Date", "leak_date"),
    ("Surface Date", "leak_date"),
    ("Download Link", "links"),
    ("Download Links", "links"),
    ("Recorded Date:", "date_of_recording"),
]

MISC = [
    ("Main Links", "links"),
    ("Main Link", "links"),
    ("Streaming Links", "links"),
    ("Streaming Link", "links"),
    ("Download Links", "links"),
    ("Download Link", "links"),
    ("Alternate Links", "alt_links"),
    ("Alternate Link", "alt_links"),
    ("Alt. Link", "alt_links"),
    ("Mirror Link", "alt_links"),
    ("Availability", "available"),
    ("Availablity", "available"),
    ("Availablitity", "available"),
    ("Available?", "available"),
    ("Available Type", "available"),
    ("Released / Unreleased", "available"),
    ("Surface Date", "date"),
    ("Surfaced Date", "date"),
    ("Release / Leak Date", "date"),
    ("Streaming?", "streaming"),
    ("On Streaming?", "streaming"),
    ("Lenght", "length"),
    ("Track Lenght", "length"),
]

# Recurring headers with no wire field (or an art/credit tab's own column): unmapped on purpose.
IGNORED = [
    "Image", "Use", "Art Type", "Project Type", "Designer", "Tracklist", "BPM", "Key", "Origin",
    "Creator", "Made By", "Price", "Cover", "File Type", "Platform", "Director", "Interviewer",
    "Editor", "Proof", "Validity", "Format", "Rating", "Target", "Curator", "Sample", "Spotify",
]


@pytest.mark.parametrize(("header", "field"), MAIN)
def test_main_header_maps(header, field):
    assert _header_cell_column(header) == field


@pytest.mark.parametrize(("header", "field"), MISC)
def test_misc_header_maps(header, field):
    assert _MISC_COLUMN_ALIASES.get(_misc_header_key(header)) == field


@pytest.mark.parametrize("header", IGNORED)
def test_ignored_header_stays_unmapped(header):
    assert _header_cell_column(header) is None
    assert _MISC_COLUMN_ALIASES.get(_misc_header_key(header)) is None


def _table(rows: list[list[str]]) -> str:
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table>{body}</table>"


def test_main_tab_available_type_fills_availability():
    html = _table([["Era", "Name", "Available Type"], ["Moon Tape", "Nova Song", "Snippet"]])
    v = parse_sheet(html, "Test").eras[0].songs[0].versions[0]
    assert v.available_length == "Snippet"


def test_content_tab_link_headers_fill_links():
    a = lambda u: f"<a href='{u}'>x</a>"  # noqa: E731
    rows = [["Era", "Name", "Main Links", "Alternate Links", "Availability", "Surface Date"],
            ["Moon Tape", "Nova Stem", a("https://pillows.su/f/aaa"), a("https://pillows.su/f/bbb"), "Full", "Jan 5, 2020"]]
    (e,) = parse_misc_tab(_table(rows), "stems", ["Moon Tape"])
    assert e.links == ["https://pillows.su/f/aaa", "https://pillows.su/f/bbb"]
    assert (e.available, e.date) == ("Full", "Jan 5, 2020")


def test_era_banner_availability_blurb_is_not_an_entry():
    blurb = "(August 5, 2014) " + "The era began with a long run of sessions. " * 3
    rows = [["Era", "Name", "Availability"],
            ["", "Moon Tape", blurb],
            ["Moon Tape", "Nova Stem", "Full"]]
    entries = parse_misc_tab(_table(rows), "stems", ["Moon Tape"])
    assert [(e.name, e.available) for e in entries] == [("Nova Stem", "Full")]


def test_second_link_column_is_alt_links():
    a = lambda u: f"<a href='{u}'>x</a>"  # noqa: E731
    rows = [["Era", "Name", "Main Links", "Download Links"],
            ["Moon Tape", "Nova Stem", a("https://pillows.su/f/aaa"), a("https://pillows.su/f/bbb")]]
    (e,) = parse_misc_tab(_table(rows), "stems", ["Moon Tape"])
    assert e.links == ["https://pillows.su/f/aaa", "https://pillows.su/f/bbb"]


BLURB = "(August 5, 2014) " + "The era began with a long run of sessions. " * 3


def test_banner_with_date_keeps_blurb_out_of_available():
    rows = [["Era", "Name", "Availability", "Date"],
            ["", "Moon Tape", BLURB, "2014"],
            ["Moon Tape", "Nova Stem", "Full", "2015"]]
    entries = parse_misc_tab(_table(rows), "stems", ["Moon Tape"])
    banner = next((e for e in entries if e.name == "Moon Tape"), None)
    assert banner is None or banner.available is None


@pytest.mark.parametrize("val", [
    "Full", "Snippet", "OG File", "Partial", "(Partial)", "(Snippet)", "(Full)", "Unavailable", "Confirmed",
    "Rumored", "N/A", "Released", "Self-Bounce", "Full (Leaked)", "Unreleased (Leaked)",
])
def test_availability_vocabulary_survives(val):
    rows = [["Era", "Name", "Availability"], ["Moon Tape", "Nova Stem", val]]
    (e,) = parse_misc_tab(_table(rows), "stems", ["Moon Tape"])
    assert e.available == val


def test_short_banner_without_other_data_is_not_an_entry():
    rows = [["Era", "Name", "Availability"],
            ["", "Moon Tape", "Early sessions 2013-2014"],
            ["Moon Tape", "Nova Stem", "Full"]]
    assert [e.name for e in parse_misc_tab(_table(rows), "stems", ["Moon Tape"])] == ["Nova Stem"]


@pytest.mark.parametrize("headers", [
    ["Main Links", "Download Links", "Alt Links"],
    ["Main Links", "Alternate Links", "Mirror Link"],
    ["Links", "Sources", "Streaming Links"],
])
def test_every_link_column_is_read(headers):
    a = lambda u: f"<a href='{u}'>x</a>"  # noqa: E731
    urls = [f"https://pillows.su/f/{c}" for c in "abc"]
    rows = [["Era", "Name", *headers], ["Moon Tape", "Nova Stem", *map(a, urls)]]
    (e,) = parse_misc_tab(_table(rows), "stems", ["Moon Tape"])
    assert e.links == urls
