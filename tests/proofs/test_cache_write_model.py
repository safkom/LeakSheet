"""Model checks of parsed-cache writes (fetcher._set_cached_parsed and its collapse guard).

The guard promises that a partial parse never replaces a good entry inside the window
(docs/decisions.md::fetcher.py::cache-collapse-guard). Two writers and write sequences are checked here.
"""

from __future__ import annotations

import itertools
import json
import threading

import pytest

from leaksheet import fetcher
from leaksheet.models import Artist, Era, Section, Song, SongVersion

URL = "https://docs.google.com/spreadsheets/d/model-cache/htmlview"


def _artist(versions: int) -> Artist:
    songs = [Song(base_name=f"s{n}", versions=[SongVersion(name=f"s{n}")]) for n in range(versions)]
    return Artist(name="Moon Tape", slug="moon-tape", eras=[Era(name="Glass Era", sections=[Section(songs=songs)])])


def _cached() -> int | None:
    path = fetcher.CACHE_DIR / f"{fetcher._cache_key(URL)}.parsed.json"
    return json.loads(path.read_text())["total_versions"] if path.exists() else None


def _two_writers(first: int, second: int, *, second_checks_first: bool) -> None:
    """Writer B passes its guard check, then writer A writes, then B writes."""
    if not second_checks_first:
        fetcher._set_cached_parsed(URL, _artist(first))
        fetcher._set_cached_parsed(URL, _artist(second))
        return
    checked, wrote = threading.Event(), threading.Event()
    real = fetcher.serialize_artist

    def pausing(artist):
        if artist.total_versions == second and threading.current_thread().name == "B":
            checked.set()
            wrote.wait(5)
        return real(artist)

    fetcher.serialize_artist = pausing
    try:
        b = threading.Thread(target=fetcher._set_cached_parsed, args=(URL, _artist(second)), name="B")
        b.start()
        assert checked.wait(5)
        fetcher._set_cached_parsed(URL, _artist(first))
        wrote.set()
        b.join(5)
    finally:
        fetcher.serialize_artist = real


@pytest.mark.xfail(strict=True, reason="the collapse check runs outside _entry_lock")
@pytest.mark.parametrize("old, good, partial", [(10, 100, 20), (1, 50, 5)])
def test_a_partial_parse_never_lands_over_a_good_one_with_two_writers(old, good, partial):
    fetcher._set_cached_parsed(URL, _artist(old))
    _two_writers(good, partial, second_checks_first=True)
    assert _cached() >= good * fetcher.CACHE_COLLAPSE_RATIO


def test_every_sequential_order_respects_the_guard():
    # Sequential writes over every order of three sizes: the entry never drops below 80% of the last one.
    for sizes in itertools.permutations((100, 85, 20)):
        for path in fetcher.CACHE_DIR.glob("*"):
            path.unlink()
        last = None
        for size in sizes:
            fetcher._set_cached_parsed(URL, _artist(size))
            now = _cached()
            if last is not None:
                assert now >= last * fetcher.CACHE_COLLAPSE_RATIO, sizes
            last = now


@pytest.mark.xfail(strict=True, reason="the guard compares with the last write, not the best in the window")
def test_repeated_partials_cannot_ratchet_a_good_entry_down():
    fetcher._set_cached_parsed(URL, _artist(100))
    for size in (81, 66, 53, 43):  # each at least 80% of the one before
        fetcher._set_cached_parsed(URL, _artist(size))
    assert _cached() >= 100 * fetcher.CACHE_COLLAPSE_RATIO


@pytest.mark.xfail(strict=True, reason="get_cached_parsed_bytes reads meta and body without _entry_lock")
def test_a_reader_never_pairs_new_bytes_with_the_old_hash(monkeypatch):
    fetcher._set_cached_parsed(URL, _artist(10))
    real = fetcher._parsed_timestamp

    def writer_lands_between_the_reads(meta):  # runs after the meta read, before the body read
        monkeypatch.setattr(fetcher, "_parsed_timestamp", real)
        fetcher._set_cached_parsed(URL, _artist(11))
        return real(meta)

    monkeypatch.setattr(fetcher, "_parsed_timestamp", writer_lands_between_the_reads)
    body, etag, _age = fetcher.get_cached_parsed_bytes(URL)
    assert fetcher.content_hash(body) == etag
