"""Size-cap eviction for the sheet/parsed file cache (2026-07-20 review).

The image cache has had a 200MB cap for a while; the sheet HTML + parsed-JSON
cache had none — a TrackerHub sweep left ~700MB behind on a 512MB-class box.
Eviction drops the oldest cache entries (grouped by hash stem: .html,
.meta.json, .parsed.json together) until the total is under the cap, and
never touches the img_* files (they have their own eviction).
"""

from __future__ import annotations

import os
import time

import pytest

import leaksheet.fetcher as fetcher


def _make_entry(cache_dir, stem: str, *, size: int, age_s: float) -> None:
    mtime = time.time() - age_s
    for suffix, payload in (
        (".html", b"h" * size),
        (".meta.json", b'{"url": "https://x/%s"}' % stem.encode()),
        (".parsed.json", b"p" * size),
    ):
        p = cache_dir / f"{stem}{suffix}"
        p.write_bytes(payload)
        os.utime(p, (mtime, mtime))


class TestSheetCacheEviction:
    def test_oldest_groups_evicted_first(self, _isolate_cache, monkeypatch):
        cache_dir = _isolate_cache
        _make_entry(cache_dir, "a" * 64, size=600, age_s=3000)   # oldest
        _make_entry(cache_dir, "b" * 64, size=600, age_s=2000)
        _make_entry(cache_dir, "c" * 64, size=600, age_s=1000)   # newest
        # Cap fits roughly two entries (2 * (600+600) bytes + meta).
        monkeypatch.setattr(fetcher, "_SHEET_CACHE_MAX_BYTES", 2600)

        fetcher._evict_sheet_cache()

        assert not (cache_dir / ("a" * 64 + ".html")).exists()
        assert not (cache_dir / ("a" * 64 + ".parsed.json")).exists()
        assert not (cache_dir / ("a" * 64 + ".meta.json")).exists()
        assert (cache_dir / ("b" * 64 + ".html")).exists()
        assert (cache_dir / ("c" * 64 + ".html")).exists()

    def test_groups_evicted_atomically(self, _isolate_cache, monkeypatch):
        cache_dir = _isolate_cache
        _make_entry(cache_dir, "a" * 64, size=1000, age_s=2000)
        _make_entry(cache_dir, "b" * 64, size=1000, age_s=1000)
        monkeypatch.setattr(fetcher, "_SHEET_CACHE_MAX_BYTES", 2500)

        fetcher._evict_sheet_cache()

        # Entry A vanishes wholesale — no orphan meta/parsed files remain.
        assert not list(cache_dir.glob("a" * 64 + "*"))
        assert len(list(cache_dir.glob("b" * 64 + "*"))) == 3

    def test_image_cache_files_untouched(self, _isolate_cache, monkeypatch):
        cache_dir = _isolate_cache
        img = cache_dir / "img_deadbeef.bin"
        img.write_bytes(b"i" * 5000)
        old = time.time() - 99999
        os.utime(img, (old, old))
        _make_entry(cache_dir, "a" * 64, size=1000, age_s=10)
        monkeypatch.setattr(fetcher, "_SHEET_CACHE_MAX_BYTES", 100)

        fetcher._evict_sheet_cache()

        assert img.exists()  # image cache has its own cap/eviction

    def test_under_cap_is_noop(self, _isolate_cache, monkeypatch):
        cache_dir = _isolate_cache
        _make_entry(cache_dir, "a" * 64, size=10, age_s=100)
        monkeypatch.setattr(fetcher, "_SHEET_CACHE_MAX_BYTES", 10_000_000)

        fetcher._evict_sheet_cache()

        assert len(list(cache_dir.glob("a" * 64 + "*"))) == 3

    def test_set_cache_triggers_throttled_eviction(self, _isolate_cache, monkeypatch):
        cache_dir = _isolate_cache
        _make_entry(cache_dir, "a" * 64, size=5000, age_s=5000)
        monkeypatch.setattr(fetcher, "_SHEET_CACHE_MAX_BYTES", 1000)
        monkeypatch.setattr(fetcher, "_last_sheet_evict", 0.0)

        fetcher._set_cache("https://example.test/tracker", "<html></html>", "T")

        # The old oversized entry was evicted by the write hook…
        assert not list(cache_dir.glob("a" * 64 + "*"))
        # …and the throttle timestamp advanced.
        assert fetcher._last_sheet_evict > 0.0


def _touch(path, *, age_s: float) -> None:
    path.write_bytes(b"x")
    mtime = time.time() - age_s
    os.utime(path, (mtime, mtime))


class TestAbandonedFileSweep:
    """Files no size cap ever counted: a killed worker's temp files and cover aliases
    whose token URL no parse has produced in weeks."""

    def test_orphaned_temp_files_are_aged_out(self, _isolate_cache):
        cache_dir = _isolate_cache
        orphan = cache_dir / ("a" * 64 + ".html.tmpAbCdEf12")
        img_orphan = cache_dir / "img_deadbeef.bin.tmpQwErTy34"
        in_flight = cache_dir / ("b" * 64 + ".parsed.json.tmpZxCvBn56")
        _touch(orphan, age_s=2 * 3600)
        _touch(img_orphan, age_s=2 * 3600)
        _touch(in_flight, age_s=5)

        fetcher._evict_sheet_cache()

        assert not orphan.exists()
        assert not img_orphan.exists()
        assert in_flight.exists()

    def test_stale_cover_aliases_are_swept(self, _isolate_cache):
        import leaksheet.api as api

        cache_dir = _isolate_cache
        stale = cache_dir / "imgalias_old.txt"
        live = cache_dir / "imgalias_new.txt"
        _touch(stale, age_s=api._IMAGE_ALIAS_TTL + 60)
        _touch(live, age_s=60)

        api._evict_image_cache()

        assert not stale.exists()
        assert live.exists()


class TestEraOriginalBudget:
    """Era originals cannot be refetched once their token dies; variants can."""

    @staticmethod
    def _put(api, name, size, age_s, original):
        key = f"{name:0<8}"
        api._write_image_cache(key, b"x" * size, "image/png", original=original)
        bin_path, meta = api._image_cache_paths(key)
        t = time.time() - age_s
        os.utime(bin_path, (t, t))
        return bin_path, meta

    def test_pressure_drops_variants_and_keeps_older_originals(self, _isolate_cache, monkeypatch):
        import leaksheet.api as api

        monkeypatch.setattr(api, "_IMAGE_CACHE_MAX_BYTES", 250)
        monkeypatch.setattr(api, "_IMAGE_ORIGINALS_MAX_BYTES", 10_000)
        orig, _ = self._put(api, "a", 200, 1000, True)  # oldest
        var1, _ = self._put(api, "b", 200, 500, False)
        var2, _ = self._put(api, "c", 200, 100, False)

        api._evict_image_cache()

        assert orig.exists()
        assert var2.exists()
        assert not var1.exists()

    def test_originals_only_overflow_is_bounded_oldest_first(self, _isolate_cache, monkeypatch):
        import leaksheet.api as api

        monkeypatch.setattr(api, "_IMAGE_ORIGINALS_MAX_BYTES", 450)
        old, old_meta = self._put(api, "a", 200, 1000, True)
        mid, _ = self._put(api, "b", 200, 500, True)
        new, _ = self._put(api, "c", 200, 100, True)

        api._evict_image_cache()

        assert not old.exists()
        assert not old_meta.exists()
        assert mid.exists()
        assert new.exists()

    def test_expired_originals_are_dropped(self, _isolate_cache, monkeypatch):
        import json

        import leaksheet.api as api

        old, meta = self._put(api, "a", 10, 0, True)
        fresh, _ = self._put(api, "b", 10, 0, True)
        data = json.loads(meta.read_text())
        data["timestamp"] = time.time() - api._IMAGE_CACHE_TTL - 60
        meta.write_text(json.dumps(data))

        api._evict_image_cache()

        assert not old.exists()
        assert not meta.exists()
        assert fresh.exists()

    def test_victim_rewritten_during_scan_is_kept(self, _isolate_cache, monkeypatch):
        import leaksheet.api as api

        monkeypatch.setattr(api, "_IMAGE_CACHE_MAX_BYTES", 100)
        victim, _ = self._put(api, "a", 200, 1000, False)
        real_stat = type(victim).stat
        calls = {"n": 0}

        def stat(self, *a, **k):
            result = real_stat(self, *a, **k)
            if self == victim:
                calls["n"] += 1
                if calls["n"] == 2:  # the re-check: a worker touched it after the scan
                    os.utime(victim, (time.time(), time.time()))
                    return real_stat(self, *a, **k)
            return result

        monkeypatch.setattr(type(victim), "stat", stat)
        api._evict_image_cache()
        assert victim.exists()


class TestSheetEntryFile:
    """Only a sheet entry's own files count toward the cap and are evicted."""

    @pytest.mark.parametrize("name", [
        "img_abc.bin", "imgalias_abc.json", "imgsrc_abc.json", "abc.meta.json.lock", "host_health.json",
    ])
    def test_state_files_are_not_entries(self, _isolate_cache, name):
        path = _isolate_cache / name
        path.write_bytes(b"x")
        assert not fetcher._is_sheet_entry_file(path)

    @pytest.mark.parametrize("name", ["abc.html", "abc.meta.json", "abc.parsed.json", "imagination.html"])
    def test_entry_files_are(self, _isolate_cache, name):
        path = _isolate_cache / name
        path.write_bytes(b"x")
        assert fetcher._is_sheet_entry_file(path)

    def test_a_directory_is_not_an_entry(self, _isolate_cache):
        (_isolate_cache / "abc.html").mkdir()
        assert not fetcher._is_sheet_entry_file(_isolate_cache / "abc.html")
