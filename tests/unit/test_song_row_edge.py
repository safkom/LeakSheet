from leaksheet.models import Badge
from leaksheet.parser import _Cell, _parse_song_row


def test_credit_only_name_cell_keeps_a_title():
    v = _parse_song_row([_Cell(text="(prod. Someone)")], {"name": 0})
    assert v is not None
    assert v.name


def test_alt_title_promoted_when_title_empty():
    v = _parse_song_row([_Cell(text="(feat. A)\n(Real Name)")], {"name": 0})
    assert v is not None
    assert v.name == "Real Name"


def test_global_stats_needs_two_stat_cells():
    from leaksheet.parser import _find_global_stats

    note = [[_Cell(text="Note: Total Full count excludes snippets")]]
    assert _find_global_stats(note) is None
    footer = [[_Cell(text="10 Total Links\n2 Missing Links"), _Cell(text="5 Lossless"), _Cell(text="7 Total Full")]]
    assert _find_global_stats(footer) is not None
    one_cell = [[_Cell(text="3 Total Links\n2 Lossless\n4 Total Full")]]
    assert _find_global_stats(one_cell) is not None


def test_confirmed_only_stats_cell_is_an_era_header():
    from leaksheet.parser import _is_era_header

    row = [_Cell(text="1 Confirmed"), _Cell(images=["https://x.test/a.png"]), _Cell(text="(2009) (Era)")]
    assert _is_era_header(row)


def test_artistgrid_csv_quoted_newline_and_u2028_and_full_url():
    from leaksheet.parser import parse_artistgrid_csv

    text = (
        'name,url,credit,links_work,updated,best\n'
        '"A\nB",abc123,x,,,\n'
        'C D,https://tracker.example.com/,,,,\n'
    )
    entries = {e.name: e.url for e in parse_artistgrid_csv(text)}
    assert entries["A\nB"] == "https://docs.google.com/spreadsheets/d/abc123/edit"
    assert entries["C D"] == "https://tracker.example.com/"


def test_ai_flagged_version_groups_with_its_song_and_keeps_its_badge():
    import tests.parse.test_wire_contract as wire
    from leaksheet.parser import parse_sheet

    def row(name):
        # Song row shape the wire fixture uses: era, name, notes, length, date, availability.
        return ["Synth Era", name, "", "3:00", "Jan 1, 2020", "Full (HQ)", "", "", ""]

    era = ["2 OG File(s)\n2 Full", "Synth Era", "(01/01/2001) (Start)", "", "", "", "", "", ""]
    table = wire._table([wire._HEADER, era, row("⭐🤖 Song [V2]"), row("Song [V1]")])
    artist = parse_sheet(table, "Synth")
    songs = [s for e in artist.eras for sec in e.sections for s in sec.songs]
    assert len(songs) == 1
    by_tag = {v.version_tag: v for v in songs[0].versions}
    assert by_tag["V2"].badge == Badge.AI
    assert by_tag["V1"].badge is None
    assert songs[0].badge == Badge.AI


def _csv_entries(text):
    from leaksheet.parser import parse_artistgrid_csv

    return parse_artistgrid_csv(text)


def test_artistgrid_csv_keeps_crlf_inside_a_quoted_name_and_splits_cr_only_rows():
    entries = _csv_entries('name,url\r\n"A\r\nB",abc\r\n')
    assert [e.name for e in entries] == ["A\r\nB"]
    assert [e.name for e in _csv_entries("name,url\rC,def\rD,ghi\r")] == ["C", "D"]


def test_artistgrid_csv_skips_rows_without_a_name_or_url_and_reads_on():
    text = "name,url,credit\nNoUrl\n,abc\nHasName,\nKept,abc123,\n"
    entries = _csv_entries(text)
    assert [e.name for e in entries] == ["Kept"]
    assert entries[0].credit is None


def test_artistgrid_csv_url_forms():
    text = "name,url\nA,HTTPS://t.example/x\nB,t.example\nC,sheetid1\nD,http://t.example/\n"
    urls = {e.name: e.url for e in _csv_entries(text)}
    assert urls == {
        "A": "HTTPS://t.example/x",
        "B": "https://t.example/",
        "C": "https://docs.google.com/spreadsheets/d/sheetid1/edit",
        "D": "http://t.example/",
    }


def test_artistgrid_csv_best_and_flags_and_order():
    text = (
        "name,url,credit,links_work,updated,best\n"
        "zed,a,,,,\nab,b,,,,\na_b,c,,,,\nbest,d,Someone,1,0, TRUE \nnotbest,e,,2,,false\n"
    )
    entries = _csv_entries(text)
    # Best first, then by name compared in lower case.
    assert [e.name for e in entries] == ["best", "a_b", "ab", "notbest", "zed"]
    best = entries[0]
    assert (best.best, best.credit, best.working_links, best.up_to_date) == (True, "Someone", True, False)
    assert entries[3].best is False
    assert entries[3].working_links is None


def _cell(text="", **kw):
    return _Cell(text=text, **kw)


_FULL_MAP = {
    "name": 0, "notes": 1, "links": 2, "alt_links": 3, "sources": 4, "available_length": 5, "quality": 6,
    "streaming": 7, "track_length": 8, "file_date": 9, "leak_date": 10, "date_of_recording": 11,
    "preview_date": 12, "recording_location": 13, "type": 14, "producers_col": 15, "credited_artists": 16,
    "engineer": 17, "og_filename_col": 18,
}


def test_every_column_lands_in_its_song_version_field():
    row = [
        _cell("⭐ Title One [V2]\n(Alias)\n(feat. Fay) (prod. Pat) (with Wes) (ref. Rae) (dir. Dee)"),
        _cell('Note line\nOG Filename: orig file.mp3\nSamples "Sample Tune" by Pat Example.'),
        _cell(links=["https://a.example/1"]),
        _cell(links=["https://a.example/2"]),
        _cell("Src one\nSrc two", links=["https://s.example/1", "https://s.example/2"], link_lines=[0, 1]),
        _cell("Full"), _cell("HQ"), _cell("Yes"), _cell("3:00"),
        _cell("Jan 1"), _cell("Feb 2"), _cell("Mar 3"), _cell("Apr 4"),
        _cell("Studio"), _cell("Demo"), _cell("Producer Column"), _cell("Credited"), _cell("Engineer"),
        _cell("my file 1.mp3\nb.mp3"),
    ]
    v = _parse_song_row(row, _FULL_MAP)
    assert (v.name, v.version_tag, v.badge, v.alt_titles) == ("Title One", "V2", Badge.BEST, ["Alias"])
    assert (v.featuring, v.producers, v.collaboration, v.refs, v.director) == ("Fay", "Pat", "Wes", "Rae", "Dee")
    assert (v.credited_artists, v.engineer, v.type, v.recording_location) == ("Credited", "Engineer", "Demo", "Studio")
    assert v.notes == 'Note line\nSamples "Sample Tune" by Pat Example.'
    assert v.samples == ["Sample Tune — Pat Example"]
    assert v.og_filenames == ["my file 1.mp3", "b.mp3", "orig file.mp3"]
    assert v.og_filename == "my file 1.mp3"
    assert [(s.label, s.url) for s in v.sources] == [("Src one", "https://s.example/1"), ("Src two", "https://s.example/2")]
    assert (v.track_length, v.file_date, v.leak_date) == ("3:00", "Jan 1", "Feb 2")
    assert (v.date_of_recording, v.preview_date) == ("Mar 3", "Apr 4")
    assert (v.available_length, v.quality, v.streaming) == ("Full", "HQ", True)
    assert v.links == ["https://a.example/1", "https://a.example/2"]


def test_a_dedicated_column_fills_the_producer_only_when_the_name_cell_has_none():
    row = [_cell("Song"), _cell("Producer Column")]
    assert _parse_song_row(row, {"name": 0, "producers_col": 1}).producers == "Producer Column"


def test_missing_columns_fall_back_to_the_second_name_and_third_notes_position():
    v = _parse_song_row([_cell("x"), _cell("Song A"), _cell("a note")], {})
    assert (v.name, v.notes) == ("Song A", "a note")


def test_a_notes_column_elsewhere_is_read_not_the_default_position():
    v = _parse_song_row([_cell("Song"), _cell(), _cell("not notes"), _cell("real notes")], {"name": 0, "notes": 3})
    assert v.notes == "real notes"


def test_without_a_streaming_column_no_neighbour_is_read_as_streaming():
    v = _parse_song_row([_cell("Song"), _cell("yes")], {"name": 0, "notes": 1})
    assert v.streaming is None


def test_an_empty_notes_cell_is_no_notes():
    assert _parse_song_row([_cell("Song"), _cell()], {"name": 0, "notes": 1}).notes is None


def test_a_credit_only_name_cell_borrows_its_first_line_as_the_title():
    assert _parse_song_row([_cell("(prod. Someone Else)")], {"name": 0}).name == "(prod. Someone Else)"
    assert _parse_song_row([_cell("(feat. A)\n(prod. B)")], {"name": 0}).name == "(feat. A)"


def test_a_name_cell_of_only_a_badge_names_no_song():
    assert _parse_song_row([_cell("⭐")], {"name": 0}) is None


def test_an_unfinished_alias_becomes_the_version_tag_unless_one_exists():
    v = _parse_song_row([_cell("Song\n[unfinished]")], {"name": 0})
    assert (v.name, v.version_tag, v.alt_titles) == ("Song", "Unfinished", [])
    v = _parse_song_row([_cell("Song [V2]\n(Unfinished)")], {"name": 0})
    assert (v.version_tag, v.alt_titles) == ("V2", [])
    assert _parse_song_row([_cell("Song\n(Alias)")], {"name": 0}).version_tag is None


def test_source_labels_come_from_the_line_each_link_closes_on():
    src = _cell(
        "Line zero\nLine one\nLine two", links=["https://s.example/a", "https://s.example/b", "https://s.example/c"],
        link_lines=[1, 3],
    )
    v = _parse_song_row([_cell("Song"), src], {"name": 0, "sources": 1, "links": 5})
    # The second link's line is past the text and the third has no line recorded: no label.
    assert [(s.label, s.url) for s in v.sources] == [
        ("Line one", "https://s.example/a"), ("", "https://s.example/b"), ("", "https://s.example/c"),
    ]


def test_the_last_line_of_the_text_labels_the_link_that_closes_on_it():
    src = _cell("zero\none", links=["https://s.example/a"], link_lines=[1])
    v = _parse_song_row([_cell("Song"), src], {"name": 0, "sources": 1, "links": 5})
    assert [s.label for s in v.sources] == ["one"]
    src = _cell("zero\none", links=["https://s.example/a"], link_lines=[2])
    assert [s.label for s in _parse_song_row([_cell("Song"), src], {"name": 0, "sources": 1, "links": 5}).sources] == [""]
