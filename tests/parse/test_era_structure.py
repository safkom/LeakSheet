"""Era headers and section structure: sub-headings, label rows, group notes, header lines.

Every name below is invented.
"""
from __future__ import annotations

import pytest

from leaksheet.models import TimelineEvent, parse_era_stats, parse_timeline
from leaksheet.parser import _era_header_names, _extract_header_notices, parse_sheet
from tests.parse.test_era_headings import _row, _sections, _song, _table

NOTES = "(OG files of released songs, and uncut radio songs)"


def _era_names(html: str) -> list[str]:
    return [e.name for e in parse_sheet(html, "SynthWave").eras]


class TestSubHeadingUnderPopulatedEra:
    HTML = _table(
        _row("2 Full", "Neon Nights", "(Jan 1, 2020) (Neon Nights begins)"),
        _song("Neon Nights", "Glass City"),
        _row("", "Prism Sessions<br>(with Nova Vale)", "(Jan 1, 2021) (Prism begins)<br>(Jun 1, 2021) (Prism ends)"),
        _song("Neon Nights", "Static Dreams"),
        _row("1 Full", "Moon Tape", "(2022) (Moon Tape begins)"),
        _song("Moon Tape", "Low Orbit"),
    )

    def test_it_opens_no_empty_era(self):
        assert _era_names(self.HTML) == ["Neon Nights", "Moon Tape"]

    def test_it_becomes_a_section_of_the_era_above_and_keeps_its_timeline(self):
        era = parse_sheet(self.HTML, "SynthWave").eras[0]
        assert _sections(era) == [
            (None, "", ["Glass City"]), (None, "Prism Sessions", ["Static Dreams"]),
        ]
        assert era.sections[1].notes == "(Jan 1, 2021) (Prism begins)\n(Jun 1, 2021) (Prism ends)"
        assert era.alt_names == []

    def test_a_header_whose_rows_name_a_new_era_still_opens_it(self):
        html = _table(
            _row("2 Full", "Neon Nights", "(2020) (Neon Nights begins)"),
            _song("Neon Nights", "Glass City"),
            _row("", "Moon Tape<br>(2022 - 2023)", "(2022) (Moon Tape begins)"),
            _song("Moon Tape", "Low Orbit"),
        )
        assert _era_names(html) == ["Neon Nights", "Moon Tape"]

    @pytest.mark.parametrize(("current", "heading", "expected"), [
        ("Moon Tape (Vol. 1)", "Moon Tape (Vol. 2)", ["Moon Tape (Vol. 1)", "Moon Tape (Vol. 2)"]),
        ("Moon Tape (Deluxe)", "Moon Tape", ["Moon Tape (Deluxe)", "Moon Tape"]),
        ("Moon Tape", "Moon Tape (Prism)", ["Moon Tape", "Moon Tape (Prism)"]),
        ("Moon Tape", "Moon Tape V3", ["Moon Tape", "Moon Tape V3"]),
        ("Moon Tape [V1]", "Moon Tape [V3]", ["Moon Tape [V1]", "Moon Tape [V3]"]),
        ("Moon Tape (Vol. 1)", "Prism Sessions", ["Moon Tape (Vol. 1)"]),
        ("Moon Tape", "Prism Sessions", ["Moon Tape"]),
    ])
    def test_a_heading_whose_rows_name_it_exactly_is_an_era_whatever_its_suffix(self, current, heading, expected):
        html = _table(
            _row("2 Full", current, "(2020) (Start)"),
            _song(current, "Glass City"),
            _row("", f"{heading}<br>(2021)", "(2021) (Next)"),
            _song(heading if heading != "Prism Sessions" else current, "Static Dreams"),
        )
        assert [e.name for e in parse_sheet(html, "SynthWave").eras] == expected

    def test_a_paren_heading_over_rows_naming_the_plain_era_is_a_sub_heading(self):
        html = _table(
            _row("2 Full", "Moon Tape", "(2020) (Start)"),
            _song("Moon Tape", "Glass City"),
            _row("", "Moon Tape (Prism)<br>(2021)", "(2021) (Next)"),
            _song("Moon Tape", "Static Dreams"),
        )
        era = parse_sheet(html, "SynthWave").eras
        assert [e.name for e in era] == ["Moon Tape"]
        assert [s.name for s in era[0].sections] == ["", "Moon Tape (Prism)"]

    @pytest.mark.parametrize("heading", ["Moon Tape V2", "Moon Tape v10"])
    def test_a_bare_version_heading_is_an_era_even_when_its_rows_name_the_plain_era(self, heading):
        html = _table(
            _row("2 Full", "Moon Tape", "(2020) (Start)"),
            _song("Moon Tape", "Glass City"),
            _row("", f"{heading}<br>(Ulysses)", "(2021) (Next)"),
            _song("Moon Tape", "Static Dreams"),
        )
        assert [e.name for e in parse_sheet(html, "SynthWave").eras] == ["Moon Tape", heading]

    def test_an_era_a_song_row_created_is_no_era_to_sit_under(self):
        # Without a header the Era column is the only era signal: a heading there names its own era.
        html = _table(
            _song("Neon Nights", "Glass City"),
            _row("", "Prism Sessions<br>(2021)", "(Jan 1, 2021) (Prism begins)"),
            _song("Neon Nights", "Static Dreams"),
        )
        assert "Prism Sessions" in _era_names(html)

    def test_an_era_the_tracker_lists_with_zero_songs_stays(self):
        html = _table(
            _row("2 Full", "Neon Nights", "(2020) (Neon Nights begins)"),
            _song("Neon Nights", "Glass City"),
            _row("0 Full<br>0 Unavailable", "Unplaced", "Songs that cannot be placed."),
            _row("1 Full", "Moon Tape", "(2022) (Moon Tape begins)"),
            _song("Moon Tape", "Low Orbit"),
        )
        assert _era_names(html) == ["Neon Nights", "Unplaced", "Moon Tape"]


class TestLinkedBannerAboveTheFirstEra:
    def test_it_is_a_notice_not_an_era(self):
        banner = '<tr><td></td><td><a href="https://example.test/invite">New server invite</a></td></tr>'
        html = _table(banner, _row("1 Full", "Moon Tape", "(2022) (Moon Tape begins)"), _song("Moon Tape", "Low Orbit"))
        artist = parse_sheet(html, "SynthWave")
        assert [e.name for e in artist.eras] == ["Moon Tape"]
        assert [(n.text, n.link) for n in artist.notices] == [("New server invite", "https://example.test/invite")]


class TestLabelRowWithAnEraCell:
    LABEL = ("", "OG Files Plus", NOTES)
    HTML = _table(
        _row("2 Full", "Neon Nights", "(2020) (Neon Nights begins)"),
        _row(*LABEL),
        _song("Neon Nights", "Glass City"),
        _row("Neon Nights", "OG Files Plus", NOTES),
        _song("Neon Nights", "Static Dreams"),
    )

    def test_a_known_label_with_an_era_cell_is_a_section_not_a_song(self):
        era = parse_sheet(self.HTML, "SynthWave").eras[0]
        assert _sections(era) == [
            (None, "OG Files Plus", ["Glass City"]), (None, "OG Files Plus", ["Static Dreams"]),
        ]
        assert era.sections[1].notes == NOTES

    @pytest.mark.parametrize("cells", [
        ("Neon Nights", "OG Files Plus", "A real note about this track."),
        ("Neon Nights", "OG Files Plus", NOTES + " Plus more."),
        ("Neon Nights", "OG Files Plus", "", "", "Throwaway"),
        ("Neon Nights", "Demos", "Collection of tracks sourced from a defunct page."),
    ])
    def test_a_known_name_with_notes_or_type_of_its_own_stays_a_song(self, cells):
        html = self.HTML.replace("</table>", _row(*cells) + "</table>")
        names = [s.base_name for sec in parse_sheet(html, "SynthWave").eras[0].sections for s in sec.songs]
        assert cells[1] in names

    def test_the_same_name_with_song_data_stays_a_song(self):
        html = self.HTML.replace(
            "</table>", _row("Neon Nights", "OG Files Plus", "x", "2:10", "Throwaway", "Full", "CD Quality") + "</table>"
        )
        era = parse_sheet(html, "SynthWave").eras[0]
        assert "OG Files Plus" in [s.base_name for sec in era.sections for s in sec.songs]


class TestLabelFedByLaterVersionsIsNotAGroup:
    def _html(self, *under_label: str) -> str:
        return _table(
            _row("2 Full", "Neon Nights", "(2020) (Neon Nights begins)"),
            _song("Neon Nights", "Glass City"),
            _row("", "Bonus Reels"),
            *under_label,
            _row("", "Loose Cuts"),
            _song("Neon Nights", "Static Dreams"),
        )

    def test_rows_that_join_songs_listed_above_make_the_label_a_section_not_a_group(self):
        era = parse_sheet(self._html(_song("Neon Nights", "Glass City [V2]")), "SynthWave").eras[0]
        assert _sections(era) == [(None, "", ["Glass City"]), (None, "Loose Cuts", ["Static Dreams"])]

    def test_a_label_with_nothing_under_it_still_groups(self):
        era = parse_sheet(self._html(), "SynthWave").eras[0]
        assert _sections(era) == [(None, "", ["Glass City"]), ("Bonus Reels", "Loose Cuts", ["Static Dreams"])]


class TestGroupLabelKeepsItsNotes:
    TIMELINE = "(Jan 1, 2020) (Prism begins)"

    def _era(self, section_notes: str = ""):
        html = _table(
            _row("2 Full", "Neon Nights", "(2020) (Neon Nights begins)"),
            _row("", "Prism Sessions", self.TIMELINE),
            _row("", "Surfaced Throwaways", section_notes),
            _song("Neon Nights", "Glass City"),
        )
        return parse_sheet(html, "SynthWave").eras[0]

    def test_the_first_section_of_the_group_carries_the_label_notes(self):
        era = self._era()
        assert [(s.group, s.name, s.notes) for s in era.sections] == [
            ("Prism Sessions", "Surfaced Throwaways", self.TIMELINE)
        ]

    def test_its_own_notes_follow_the_label_notes(self):
        era = self._era("Rough cuts.")
        assert era.sections[0].notes == f"{self.TIMELINE}\nRough cuts."


@pytest.mark.parametrize(("cell", "alts"), [
    ("Neon\n(Prism)", ["Prism"]),
    ("Neon\n(Prism, Glass City)", ["Prism, Glass City"]),
    ("Neon\n(Prism (Deluxe))", ["Prism (Deluxe)"]),
    ("Neon\nWith Love", ["With Love"]),
    ("Neon\n℗ 2014 Moon Records", []),
    ("Neon\n© 2014 Moon Records", []),
    ("Neon\n(exec. prod. Nova Vale)", []),
    ("Neon\n(Executive produced by Nova Vale)", []),
    ("Neon\n(Collaboration with Nova Vale)", []),
    ("Neon\n(with Nova Vale)", []),
    ("Neon\n(Album by Nova Vale)", []),
    ("Neon\n(prod. Nova Vale & Kit Orbit)", []),
    ("Neon\n(feat. Nova Vale)", []),
    ("Neon\nexecutive produced by Nova Vale", []),
    ("Neon\n(Prodigy)", ["Prodigy"]),
    ("Neon\n(Album by Nova Vale) (exec. prod. Kit Orbit)", []),
    ("Neon\n(Prism) (Album by Nova Vale)", ["Prism"]),
    ("Neon\n(Prism) (Glass City)", ["Prism", "Glass City"]),
    ("Neon\n(Prism), (Glass City [V2])", ["Prism", "Glass City [V2]"]),
    ("Neon\n(Prism (Deluxe)", ["Prism (Deluxe"]),
    ("Neon\n(Prism)\n(Collaboration with Nova Vale)\n(Glass City)", ["Prism", "Glass City"]),
])
def test_era_header_alt_names(cell, alts):
    assert _era_header_names(cell) == ("Neon", alts, False)


def test_credit_lines_leave_alt_names_but_stay_match_keys():
    html = _table(
        _row("2 Full", "Neon Nights<br>(Collaboration with Nova Vale)", "(2020) (Neon Nights begins)"),
        _song("Neon Nights", "Glass City"),
        _row("1 Full", "Moon Tape", "(2022) (Moon Tape begins)"),
        _song("Collaboration with Nova Vale", "Low Orbit"),
    )
    neon, moon = parse_sheet(html, "SynthWave").eras
    assert neon.alt_names == []
    assert ([s.base_name for s in neon.songs], [s.base_name for s in moon.songs]) == (["Glass City", "Low Orbit"], [])


@pytest.mark.parametrize(("raw", "partial", "release_types"), [
    ("1 OG Files\n1 Partials", 1, {}),
    ("2 Partials", 2, {}),
    ("1 Partial", 1, {}),
    ("3 Partials / Cut", 3, {}),
    ("1 Partial / Cut", 1, {}),
])
def test_partial_plural_maps_like_the_singular(raw, partial, release_types):
    stats = parse_era_stats(raw)
    assert (stats.partial, stats.release_types) == (partial, release_types)


@pytest.mark.parametrize(("text", "events"), [
    ("(2020) (Moon Tape begins)\n(Ongoing)", [("2020", "Moon Tape begins"), ("Ongoing", "")]),
    ("(Ongoing)", [("Ongoing", "")]),
    ("(Ongoing)\n(2020) (Moon Tape begins)", [("2020", "Moon Tape begins")]),
    ("(Jan 1, 2020) (Prism begins) (Feb 1, 2020) (Prism ends)",
     [("Jan 1, 2020", "Prism begins"), ("Feb 1, 2020", "Prism ends")]),
    ("(2020) (A begins)\n(2021) (B begins) (2022) (C begins)",
     [("2020", "A begins"), ("2021", "B begins"), ("2022", "C begins")]),
    ("(2020) (A) (B)", [("2020", "(A) (B)")]),
    ("(2020) (A (live) debut)", [("2020", "A (live) debut")]),
    ("(2016) Moon Tape is released.", [("2016", "Moon Tape is released.")]),
])
def test_timeline_lines(text, events):
    assert parse_timeline(text) == [TimelineEvent(date=d, event=e) for d, e in events]


class TestContactSubLinesOfAHeaderCell:
    @staticmethod
    def _notices(cell_text: str) -> list[str]:
        from leaksheet.parser import _Cell

        return [n.text for n in _extract_header_notices([_Cell(text=cell_text)], [], "x")]

    @pytest.mark.parametrize("line", [
        "(pillows.su) + socials", "pillows.su", "(pillows.su)", "exoshare.org + Socials", "(pillows.su) + twitter",
        "(pillows.su + socials)", "discord.gg/abc123", "pillows.su | instagram", "(pillows.su) + twitter + discord",
    ])
    def test_a_line_of_hosts_invites_and_social_words_is_no_notice(self, line):
        assert self._notices(f"Links\n{line}") == []

    @pytest.mark.parametrize("line", ["Join the Discord (invite.gg/abc)", "Mirror at pillows.su/f/abc123 today", "socials"])
    def test_anything_else_stays_a_notice(self, line):
        assert self._notices(f"Links\n{line}") == ([line] if len(line) >= 10 else [])

    @pytest.mark.parametrize("line", ["B.M.W", "v2.0", "Moon.Tape", "M.T.N", "1.5"])
    def test_a_name_is_no_contact_line(self, line):
        from leaksheet.parser import _is_header_contact_line

        assert _is_header_contact_line(line) is False


@pytest.mark.parametrize("name", ["Moon.Tape", "M.T.N", "Nova.Vale", "1.5", "v2.0"])
def test_a_dotted_era_name_is_not_a_contact_line(name):
    from leaksheet.parser import _looks_like_era_name

    assert _looks_like_era_name(name)


class TestBannerAboveTheFirstEraNeverFooter:
    BELOW = (_row("1 Full", "Moon Tape", "(2022) (Moon Tape begins)"), _song("Moon Tape", "Low Orbit"))

    @pytest.mark.parametrize("banner", [
        '<tr><td></td><td><a href="https://example.test/join">Want to contribute? Join our team</a></td></tr>',
        "<tr><td></td><td>Want to contribute? Join our team</td></tr>",
        '<tr><td>Changelog</td><td><a href="https://example.test/log">see what changed</a></td></tr>',
        "<tr><td>Changelog</td><td>see what changed</td></tr>",
    ])
    def test_it_is_a_notice_and_the_rows_below_still_parse(self, banner):
        artist = parse_sheet(_table(banner, *self.BELOW), "SynthWave")
        assert [e.name for e in artist.eras] == ["Moon Tape"]
        assert len(artist.eras[0].songs) == 1
        assert any("contribute" in n.text or "Changelog" in n.text for n in artist.notices)

    @pytest.mark.parametrize("cells", [("2025", "Changelog"), ("12 Full", "Changelog"), ("12 Full\n3 Snippet(s)", "Changelog")])
    def test_a_number_or_stats_beside_the_keyword_does_not_hide_the_rows_below(self, cells):
        banner = "<tr>" + "".join(f"<td>{c.replace(chr(10), '<br>')}</td>" for c in cells) + "</tr>"
        artist = parse_sheet(_table(banner, *self.BELOW), "SynthWave")
        assert [e.name for e in artist.eras] == ["Moon Tape"]
        assert len(artist.eras[0].songs) == 1
        assert [n.text for n in artist.notices] == ["Changelog"]

    def test_a_real_stats_header_with_a_footer_word_in_its_notes_still_opens_its_era(self):
        header = _row("12 Full", "Moon Tape", "(2022) (Moon Tape begins)", "", "", "", "", "See the changelog page")
        artist = parse_sheet(_table(header, _song("Moon Tape", "Low Orbit")), "SynthWave")
        assert [e.name for e in artist.eras] == ["Moon Tape"]
        assert artist.eras[0].stats is not None

    def test_a_footer_after_an_era_is_still_a_footer(self):
        html = _table(*self.BELOW, "<tr><td></td><td>Changelog</td></tr>", _song("Moon Tape", "After Footer"))
        assert [s.base_name for s in parse_sheet(html, "SynthWave").eras[0].songs] == ["Low Orbit"]


def test_a_group_label_with_notes_and_nothing_after_it_stays_a_section():
    html = _table(
        _row("2 Full", "Neon Nights", "(2020) (Neon Nights begins)"),
        _song("Neon Nights", "Glass City"),
        _row("", "Prism Sessions", "(Jan 1, 2020) (Prism begins)"),
    )
    era = parse_sheet(html, "SynthWave").eras[0]
    assert [(s.name, s.notes) for s in era.sections][-1] == ("Prism Sessions", "(Jan 1, 2020) (Prism begins)")


class TestCreditLinesStillNameTheEra:
    @pytest.mark.parametrize(("prior", "credit"), [
        ("Collaboration with Kilo Band", "Collaboration with Nova Vale"),
        ("Album by Kilo Band", "Album by Nova Vale"),
        ("exec. prod. Kilo Band", "exec. prod. Nova Vale"),
    ])
    def test_rows_naming_a_header_credit_land_in_that_era_not_a_prefix_sibling(self, prior, credit):
        html = _table(
            _row("1 Full", prior, "(2019) (Start)"),
            _song(prior, "Glass City"),
            _row("2 Full", f"Moon Tape<br>({credit})", "(2020) (Start)"),
            _song(credit, "Low Orbit"),
            _song(credit, "Static Dreams"),
        )
        kilo, moon = parse_sheet(html, "SynthWave").eras
        assert ([s.base_name for s in kilo.songs], [s.base_name for s in moon.songs]) == (
            ["Glass City"], ["Low Orbit", "Static Dreams"])
        assert moon.alt_names == []

    @pytest.mark.parametrize("key", [
        "collaboration with nova vale", "album by nova vale", "exec. prod. nova vale", "feat. nova vale",
    ])
    def test_a_shared_credit_prefix_is_not_a_fuzzy_match(self, key):
        from leaksheet.models import Era
        from leaksheet.parser import _fuzzy_era_match

        other = key.replace("nova vale", "kilo band")
        assert _fuzzy_era_match(key, {other: Era(name=other)}) is None
