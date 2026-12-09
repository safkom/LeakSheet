"""Sheet-cache eviction (fetcher._evict_sheet_cache) over generated cache directories.

It never touches image-cache, pointer, held-lock, shared-state or in-flight temp files, keeps or drops
each entry whole, ends at or under the cap, evicts least-recently-written entries first, and
stops at the first entry that brings the cache under the cap. An idle entry-less lock may go:
_entry_lock re-checks the inode, so two holders never coexist (checked below with eviction racing).
"""

from __future__ import annotations

import fcntl
import os
import threading

from hypothesis import given
from hypothesis import strategies as st

from leaksheet import fetcher

_SUFFIXES = (".html", ".meta.json", ".parsed.json")
# Every other name a module writes into CACHE_DIR (grep CACHE_DIR in leaksheet/).
_PROTECTED = ("img_a1.bin", "img_a1.meta.json", "imgalias_b2.txt", "imgsrc_c3.json",
              "host_health.json", "host_health.lock", "host_health.probe.lock")
# Per file: suffix -> mtime offset in seconds (small so ties happen); per entry: bytes per file.
_ENTRY = st.tuples(st.dictionaries(st.sampled_from(_SUFFIXES), st.integers(0, 50), min_size=1), st.integers(1, 400))
_BASE = 1_700_000_000


@given(st.lists(_ENTRY, max_size=8), st.integers(0, 4000))
def test_eviction_keeps_entries_whole_and_lru(entries, cap):
    cache = fetcher.CACHE_DIR
    cache.mkdir(parents=True, exist_ok=True)
    for path in cache.iterdir():
        path.unlink()
    for i, (files, size) in enumerate(entries):
        for suffix, offset in files.items():
            path = cache / f"{i:064x}{suffix}"
            path.write_bytes(b"x" * size)
            os.utime(path, (_BASE + offset, _BASE + offset))
    for name in _PROTECTED:
        (cache / name).write_bytes(b"p" * 500)
        os.utime(cache / name, (_BASE, _BASE))
    in_flight = cache / f"{0:064x}.parsed.json.tmpq7z1ab8c"  # mkstemp's shape
    in_flight.write_bytes(b"t" * 900)
    held = cache / "imgsrc_c3.meta.lock"
    held.write_bytes(b"")
    os.utime(held, (_BASE, _BASE))

    saved, fetcher._SHEET_CACHE_MAX_BYTES = fetcher._SHEET_CACHE_MAX_BYTES, cap
    try:
        with open(held, "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            fetcher._evict_sheet_cache()
    finally:
        fetcher._SHEET_CACHE_MAX_BYTES = saved

    assert all((cache / name).exists() for name in _PROTECTED)
    assert in_flight.exists() and held.exists()
    kept, gone = [], []
    for i, (files, size) in enumerate(entries):
        present = {s for s in files if (cache / f"{i:064x}{s}").exists()}
        assert present in (set(), set(files)), "an entry was split"
        (kept if present else gone).append((max(files.values()), size * len(files)))  # its last write
    kept_bytes = sum(b for _, b in kept)
    assert kept_bytes <= cap
    if kept and gone:
        assert max(o for o, _ in gone) <= min(o for o, _ in kept)
    if gone:  # the newest evicted entry was needed: without it the cache was still over the cap
        newest = max(o for o, _ in gone)
        assert kept_bytes + max(b for o, b in gone if o == newest) > cap


def test_entry_lock_never_has_two_holders_while_eviction_unlinks_idle_locks():
    fetcher.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key, inside, overlaps = "e" * 64, [0], []
    guard = threading.Lock()

    def worker():
        for _ in range(200):
            with fetcher._entry_lock(key):
                with guard:
                    inside[0] += 1
                    overlaps.append(inside[0])
                with guard:
                    inside[0] -= 1

    def evictor():
        lock = fetcher.CACHE_DIR / f"{key}.meta.lock"
        for _ in range(400):  # the entry has no files, so every pass may unlink its idle lock
            fetcher._remove_idle_lock(lock, float("inf"))

    threads = [threading.Thread(target=worker) for _ in range(3)] + [threading.Thread(target=evictor)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert max(overlaps) == 1


def test_a_waiter_on_an_unlinked_lock_never_enters_beside_the_new_holder(monkeypatch):
    fetcher.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = "f" * 64
    path = fetcher.CACHE_DIR / f"{key}.meta.lock"
    real_flock = fcntl.flock
    opened, c_inside, c_may_leave = threading.Event(), threading.Event(), threading.Event()
    inside, seen = [0], []
    guard = threading.Lock()

    def flock(fd, op):  # B has opened the old file; hold it there until eviction unlinks it and C holds the new one
        if threading.current_thread().name == "B" and not opened.is_set():
            opened.set()
            c_inside.wait(5)
        return real_flock(fd, op)

    def body(name):
        with guard:
            inside[0] += 1
            seen.append((name, inside[0]))
        if name == "C":
            c_inside.set()
            c_may_leave.wait(5)
        with guard:
            inside[0] -= 1

    def holder(name):
        with fetcher._entry_lock(key):
            body(name)

    monkeypatch.setattr(fcntl, "flock", flock)
    b = threading.Thread(target=holder, args=("B",), name="B")
    b.start()
    assert opened.wait(5)
    fetcher._remove_idle_lock(path, float("inf"))
    assert not path.exists()
    c = threading.Thread(target=holder, args=("C",), name="C")
    c.start()
    assert c_inside.wait(5)
    b.join(0.3)  # B now locks the unlinked file; it must not get in while C holds the live one
    c_may_leave.set()
    b.join(5)
    c.join(5)
    assert max(n for _, n in seen) == 1, seen
