from __future__ import annotations

import asyncio
import fcntl
import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from leaksheet import api, sheet_routes, tracker_feed
import leaksheet.fetcher as fetcher
from leaksheet import prewarm
from leaksheet.fetcher import COLLAPSE_GUARD_TTL, normalize_url, _set_cached_parsed
from tests.conftest import read_synthetic
from leaksheet.models import TrackerEntry
from leaksheet.parser import parse_sheet

START = 1_800_000_000.0
A, B, C = (f"https://docs.google.com/spreadsheets/d/{name * 8}/htmlview" for name in "ABC")


@pytest.fixture
def clock(monkeypatch):
    now = [START]
    monkeypatch.setattr(time, "time", lambda: now[0])
    return now


def _cache(url: str) -> None:
    _set_cached_parsed(normalize_url(url), parse_sheet(read_synthetic("main_tab"), "SynthWave"))


def _claims(clock, urls, ticks: int) -> list[str | None]:
    claimed = []
    for _ in range(ticks):
        claimed.append(prewarm.claim_due(urls))
        clock[0] += prewarm.TICK_S
    return claimed


class TestClaimDue:
    def test_missing_trackers_come_first_then_the_oldest(self, clock):
        _cache(C)
        clock[0] += 60
        _cache(A)
        clock[0] += prewarm.REFRESH_AGE_S
        assert _claims(clock, [A, B, C], 4) == [B, C, A, None]

    def test_a_fresh_entry_is_left_alone_until_the_refresh_age(self, clock):
        _cache(A)
        clock[0] += prewarm.REFRESH_AGE_S - 1
        assert prewarm.claim_due([A]) is None
        clock[0] += 1
        assert prewarm.claim_due([A]) == A

    def test_only_one_claim_per_tick_across_workers(self, clock):
        assert prewarm.claim_due([A, B]) == A
        clock[0] += prewarm.TICK_S - 1
        assert prewarm.claim_due([A, B]) is None
        clock[0] += 1
        assert prewarm.claim_due([A, B]) == B

    def test_a_tracker_that_never_loads_waits_a_round_and_starves_nobody(self, clock):
        assert _claims(clock, [A, B, C], 4) == [A, B, C, None]
        clock[0] = START + prewarm.REFRESH_AGE_S
        assert prewarm.claim_due([A, B, C]) == A

    def test_every_popular_tracker_fits_in_one_round(self):
        assert prewarm.MAX_TRACKERS * prewarm.TICK_S < prewarm.REFRESH_AGE_S / 1.5

    def test_a_refresh_lands_inside_the_collapse_guard(self):
        assert prewarm.REFRESH_AGE_S + 2 * prewarm.TICK_S < COLLAPSE_GUARD_TTL

    def test_spellings_of_one_tracker_are_one_claim_and_bad_rows_are_skipped(self, clock):
        edit = A.replace("/htmlview", "/edit?usp=sharing")
        assert _claims(clock, ["https://host:bad/x", A, edit], 2) == [A, None]

    @pytest.mark.parametrize("damage", ["", "{", "[]", '{"a": "x"}'])
    def test_damaged_state_starts_a_new_round(self, clock, damage):
        (fetcher.CACHE_DIR / "prewarm.json").write_text(damage)
        assert prewarm.claim_due([A]) == A

    def test_state_forgets_an_attempt_after_a_round(self, clock):
        _claims(clock, [A, B], 2)
        clock[0] = START + prewarm.REFRESH_AGE_S
        prewarm.claim_due([C])
        assert len(json.loads((fetcher.CACHE_DIR / "prewarm.json").read_text())) == 2

    def test_a_worker_with_a_shorter_list_does_not_erase_the_attempts_of_others(self, clock):
        dead = A
        claims = [prewarm.claim_due([dead])]
        for urls in ([B], [dead, C], [dead]):
            clock[0] += prewarm.TICK_S
            claims.append(prewarm.claim_due(urls))
        assert claims == [dead, B, C, None]

    def test_an_attempt_stamped_in_the_future_does_not_stop_the_rounds(self, clock):
        clock[0] += 365 * 86400
        prewarm.claim_due([A])
        clock[0] = START
        assert prewarm.claim_due([A]) == A

    def test_a_claim_waits_for_the_lock_another_worker_holds(self):
        with open(fetcher.CACHE_DIR / "prewarm.lock", "a") as lock, ThreadPoolExecutor(1) as pool:
            fcntl.flock(lock, fcntl.LOCK_EX)
            claim = pool.submit(prewarm.claim_due, [A])
            with pytest.raises(TimeoutError):
                claim.result(timeout=0.2)
            fcntl.flock(lock, fcntl.LOCK_UN)
            assert claim.result(timeout=5) == A

    def test_clearing_the_cache_starts_a_new_round(self, clock):
        assert prewarm.claim_due([A]) == A
        fetcher.clear_cache()
        assert prewarm.claim_due([A]) == A

    def test_eviction_never_takes_the_state(self, clock, monkeypatch):
        prewarm.claim_due([A])
        monkeypatch.setattr(fetcher, "_SHEET_CACHE_MAX_BYTES", 0)
        fetcher._evict_sheet_cache()
        assert (fetcher.CACHE_DIR / "prewarm.json").exists()


class TestPopular:
    def _listed(self, *urls, best=()):
        return [TrackerEntry(name=url[-20:], url=url, best=url in best) for url in urls]

    def test_best_then_seeds_then_opened_and_nothing_else(self, monkeypatch):
        monkeypatch.setattr(prewarm, "SEED_TRACKERS", [("A", A), ("Delisted", "https://docs.google.com/spreadsheets/d/GONEGONE/htmlview")])
        _cache(B)
        best, unknown = A.replace("A", "D"), A.replace("A", "E")
        assert prewarm.popular(self._listed(unknown, A, B, best, best=[best])) == [best, A, B]

    def test_a_tracker_is_listed_once_by_its_strongest_reason(self, monkeypatch):
        monkeypatch.setattr(prewarm, "SEED_TRACKERS", [("A", A)])
        _cache(A)
        assert prewarm.popular(self._listed(B, A, best=[A])) == [A]

    def test_a_seed_is_found_whatever_tab_the_registry_links(self, monkeypatch):
        monkeypatch.setattr(prewarm, "SEED_TRACKERS", [("A", f"{A}?gid=1#gid=1")])
        listed = f"{A}?gid=2#gid=2"
        assert prewarm.popular(self._listed(listed)) == [listed]

    def test_the_list_stops_at_the_cap(self, monkeypatch):
        urls = [f"https://docs.google.com/spreadsheets/d/SHEET{i:04}/htmlview" for i in range(200)]
        monkeypatch.setattr(prewarm, "SEED_TRACKERS", [(url, url) for url in urls])
        assert prewarm.popular(self._listed(*urls)) == urls[:150]

    def test_one_damaged_entry_does_not_hide_the_others(self, monkeypatch):
        monkeypatch.setattr(prewarm, "SEED_TRACKERS", [])
        _cache(A)
        _cache(B)
        (fetcher.CACHE_DIR / f"{fetcher._cache_key(normalize_url(A))}.meta.json").write_bytes(b"\xff\xfe{}")
        assert prewarm.popular(self._listed(A, B)) == [B]


class TestPrewarmOnce:
    async def test_it_refreshes_one_due_catalogue_tracker(self, clock, monkeypatch):
        refreshed = []

        async def revalidate(url):
            refreshed.append(url)

        tracker_feed._trackers_cache.set("trackers", json.dumps([
            {"name": "A", "url": A, "best": True}, {"name": "B", "url": B, "best": True}, {"name": "C", "url": C},
        ]))
        monkeypatch.setattr(sheet_routes, "_background_revalidate", revalidate)
        for _ in range(4):
            await sheet_routes._prewarm_once()
            clock[0] += prewarm.TICK_S / 2
        assert refreshed == [A, B]

    async def test_a_failing_round_does_not_end_the_loop(self, monkeypatch, caplog):
        sleeps = []

        async def sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) == 3:
                raise asyncio.CancelledError

        async def broken():
            raise OSError("disk full")

        monkeypatch.setattr(sheet_routes.asyncio, "sleep", sleep)
        monkeypatch.setattr(sheet_routes, "_prewarm_once", broken)
        with pytest.raises(asyncio.CancelledError):
            await sheet_routes.prewarm_forever()
        assert sleeps == [prewarm.TICK_S] * 3
        assert "disk full" in caplog.text

    @pytest.mark.parametrize(("value", "runs"), [(None, False), ("0", False), ("1", True)])
    async def test_only_an_opted_in_server_prewarms(self, monkeypatch, value, runs):
        started, cancelled = [], []

        async def forever():
            started.append(1)
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.append(1)
                raise

        monkeypatch.delenv("LEAKSHEET_PREWARM", raising=False)
        if value is not None:
            monkeypatch.setenv("LEAKSHEET_PREWARM", value)
        monkeypatch.setattr(sheet_routes, "prewarm_forever", forever)
        async with api.lifespan(api.app):
            await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert bool(started) is bool(cancelled) is runs
