"""Heading rows a parse must not drop or leave unnamed.

Sub-era headings pair a two-line label ('<Sub-era> Sessions' over the section)
with the sub-era's '(date) (event)' range; some era headers carry their name
only as an image, so the era's own description or timeline has to name it.
"""
from __future__ import annotations

import pytest

from leaksheet.models import Era, TimelineEvent
from leaksheet.parser import _derived_era_name, parse_sheet

HEADER = (
    "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Track Length</td><td>Type</td>"
    "<td>Available Length</td><td>Quality</td><td>Links</td></tr>"
)


def _row(*cells: str) -> str:
    padded = list(cells) + [""] * (8 - len(cells))
    return "<tr>" + "".join(f"<td>{c}</td>" for c in padded) + "</tr>"


def _song(era: str, name: str) -> str:
    return _row(era, name, "A demo.", "2:10", "Throwaway", "Full", "CD Quality")


def _table(*rows: str) -> str:
    return "<table>" + HEADER + "".join(rows) + "</table>"


def _sections(era: Era) -> list[tuple[str | None, str, list[str]]]:
    return [(s.group, s.name, [song.base_name for song in s.songs]) for s in era.sections]


class TestSubEraHeadingRows:
    HTML = _table(
        _row(
            "2 Full<br>1 Snippet(s)", "Neon Nights",
            "(Jan 1, 2020) (Prism is released)<br>(Mar 1, 2021) (Neon Nights is released)",
            "", "Neon Nights is the second album.",
        ),
        _row("", "", "Prism Deluxe Sessions<br>THROWAWAYS",
             "(Jan 1, 2020) (Prism is released)<br>(Jun 1, 2020) (Prism Deluxe is released)"),
        _song("Neon Nights", "Glass City"),
        _row("", "", "UNAVAILABLE"),
        _song("Neon Nights", "Static Dreams"),
        _row("", "", "Neon Nights Sessions<br>THROWAWAYS",
             "(Jun 1, 2020) (Prism Deluxe is released)<br>(Mar 1, 2021) (Neon Nights is released)"),
        _song("Neon Nights", "Blank Tape"),
    )

    def test_heading_starts_a_group_and_a_section(self):
        artist = parse_sheet(self.HTML, "SynthWave")
        assert _sections(artist.eras[0]) == [
            ("Prism Deluxe Sessions", "THROWAWAYS", ["Glass City"]),
            ("Prism Deluxe Sessions", "UNAVAILABLE", ["Static Dreams"]),
            ("Neon Nights Sessions", "THROWAWAYS", ["Blank Tape"]),
        ]

    def test_heading_section_keeps_the_sub_era_range(self):
        artist = parse_sheet(self.HTML, "SynthWave")
        assert artist.eras[0].sections[0].notes == (
            "(Jan 1, 2020) (Prism is released)\n(Jun 1, 2020) (Prism Deluxe is released)"
        )

    def test_heading_rows_are_not_reported_unmatched(self):
        artist = parse_sheet(self.HTML, "SynthWave")
        assert artist.parse_metadata.unmatched_rows_total == 0

    def test_single_line_label_beside_a_range_is_not_a_heading(self):
        # Only the two-line form is seen in trackers; a one-line label would inherit
        # the group of an earlier two-line heading.
        html = _table(
            _row("1 Full", "Neon Nights", "(2020) (Neon Nights begins)"),
            _song("Neon Nights", "Glass City"),
            _row("", "", "Bonus Sessions", "(Jan 1, 2021) (Bonus Sessions begin)"),
            _song("Neon Nights", "Static Dreams"),
        )
        artist = parse_sheet(html, "SynthWave")
        assert [s.name for s in artist.eras[0].sections] == [""]
        assert artist.parse_metadata.unmatched_rows_total == 1

    def test_alias_line_is_not_a_section(self):
        html = _table(
            _row("1 Full", "Neon Nights", "(2020) (Neon Nights begins)"),
            _song("Neon Nights", "Glass City"),
            _row("", "", "Prism<br>(Glass Prism)", "(Jan 1, 2021) (Prism is released)"),
            _song("Neon Nights", "Static Dreams"),
        )
        artist = parse_sheet(html, "SynthWave")
        assert [s.name for s in artist.eras[0].sections] == [""]

    def test_tab_without_stats_headers_keeps_label_rows_out(self):
        # Without stats headers a label beside a range heads an ERA the rows name in their
        # Era column; as a section it would split the previous era instead.
        html = _table(
            _song("Neon Nights", "Glass City"),
            _row("", "", "Prism", "(Jan 1, 2020) (Neon Nights is released)<br>(Jun 1, 2021) (Prism is released)"),
            _song("Prism", "Static Dreams"),
            _song("Neon Nights", "Blank Tape"),
        )
        artist = parse_sheet(html, "SynthWave")
        assert {e.name: [s.name for s in e.sections] for e in artist.eras} == {
            "Neon Nights": [""], "Prism": [""],
        }

    def test_two_line_text_without_a_range_is_not_a_heading(self):
        html = _table(
            _row("1 Full", "Neon Nights", "(2020) (Neon Nights begins)"),
            _song("Neon Nights", "Glass City"),
            _row("", "", "Read the pinned rules<br>before you ask for links"),
            _song("Neon Nights", "Static Dreams"),
        )
        artist = parse_sheet(html, "SynthWave")
        assert [s.name for s in artist.eras[0].sections] == [""]
        assert artist.parse_metadata.unmatched_rows_total == 1


class TestImageOnlyEraNames:
    HTML = _table(
        _row("1 Full", '<img src="https://example.com/a.png">', "(1999) (SynthWave forms)",
             "", "Glass Garden is an unofficial bootleg mixtape of early demos."),
        _row('<img src="https://example.com/a.png">', "Glass City", "A demo.", "2:10", "Demo", "Full", "CD Quality"),
        _row("1 Full", '<img src="https://example.com/b.png">',
             "(April 2001) (Prism begins recording)<br>(May 2nd, 2002) (Prism Is Released)",
             "", "The band's debut, released through Example Records."),
        _row('<img src="https://example.com/b.png">', "Static Dreams", "A demo.", "2:10", "Demo", "Full", "CD Quality"),
        _row("1 Full", '<img src="https://example.com/c.png">', "(2004) (SynthWave tours Europe)",
             "", "This era is the band's darkest album."),
        _row('<img src="https://example.com/c.png">', "Blank Tape", "A demo.", "2:10", "Demo", "Full", "CD Quality"),
    )

    def test_names_come_from_description_then_timeline(self):
        artist = parse_sheet(self.HTML, "SynthWave")
        assert [e.name for e in artist.eras] == ["Glass Garden", "Prism", "Untitled Era 3"]

    def test_derived_name_never_takes_a_real_eras_name(self):
        # A scrapped era's range often ends with the next album's release.
        html = _table(
            _row("1 Full", '<img src="https://example.com/a.png">',
                 "(2019) (Prism is released)<br>(2021) (Neon Nights is released)"),
            _row('<img src="https://example.com/a.png">', "Glass City", "A demo.", "2:10", "Demo", "Full", "CD Quality"),
            _row("1 Full", "Neon Nights", "(2021) (Neon Nights is released)"),
            _song("Neon Nights", "Static Dreams"),
        )
        assert [e.name for e in parse_sheet(html, "SynthWave").eras] == ["Untitled Era 1", "Neon Nights"]

    def test_a_shared_derived_name_goes_to_the_later_era(self):
        html = _table(
            _row("1 Full", '<img src="https://example.com/a.png">',
                 "(2019) (Prism is released)<br>(2021) (Neon Nights is released)"),
            _row('<img src="https://example.com/a.png">', "Glass City", "A demo.", "2:10", "Demo", "Full", "CD Quality"),
            _row("1 Full", '<img src="https://example.com/b.png">',
                 "(2020) (Neon Nights begins recording)<br>(2021) (Neon Nights is released)"),
            _row('<img src="https://example.com/b.png">', "Static Dreams", "A demo.", "2:10", "Demo", "Full", "CD Quality"),
        )
        assert [e.name for e in parse_sheet(html, "SynthWave").eras] == ["Untitled Era 1", "Neon Nights"]


@pytest.mark.parametrize("description,timeline,expected", [
    ("Untold Static is the fifth album by SynthWave.", [], "Untold Static"),
    ("'Glass Garden' is the debut studio album by SynthWave.", [], "Glass Garden"),
    ("Glass Garden' is the debut studio album by SynthWave.", [], "Glass Garden"),
    ("Prism was the working title for the band's lost record.", [], "Prism"),
    ("Neon 2.0 is the first official studio album.", [], "Neon 2.0"),
    (None, [("2001", "Prism begins recording"), ("2002", "Prism Is Released")], "Prism"),
    (None, [("2019", "'Fine Glass' is released"), ("2021", "'Neon Hearts' is released")], "Neon Hearts"),
    ("\"'Glass Garden'\" is the debut studio album by SynthWave.", [], "Glass Garden"),
    (None, [("2019", "\"'Fine Glass'\" is released")], "Fine Glass"),
    ("The Orchard is the second album by SynthWave.", [], "The Orchard"),
    ("The 2nd Chapter is the debut album.", [], "The 2nd Chapter"),
    ("The is the debut album.", [], None),
    (None, [("2001", "Untold Static releases")], "Untold Static"),
    (None, [("2001", "Glass Garden officially releases")], "Glass Garden"),
    (None, [("2001", "Glass Garden is officially released")], "Glass Garden"),
    (None, [("2001", "The Neon Years is released")], "The Neon Years"),
    # A clause, a pronoun or a non-album subject is not a name.
    (None, [("2004", "The album is released")], None),
    (None, [("2004", "It is released")], None),
    ("The debut album is the band's most celebrated record.", [], None),
    ("The very first EP released by SynthWave, Glass was the true beginning.", [], None),
    ("A week after the compilation album Prism was released, the band toured.", [], None),
    ("This era is the band's darkest album.", [], None),
    ("SynthWave was a British synth-pop band formed in 1999.", [], None),
    (None, [("2008", "The drummer gets in an accident")], None),
])
def test_derived_era_name(description, timeline, expected):
    era = Era(
        name="",
        description=description,
        timeline=[TimelineEvent(date=d, event=e) for d, e in timeline],
    )
    assert _derived_era_name(era) == expected
