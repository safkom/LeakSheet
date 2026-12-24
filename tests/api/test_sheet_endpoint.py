from __future__ import annotations

import gzip
import json
import time

import pytest

from leaksheet import covers, sheet_routes
import leaksheet.fetcher as fetcher
from leaksheet.fetcher import (
    AccessDeniedError,
    InvalidURLError,
    NetworkError,
    NoTablesError,
    ParseError,
    SignedOutError,
    SourceGoneError,
    _cache_key,
    normalize_url,
    _set_cache,
    _set_cached_parsed,
)
from leaksheet.parser import parse_sheet
from tests.conftest import read_synthetic

URL = "https://docs.google.com/spreadsheets/d/SHEETABC/htmlview"


@pytest.fixture
def artist():
    return parse_sheet(read_synthetic("main_tab"), "SynthWave")


def _populate_cache(url: str, artist, *, age_seconds: float = 0.0) -> str:
    un = normalize_url(url)
    _set_cache(un, "<html></html>", "SynthWave Tracker")
    _set_cached_parsed(un, artist)
    if age_seconds:
        _age_entry(url, age_seconds)
    from leaksheet.fetcher import cached_state
    return cached_state(url)[0]


def _age_entry(url: str, age_seconds: float) -> None:
    meta_path = covers.CACHE_DIR / f"{_cache_key(normalize_url(url))}.meta.json"
    meta = json.loads(meta_path.read_text())
    meta["timestamp"] = meta["parsed_timestamp"] = time.time() - age_seconds
    meta_path.write_text(json.dumps(meta))


def _caching_fetch(artist):
    async def fake_fetch(url, **kwargs):
        _set_cached_parsed(normalize_url(url), artist)
        return artist
    return fake_fetch


class TestCacheMiss:
    def test_miss_calls_fetch_and_returns_artist(self, api_client, artist, monkeypatch):
        async def fake_fetch(url, **kwargs):
            return artist

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        r = api_client.post("/sheet", json={"url": URL})
        assert r.status_code == 200
        assert r.headers["X-Cache-Status"] == "miss"
        assert r.headers["ETag"].startswith('"')
        body = r.json()
        assert body["name"] == "SynthWave"
        assert body["total_songs"] == 4


class TestCacheHitAndValidation:
    def test_hit_serves_cache_without_fetching(self, api_client, artist, monkeypatch):
        async def boom(*a, **k):
            raise AssertionError("must not fetch on a fresh cache hit")

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", boom)
        _populate_cache(URL, artist)
        r = api_client.post("/sheet", json={"url": URL})
        assert r.status_code == 200
        assert r.headers["X-Cache-Status"] == "hit"
        assert r.json()["total_songs"] == 4

    def test_if_none_match_returns_304(self, api_client, artist, monkeypatch):
        async def boom(*a, **k):
            raise AssertionError("must not fetch on a validated 304")

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", boom)
        etag = _populate_cache(URL, artist)
        r = api_client.post(
            "/sheet", json={"url": URL}, headers={"If-None-Match": f'"{etag}"'}
        )
        assert r.status_code == 304
        assert r.headers["X-Cache-Status"] == "validated"

    def test_stale_serves_cache_and_schedules_revalidation(self, api_client, artist, monkeypatch):
        calls: list[str] = []

        async def fake_fetch(url, **kwargs):
            calls.append(url)
            return artist

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        _populate_cache(URL, artist, age_seconds=2 * 3600)
        r = api_client.post("/sheet", json={"url": URL})
        assert r.status_code == 200
        assert r.headers["X-Cache-Status"] == "stale"
        assert calls == [URL]

    def test_stale_revalidation_never_writes_the_callers_name(self, api_client, artist, monkeypatch):
        names: list[str | None] = []

        async def fake_fetch(url, **kwargs):
            names.append(kwargs.get("artist_name"))
            return artist

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        _populate_cache(URL, artist, age_seconds=2 * 3600)
        r = api_client.post("/sheet", json={"url": URL, "artist_name": "pwned"})
        assert r.headers["X-Cache-Status"] == "stale"
        etag = r.headers["ETag"]
        r = api_client.post(
            "/sheet", json={"url": URL, "artist_name": "pwned"}, headers={"If-None-Match": etag}
        )
        assert r.status_code == 304
        assert names == [None, None]


class TestServeStaleWindow:
    DAY = 86400

    def test_two_day_old_entry_is_served_stale_and_revalidated(self, api_client, artist, monkeypatch):
        calls: list[str] = []

        async def fake_fetch(url, **kwargs):
            calls.append(url)
            return artist

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        _populate_cache(URL, artist, age_seconds=2 * self.DAY)
        r = api_client.post("/sheet", json={"url": URL})
        assert r.status_code == 200
        assert r.headers["X-Cache-Status"] == "stale"
        assert r.json()["total_songs"] == 4
        assert calls == [URL]

    def test_matching_etag_at_two_days_gets_304_and_revalidates(self, api_client, artist, monkeypatch):
        calls: list[str] = []

        async def fake_fetch(url, **kwargs):
            calls.append(url)
            return artist

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        etag = _populate_cache(URL, artist, age_seconds=2 * self.DAY)
        r = api_client.post(
            "/sheet", json={"url": URL}, headers={"If-None-Match": f'"{etag}"'}
        )
        assert r.status_code == 304
        assert r.headers["X-Cache-Status"] == "validated"
        assert calls == [URL]

    @pytest.mark.parametrize("with_etag", [False, True])
    def test_eight_day_old_entry_is_a_cold_parse(self, api_client, artist, monkeypatch, with_etag):
        calls: list[str] = []

        async def fake_fetch(url, **kwargs):
            calls.append(url)
            return artist

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        etag = _populate_cache(URL, artist, age_seconds=8 * self.DAY)
        headers = {"If-None-Match": f'"{etag}"'} if with_etag else {}
        r = api_client.post("/sheet", json={"url": URL}, headers=headers)
        assert r.status_code == 200
        assert r.headers["X-Cache-Status"] == "miss"
        assert calls == [URL]

    def test_the_serve_window_is_a_week_and_outlives_the_collapse_guard(self):
        from leaksheet import fetcher

        assert fetcher.SERVE_STALE_TTL == 7 * self.DAY
        assert fetcher.COLLAPSE_GUARD_TTL == self.DAY


class TestRevalidationDropsGoneSources:
    DAY = 86400

    @staticmethod
    def _failing_fetch(monkeypatch, exc):
        async def fake_fetch(url, **kwargs):
            raise exc

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)

    @pytest.mark.parametrize(
        ("exc", "status"),
        [(SourceGoneError("404"), 400), (SignedOutError("sign-in"), 403)],
    )
    @pytest.mark.parametrize("with_etag", [False, True])
    def test_a_gone_source_stops_being_served(
        self, api_client, artist, monkeypatch, exc, status, with_etag
    ):
        from leaksheet.fetcher import cached_state

        self._failing_fetch(monkeypatch, exc)
        etag = _populate_cache(URL, artist, age_seconds=2 * self.DAY)
        headers = {"If-None-Match": f'"{etag}"'} if with_etag else {}
        first = api_client.post("/sheet", json={"url": URL}, headers=headers)
        assert first.status_code in (200, 304)
        assert cached_state(URL)[0] is None
        assert not [p for p in covers.CACHE_DIR.iterdir() if p.suffix != ".lock"]

        second = api_client.post("/sheet", json={"url": URL}, headers=headers)
        assert second.status_code == status

    def test_a_private_google_sheet_is_dropped_through_the_real_fetch(
        self, api_client, artist, monkeypatch
    ):
        import httpx

        from leaksheet import fetcher
        from leaksheet.fetcher import cached_state

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "accounts.google.com":
                return httpx.Response(200, html="<html><body>Sign in</body></html>")
            return httpx.Response(302, headers={"location": "https://accounts.google.com/ServiceLogin"})

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)
        monkeypatch.setattr(fetcher, "_get_sheets_client", lambda: client)
        _populate_cache(URL, artist, age_seconds=2 * self.DAY)

        first = api_client.post("/sheet", json={"url": URL})
        assert first.headers["X-Cache-Status"] == "stale"
        assert cached_state(URL)[0] is None
        assert api_client.post("/sheet", json={"url": URL}).status_code == 403

    def test_a_plain_403_keeps_the_stale_copy(self, api_client, artist, monkeypatch):
        from leaksheet.fetcher import cached_state

        self._failing_fetch(monkeypatch, AccessDeniedError("Access denied (403)"))
        _populate_cache(URL, artist, age_seconds=2 * self.DAY)
        assert api_client.post("/sheet", json={"url": URL}).headers["X-Cache-Status"] == "stale"
        assert cached_state(URL)[0] is not None

    def test_a_failed_drop_does_not_escape_the_background_task(self, artist, monkeypatch):
        import asyncio

        def broken(url):
            raise PermissionError("read-only cache")

        self._failing_fetch(monkeypatch, SourceGoneError("404"))
        monkeypatch.setattr(sheet_routes, "drop_cached_entry", broken)
        asyncio.run(sheet_routes._background_revalidate(URL))

    @pytest.mark.parametrize(
        "exc",
        [
            NetworkError("HTTP 503"),
            NetworkError("HTTP 429"),
            TimeoutError(),
            NoTablesError("no tables"),
            ParseError("zero eras"),
            InvalidURLError("host not allowed for tracker fetching"),
            RuntimeError("bug"),
        ],
    )
    def test_a_transient_failure_keeps_serving_the_stale_copy(
        self, api_client, artist, monkeypatch, exc
    ):
        from leaksheet.fetcher import cached_state

        self._failing_fetch(monkeypatch, exc)
        etag = _populate_cache(URL, artist, age_seconds=2 * self.DAY)
        first = api_client.post("/sheet", json={"url": URL})
        assert first.headers["X-Cache-Status"] == "stale"
        assert cached_state(URL)[0] == etag

        second = api_client.post("/sheet", json={"url": URL})
        assert second.status_code == 200
        assert second.headers["X-Cache-Status"] == "stale"
        assert second.json()["total_songs"] == 4


class TestEmptyTracker:
    NDJSON = {"Accept": "application/x-ndjson, application/json"}

    @staticmethod
    def _empty():
        from leaksheet.models import Artist, Era
        return Artist(name="SynthWave", slug="synthwave", eras=[Era(name="Index", sections=[])])

    def test_an_empty_parse_is_a_404_on_both_responses(self, api_client, monkeypatch):
        async def fake_fetch(url, **kwargs):
            return self._empty()
        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)

        plain = api_client.post("/sheet", json={"url": URL})
        streamed = api_client.post("/sheet", json={"url": URL}, headers=self.NDJSON)
        assert plain.status_code == 404
        assert plain.json()["detail"] == "No songs found in this tracker."
        last = json.loads([line for line in streamed.content.split(b"\n") if line][-1])
        assert last == {"type": "error", "status": 404, "detail": "No songs found in this tracker."}

    def test_a_tracker_with_only_tab_entries_is_served(self, api_client, monkeypatch):
        from leaksheet.models import MiscEntry, TabSection

        async def fake_fetch(url, **kwargs):
            artist = self._empty()
            artist.tabs = [TabSection(kind="misc", name="Misc", entries=[MiscEntry(name="Demo", source_tab="misc")])]
            return artist

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        r = api_client.post("/sheet", json={"url": URL})
        assert r.status_code == 200
        assert r.json()["tabs"][0]["entries"]

    def test_a_loaded_misc_tab_does_not_hide_failed_song_tabs(self, api_client, monkeypatch):
        from leaksheet.models import MiscEntry, TabSection

        async def fake_fetch(url, *, timer, **kwargs):
            timer.tab_loaded("100", False)
            artist = self._empty()
            artist.tabs = [TabSection(kind="misc", name="Misc", entries=[MiscEntry(name="Demo", source_tab="misc")])]
            return artist

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        assert api_client.post("/sheet", json={"url": URL}).status_code == 503

    def test_an_empty_parse_with_failed_tabs_is_a_retryable_503(self, api_client, monkeypatch):
        async def fake_fetch(url, *, timer, **kwargs):
            timer.tab_loaded("100", False)
            return self._empty()
        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)

        r = api_client.post("/sheet", json={"url": URL})
        assert r.status_code == 503
        assert r.json()["detail"] == "This tracker's tabs did not load. Please try again."

    @pytest.mark.parametrize("with_etag", [False, True])
    @pytest.mark.parametrize("age_seconds", [0, 2 * 86400])
    def test_an_empty_entry_on_disk_is_never_served(
        self, api_client, artist, monkeypatch, with_etag, age_seconds
    ):
        from leaksheet.fetcher import cached_state, serialize_artist

        _populate_cache(URL, artist, age_seconds=age_seconds)
        key = _cache_key(normalize_url(URL))
        body, etag = serialize_artist(self._empty())
        (covers.CACHE_DIR / f"{key}.parsed.json").write_bytes(body)
        meta_path = covers.CACHE_DIR / f"{key}.meta.json"
        meta = json.loads(meta_path.read_text())
        meta.update(content_hash=etag, total_versions=0, era_count=1)
        meta_path.write_text(json.dumps(meta))

        async def fake_fetch(url, **kwargs):
            return self._empty()
        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)

        headers = {"If-None-Match": f'"{etag}"'} if with_etag else {}
        r = api_client.post("/sheet", json={"url": URL}, headers=headers)
        assert r.status_code == 404
        assert cached_state(URL)[0] is None


class TestForceRefresh:
    def test_force_refresh_bypasses_fresh_cache(self, api_client, artist, monkeypatch):
        calls: list[str] = []

        async def fake_fetch(url, **kwargs):
            calls.append(url)
            return artist

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        _populate_cache(URL, artist)
        r = api_client.post("/sheet", json={"url": URL, "force_refresh": True})
        assert r.status_code == 200
        assert r.headers["X-Cache-Status"] == "miss"
        assert calls == [URL]


class TestErrorMapping:
    @pytest.mark.parametrize(
        ("exc", "status", "detail"),
        [
            (InvalidURLError("bad"), 400, "Invalid URL: bad"),
            (AccessDeniedError("nope"), 403, "This tracker is private or has been taken down."),
            (NetworkError("down"), 503, "Could not reach the tracker source."),
            (NoTablesError("empty"), 404, "No table data found at that URL."),
            (ValueError("garbage"), 422, "Could not parse this tracker."),
            (TimeoutError(), 503, "This tracker took too long to load. Please try again."),
            (RuntimeError("bug"), 500, "Internal error"),
        ],
    )
    def test_fetch_errors_map_to_http_status(self, api_client, monkeypatch, exc, status, detail):
        async def raiser(url, **kwargs):
            raise exc

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", raiser)
        r = api_client.post("/sheet", json={"url": URL})
        assert (r.status_code, r.json()["detail"]) == (status, detail)


class TestSSRFGuard:
    @pytest.fixture(autouse=True)
    def _no_feed_refresh(self, monkeypatch):
        from leaksheet import config, fetcher
        from leaksheet.config import register_tracker_hosts

        async def _noop():
            register_tracker_hosts([])

        monkeypatch.setattr(config, "_tracker_hosts", set())
        monkeypatch.setattr(config, "_tracker_hosts_at", 0.0)
        monkeypatch.setattr(fetcher, "_refresh_tracker_hosts", _noop)

    @pytest.mark.parametrize("url", [
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8000/admin",
        "http://10.0.0.5/internal",
        "https://evil.example/sheet",
    ])
    def test_disallowed_hosts_are_rejected(self, api_client, url):
        r = api_client.post("/sheet", json={"url": url})
        assert r.status_code == 400
        assert "host not allowed" in r.json()["detail"]

    def test_rejection_happens_before_any_request(self, api_client, monkeypatch):
        from leaksheet import fetcher

        def _boom():
            raise AssertionError("no HTTP client may be built for a blocked host")

        monkeypatch.setattr(fetcher, "_get_sheets_client", _boom)
        r = api_client.post("/sheet", json={"url": "http://169.254.169.254/"})
        assert r.status_code == 400


class TestSerializeOnce:
    def test_miss_serves_the_cached_bytes_and_etag(self, api_client, artist, monkeypatch):
        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", _caching_fetch(artist))
        calls = []
        real = sheet_routes.serialize_artist
        monkeypatch.setattr(sheet_routes, "serialize_artist", lambda a: calls.append(1) or real(a))

        r = api_client.post("/sheet", json={"url": URL})
        assert r.status_code == 200
        assert calls == [], "the miss path serialized again instead of reusing the cache write"

        cached = (covers.CACHE_DIR / f"{_cache_key(normalize_url(URL))}.parsed.json").read_bytes()
        assert r.content == cached
        from leaksheet.fetcher import cached_state
        assert r.headers["ETag"] == f'"{cached_state(URL)[0]}"'

    def test_a_later_hit_carries_the_same_etag(self, api_client, artist, monkeypatch):
        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", _caching_fetch(artist))
        miss = api_client.post("/sheet", json={"url": URL})
        hit = api_client.post("/sheet", json={"url": URL})
        assert hit.headers["X-Cache-Status"] == "hit"
        assert hit.headers["ETag"] == miss.headers["ETag"]

    def test_a_rename_does_not_reuse_the_shared_bytes(self, api_client, artist, monkeypatch):
        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", _caching_fetch(artist))
        r = api_client.post("/sheet", json={"url": URL, "artist_name": "Renamed"})
        assert r.json()["name"] == "Renamed"
        cached = json.loads(
            (covers.CACHE_DIR / f"{_cache_key(normalize_url(URL))}.parsed.json").read_text()
        )
        assert cached["name"] != "Renamed"

    def test_a_refused_cache_write_still_serializes(self, api_client, artist, monkeypatch):
        async def fake_fetch(url, **kwargs):
            return artist
        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        r = api_client.post("/sheet", json={"url": URL})
        assert r.status_code == 200
        assert r.json()["name"] == artist.name


class TestProgressStream:
    NDJSON = {"Accept": "application/x-ndjson, application/json"}

    @staticmethod
    def _lines(response) -> list[bytes]:
        return [line for line in response.content.split(b"\n") if line]

    def test_cold_parse_streams_progress_then_the_artist(self, api_client, artist, monkeypatch):
        async def fake_fetch(url, *, timer, **kwargs):
            timer.report("fetching", "Found 3 tabs — downloading Unreleased")
            timer.report("tabs", "Read Misc", done=1, total=2)
            _set_cached_parsed(normalize_url(url), artist)
            return artist
        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)

        r = api_client.post("/sheet", json={"url": URL}, headers=self.NDJSON)
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("application/x-ndjson")
        assert r.headers["x-accel-buffering"] == "no"

        *events, payload = self._lines(r)
        events = [json.loads(e) for e in events]
        assert events[0] == {"type": "progress", "stage": "fetching",
                             "message": "Found 3 tabs — downloading Unreleased"}
        assert events[1]["done"] == 1
        assert events[1]["total"] == 2
        header = events[-1]
        assert header["type"] == "artist"
        assert header["bytes"] == len(payload)

        cached = (covers.CACHE_DIR / f"{_cache_key(normalize_url(URL))}.parsed.json").read_bytes()
        assert payload == cached
        from leaksheet.fetcher import cached_state
        assert header["etag"] == cached_state(URL)[0]

    def test_failure_ends_the_stream_with_the_json_status_and_message(self, api_client, monkeypatch):
        async def fake_fetch(url, **kwargs):
            raise AccessDeniedError("403 from provider, internal detail")
        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)

        streamed = api_client.post("/sheet", json={"url": URL}, headers=self.NDJSON)
        plain = api_client.post("/sheet", json={"url": URL})
        last = json.loads(self._lines(streamed)[-1])
        assert last == {"type": "error", "status": plain.status_code,
                        "detail": plain.json()["detail"]}
        assert "internal detail" not in streamed.text

    def test_a_cache_hit_stays_plain_json_even_when_a_stream_was_asked_for(
        self, api_client, artist, monkeypatch
    ):
        _populate_cache(URL, artist)
        r = api_client.post("/sheet", json={"url": URL}, headers=self.NDJSON)
        assert r.headers["content-type"].startswith("application/json")
        assert r.headers["X-Cache-Status"] == "hit"

    def test_a_client_that_does_not_ask_gets_plain_json(self, api_client, artist, monkeypatch):
        async def fake_fetch(url, **kwargs):
            return artist
        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        r = api_client.post("/sheet", json={"url": URL})
        assert r.headers["content-type"].startswith("application/json")

    def test_the_stream_is_gzipped_and_still_decodes(self, api_client, artist, monkeypatch):
        async def fake_fetch(url, **kwargs):
            return artist
        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        r = api_client.post(
            "/sheet", json={"url": URL},
            headers={**self.NDJSON, "Accept-Encoding": "gzip"},
        )
        assert r.headers.get("content-encoding") == "gzip"
        assert json.loads(self._lines(r)[-2])["type"] == "artist"

    def test_every_sheet_response_varies_on_accept(self, api_client, artist, monkeypatch):
        async def fake_fetch(url, **kwargs):
            return artist
        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        streamed = api_client.post("/sheet", json={"url": URL, "use_cache": False}, headers=self.NDJSON)
        plain_miss = api_client.post("/sheet", json={"url": URL, "use_cache": False})
        _populate_cache(URL, artist)
        hit = api_client.post("/sheet", json={"url": URL})
        for r in (streamed, plain_miss, hit):
            assert "accept" in [v.strip().lower() for v in r.headers["vary"].split(",")]


class TestOneParsePerTracker:
    def test_concurrent_callers_share_one_fetch(self, artist, monkeypatch):
        import asyncio

        calls: list[str] = []
        release = asyncio.Event()

        async def fake_fetch(url, *, timer, **kwargs):
            calls.append(url)
            timer.report("fetching", "Opening the tracker")
            await release.wait()
            return artist

        async def fake_warm(artist, url):
            return None

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        monkeypatch.setattr(sheet_routes, "warm_era_art", fake_warm)

        async def scenario():
            first_events: list[dict] = []
            second_events: list[dict] = []
            first = asyncio.create_task(sheet_routes._parse_once(
                URL, cache_ttl=3600, use_cache=True, write_cache=True,
                timer=sheet_routes.PhaseTimer(on_progress=first_events.append),
            ))
            await asyncio.sleep(0)
            quitter = asyncio.create_task(sheet_routes._parse_once(
                URL.replace("htmlview", "edit") + "#", cache_ttl=0, use_cache=False, write_cache=False,
            ))
            second = asyncio.create_task(sheet_routes._parse_once(
                URL, cache_ttl=0, use_cache=False, write_cache=True,
                timer=sheet_routes.PhaseTimer(on_progress=second_events.append),
            ))
            await asyncio.sleep(0)
            quitter.cancel()
            release.set()
            (a1, _), (a2, _) = await asyncio.gather(first, second)
            return a1, a2, first_events

        a1, a2, first_events = asyncio.run(scenario())
        assert calls == [URL]
        assert a1 is a2 is artist
        assert first_events == [{"type": "progress", "stage": "fetching", "message": "Opening the tracker"}]
        assert sheet_routes._parses == {}

    def test_other_trackers_and_a_gid_parse_apart(self, artist, monkeypatch):
        import asyncio

        calls: list[str] = []
        release = asyncio.Event()

        async def fake_fetch(url, **kwargs):
            calls.append(url)
            await release.wait()
            return artist

        async def fake_warm(artist, url):
            return None

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        monkeypatch.setattr(sheet_routes, "warm_era_art", fake_warm)
        urls = [URL, URL.replace("SHEETABC", "SHEETXYZ"), URL + "#gid=5"]

        async def scenario():
            tasks = [asyncio.create_task(sheet_routes._parse_once(u, cache_ttl=0, use_cache=False, write_cache=False))
                     for u in urls]
            await asyncio.sleep(0)
            release.set()
            await asyncio.gather(*tasks)

        asyncio.run(scenario())
        assert sorted(calls) == sorted(urls)


class TestDisplayName:
    def test_every_path_serves_the_same_name_and_etag(self, api_client, artist, monkeypatch):
        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", _caching_fetch(artist))
        body = {"url": URL, "artist_name": "Renamed"}
        miss = api_client.post("/sheet", json=body)
        hit = api_client.post("/sheet", json=body)
        assert hit.headers["X-Cache-Status"] == "hit"
        for r in (miss, hit):
            assert (r.json()["name"], r.json()["slug"]) == ("Renamed", "renamed")
        assert hit.headers["ETag"] == miss.headers["ETag"]
        not_modified = api_client.post("/sheet", json=body, headers={"If-None-Match": hit.headers["ETag"]})
        assert not_modified.status_code == 304

    def test_the_renamed_etag_differs_from_the_shared_one(self, api_client, artist, monkeypatch):
        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", _caching_fetch(artist))
        plain = api_client.post("/sheet", json={"url": URL})
        renamed = api_client.post("/sheet", json={"url": URL, "artist_name": "Renamed"})
        assert plain.headers["ETag"] != renamed.headers["ETag"]
        r = api_client.post(
            "/sheet", json={"url": URL, "artist_name": "Renamed"},
            headers={"If-None-Match": plain.headers["ETag"]},
        )
        assert r.status_code == 200
        assert r.json()["name"] == "Renamed"


class TestPackedHit:
    GZIP = {"Accept-Encoding": "gzip"}

    @pytest.fixture
    def packs(self, monkeypatch):
        calls: list[int] = []

        def counting(body: bytes) -> bytes:
            calls.append(len(body))
            return gzip.compress(body)

        monkeypatch.setattr(sheet_routes, "_pack", counting)
        return calls

    @pytest.mark.parametrize("name", [None, "Other Name"])
    def test_a_repeated_hit_reuses_the_compressed_body(self, api_client, artist, packs, name):
        _populate_cache(URL, artist)
        body = {"url": URL, "artist_name": name}
        plain = api_client.post("/sheet", json=body, headers={"Accept-Encoding": "identity"})
        assert "Content-Encoding" not in plain.headers
        assert packs == []
        for _ in range(2):
            r = api_client.post("/sheet", json=body, headers=self.GZIP)
            assert r.headers["Content-Encoding"] == "gzip"
            assert r.headers["Vary"] == "Accept, Accept-Encoding"
            assert r.headers["X-Cache-Status"] == "hit"
            assert r.headers["ETag"] == plain.headers["ETag"]
            assert r.content == plain.content
        assert packs == [len(plain.content)]
        assert "cache_read" in r.headers["Server-Timing"]

    def test_a_client_without_gzip_never_gets_the_packed_body(self, api_client, artist, packs):
        _populate_cache(URL, artist)
        packed = api_client.post("/sheet", json={"url": URL}, headers=self.GZIP)
        del api_client.headers["Accept-Encoding"]
        for headers in ({}, {"Accept-Encoding": "identity"}):
            r = api_client.post("/sheet", json={"url": URL}, headers=headers)
            assert "Content-Encoding" not in r.headers
            assert r.content == packed.content

    def test_a_stale_packed_hit_still_revalidates(self, api_client, artist, packs, monkeypatch):
        _populate_cache(URL, artist)
        api_client.post("/sheet", json={"url": URL}, headers=self.GZIP)
        calls: list[str] = []

        async def fake_fetch(url, **kwargs):
            calls.append(url)
            return artist

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        _age_entry(URL, 2 * 3600)
        r = api_client.post("/sheet", json={"url": URL}, headers=self.GZIP)
        assert r.headers["X-Cache-Status"] == "stale"
        assert calls == [URL]
        assert len(packs) == 1

    def test_a_packed_body_is_not_served_past_the_stale_window(self, api_client, artist, packs, monkeypatch):
        _populate_cache(URL, artist)
        api_client.post("/sheet", json={"url": URL}, headers=self.GZIP)
        _age_entry(URL, 8 * 86400)
        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", _caching_fetch(artist))
        r = api_client.post("/sheet", json={"url": URL}, headers=self.GZIP)
        assert r.headers["X-Cache-Status"] == "miss"

    def test_new_content_and_new_names_never_get_an_old_body(self, api_client, artist, packs):
        _populate_cache(URL, artist)
        for name in ("First", "Second", "First"):
            r = api_client.post("/sheet", json={"url": URL, "artist_name": name}, headers=self.GZIP)
            assert r.json()["name"] == name
        changed = artist.model_copy(update={"name": "Changed"})
        _set_cached_parsed(normalize_url(URL), changed)
        assert api_client.post("/sheet", json={"url": URL}, headers=self.GZIP).json()["name"] == "Changed"

    def test_a_refresh_with_the_same_content_replaces_a_damaged_packed_body(self, api_client, artist, packs):
        _populate_cache(URL, artist)
        api_client.post("/sheet", json={"url": URL}, headers=self.GZIP)
        stored = next(covers.CACHE_DIR.glob("*.packed"))
        stored.write_bytes(stored.read_bytes()[:40])
        _set_cached_parsed(normalize_url(URL), artist)
        assert api_client.post("/sheet", json={"url": URL}, headers=self.GZIP).json()["total_songs"] == 4

    @pytest.mark.parametrize(("length", "status"), [(300, 200), (301, 422)])
    def test_a_caller_cannot_grow_the_cache_with_a_long_name(self, api_client, artist, packs, length, status):
        _populate_cache(URL, artist)
        r = api_client.post("/sheet", json={"url": URL, "artist_name": "n" * length}, headers=self.GZIP)
        assert r.status_code == status

    def test_a_failed_write_still_serves_the_body(self, api_client, artist, packs, monkeypatch):
        def full_disk(*_args):
            raise OSError("disk full")

        _populate_cache(URL, artist)
        monkeypatch.setattr(fetcher, "atomic_write_bytes", full_disk)
        for _ in range(2):
            assert api_client.post("/sheet", json={"url": URL}, headers=self.GZIP).json()["total_songs"] == 4
        assert len(packs) == 2


class TestRevalidationBackoff:
    async def test_a_failed_revalidation_is_not_retried_on_every_stale_hit(self, monkeypatch):
        calls: list[str] = []

        async def failing_fetch(url, **kwargs):
            calls.append(url)
            raise sheet_routes.NetworkError("upstream down")

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", failing_fetch)
        await sheet_routes._background_revalidate(URL)
        await sheet_routes._background_revalidate(URL)
        await sheet_routes._background_revalidate(URL.replace("SHEETABC", "SHEETDEF"))
        assert calls == [URL, URL.replace("SHEETABC", "SHEETDEF")]

        monkeypatch.setitem(sheet_routes._revalidate_backoff, sheet_routes.request_key(URL), time.monotonic() - 1)
        await sheet_routes._background_revalidate(URL)
        assert calls.count(URL) == 2

    async def test_a_refresh_skips_the_stored_copy_and_replaces_it(self, artist, monkeypatch):
        asked = []

        async def fetch(url, *, cache_ttl, use_cache, write_cache, **kwargs):
            asked.append((cache_ttl, use_cache, write_cache))
            return artist

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fetch)
        await sheet_routes._background_revalidate(URL)
        assert asked == [(0, True, True)]

    async def test_an_entry_another_worker_just_refreshed_is_not_parsed_again(self, artist, monkeypatch):
        calls: list[str] = []

        async def fetch(url, **kwargs):
            calls.append(url)
            return artist

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fetch)
        _populate_cache(URL, artist, age_seconds=60)
        await sheet_routes._background_revalidate(URL)
        assert calls == []


class TestInvalidURL:
    @pytest.mark.parametrize("headers", [{}, {"If-None-Match": '"x"'}, {"Accept": "application/x-ndjson"}])
    def test_a_bad_port_is_a_400_on_every_path(self, api_client, headers):
        r = api_client.post("/sheet", json={"url": "https://example.com:99999/"}, headers=headers)
        assert r.status_code == 400


def test_the_rename_splice_matches_a_full_rewrite(artist):
    from leaksheet.fetcher import serialize_artist

    raw, etag = serialize_artist(artist)
    for name in ("Renamed", 'Kanye "Ye" West', "Beyoncé", artist.name):
        body, tagged = sheet_routes._with_display_name(raw, etag, name)
        data = json.loads(body)
        expected = {**json.loads(raw), "name": name, "slug": sheet_routes.slugify(name)}
        assert data == expected
        assert tagged == sheet_routes._display_etag(etag, name)


class TestPartialLoadReachesTheTimingLine:
    @pytest.mark.parametrize("headers,marker", [
        ({}, "status=miss "),
        ({"Accept": "application/x-ndjson"}, "status=miss stream"),
    ])
    def test_sheet_timing_carries_the_failed_tab_count(
        self, api_client, workbook_client, patch_sheets_client, caplog, headers, marker
    ):
        workbook = {
            "100": read_synthetic("main_tab"),
            "200": read_synthetic("misc_tab"),
            "300": read_synthetic("art_tab"),
        }
        names = {"100": "Unreleased", "200": "Misc", "300": "Art"}
        patch_sheets_client(workbook_client(workbook, tab_names=names, fail_gids={"300"}))

        with caplog.at_level("INFO", logger="leaksheet.sheet_routes"):
            r = api_client.post("/sheet", json={"url": URL}, headers=headers)
        assert r.status_code == 200

        lines = [m for m in (rec.getMessage() for rec in caplog.records)
                 if m.startswith("sheet_timing") and marker in m]
        assert len(lines) == 1, caplog.text
        assert "failed_tabs=1/3" in lines[0]


class TestSheetsApiCountReachesTheTimingLine:
    def test_parse_once_carries_the_api_tab_counters(self, monkeypatch):
        import asyncio

        from leaksheet import sheet_routes
        from leaksheet.fetcher import PhaseTimer

        async def fake_fetch(url, *, timer, **_kw):
            timer.api_tabs_asked, timer.api_tabs_served = 3, 2
            return object()

        async def no_warm(*_a, **_kw):
            return None

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        monkeypatch.setattr(sheet_routes, "warm_era_art", no_warm)

        async def run() -> PhaseTimer:
            timer = PhaseTimer()
            _artist, warm = await sheet_routes._parse_once(
                URL, cache_ttl=0, use_cache=False, write_cache=False, timer=timer
            )
            await warm
            return timer

        timer = asyncio.run(run())
        assert "api_tabs=2/3" in timer.log_line()


@pytest.mark.parametrize("accept", ["application/json", "application/x-ndjson"])
@pytest.mark.parametrize("field", ["artist_name", "url"])
def test_a_lone_surrogate_in_the_request_is_not_a_server_error(
    api_client, workbook_client, patch_sheets_client, field, accept
):
    patch_sheets_client(workbook_client({"100": read_synthetic("main_tab")}))
    body = json.dumps({"url": URL, "artist_name": "x"} | {field: (URL if field == "url" else "Nova") + "\ud800"})
    for _ in range(2):
        r = api_client.post(
            "/sheet", content=body, headers={"Accept": accept, "Content-Type": "application/json"}
        )
        assert r.status_code < 500
        assert '"status":500' not in r.text
