from __future__ import annotations

import asyncio
import io
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from leaksheet import covers, http_helpers, sheet_routes
import leaksheet.fetcher as fetcher
from leaksheet.api import app
from leaksheet.models import Artist, Era, Section, Song, SongVersion

TRACKER = "https://yetracker.net/"


def _png(width: int = 400, height: int = 400) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (200, 30, 30)).save(buf, format="PNG")
    return buf.getvalue()


def _cover(token: str) -> str:
    return f"https://docs.google.com/sheets-images-rt/{token}=w340-h339"


class _Response:
    def __init__(self, url: str, content: bytes, status: int):
        self.url = url
        self.status_code = status
        self.headers = {"content-type": "image/png" if status == 200 else "text/html"}
        self._content = content

    async def aiter_bytes(self):
        yield self._content

    async def aclose(self):
        pass


class _Google:
    def __init__(self):
        self.alive: set[str] = set()
        self.requested: list[str] = []
        self.content: dict[str, bytes] = {}

    def build_request(self, method, url, headers=None):
        return SimpleNamespace(url=url)

    async def send(self, request, stream=False):
        self.requested.append(request.url)
        ok = request.url in self.alive
        body = self.content.get(request.url, _png()) if ok else b""
        return _Response(request.url, body, 200 if ok else 403)


@pytest.fixture
def google(monkeypatch, tmp_path):
    fake = _Google()
    monkeypatch.setattr(covers, "_get_proxy_client", lambda: fake)
    monkeypatch.setattr(covers, "CACHE_DIR", tmp_path)
    return fake


def _artist(*covers: tuple[str, str]) -> Artist:
    songs = [Song(base_name="Intro", versions=[SongVersion(name="Intro")])]
    return Artist(
        name="Ye", slug="ye",
        eras=[Era(name=n, art_url=u, sections=[Section(songs=songs)]) for n, u in covers],
    )


class TestWarmEraArt:
    def test_a_cover_still_loads_after_its_token_expires(self, google):
        url = _cover("fresh")
        google.alive.add(url)
        asyncio.run(covers.warm_era_art(_artist(("Donda", url)), TRACKER))

        google.alive.clear()
        google.requested.clear()
        r = TestClient(app).get("/image-proxy", params={"url": url, "w": 320})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("image/")
        assert google.requested == []

    def test_a_dead_token_reuses_the_last_good_cover_for_that_era(self, google):
        first = _cover("parse1")
        google.alive.add(first)
        asyncio.run(covers.warm_era_art(_artist(("Donda", first)), TRACKER))

        stale = _cover("parse2-stale")
        asyncio.run(covers.warm_era_art(_artist(("Donda", stale)), TRACKER))

        r = TestClient(app).get("/image-proxy", params={"url": stale})
        assert r.status_code == 200
        assert r.content == _png()

    def test_an_era_never_fetched_successfully_still_falls_through_upstream(self, google):
        stale = _cover("never-good")
        asyncio.run(covers.warm_era_art(_artist(("Yandhi", stale)), TRACKER))
        r = TestClient(app).get("/image-proxy", params={"url": stale, "w": 320})
        assert r.status_code == 404

    def test_covers_from_another_tracker_are_not_borrowed(self, google):
        good = _cover("other-tracker")
        google.alive.add(good)
        asyncio.run(covers.warm_era_art(_artist(("Donda", good)), "https://example-tracker.net/"))

        stale = _cover("ye-stale")
        asyncio.run(covers.warm_era_art(_artist(("Donda", stale)), TRACKER))
        r = TestClient(app).get("/image-proxy", params={"url": stale})
        assert r.status_code == 404

    def test_a_rewarm_marks_the_current_cover_recently_used(self, google):
        import os

        url = _cover("stable")
        google.alive.add(url)
        asyncio.run(covers.warm_era_art(_artist(("Donda", url)), TRACKER))
        bin_path, _meta = covers._image_cache_paths(
            covers.image_cache_key(covers.era_art_base(TRACKER, "Donda"), None)
        )
        os.utime(bin_path, (1, 1))

        asyncio.run(covers.warm_era_art(_artist(("Donda", url)), TRACKER))
        assert bin_path.stat().st_mtime > 1

    def test_a_changed_cover_replaces_the_slot_and_its_thumbnails(self, google):
        first, second = _cover("old-art"), _cover("new-art")
        google.alive.add(first)
        google.content[first] = _drawn(1, 400)
        asyncio.run(covers.warm_era_art(_artist(("Yandhi", first)), TRACKER))
        base = covers.era_art_base(TRACKER, "Yandhi")
        covers._write_image_cache(covers.image_cache_key(base, 320), _png(320, 320), "image/png")

        google.alive = {second}
        google.content[second] = _drawn(2, 300)
        asyncio.run(covers.warm_era_art(_artist(("Yandhi", second)), TRACKER))

        assert covers._read_image_cache(covers.image_cache_key(base, None))[0] == _drawn(2, 300)
        assert covers._read_image_cache(covers.image_cache_key(base, 320)) is None

    def test_a_warmed_original_is_flagged_for_the_originals_budget(self, google):
        import json

        url = _cover("flagged")
        google.alive.add(url)
        asyncio.run(covers.warm_era_art(_artist(("Donda", url)), TRACKER))
        key = covers.image_cache_key(covers.era_art_base(TRACKER, "Donda"), None)
        _bin, meta = covers._image_cache_paths(key)
        assert json.loads(meta.read_text())["original"] is True

    def test_an_unresizable_oversize_original_is_not_stored_and_keeps_the_old_copy(self, google):
        first, huge = _cover("good"), _cover("giant")
        google.alive.add(first)
        google.content[first] = _drawn(1, 400)
        asyncio.run(covers.warm_era_art(_artist(("Donda", first)), TRACKER))
        google.alive = {huge}
        google.content[huge] = _drawn(1, 400) + b"0" * (16 * 1024 * 1024)
        asyncio.run(covers.warm_era_art(_artist(("Donda", huge)), TRACKER))
        key = covers.image_cache_key(covers.era_art_base(TRACKER, "Donda"), None)
        assert covers._read_image_cache(key)[0] == _drawn(1, 400)

    def test_an_unchanged_small_cover_is_byte_equal_across_warms(self, google):
        url = _cover("steady")
        google.alive.add(url)
        google.content[url] = _drawn(2, 900)
        key = covers.image_cache_key(covers.era_art_base(TRACKER, "Donda"), None)
        asyncio.run(covers.warm_era_art(_artist(("Donda", url)), TRACKER))
        before = covers._read_image_cache(key)
        asyncio.run(covers.warm_era_art(_artist(("Donda", url)), TRACKER))
        assert covers._read_image_cache(key)[:2] == before[:2] == (_drawn(2, 900), "image/png")

    def test_an_alpha_png_stays_png_when_capped(self, google):
        import io

        buf = io.BytesIO()
        Image.new("RGBA", (2400, 2400), (10, 20, 30, 128)).save(buf, format="PNG")
        url = _cover("alpha")
        google.alive.add(url)
        google.content[url] = buf.getvalue()
        asyncio.run(covers.warm_era_art(_artist(("Donda", url)), TRACKER))
        key = covers.image_cache_key(covers.era_art_base(TRACKER, "Donda"), None)
        data, ct, _ = covers._read_image_cache(key)
        img = Image.open(io.BytesIO(data))
        assert (ct, img.format, img.width) == ("image/png", "PNG", 1600)

    def test_overlapping_warms_both_store_their_covers(self, google):
        donda, yandhi = _cover("donda"), _cover("yandhi")
        google.alive.update({donda, yandhi})

        async def both():
            await asyncio.gather(
                covers.warm_era_art(_artist(("Donda", donda)), TRACKER),
                covers.warm_era_art(_artist(("Yandhi", yandhi)), TRACKER),
            )

        asyncio.run(both())
        for era in ("Donda", "Yandhi"):
            key = covers.image_cache_key(covers.era_art_base(TRACKER, era), None)
            assert covers._read_image_cache(key), era


class TestImageProxyReads:
    def test_a_thumbnail_hit_never_reads_the_original(self, google, monkeypatch):
        url = _cover("thumb")
        google.alive.add(url)
        asyncio.run(covers.warm_era_art(_artist(("Donda", url)), TRACKER))
        covers._write_image_cache(
            covers.image_cache_key(covers.era_art_base(TRACKER, "Donda"), 320),
            _png(320, 320), "image/png",
        )
        client = TestClient(app)

        reads: list[str] = []
        real_read = covers._read_image_cache
        monkeypatch.setattr(covers, "_read_image_cache", lambda key: reads.append(key) or real_read(key))
        r = client.get("/image-proxy", params={"url": url, "w": 320})
        assert r.headers["x-cache-status"] == "hit"
        assert reads == [covers.image_cache_key(covers.era_art_base(TRACKER, "Donda"), 320)]


class TestWarmRunsAfterEveryServerParse:
    def _record(self, monkeypatch) -> list[str]:
        calls: list[str] = []

        def fake_warm(artist, tracker_url):
            calls.append(tracker_url)
            return asyncio.sleep(0)

        monkeypatch.setattr(sheet_routes, "warm_era_art", fake_warm)
        return calls

    def test_a_cold_parse_warms_its_covers(self, monkeypatch, tmp_path):
        calls = self._record(monkeypatch)
        monkeypatch.setattr(covers, "CACHE_DIR", tmp_path)

        async def fake_fetch(url, **kwargs):
            return _artist(("Donda", _cover("x")))

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        r = TestClient(app).post("/sheet", json={"url": TRACKER, "use_cache": False})
        assert r.status_code == 200
        assert calls == [TRACKER]

    def test_a_background_revalidation_warms_its_covers(self, monkeypatch):
        calls = self._record(monkeypatch)

        async def fake_fetch(url, **kwargs):
            return _artist(("Donda", _cover("x")))

        monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fake_fetch)
        asyncio.run(sheet_routes._background_revalidate(TRACKER))
        assert calls == [TRACKER]


class TestStableCoverKeying:
    @staticmethod
    def _covers(tmp_path):
        return sorted(p.name for p in tmp_path.glob("img_*.bin"))

    def test_a_reparse_reuses_one_entry_instead_of_minting_another(self, google, tmp_path):
        first, second = _cover("hour1"), _cover("hour2")
        google.alive.add(first)
        asyncio.run(covers.warm_era_art(_artist(("Donda", first)), TRACKER))
        assert len(self._covers(tmp_path)) == 1

        google.alive.clear()
        google.alive.add(second)
        asyncio.run(covers.warm_era_art(_artist(("Donda", second)), TRACKER))
        assert len(self._covers(tmp_path)) == 1, "a reparse must not add a second entry"

    def test_a_client_holding_last_hours_url_still_gets_the_cover(self, google):
        old_url, new_url = _cover("payload-the-client-cached"), _cover("current-parse")
        google.alive.add(old_url)
        asyncio.run(covers.warm_era_art(_artist(("Donda", old_url)), TRACKER))

        google.alive.clear()
        google.alive.add(new_url)
        asyncio.run(covers.warm_era_art(_artist(("Donda", new_url)), TRACKER))
        google.alive.clear()
        google.requested.clear()

        r = TestClient(app).get("/image-proxy", params={"url": old_url, "w": 320})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("image/")
        assert google.requested == [], "must be served from the slot, not upstream"

    def test_the_thumbnail_survives_a_reparse_too(self, google):
        first, second = _cover("t1"), _cover("t2")
        google.alive.add(first)
        asyncio.run(covers.warm_era_art(_artist(("Donda", first)), TRACKER))
        covers._write_image_cache(
            covers.image_cache_key(covers.era_art_base(TRACKER, "Donda"), 320),
            _png(320, 320), "image/png",
        )

        google.alive.clear()
        google.alive.add(second)
        asyncio.run(covers.warm_era_art(_artist(("Donda", second)), TRACKER))
        google.requested.clear()

        r = TestClient(app).get("/image-proxy", params={"url": second, "w": 320})
        assert r.status_code == 200
        assert r.headers["x-cache-status"] == "hit"
        assert google.requested == []

    def test_an_unwarmed_url_is_unaffected(self, google):
        url = _cover("never-warmed")
        google.alive.add(url)
        r = TestClient(app).get("/image-proxy", params={"url": url})
        assert r.status_code == 200
        assert google.requested == [url]

    def test_two_eras_of_one_tracker_get_different_slots(self, google):
        assert covers.era_art_base(TRACKER, "Donda") != covers.era_art_base(TRACKER, "Yandhi")

    def test_the_same_era_name_under_two_trackers_does_not_collide(self, google):
        assert covers.era_art_base(TRACKER, "Donda") != covers.era_art_base("https://other/", "Donda")

    def test_a_corrupt_alias_is_ignored_rather_than_used_as_a_key(self, google, tmp_path):
        url = _cover("corrupt")
        covers._write_image_alias(url, "leaksheet:art/aa/bb")
        covers._image_alias_path(url).write_text("../../etc/passwd")
        assert covers._read_image_alias(url) is None


def _drawn(seed: int, size: int, fmt: str = "PNG") -> bytes:
    from PIL import ImageDraw

    img = Image.new("RGB", (400, 400), (30, 30, 30))
    draw = ImageDraw.Draw(img)
    for i in range(5):
        x, y = (seed * 97 + i * 71) % 300, (seed * 53 + i * 131) % 300
        draw.ellipse((x, y, x + 100, y + 100), fill=((seed * 60 + i * 40) % 255, 200, 90))
    buf = io.BytesIO()
    img.resize((size, size)).save(buf, format=fmt)
    return buf.getvalue()


class TestSlotKeysInThePayload:
    def test_a_slot_key_serves_the_warmed_cover(self, google):
        url = _cover("live")
        google.alive.add(url)
        asyncio.run(covers.warm_era_art(_artist(("Donda", url)), TRACKER))
        google.requested.clear()
        key = covers.era_art_base(TRACKER, "Donda") + "?v=1"
        r = TestClient(app).get("/image-proxy", params={"url": key, "w": 320})
        assert r.status_code == 200
        assert google.requested == []

    def test_a_cold_slot_is_filled_from_its_source(self, google):
        url = _cover("source")
        google.alive.add(url)
        artist = _artist(("Donda", url))
        fetcher._finalize(artist, TRACKER)
        key = artist.eras[0].art_url
        assert key == covers.era_art_base(TRACKER, "Donda") + "?v=1"

        client = TestClient(app)
        assert client.get("/image-proxy", params={"url": key, "w": 320}).status_code == 200
        assert google.requested == [url]
        google.alive.clear()
        google.requested.clear()
        assert client.get("/image-proxy", params={"url": key, "w": 640}).status_code == 200
        assert google.requested == []

    def test_a_dead_token_is_logged_at_info(self, google, caplog):
        import logging

        with caplog.at_level(logging.INFO):
            TestClient(app).get("/image-proxy", params={"url": _cover("dead"), "w": 320})
        assert any("cover token" in r.getMessage() for r in caplog.records)

    def test_a_cold_slot_stores_its_original_off_the_request_path(self, google, monkeypatch):
        url = _cover("source")
        google.alive.add(url)
        artist = _artist(("Donda", url))
        fetcher._finalize(artist, TRACKER)
        spawned = []
        real = http_helpers.spawn_detached
        monkeypatch.setattr(covers, "spawn_detached", lambda coro: spawned.append(coro.__name__) or real(coro))

        r = TestClient(app).get("/image-proxy", params={"url": artist.eras[0].art_url, "w": 320})
        assert r.status_code == 200
        assert spawned == ["_store_slot_original"]

    def test_a_late_slot_fill_never_overwrites_a_warmed_original(self, google):
        key = covers.image_cache_key("leaksheet:art/v2/" + "a" * 32 + "/" + "b" * 32, None)
        warmed = _png(800, 800)
        covers._write_image_cache(key, warmed, "image/png", original=True)
        asyncio.run(covers._store_slot_original(
            "leaksheet:art/v2/" + "a" * 32 + "/" + "b" * 32, _png(100, 100), "image/png"
        ))
        assert covers._read_image_cache(key)[0] == warmed

    def test_an_unknown_slot_is_404(self, google):
        key = "leaksheet:art/v2/" + "a" * 32 + "/" + "b" * 32
        assert TestClient(app).get("/image-proxy", params={"url": key}).status_code == 404

    @pytest.mark.parametrize("key", ["leaksheet:art/v2/../../etc", "leaksheet:art/v1/aa/bb"])
    def test_a_malformed_slot_key_is_400(self, google, key):
        assert TestClient(app).get("/image-proxy", params={"url": key}).status_code == 400

    def test_a_new_picture_bumps_the_version_the_next_payload_carries(self, google):
        a, b = _cover("pic-a"), _cover("pic-b")
        google.alive = {a, b}
        google.content[a], google.content[b] = _drawn(1, 340), _drawn(2, 340)

        first = _artist(("Donda", a))
        fetcher._finalize(first, TRACKER)
        asyncio.run(covers.warm_era_art(first, TRACKER))
        second = _artist(("Donda", b))
        fetcher._finalize(second, TRACKER)
        assert second.eras[0].art_url.endswith("?v=1")
        asyncio.run(covers.warm_era_art(second, TRACKER))

        third = _artist(("Donda", b))
        fetcher._finalize(third, TRACKER)
        assert third.eras[0].art_url.endswith("?v=2")

    def test_the_same_picture_under_a_new_token_keeps_the_version(self, google):
        a, b = _cover("same-1"), _cover("same-2")
        google.alive = {a, b}
        google.content[a] = google.content[b] = _drawn(1, 340)
        for url in (a, b, b):
            artist = _artist(("Donda", url))
            fetcher._finalize(artist, TRACKER)
            asyncio.run(covers.warm_era_art(artist, TRACKER))
        assert artist.eras[0].art_url.endswith("?v=1")


class TestArtTabUpgrade:
    def test_only_a_matching_art_tab_cover_is_stored(self, google):
        main = {"A": _cover("main-a"), "B": _cover("main-b"), "C": _cover("main-c")}
        tab = {"A": _cover("tab-a"), "B": _cover("tab-b"), "C": _cover("tab-c")}
        google.content.update({
            main["A"]: _drawn(1, 102, "JPEG"), tab["A"]: _drawn(1, 340),
            main["B"]: _drawn(2, 102, "JPEG"), tab["B"]: _drawn(3, 340),
            main["C"]: _drawn(4, 102, "JPEG"),
        })
        google.alive = {main["A"], main["B"], main["C"], tab["A"], tab["B"]}
        artist = _artist(*main.items())
        artist._art_candidates = dict(tab)
        asyncio.run(covers.warm_era_art(artist, TRACKER))

        stored = {
            era: covers._read_image_cache(covers.image_cache_key(covers.era_art_base(TRACKER, era), None))[0]
            for era in "ABC"
        }
        assert stored == {"A": _drawn(1, 340), "B": _drawn(2, 102, "JPEG"), "C": _drawn(4, 102, "JPEG")}

    def test_a_same_hash_picture_of_another_shape_is_not_an_upgrade(self, google):
        main, tab = _cover("logo"), _cover("square")
        google.content.update({main: _png(1600, 398), tab: _png(1600, 1600)})
        google.alive = {main, tab}
        artist = _artist(("Narcissist", main))
        artist._art_candidates = {"Narcissist": tab}
        asyncio.run(covers.warm_era_art(artist, TRACKER))
        key = covers.image_cache_key(covers.era_art_base(TRACKER, "Narcissist"), None)
        assert covers._read_image_cache(key)[0] == _png(1600, 398)

    def test_a_rewarm_decodes_each_image_once_for_its_fingerprint(self, google, monkeypatch):
        main, tab = _cover("main"), _cover("tab")
        google.content.update({main: _drawn(1, 102, "JPEG"), tab: _drawn(1, 340)})
        google.alive = {main}
        asyncio.run(covers.warm_era_art(_artist(("Donda", main)), TRACKER))

        google.content[main] = _drawn(1, 200, "JPEG")
        google.alive = {main, tab}
        calls = []
        real = covers._dhash
        monkeypatch.setattr(covers, "_dhash", lambda data, *a: calls.append(1) or real(data, *a))
        artist = _artist(("Donda", main))
        artist._art_candidates = {"Donda": tab}
        asyncio.run(covers.warm_era_art(artist, TRACKER))
        assert len(calls) == 3

    def test_a_failed_art_tab_download_keeps_the_upgraded_cover(self, google):
        main, tab = _cover("main"), _cover("tab")
        google.content.update({main: _drawn(1, 102, "JPEG"), tab: _drawn(1, 340)})
        google.alive = {main, tab}
        first = _artist(("Donda", main))
        first._art_candidates = {"Donda": tab}
        asyncio.run(covers.warm_era_art(first, TRACKER))

        google.alive = {main}
        second = _artist(("Donda", main))
        second._art_candidates = {"Donda": tab}
        asyncio.run(covers.warm_era_art(second, TRACKER))
        key = covers.image_cache_key(covers.era_art_base(TRACKER, "Donda"), None)
        assert covers._read_image_cache(key)[0] == _drawn(1, 340)


class TestFullSizeCovers:
    def test_the_url_asks_for_1600_px_and_keeps_host_and_path(self):
        url = "https://docs.google.com/sheets-images-rt/AbC-d_9=w130-h136"
        assert covers._full_size_cover_url(url) == "https://docs.google.com/sheets-images-rt/AbC-d_9=w1600"

    @pytest.mark.parametrize("url", [
        "https://lh7-rt.googleusercontent.com/sheetsz/AbC=w130-h136",
        "https://tracker.example.test/art.png",
        "https://docs.google.com/spreadsheets/d/x/htmlview=w130",
    ])
    def test_other_urls_are_left_alone(self, url):
        assert covers._full_size_cover_url(url) == url

    def test_the_full_size_copy_is_stored(self, google):
        thumb = _cover("tok")
        full = covers._full_size_cover_url(thumb)
        google.alive = {thumb, full}
        google.content.update({thumb: _drawn(1, 102, "JPEG"), full: _drawn(1, 800)})
        asyncio.run(covers.warm_era_art(_artist(("Donda", thumb)), TRACKER))
        key = covers.image_cache_key(covers.era_art_base(TRACKER, "Donda"), None)
        assert covers._read_image_cache(key)[0] == _drawn(1, 800)

    def test_a_failed_full_size_download_never_downgrades_the_stored_copy(self, google):
        thumb = _cover("tok")
        full = covers._full_size_cover_url(thumb)
        google.alive = {thumb, full}
        google.content.update({thumb: _drawn(1, 102, "JPEG"), full: _drawn(1, 800)})
        asyncio.run(covers.warm_era_art(_artist(("Donda", thumb)), TRACKER))

        google.alive = {thumb}
        asyncio.run(covers.warm_era_art(_artist(("Donda", thumb)), TRACKER))
        key = covers.image_cache_key(covers.era_art_base(TRACKER, "Donda"), None)
        assert covers._read_image_cache(key)[0] == _drawn(1, 800)

    def test_a_sharper_copy_bumps_the_slot_version(self, google):
        from leaksheet.fetcher import read_art_pointer
        thumb = _cover("tok")
        full = covers._full_size_cover_url(thumb)
        google.alive = {thumb}
        google.content.update({thumb: _drawn(1, 102, "JPEG"), full: _drawn(1, 800)})
        asyncio.run(covers.warm_era_art(_artist(("Donda", thumb)), TRACKER))
        base = covers.era_art_base(TRACKER, "Donda")
        before = read_art_pointer(base)

        google.alive = {thumb, full}
        asyncio.run(covers.warm_era_art(_artist(("Donda", thumb)), TRACKER))
        assert read_art_pointer(base) != before


def test_one_cover_that_fails_to_store_does_not_fail_the_warm(monkeypatch):
    warmed: list[str] = []

    async def warm(self, era_name, url):
        if era_name == "Bad":
            raise OSError("disk full")
        warmed.append(era_name)

    monkeypatch.setattr(covers._EraArtWarm, "warm", warm)
    asyncio.run(covers.warm_era_art(_artist(("Bad", _cover("a")), ("Good", _cover("b"))), TRACKER))
    assert warmed == ["Good"]


class TestTitleArt:
    @pytest.fixture
    def warmed(self, google, monkeypatch, tmp_path):
        monkeypatch.setattr(fetcher, "CACHE_DIR", tmp_path)

        def warm(era: str, width: int, height: int) -> None:
            url = _cover(f"{era}-{width}x{height}")
            google.alive.add(url)
            google.content[url] = _png(width, height)
            asyncio.run(covers.warm_era_art(_artist((era, url)), TRACKER))

        return warm

    def _finalized(self, era: str) -> Era:
        artist = _artist((era, _cover(f"{era}-next-parse")))
        fetcher._finalize(artist, TRACKER)
        return artist.eras[0]

    def test_a_wide_logo_becomes_title_art_not_cover(self, warmed):
        warmed("Narcissist", 1600, 398)
        era = self._finalized("Narcissist")
        assert era.art_url is None
        assert era.title_art_url.startswith(covers.era_art_base(TRACKER, "Narcissist") + "?v=")

    def test_a_square_cover_stays_the_cover(self, warmed):
        warmed("MUSIC", 1080, 1065)
        era = self._finalized("MUSIC")
        assert era.art_url.startswith(covers.era_art_base(TRACKER, "MUSIC") + "?v=")
        assert era.title_art_url is None

    def test_a_landscape_photo_cover_stays_the_cover(self, warmed):
        warmed("Bodega", 320, 213)
        assert self._finalized("Bodega").title_art_url is None

    def test_exactly_two_to_one_is_title_art(self, warmed):
        warmed("Banner", 800, 400)
        assert self._finalized("Banner").title_art_url is not None

    def test_a_title_era_keeps_its_logo_warmed(self, warmed):
        warmed("Narcissist", 1600, 398)
        artist = _artist(("Narcissist", _cover("Narcissist-next-parse")))
        fetcher._finalize(artist, TRACKER)
        assert "Narcissist" in covers._warm_covers(artist)

    def test_a_title_era_takes_its_cover_from_the_art_tab(self, warmed, google):
        warmed("Narcissist", 1600, 398)
        cover = _cover("art-tab-square")
        google.alive.add(cover)
        google.content[cover] = _drawn(7, 400)
        artist = _artist(("Narcissist", _cover("Narcissist-next-parse")))
        artist._art_candidates = {"Narcissist": cover}
        fetcher._finalize(artist, TRACKER)
        era = artist.eras[0]
        assert era.title_art_url.startswith(covers.era_art_base(TRACKER, "Narcissist") + "?v=")
        assert era.art_url and era.art_url.split("?")[0] != era.title_art_url.split("?")[0]

        asyncio.run(covers.warm_era_art(artist, TRACKER))
        google.alive.clear()
        r = TestClient(app).get("/image-proxy", params={"url": era.art_url})
        assert r.status_code == 200 and r.content == _drawn(7, 400)
        logo = TestClient(app).get("/image-proxy", params={"url": era.title_art_url})
        assert logo.status_code == 200 and logo.content == _png(1600, 398)

    def test_a_title_era_without_an_art_tab_cover_has_none(self, warmed):
        warmed("Narcissist", 1600, 398)
        assert self._finalized("Narcissist").art_url is None

    def test_an_image_never_warmed_stays_the_cover(self, google, monkeypatch, tmp_path):
        monkeypatch.setattr(fetcher, "CACHE_DIR", tmp_path)
        era = self._finalized("Unwarmed")
        assert era.art_url.startswith("leaksheet:art/v2/")
        assert era.title_art_url is None


def _noisy_png(width: int, mode: str) -> bytes:
    import random

    pixels = random.Random(7).randbytes(width * width * len(mode))
    buf = io.BytesIO()
    Image.frombytes(mode, (width, width), pixels).save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.parametrize(("mode", "width"), [("RGB", 1100), ("RGBA", 1280), ("RGBA", 1000)])
async def test_a_cover_over_the_byte_cap_is_shrunk_instead_of_dropped(mode, width):
    heavy = _noisy_png(width, mode)
    assert len(heavy) > covers._IMAGE_ORIGINAL_MAX_BYTES
    data, content_type = await covers._cap_original(heavy, "image/png")
    assert 0 < len(data) <= covers._IMAGE_ORIGINAL_MAX_BYTES
    assert content_type == ("image/jpeg" if mode == "RGB" else "image/png")


async def test_a_heavy_image_that_cannot_be_decoded_is_still_dropped():
    junk = b"\x89PNG\r\n\x1a\n" + b"\0" * (covers._IMAGE_ORIGINAL_MAX_BYTES + 1)
    assert await covers._cap_original(junk, "image/png") == (b"", "")


async def test_a_narrow_photo_keeps_its_width_when_only_its_bytes_are_too_many():
    data, _ = await covers._cap_original(_noisy_png(1100, "RGB"), "image/png")
    with Image.open(io.BytesIO(data)) as img:
        assert img.width == 1100


@pytest.mark.parametrize(("transparent", "stored_as"), [(True, "image/png"), (False, "image/jpeg")])
def test_a_palette_cover_keeps_its_transparency(transparent, stored_as):
    img = Image.new("P", (400, 400))
    img.putpalette([200, 30, 30, 30, 200, 30] + [0] * 762)
    buf = io.BytesIO()
    img.save(buf, format="PNG", **({"transparency": 0} if transparent else {}))
    data, content_type = covers._resize_image_bytes(buf.getvalue(), 100, "image/png")
    assert content_type == stored_as
    with Image.open(io.BytesIO(data)) as small:
        assert small.width == 100
        pixel = small.convert("RGBA").getpixel((50, 50))
    assert (pixel[3] == 0) is transparent
    assert transparent or pixel[0] > 150


def test_a_heavy_cover_with_an_unused_alpha_channel_keeps_its_width():
    noise = Image.effect_noise((1600, 1600), 60).convert("RGB")
    noise.putalpha(255)
    buf = io.BytesIO()
    noise.save(buf, format="PNG", compress_level=1)
    assert len(buf.getvalue()) > covers._IMAGE_ORIGINAL_MAX_BYTES
    data, content_type = asyncio.run(covers._cap_original(buf.getvalue(), "image/png"))
    assert content_type == "image/jpeg"
    with Image.open(io.BytesIO(data)) as stored:
        assert stored.width == 1600
