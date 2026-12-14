"""Credit labels, unbalanced groups, alias lists and OG lead-ins (invented names only)."""

from __future__ import annotations

import pytest

from leaksheet.models import extract_og_filenames, parse_song_credits, strip_og_filename_lines
from leaksheet.parser import parse_sheet

# label -> the credit field it fills
_LABELS = {
    "feat.": "featuring", "ft.": "featuring", "featuring": "featuring", "add.": "featuring",
    "perf.": "featuring", "nar.": "featuring", "starring": "featuring",
    "prod.": "producers", "add. prod.": "producers",
    "ref.": "refs", "dir.": "director",
    "engineer.": "engineer", "eng.": "engineer",
    "with": "collaboration", "with.": "collaboration", "w/": "collaboration",
}
_BARE_OK = {k: v for k, v in _LABELS.items() if v != "collaboration"}


@pytest.mark.parametrize("label,field", _LABELS.items())
@pytest.mark.parametrize("wrap", ["({})", "[{}]"])
def test_a_credit_label_fills_its_field_and_never_reaches_alt_titles(label, field, wrap):
    c = parse_song_credits("Moon Tape\n" + wrap.format(f"{label} Nova Vale"))
    assert getattr(c, field) == "Nova Vale"
    assert c.alt_titles == []


@pytest.mark.parametrize("label,field", _BARE_OK.items())
def test_a_bare_credit_line_fills_its_field(label, field):
    c = parse_song_credits(f"Moon Tape\n{label} Nova Vale & Kilo")
    assert getattr(c, field) == "Nova Vale & Kilo"
    assert c.alt_titles == []


@pytest.mark.parametrize("raw,fields", [
    ("Moon Tape\n(feat. Nova; add. Kilo)", {"featuring": "Nova, Kilo"}),
    ("Moon Tape\n(feat. Nova, perf. Kilo)", {"featuring": "Nova, Kilo"}),
    ("Moon Tape\n(prod. Nova; add. prod. Kilo)", {"producers": "Nova, Kilo"}),
    ("Moon Tape\n(prod. Nova; engineer. Kilo)", {"producers": "Nova", "engineer": "Kilo"}),
    ("Moon Tape\n(feat. Nova) (engineer. Kilo)", {"featuring": "Nova", "engineer": "Kilo"}),
    ("Moon Tape\n(feat. Nova & eng. Kilo & Zed)", {"featuring": "Nova", "engineer": "Kilo & Zed"}),
    ("Moon Tape\n(prod. Nova / feat. Kilo)", {"producers": "Nova", "featuring": "Kilo"}),
])
def test_a_label_after_a_separator_starts_its_own_credit(raw, fields):
    c = parse_song_credits(raw)
    assert {f: getattr(c, f) for f in fields} == fields
    assert c.alt_titles == []


@pytest.mark.parametrize("raw", [
    "Moon Tape\n(prod. Nova (JPN), Kilo)",
    "Moon Tape\n(prod. Nova (JPN),\nKilo)",
    "Moon Tape\n(prod. Nova (JPN), Kilo",
    "Moon Tape\n((prod. Nova (JPN), Kilo)",
    "Moon Tape\n((prod. Nova (JPN), Kilo))",
    "Moon Tape (prod. Nova (JPN), Kilo",
    "Moon Tape\n[prod. Nova (JPN), Kilo)",
])
def test_nested_doubled_unclosed_and_wrapped_groups_keep_the_one_line_producers(raw):
    c = parse_song_credits(raw)
    assert (c.title, c.producers, c.alt_titles) == ("Moon Tape", "Nova (JPN), Kilo", [])


@pytest.mark.parametrize("raw,producers", [
    ("Moon Tape\n(prod. Nova\nKilo)", "Nova Kilo"),
    ("Moon Tape\n(prod. Nova &\nKilo)", "Nova & Kilo"),
    ("Moon Tape\n(prod.\nNova)", "Nova"),
])
def test_a_group_split_across_lines_is_joined(raw, producers):
    assert parse_song_credits(raw).producers == producers


def test_an_unclosed_group_never_swallows_the_alt_title_lines_below_it():
    c = parse_song_credits("Moon Tape\n(prod. Nova\n(Alias One)\n(Alias Two)")
    assert (c.producers, c.alt_titles) == ("Nova", ["Alias One", "Alias Two"])


def test_a_title_split_after_a_dash_across_lines_is_joined():
    assert parse_song_credits("Moon Tape -\nNova Mix\n(prod. Kilo)").title == "Moon Tape - Nova Mix"


def test_a_non_credit_group_is_left_alone():
    c = parse_song_credits("Moon Tape\n(Alias (prod. Kilo))\n(Some Title, prod. Kilo)")
    assert c.producers is None


@pytest.mark.parametrize("raw,fields", [
    ("Moon Tape\n(prod. Nova & Prod. Kilo)", {"producers": "Nova & Kilo"}),
    ("Moon Tape\n(prod. Nova / prod. Kilo)", {"producers": "Nova / Kilo"}),
    ("Moon Tape\n(prod. Nova and the Kilos)", {"producers": "Nova and the Kilos"}),
    ("Moon Tape\n(ref. / feat. Nova)", {"refs": "Nova", "featuring": "Nova"}),
    ("Moon Tape\n(ref./feat. Nova)", {"refs": "Nova", "featuring": "Nova"}),
])
def test_a_repeated_label_is_dropped_and_a_double_label_fills_both_fields(raw, fields):
    c = parse_song_credits(raw)
    assert {f: getattr(c, f) for f in fields} == fields
    assert c.alt_titles == []


def test_a_capitalised_with_line_is_still_a_collaborator():
    # The census (docs/decisions.md::parser.py::_reconcile_title_misreads) found real collaborators too.
    assert parse_song_credits("Moon Tape\n(With Nova Vale)").collaboration == "Nova Vale"


@pytest.mark.parametrize("line,alts", [
    ("(K9, Alpha, Beta)", ["K9", "Alpha", "Beta"]),
    ("(3, Alpha)", ["3", "Alpha"]),
    ("(Alpha, Pt. 1, Beta)", ["Alpha, Pt. 1", "Beta"]),
    ("(Alpha, Pt. 1)", ["Alpha, Pt. 1"]),
    ('("x, y", Alpha)', ['"x, y"', "Alpha"]),
    ("(10,000 Days)", ["10,000 Days"]),
    ("(Meet The Moon, Vol. 2)", ["Meet The Moon, Vol. 2"]),
    ("(Meet The Moon, Vol. 2, Alpha)", ["Meet The Moon, Vol. 2", "Alpha"]),
    ("(14*29, 1429, Trip EP)", ["14*29", "1429", "Trip EP"]),
    ("(1, 2, 3)", ["1, 2, 3"]),
    ("(AKA: Alpha, Beta)", ["Alpha", "Beta"]),
    ("(Bad Taste, Law Of Attraction", ["Bad Taste", "Law Of Attraction"]),
    ("(Bad Taste", ["Bad Taste"]),
])
def test_alias_lists_split_at_commas_except_titles_numbers_and_quotes(line, alts):
    assert parse_song_credits("Moon Tape\n" + line).alt_titles == alts


def test_an_unclosed_paren_is_closed_on_the_last_alias_line_only():
    c = parse_song_credits("Moon Tape\n(Alpha, Beta\n(Gamma)")
    assert c.alt_titles == ["(Alpha, Beta", "Gamma"]


def test_a_placeholder_alias_keeps_its_question_marks():
    assert parse_song_credits("???\n(???. Nova)").alt_titles == ["???. Nova"]


_HEADER = ["Era", "Name", "Notes", "Length", "Leak Date", "Available", "Quality", "Link(s)"]


def _sheet(era: str, *names: str):
    cells = lambda *v: "<tr>" + "".join(f"<td>{x}</td>" for x in v) + "</tr>"  # noqa: E731
    rows = [cells(*_HEADER), cells("1 Full", era, "", "", "", "", "", "")]
    rows += [cells(era, n.replace("\n", "<br>"), "", "", "", "Full", "", "") for n in names]
    return parse_sheet("<table>" + "".join(rows) + "</table>", "Synth Artist")


def _alts(artist):
    return [v.alt_titles for e in artist.eras for s in e.sections for song in s.songs for v in song.versions]


def test_an_alias_list_naming_the_era_stays_one_alias():
    assert _alts(_sheet("Glass Hour, Neon City", "Echo\n(Glass Hour, Neon City)")) == [["Glass Hour, Neon City"]]


def test_an_alias_list_that_is_not_a_title_still_splits():
    assert _alts(_sheet("Glass Hour", "Echo\n(Alpha Beta, Gamma Delta)")) == [["Alpha Beta", "Gamma Delta"]]


@pytest.mark.parametrize("notes,names", [
    ("OG Filename*: Moon Tape v2", ["Moon Tape v2"]),
    ("OG Filename [?]: Moon Tape v2", ["Moon Tape v2"]),
    ("OG Filename[1]: Moon Tape v2", ["Moon Tape v2"]),
    ("OG Filename #1: Moon Tape v2\nOG Filename #2: Moon Tape v3", ["Moon Tape v2", "Moon Tape v3"]),
    ("OG Filename #1 - Moon Tape v2", ["Moon Tape v2"]),
    ("OG Filename (?): Moon Tape v2", ["Moon Tape v2"]),
    ("Rumored OG Filename: Moon Tape v2", ["Rumored: Moon Tape v2"]),
    ("Potential OG Filename (Metadata): Moon Tape v2", ["Potential: Moon Tape v2"]),
    ("Partial OG Filename: Moon Tape v2 &\nMoon Tape v3", ["Partial: Moon Tape v2", "Partial: Moon Tape v3"]),
    ("Rumoured OG Filename: Moon Tape v2", ["Rumored: Moon Tape v2"]),
    ("OG Filename: Moon Tape v2", ["Moon Tape v2"]),
    ("OG Filename Moon Tape - take 2", ["Moon Tape - take 2"]),
    ("OG Filename #3 Moon Tape", ["Moon Tape"]),
    ("OG Filename : Moon Tape v2", ["Moon Tape v2"]),
    ("OG Filename 2: Moon Tape v2", ["Moon Tape v2"]),
    ("OG Filename 2 - Moon Tape v2", ["Moon Tape v2"]),
    ("OG Filename 1-20-25 take", ["1-20-25 take"]),
    ("Rumored OG Filename Moon Tape", ["Rumored: Moon Tape"]),
    ("Rumored OG Filename is unknown", []),
])
def test_og_lead_ins_give_clean_names_and_keep_a_qualifier(notes, names):
    assert extract_og_filenames(notes) == names


def test_a_qualified_og_line_leaves_the_notes():
    assert strip_og_filename_lines("Leaked early.\nRumored OG Filename: Moon Tape v2") == "Leaked early."


def test_an_engineer_credit_in_the_name_cell_reaches_the_version_and_leads_the_column():
    from leaksheet.parser import _Cell, _parse_song_row
    row = [_Cell("Moon Tape\n(engineer. Nova Vale)"), _Cell("Column Engineer")]
    assert _parse_song_row(row, {"name": 0}).engineer == "Nova Vale"
    assert _parse_song_row(row, {"name": 0, "engineer": 1}).engineer == "Nova Vale"
    assert _parse_song_row([_Cell("Moon Tape"), _Cell("Column Engineer")], {"name": 0, "engineer": 1}).engineer == "Column Engineer"


def test_an_era_alias_list_with_a_short_part_registers_no_short_key():
    from leaksheet.models import Era
    from leaksheet.parser import _register_era_keys
    era = Era(name="Alpha", alt_names=["Alpha Tape, 5", "Beta Tape, Gamma Tape"])
    by_key: dict = {}
    fallback: dict = {}
    _register_era_keys(era, era.name, by_key, fallback)
    assert "5" not in {*by_key, *fallback}
    assert {"beta tape", "gamma tape"} <= set(fallback)


def test_a_lowercase_og_sentence_with_a_bracket_still_reads_as_a_listing():
    # A bracket that no separator follows is part of the value, as before the lead-in grew markers.
    assert extract_og_filenames("og filename (100% made), 2017-10-12") == ["(100% made), 2017-10-12"]


@pytest.mark.parametrize("raw,producers", [
    ("Moon Tape\n(prod. &Me)", "&Me"),
    ("Moon Tape\n(prod. &Vex, Tavo)", "&Vex, Tavo"),
    ("Moon Tape\n(prod. Nova & &Me)", "Nova & &Me"),
    ("Moon Tape\n(prod. +Pluto, 'Cause & $ign)", "+Pluto, 'Cause & $ign"),
    ("Moon Tape\n(prod. Me&)", "Me&"),
    ("Moon Tape\n(prod. Dr.)", "Dr."),
    ("Moon Tape\n(prod. Nova /)", "Nova"),
    ("Moon Tape\n(prod. Nova &)", "Nova"),
    ("Moon Tape\n(prod. Nova,)", "Nova"),
    ("Moon Tape\n(prod. Nova / Kilo /)", "Nova / Kilo"),
    ("Moon Tape\n(prod. & Nova)", "Nova"),
    ("Moon Tape\n(prod. Nova, &)", "Nova"),
    ("Moon Tape\nprod. Nova /", "Nova"),
    ("Moon Tape\n(prod. Nova & Kilo", "Nova & Kilo"),
])
def test_only_real_separators_are_trimmed_from_a_credit_value(raw, producers):
    assert parse_song_credits(raw).producers == producers


def test_an_unbalanced_quote_does_not_keep_the_alias_list_whole():
    c = parse_song_credits('Moon Tape\n(Alpha 12", Beta, Gamma)')
    assert c.alt_titles == ['Alpha 12"', "Beta", "Gamma"]
    assert parse_song_credits('Moon Tape\n("x, y", Alpha 12", Beta)').alt_titles == ['"x, y"', 'Alpha 12"', "Beta"]


@pytest.mark.parametrize("values,joined", [
    (["Ana", "Ana, Bo"], "Ana, Bo"),
    (["ana", "Ana & Bo"], "Ana & Bo"),
    (["Ana, Bo"], "Ana, Bo"),
    (["Ana, Bo", "Ana, Bo"], "Ana, Bo"),
    (["Ana, Bo", "Cy"], "Ana, Bo, Cy"),
    (["Ana", "Bo, Cy"], "Ana, Bo, Cy"),
    (["Ana, Bo", "Bo, Cy"], "Ana, Bo, Bo, Cy"),
])
def test_a_credit_already_inside_another_value_is_not_repeated(values, joined):
    from leaksheet.models import _joined_credit

    assert _joined_credit(values) == joined
