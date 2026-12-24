from __future__ import annotations

import glob
import json
import os
from collections.abc import Iterator

import pytest

from leaksheet.parser import parse_sheet
from tests.conftest import SYNTHETIC_DIR, read_synthetic
from tests.quality.invariants import violations

CORPUS_DIR = os.environ.get("LEAKSHEET_CORPUS", ".cache")

SYNTHETIC_TABS = sorted(p.stem for p in SYNTHETIC_DIR.glob("*.html"))


class TestSyntheticInvariants:

    @pytest.mark.parametrize("name", SYNTHETIC_TABS)
    def test_fixture_parses_cleanly(self, name):
        artist = parse_sheet(read_synthetic(name), "SynthWave")
        assert violations(artist) == []

    def test_there_are_fixtures_to_run(self):
        assert len(SYNTHETIC_TABS) >= 8


def _corpus_paths() -> list[str]:
    if not os.path.isdir(CORPUS_DIR):
        return []
    out = []
    for path in sorted(glob.glob(os.path.join(CORPUS_DIR, "*.html"))):
        try:
            if 20_000 < os.path.getsize(path) < 16_000_000:
                out.append(path)
        except OSError:
            continue
    return out


def corpus_tabs() -> "Iterator[tuple[str, str, str]]":
    for path in _corpus_paths():
        meta_path = path.replace(".html", ".meta.json")
        title, url = "?", ""
        if os.path.exists(meta_path):
            try:
                meta = json.load(open(meta_path))
                title, url = meta.get("title", "?"), meta.get("url", "")
            except (OSError, ValueError):
                pass
        try:
            yield open(path, encoding="utf-8", errors="replace").read(), title, url
        except OSError:
            continue


corpus_required = pytest.mark.skipif(
    not _corpus_paths(),
    reason=f"no captured corpus at {CORPUS_DIR} (real tracker HTML is never committed)",
)

_PARSED: "list[tuple[str, object]] | None" = None
_CRASHES: "list[str]" = []


def parsed_corpus() -> "list[tuple[str, object]]":
    global _PARSED
    if _PARSED is None:
        out = []
        for html, title, url in corpus_tabs():
            try:
                out.append((title, parse_sheet(html, title, url or None)))
            except Exception as e:
                _CRASHES.append(f"{title}: {e!r}")
        _PARSED = out
    return _PARSED


@pytest.mark.accuracy
@corpus_required
class TestCorpusInvariants:

    def test_no_sheet_crashes_the_parser(self):
        parsed_corpus()
        assert _CRASHES == [], f"{len(_CRASHES)} sheets crash, e.g. {_CRASHES[:3]}"

    def test_no_relative_art_urls_anywhere(self):
        bad = [
            f"{title}: {era.name} -> {era.art_url}"
            for title, artist in parsed_corpus()
            for era in artist.eras
            if era.art_url and era.art_url.startswith("/")
        ]
        assert bad == [], f"{len(bad)} relative art URLs, e.g. {bad[:3]}"

    def test_row_accounting_holds_on_every_tracker(self):
        from tests.quality.invariants import check_row_accounting
        bad = [
            f"{title}: {v}"
            for title, artist in parsed_corpus()
            for v in check_row_accounting(artist)
        ]
        assert bad == [], f"{len(bad)} row-accounting failures, e.g. {bad[:3]}"

    def test_no_duplicate_era_names(self):
        bad = []
        for title, artist in parsed_corpus():
            names = [e.name for e in artist.eras]
            if len(names) != len(set(names)):
                dupes = {n for n in names if names.count(n) > 1}
                bad.append(f"{title}: {sorted(dupes)[:3]}")
        assert bad == [], f"{len(bad)} trackers with duplicate era names, e.g. {bad[:3]}"

    def test_ratings_are_within_range(self):
        from tests.quality.invariants import check_field_sanity
        bad = [
            f"{title}: {v}"
            for title, artist in parsed_corpus()
            for v in check_field_sanity(artist)
            if "rating" in v
        ]
        assert bad == [], f"{len(bad)} rating violations, e.g. {bad[:3]}"

    def test_parsing_never_raises(self):
        bad = []
        for html, title, url in corpus_tabs():
            try:
                parse_sheet(html, title, url or None)
            except Exception as exc:
                bad.append(f"{title}: {type(exc).__name__}: {exc}")
        assert bad == [], f"{len(bad)} trackers raised, e.g. {bad[:3]}"


class TestNameHygieneInvariant:
    def test_flags_each_defect(self):
        from leaksheet.models import Artist, Era, Section, Song, SongVersion
        from tests.quality.invariants import check_name_hygiene, ios_contract_violations

        songs = [
            Song(base_name="", versions=[SongVersion(name="")]),
            Song(base_name="🏆 Left (open", versions=[SongVersion(name="x", featuring="A (B")]),
            Song(base_name="Dup", song_key="dup", versions=[SongVersion(name="Dup")]),
            Song(base_name="Dup", song_key="dup", versions=[SongVersion(name="Dup")]),
        ]
        artist = Artist(name="X", slug="x", eras=[Era(name="E", sections=[Section(songs=songs)])])
        found = " | ".join(check_name_hygiene(artist))
        for needle in ("empty name", "badge emoji", "unbalanced brackets in name",
                       "unbalanced brackets in featuring", "duplicate song_key"):
            assert needle in found
        payload = {"name": "X", "slug": "x", "eras": [{"name": "E", "sections": [
            {"name": "", "songs": [{"base_name": "", "song_key": "k", "versions": [{"name": ""}]}]}]}]}
        assert len(ios_contract_violations(payload)) == 2
