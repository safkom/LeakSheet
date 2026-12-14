from __future__ import annotations

from leaksheet.parser import parse_misc_tab, parse_sheet
from tests.conftest import read_synthetic
from tests.quality.invariants import ios_contract_violations


def _check_artist_payload(payload: dict) -> None:
    assert not ios_contract_violations(payload)


class TestIOSHardDecodeContract:
    def test_main_tab_payload(self):
        artist = parse_sheet(read_synthetic("main_tab"), "SynthWave")
        _check_artist_payload(artist.model_dump())

    def test_travis_style_payload(self):
        artist = parse_sheet(read_synthetic("travis_style"), "Astro")
        _check_artist_payload(artist.model_dump())

    def test_payload_with_misc_entries(self):
        artist = parse_sheet(read_synthetic("main_tab"), "SynthWave")
        artist.misc_entries.extend(parse_misc_tab(read_synthetic("misc_tab"), "misc"))
        _check_artist_payload(artist.model_dump())

    def test_degenerate_payload(self):
        artist = parse_sheet("", "Nobody")
        _check_artist_payload(artist.model_dump())
