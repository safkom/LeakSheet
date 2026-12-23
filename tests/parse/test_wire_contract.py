from __future__ import annotations

import json

from leaksheet.config import ROOT_DIR
from leaksheet.evolution import link_evolutions, link_tab_entries
from leaksheet.fetcher import serialize_artist
from leaksheet.models import Artist, Era, MiscEntry, Section, Song, TabSection
from leaksheet.parser import parse_misc_tab, parse_sheet
from tests.quality.invariants import ios_contract_violations
from tests.conftest import table

FIXTURE = ROOT_DIR / "LeakSheet-iOS" / "LeakSheetTests" / "Fixtures" / "contract.json"
EDGE_FIXTURE = FIXTURE.with_name("contract_edge.json")


_HEADER = ["Era", "Name", "Notes", "Track Length", "Leak Date", "What's Available?", "Sources", "Artist", "Link(s)"]
MAIN = table([
    _HEADER,
    ["2 OG File(s)\n2 Full", "Contract Era", "(01/01/2001) (Start)", "", "", "", "", "", ""],
    ["", "Deluxe Sessions", "", "", "", "", "", "", ""],
    ["", "Early Takes", "(02/02/2002) (Sessions begin)", "", "", "", "", "", ""],
    ["Contract Era", "First Song [V1]\n(prod. Maker)", "first", "3:00", "Jan 1, 2020", "Full (HQ) ⭐⭐⭐⭐",
     '<a href="https://example.org/proof">Proof</a>', "Guest Performer", '<a href="https://pillows.su/f/aaa">aaa</a>'],
    ["", "Late Takes", "(03/03/2003) (Sessions end)", "", "", "", "", "", ""],
    ["Contract Era", "Second Song", "second", "2:00", "Jan 2, 2020", "Snippet", "", "", '<a href="https://pillows.su/f/bbb">bbb</a>'],
    ["1 Full", "Later Era", "(01/01/2021) (Start)", "", "", "", "", "", ""],
    ["Later Era", "Renamed Song [V2]\n(First Song)", "third", "3:10", "Jan 3, 2021", "Full (HQ)", "", "",
     '<a href="https://pillows.su/f/ddd">ddd</a>'],
])
STEMS = table([
    ["Era", "Name", "Notes", "Length", "Link(s)"],
    ["", "Contract Era", "", "", ""],
    ["", "Instrumentals", "", "", ""],
    ["Contract Era", "Beat 1", "demo", "1:44", '<a href="https://pillows.su/f/ccc">ccc</a>'],
    ["Contract Era", "Second Song [Acapella]", "", "2:00", '<a href="https://pillows.su/f/eee">eee</a>'],
])


def contract_payload() -> dict:
    artist = parse_sheet(MAIN, "Contract Artist")
    artist.tabs.append(TabSection(kind="stems", name="Stems", entries=parse_misc_tab(STEMS, "stems", ["Contract Era"])))
    artist.eras[0].title_art_url = f"leaksheet:art/v2/{'0' * 32}/{'1' * 32}?v=1"
    link_evolutions(artist)
    link_tab_entries(artist)
    body, _etag = serialize_artist(artist)
    return json.loads(body)


def edge_payload() -> dict:
    bare = MiscEntry(name="Bare", source_tab="other")
    artist = Artist(
        name="Edge Artist", slug="edge-artist",
        eras=[Era(name="Edge Era", sections=[Section(songs=[Song(base_name="Hollow", versions=[])])])],
        misc_entries=[bare],
        tabs=[TabSection(kind="other", name="Sparse", entries=[bare])],
    )
    body, _etag = serialize_artist(artist)
    return json.loads(body)


def test_section_notes_and_groups_reach_the_wire():
    sections = contract_payload()["eras"][0]["sections"]
    assert [(s["name"], s["group"], s.get("notes")) for s in sections] == [
        ("Early Takes", "Deluxe Sessions", "(02/02/2002) (Sessions begin)"),
        ("Late Takes", "Deluxe Sessions", "(03/03/2003) (Sessions end)"),
    ]


def test_a_renamed_song_reaches_the_wire_as_one_evolution():
    songs = [s for era in contract_payload()["eras"] for section in era["sections"] for s in section["songs"]]
    assert [(s["base_name"], s["evolution"], s["evolution_order"]) for s in songs] == [
        ("First Song", 0, [0]), ("Second Song", 2, [0]), ("Renamed Song", 0, [1]),
    ]


def test_a_tab_entry_reaches_the_wire_with_the_number_of_its_song():
    entries = contract_payload()["tabs"][0]["entries"]
    assert [(e["name"], e["evolution"]) for e in entries] == [("Beat 1", None), ("Second Song [Acapella]", 2)]


def test_the_payload_keeps_the_ios_hard_decode_contract():
    assert not ios_contract_violations(contract_payload())


def test_the_shared_fixture_matches_the_serializer():
    assert FIXTURE.exists()
    assert json.loads(FIXTURE.read_text()) == contract_payload(), (
        "The /sheet wire format changed. Regenerate the Swift fixture: "
        "uv run python -m tests.parse.test_wire_contract"
    )


def test_edge_payload_is_what_swift_can_decode():
    payload = edge_payload()
    assert payload.get("tracker_stats") is None
    assert payload.get("parse_metadata") is None
    entry = payload["misc_entries"][0]
    assert entry["links"] == []
    assert entry["era_name"] == ""
    assert entry["source_tab"] == "other"
    assert payload["eras"][0]["sections"][0]["songs"][0]["versions"] == []
    assert ios_contract_violations(payload) == ["Song 'Hollow' has no versions"]


def test_the_edge_fixture_matches_the_serializer():
    assert EDGE_FIXTURE.exists()
    assert json.loads(EDGE_FIXTURE.read_text()) == edge_payload(), (
        "Regenerate the Swift fixtures: uv run python -m tests.parse.test_wire_contract"
    )


def test_non_ascii_text_is_served_as_utf8_not_escaped():
    artist = Artist(name="Zoë Ångström", slug="zoe", eras=[])
    body, _etag = serialize_artist(artist)
    assert "Zoë Ångström".encode() in body
    assert b"\\u" not in body


if __name__ == "__main__":
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE.write_text(json.dumps(contract_payload(), ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    EDGE_FIXTURE.write_text(json.dumps(edge_payload(), ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    print(f"wrote {FIXTURE} and {EDGE_FIXTURE}")
