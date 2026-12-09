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
from leaksheet.models import Artist, Era, MiscEntry, Section, Song, SongVersion, TabSection

URL = "https://docs.google.com/spreadsheets/d/model-cache/htmlview"


def _artist(versions: int, tab_entries: int = 0) -> Artist:
    songs = [Song(base_name=f"s{n}", versions=[SongVersion(name=f"s{n}")]) for n in range(versions)]
    tabs = [TabSection(kind="misc", name="Misc", entries=[MiscEntry(name=f"m{n}", source_tab="misc") for n in range(tab_entries)])]
    return Artist(name="Moon Tape", slug="moon-tape", eras=[Era(name="Glass Era", sections=[Section(songs=songs)])],
                  tabs=tabs if tab_entries else [])


def _cached() -> int | None:
    path = fetcher.CACHE_DIR / f"{fetcher._cache_key(URL)}.parsed.json"
    return json.loads(path.read_text())["total_versions"] if path.exists() else None


def _cached_tab_entries() -> int:
    return fetcher._read_meta(fetcher._cache_key(URL))["tab_entries"]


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


def test_repeated_partials_cannot_ratchet_a_good_entry_down():
    fetcher._set_cached_parsed(URL, _artist(100))
    for size in (81, 66, 53, 43):  # each at least 80% of the one before
        fetcher._set_cached_parsed(URL, _artist(size))
    assert _cached() >= 100 * fetcher.CACHE_COLLAPSE_RATIO


def test_repeated_partial_tab_loads_cannot_ratchet_tab_entries_down():
    fetcher._set_cached_parsed(URL, _artist(10, tab_entries=100))
    for entries in (81, 66, 53, 43):  # songs intact, each tab load a bit more partial
        fetcher._set_cached_parsed(URL, _artist(10, tab_entries=entries), failed_tabs=1)
    assert _cached_tab_entries() >= 100 * fetcher.CACHE_COLLAPSE_RATIO


def test_a_shrink_is_accepted_once_the_window_expires(monkeypatch):
    fetcher._set_cached_parsed(URL, _artist(100))
    fetcher._set_cached_parsed(URL, _artist(81))
    later = fetcher.time.time() + fetcher.COLLAPSE_GUARD_TTL + 1
    monkeypatch.setattr(fetcher.time, "time", lambda: later)
    for size in (66, 50):  # past the window the first write resets the peak; 50 is then a partial of 66
        fetcher._set_cached_parsed(URL, _artist(size))
    assert _cached() == 66


def test_a_reader_never_pairs_new_bytes_with_the_old_hash(monkeypatch):
    fetcher._set_cached_parsed(URL, _artist(10))
    real = fetcher._parsed_timestamp
    writer = threading.Thread(target=fetcher._set_cached_parsed, args=(URL, _artist(11)))

    def writer_lands_between_the_reads(meta):  # runs after the meta read, before the body read
        monkeypatch.setattr(fetcher, "_parsed_timestamp", real)
        writer.start()
        writer.join(1)  # it finishes here unless the reader's lock holds it off
        return real(meta)

    monkeypatch.setattr(fetcher, "_parsed_timestamp", writer_lands_between_the_reads)
    body, etag, _age = fetcher.get_cached_parsed_bytes(URL)
    writer.join(5)
    assert fetcher.content_hash(body) == etag
    assert _cached() == 11  # the writer was delayed, not lost


def test_partial_tab_loads_past_the_short_window_still_cannot_ratchet(monkeypatch):
    fetcher._set_cached_parsed(URL, _artist(100))
    later = fetcher.time.time() + 2 * fetcher.COLLAPSE_GUARD_TTL
    monkeypatch.setattr(fetcher.time, "time", lambda: later)
    for size in (81, 66):  # failed tab loads keep the week-long window, so the peak is still 100
        fetcher._set_cached_parsed(URL, _artist(size), failed_tabs=1)
    assert _cached() == 81


def test_readers_share_the_entry_lock(monkeypatch):
    # A hot tracker's warm hits must not queue behind each other: only a writer excludes them.
    fetcher._set_cached_parsed(URL, _artist(10))
    real = fetcher._parsed_timestamp
    served = []
    second = threading.Thread(target=lambda: served.append(fetcher.get_cached_parsed_bytes(URL)))

    def second_reader_runs_meanwhile(meta):
        monkeypatch.setattr(fetcher, "_parsed_timestamp", real)
        second.start()
        second.join(2)
        return real(meta)

    monkeypatch.setattr(fetcher, "_parsed_timestamp", second_reader_runs_meanwhile)
    assert fetcher.get_cached_parsed_bytes(URL) is not None
    assert served and served[0] is not None  # the second read finished while the first held the lock
    second.join(5)
