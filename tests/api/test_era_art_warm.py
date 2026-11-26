"""Era covers outlive Google's image tokens.

Google's `sheets-images-rt` cover URLs carry a signed token that stops working
within minutes to tens of minutes, while a parse is served for hours and clients
keep it for days. So covers loaded only while the parse was young: in production
Ye and Travis showed none while freshly parsed Kendrick and Baby Keem did.
yetracker.net makes it worse by serving Cloudflare copies up to an hour old, so
its tokens are often dead at parse time already.

The backend now downloads each era cover right after parsing, while the token
still works, and the image proxy serves that copy afterwards.
"""

from __future__ import annotations

import asyncio
import io
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import leaksheet.api as api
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
    """Serves covers only for tokens still alive; everything else is a 403."""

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
    monkeypatch.setattr(api, "_get_proxy_client", lambda: fake)
    monkeypatch.setattr(api, "CACHE_DIR", tmp_path)
    return fake


def _artist(*covers: tuple[str, str]) -> Artist:
    # One song per era: a songless artist is a 404, not a tracker.
    songs = [Song(base_name="Intro", versions=[SongVersion(name="Intro")])]
    return Artist(
        name="Ye", slug="ye",
        eras=[Era(name=n, art_url=u, sections=[Section(songs=songs)]) for n, u in covers],
    )


class TestWarmEraArt:
    def test_a_cover_still_loads_after_its_token_expires(self, google):
        url = _cover("fresh")
        google.alive.add(url)
        asyncio.run(api._warm_era_art(_artist(("Donda", url)), TRACKER))

        google.alive.clear()  # the token dies
        google.requested.clear()
        r = TestClient(app).get("/image-proxy", params={"url": url, "w": 320})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("image/")
        assert google.requested == []  # served from the copy, not upstream

    def test_a_dead_token_reuses_the_last_good_cover_for_that_era(self, google):
        first = _cover("parse1")
        google.alive.add(first)
        asyncio.run(api._warm_era_art(_artist(("Donda", first)), TRACKER))

        # Next parse: yetracker.net served an hour-old page, token already dead.
        stale = _cover("parse2-stale")
        asyncio.run(api._warm_era_art(_artist(("Donda", stale)), TRACKER))

        r = TestClient(app).get("/image-proxy", params={"url": stale})
        assert r.status_code == 200
        assert r.content == _png()

    def test_an_era_never_fetched_successfully_still_falls_through_upstream(self, google):
        stale = _cover("never-good")
        asyncio.run(api._warm_era_art(_artist(("Yandhi", stale)), TRACKER))
        r = TestClient(app).get("/image-proxy", params={"url": stale, "w": 320})
        # 404, not the 403 Google gave us or a 503 that reads as an outage: an expired
        # token is a cover that is gone.
        assert r.status_code == 404

    def test_covers_from_another_tracker_are_not_borrowed(self, google):
        good = _cover("other-tracker")
        google.alive.add(good)
        asyncio.run(api._warm_era_art(_artist(("Donda", good)), "https://example-tracker.net/"))

        stale = _cover("ye-stale")
        asyncio.run(api._warm_era_art(_artist(("Donda", stale)), TRACKER))
        r = TestClient(app).get("/image-proxy", params={"url": stale})
        assert r.status_code == 404

    def test_a_rewarm_marks_the_current_cover_recently_used(self, google):
        """Eviction drops the oldest mtime first; a cover the live parse still
        points at must not be dated to its first download."""
        import os

        url = _cover("stable")
        google.alive.add(url)
        asyncio.run(api._warm_era_art(_artist(("Donda", url)), TRACKER))
        bin_path, _meta = api._image_cache_paths(
            api._image_cache_key(api._era_art_base(TRACKER, "Donda"), None)
        )
        os.utime(bin_path, (1, 1))

        asyncio.run(api._warm_era_art(_artist(("Donda", url)), TRACKER))
        assert bin_path.stat().st_mtime > 1

    def test_a_changed_cover_replaces_the_slot_and_its_thumbnails(self, google):
        """The sheet swapped this era's art: the next good download shows, not the old
        copy or a thumbnail resized from it."""
        first, second = _cover("old-art"), _cover("new-art")
        google.alive.add(first)
        google.content[first] = _drawn(1, 400)
        asyncio.run(api._warm_era_art(_artist(("Yandhi", first)), TRACKER))
        base = api._era_art_base(TRACKER, "Yandhi")
        api._write_image_cache(api._image_cache_key(base, 320), _png(320, 320), "image/png")

        google.alive = {second}
        google.content[second] = _drawn(2, 300)
        asyncio.run(api._warm_era_art(_artist(("Yandhi", second)), TRACKER))

        assert api._read_image_cache(api._image_cache_key(base, None))[0] == _drawn(2, 300)
        assert api._read_image_cache(api._image_cache_key(base, 320)) is None

    def test_a_warmed_original_is_flagged_for_the_originals_budget(self, google):
        import json

        url = _cover("flagged")
        google.alive.add(url)
        asyncio.run(api._warm_era_art(_artist(("Donda", url)), TRACKER))
        key = api._image_cache_key(api._era_art_base(TRACKER, "Donda"), None)
        _bin, meta = api._image_cache_paths(key)
        assert json.loads(meta.read_text())["original"] is True

    def test_an_oversized_original_is_stored_at_the_widest_bucket(self, google):
        import io

        url = _cover("huge")
        google.alive.add(url)
        google.content[url] = _drawn(3, 4000)
        asyncio.run(api._warm_era_art(_artist(("Donda", url)), TRACKER))
        key = api._image_cache_key(api._era_art_base(TRACKER, "Donda"), None)
        stored = api._read_image_cache(key)[0]
        assert Image.open(io.BytesIO(stored)).width <= 1600

    def test_an_unresizable_oversize_original_is_not_stored_and_keeps_the_old_copy(self, google):
        first, huge = _cover("good"), _cover("giant")
        google.alive.add(first)
        google.content[first] = _drawn(1, 400)
        asyncio.run(api._warm_era_art(_artist(("Donda", first)), TRACKER))
        google.alive = {huge}
        google.content[huge] = _drawn(1, 400) + b"0" * (16 * 1024 * 1024)  # over the 15 MB resize cap
        asyncio.run(api._warm_era_art(_artist(("Donda", huge)), TRACKER))
        key = api._image_cache_key(api._era_art_base(TRACKER, "Donda"), None)
        assert api._read_image_cache(key)[0] == _drawn(1, 400)

    def test_an_unchanged_small_cover_is_byte_equal_across_warms(self, google):
        url = _cover("steady")
        google.alive.add(url)
        google.content[url] = _drawn(2, 900)
        key = api._image_cache_key(api._era_art_base(TRACKER, "Donda"), None)
        asyncio.run(api._warm_era_art(_artist(("Donda", url)), TRACKER))
        before = api._read_image_cache(key)
        asyncio.run(api._warm_era_art(_artist(("Donda", url)), TRACKER))
        assert api._read_image_cache(key)[:2] == before[:2] == (_drawn(2, 900), "image/png")

    def test_an_alpha_png_stays_png_when_capped(self, google):
        import io

        buf = io.BytesIO()
        Image.new("RGBA", (2400, 2400), (10, 20, 30, 128)).save(buf, format="PNG")
        url = _cover("alpha")
        google.alive.add(url)
        google.content[url] = buf.getvalue()
        asyncio.run(api._warm_era_art(_artist(("Donda", url)), TRACKER))
        key = api._image_cache_key(api._era_art_base(TRACKER, "Donda"), None)
        data, ct, _ = api._read_image_cache(key)
        img = Image.open(io.BytesIO(data))
        assert (ct, img.format, img.width) == ("image/png", "PNG", 1600)

    def test_overlapping_warms_both_store_their_covers(self, google):
        donda, yandhi = _cover("donda"), _cover("yandhi")
        google.alive.update({donda, yandhi})

        async def both():
            await asyncio.gather(
                api._warm_era_art(_artist(("Donda", donda)), TRACKER),
                api._warm_era_art(_artist(("Yandhi", yandhi)), TRACKER),
            )

        asyncio.run(both())
        for era in ("Donda", "Yandhi"):
            key = api._image_cache_key(api._era_art_base(TRACKER, era), None)
            assert api._read_image_cache(key), era


class TestImageProxyReads:
    def test_a_thumbnail_hit_never_reads_the_original(self, google, monkeypatch):
        url = _cover("thumb")
        google.alive.add(url)
        asyncio.run(api._warm_era_art(_artist(("Donda", url)), TRACKER))
        api._write_image_cache(
            api._image_cache_key(api._era_art_base(TRACKER, "Donda"), 320),
            _png(320, 320), "image/png",
        )
        client = TestClient(app)

        reads: list[str] = []
        real_read = api._read_image_cache
        monkeypatch.setattr(api, "_read_image_cache", lambda key: reads.append(key) or real_read(key))
        r = client.get("/image-proxy", params={"url": url, "w": 320})
        assert r.headers["x-cache-status"] == "hit"
        assert reads == [api._image_cache_key(api._era_art_base(TRACKER, "Donda"), 320)]


class TestWarmRunsAfterEveryServerParse:
    def _record(self, monkeypatch) -> list[str]:
        calls: list[str] = []

        def fake_warm(artist, tracker_url):
            calls.append(tracker_url)
            return asyncio.sleep(0)

        monkeypatch.setattr(api, "_warm_era_art", fake_warm)
        return calls

    def test_a_cold_parse_warms_its_covers(self, monkeypatch, tmp_path):
        calls = self._record(monkeypatch)
        monkeypatch.setattr(api, "CACHE_DIR", tmp_path)

        async def fake_fetch(url, **kwargs):
            return _artist(("Donda", _cover("x")))

        monkeypatch.setattr(api, "async_fetch_and_parse", fake_fetch)
        r = TestClient(app).post("/sheet", json={"url": TRACKER, "use_cache": False})
        assert r.status_code == 200
        assert calls == [TRACKER]

    def test_a_background_revalidation_warms_its_covers(self, monkeypatch):
        calls = self._record(monkeypatch)

        async def fake_fetch(url, **kwargs):
            return _artist(("Donda", _cover("x")))

        monkeypatch.setattr(api, "async_fetch_and_parse", fake_fetch)
        asyncio.run(api._background_revalidate(TRACKER))
        assert calls == [TRACKER]


class TestStableCoverKeying:
    """The cover cache is keyed on (tracker, era), not on Google's token URL.

    Keying on the URL meant every hourly reparse filed the same bytes under a
    new name and let the LRU evict the old one. A client holding a payload a
    few hours old then asked for an evicted entry, went upstream, and got
    Google's 403 on the expired token — 33 of 209 /image-proxy requests on
    2026-09-21, all from the iOS app.
    """

    @staticmethod
    def _covers(tmp_path):
        return sorted(p.name for p in tmp_path.glob("img_*.bin"))

    def test_a_reparse_reuses_one_entry_instead_of_minting_another(self, google, tmp_path):
        first, second = _cover("hour1"), _cover("hour2")
        google.alive.add(first)
        asyncio.run(api._warm_era_art(_artist(("Donda", first)), TRACKER))
        assert len(self._covers(tmp_path)) == 1

        # Next hour: same cover, freshly minted URL.
        google.alive.clear()
        google.alive.add(second)
        asyncio.run(api._warm_era_art(_artist(("Donda", second)), TRACKER))
        assert len(self._covers(tmp_path)) == 1, "a reparse must not add a second entry"

    def test_a_client_holding_last_hours_url_still_gets_the_cover(self, google):
        """The exact production failure, end to end."""
        old_url, new_url = _cover("payload-the-client-cached"), _cover("current-parse")
        google.alive.add(old_url)
        asyncio.run(api._warm_era_art(_artist(("Donda", old_url)), TRACKER))

        # An hour passes: the tracker is reparsed under a new token, and the
        # token the client still holds stops working.
        google.alive.clear()
        google.alive.add(new_url)
        asyncio.run(api._warm_era_art(_artist(("Donda", new_url)), TRACKER))
        google.alive.clear()
        google.requested.clear()

        r = TestClient(app).get("/image-proxy", params={"url": old_url, "w": 320})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("image/")
        assert google.requested == [], "must be served from the slot, not upstream"

    def test_the_thumbnail_survives_a_reparse_too(self, google):
        """A resize done under one token is reused under the next.

        The thumbnail is written by hand for the same reason the test above
        does it: the solid-colour fixture does not get smaller when resized,
        and the proxy only caches a resize that actually shrank.
        """
        first, second = _cover("t1"), _cover("t2")
        google.alive.add(first)
        asyncio.run(api._warm_era_art(_artist(("Donda", first)), TRACKER))
        api._write_image_cache(
            api._image_cache_key(api._era_art_base(TRACKER, "Donda"), 320),
            _png(320, 320), "image/png",
        )

        google.alive.clear()
        google.alive.add(second)
        asyncio.run(api._warm_era_art(_artist(("Donda", second)), TRACKER))
        google.requested.clear()

        # Requested under the NEW token, served from the thumbnail cached
        # under the old one — because neither is keyed on the token.
        r = TestClient(app).get("/image-proxy", params={"url": second, "w": 320})
        assert r.status_code == 200
        assert r.headers["x-cache-status"] == "hit"
        assert google.requested == []

    def test_an_unwarmed_url_is_unaffected(self, google):
        """No alias, no change: a plain image still goes upstream as before."""
        url = _cover("never-warmed")
        google.alive.add(url)
        r = TestClient(app).get("/image-proxy", params={"url": url})
        assert r.status_code == 200
        assert google.requested == [url]

    def test_two_eras_of_one_tracker_get_different_slots(self, google):
        assert api._era_art_base(TRACKER, "Donda") != api._era_art_base(TRACKER, "Yandhi")

    def test_the_same_era_name_under_two_trackers_does_not_collide(self, google):
        assert api._era_art_base(TRACKER, "Donda") != api._era_art_base("https://other/", "Donda")

    def test_a_corrupt_alias_is_ignored_rather_than_used_as_a_key(self, google, tmp_path):
        url = _cover("corrupt")
        api._write_image_alias(url, "leaksheet:art/aa/bb")
        api._image_alias_path(url).write_text("../../etc/passwd")
        assert api._read_image_alias(url) is None


def _drawn(seed: int, size: int, fmt: str = "PNG") -> bytes:
    """A distinct picture per seed (solid colours all hash alike), at *size* px."""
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
    """The payload carries the (tracker, era) slot, not Google's re-signed token, so
    its bytes and ETag stay put between reparses: docs/decisions.md::api.py::_era_art_base."""

    def test_a_slot_key_serves_the_warmed_cover(self, google):
        url = _cover("live")
        google.alive.add(url)
        asyncio.run(api._warm_era_art(_artist(("Donda", url)), TRACKER))
        google.requested.clear()
        key = api._era_art_base(TRACKER, "Donda") + "?v=1"
        r = TestClient(app).get("/image-proxy", params={"url": key, "w": 320})
        assert r.status_code == 200
        assert google.requested == []

    def test_a_cold_slot_is_filled_from_its_source(self, google):
        url = _cover("source")
        google.alive.add(url)
        artist = _artist(("Donda", url))
        fetcher._finalize(artist, TRACKER)
        key = artist.eras[0].art_url
        assert key == api._era_art_base(TRACKER, "Donda") + "?v=1"

        client = TestClient(app)
        assert client.get("/image-proxy", params={"url": key, "w": 320}).status_code == 200
        assert google.requested == [url]
        google.alive.clear()
        google.requested.clear()
        # The original was filed under the slot: another width needs no upstream.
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
        real = api._spawn_detached
        monkeypatch.setattr(api, "_spawn_detached", lambda coro: spawned.append(coro.cr_code.co_name) or real(coro))

        r = TestClient(app).get("/image-proxy", params={"url": artist.eras[0].art_url, "w": 320})
        assert r.status_code == 200
        assert spawned == ["_store_slot_original"]

    def test_a_late_slot_fill_never_overwrites_a_warmed_original(self, google):
        key = api._image_cache_key("leaksheet:art/v2/" + "a" * 32 + "/" + "b" * 32, None)
        warmed = _png(800, 800)
        api._write_image_cache(key, warmed, "image/png", original=True)
        asyncio.run(api._store_slot_original(
            "leaksheet:art/v2/" + "a" * 32 + "/" + "b" * 32, _png(100, 100), "image/png"
        ))
        assert api._read_image_cache(key)[0] == warmed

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
        asyncio.run(api._warm_era_art(first, TRACKER))
        second = _artist(("Donda", b))
        fetcher._finalize(second, TRACKER)
        assert second.eras[0].art_url.endswith("?v=1")  # not yet known to differ
        asyncio.run(api._warm_era_art(second, TRACKER))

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
            asyncio.run(api._warm_era_art(artist, TRACKER))
        assert artist.eras[0].art_url.endswith("?v=1")


class TestArtTabUpgrade:
    """An Art-tab cover replaces the main-tab one only when it is the same picture
    (docs/decisions.md::fetcher.py::art-tab-identity); the comparison runs here,
    after the response, instead of holding up a cold parse."""

    def test_only_a_matching_art_tab_cover_is_stored(self, google):
        main = {"A": _cover("main-a"), "B": _cover("main-b"), "C": _cover("main-c")}
        tab = {"A": _cover("tab-a"), "B": _cover("tab-b"), "C": _cover("tab-c")}
        google.content.update({
            main["A"]: _drawn(1, 102, "JPEG"), tab["A"]: _drawn(1, 340),   # same art: upgrade
            main["B"]: _drawn(2, 102, "JPEG"), tab["B"]: _drawn(3, 340),   # another picture
            main["C"]: _drawn(4, 102, "JPEG"),                             # tab image dead
        })
        google.alive = {main["A"], main["B"], main["C"], tab["A"], tab["B"]}
        artist = _artist(*main.items())
        artist._art_candidates = dict(tab)
        asyncio.run(api._warm_era_art(artist, TRACKER))

        stored = {
            era: api._read_image_cache(api._image_cache_key(api._era_art_base(TRACKER, era), None))[0]
            for era in "ABC"
        }
        assert stored == {"A": _drawn(1, 340), "B": _drawn(2, 102, "JPEG"), "C": _drawn(4, 102, "JPEG")}

    def test_a_same_hash_picture_of_another_shape_is_not_an_upgrade(self, google):
        """dHash squashes both to 17x16, so a title logo and a plain square cover can hash
        alike; a different aspect ratio means a different picture."""
        main, tab = _cover("logo"), _cover("square")
        google.content.update({main: _png(1600, 398), tab: _png(1600, 1600)})
        google.alive = {main, tab}
        artist = _artist(("Narcissist", main))
        artist._art_candidates = {"Narcissist": tab}
        asyncio.run(api._warm_era_art(artist, TRACKER))
        key = api._image_cache_key(api._era_art_base(TRACKER, "Narcissist"), None)
        assert api._read_image_cache(key)[0] == _png(1600, 398)

    def test_a_rewarm_decodes_each_image_once_for_its_fingerprint(self, google, monkeypatch):
        main, tab = _cover("main"), _cover("tab")
        google.content.update({main: _drawn(1, 102, "JPEG"), tab: _drawn(1, 340)})
        google.alive = {main}
        asyncio.run(api._warm_era_art(_artist(("Donda", main)), TRACKER))

        google.content[main] = _drawn(1, 200, "JPEG")  # a new copy, so old and new are compared
        google.alive = {main, tab}
        calls = []
        real = api._dhash
        monkeypatch.setattr(api, "_dhash", lambda data, *a: calls.append(1) or real(data, *a))
        artist = _artist(("Donda", main))
        artist._art_candidates = {"Donda": tab}
        asyncio.run(api._warm_era_art(artist, TRACKER))
        assert len(calls) == 3  # new copy, Art-tab copy, stored copy

    def test_a_failed_art_tab_download_keeps_the_upgraded_cover(self, google):
        main, tab = _cover("main"), _cover("tab")
        google.content.update({main: _drawn(1, 102, "JPEG"), tab: _drawn(1, 340)})
        google.alive = {main, tab}
        first = _artist(("Donda", main))
        first._art_candidates = {"Donda": tab}
        asyncio.run(api._warm_era_art(first, TRACKER))

        google.alive = {main}  # the Art-tab token died this time
        second = _artist(("Donda", main))
        second._art_candidates = {"Donda": tab}
        asyncio.run(api._warm_era_art(second, TRACKER))
        key = api._image_cache_key(api._era_art_base(TRACKER, "Donda"), None)
        assert api._read_image_cache(key)[0] == _drawn(1, 340)


class TestFullSizeCovers:
    """A sheet emits each image at its cell's size (often ~100 px); the warm stores the
    same image at up to 1600 px (docs/decisions.md::api.py::full-size-covers)."""

    def test_the_url_asks_for_1600_px_and_keeps_host_and_path(self):
        url = "https://docs.google.com/sheets-images-rt/AbC-d_9=w130-h136"
        assert api._full_size_cover_url(url) == "https://docs.google.com/sheets-images-rt/AbC-d_9=w1600"

    @pytest.mark.parametrize("url", [
        "https://lh7-rt.googleusercontent.com/sheetsz/AbC=w130-h136",
        "https://tracker.example.test/art.png",
        "https://docs.google.com/spreadsheets/d/x/htmlview=w130",
    ])
    def test_other_urls_are_left_alone(self, url):
        assert api._full_size_cover_url(url) == url

    def test_the_full_size_copy_is_stored(self, google):
        thumb = _cover("tok")
        full = api._full_size_cover_url(thumb)
        google.alive = {thumb, full}
        google.content.update({thumb: _drawn(1, 102, "JPEG"), full: _drawn(1, 800)})
        asyncio.run(api._warm_era_art(_artist(("Donda", thumb)), TRACKER))
        key = api._image_cache_key(api._era_art_base(TRACKER, "Donda"), None)
        assert api._read_image_cache(key)[0] == _drawn(1, 800)

    def test_a_failed_full_size_download_never_downgrades_the_stored_copy(self, google):
        thumb = _cover("tok")
        full = api._full_size_cover_url(thumb)
        google.alive = {thumb, full}
        google.content.update({thumb: _drawn(1, 102, "JPEG"), full: _drawn(1, 800)})
        asyncio.run(api._warm_era_art(_artist(("Donda", thumb)), TRACKER))

        google.alive = {thumb}
        asyncio.run(api._warm_era_art(_artist(("Donda", thumb)), TRACKER))
        key = api._image_cache_key(api._era_art_base(TRACKER, "Donda"), None)
        assert api._read_image_cache(key)[0] == _drawn(1, 800)

    def test_a_sharper_copy_bumps_the_slot_version(self, google):
        from leaksheet.fetcher import read_art_pointer
        thumb = _cover("tok")
        full = api._full_size_cover_url(thumb)
        google.alive = {thumb}
        google.content.update({thumb: _drawn(1, 102, "JPEG"), full: _drawn(1, 800)})
        asyncio.run(api._warm_era_art(_artist(("Donda", thumb)), TRACKER))
        base = api._era_art_base(TRACKER, "Donda")
        before = read_art_pointer(base)

        google.alive = {thumb, full}
        asyncio.run(api._warm_era_art(_artist(("Donda", thumb)), TRACKER))
        assert read_art_pointer(base) != before


def test_one_cover_that_fails_to_store_does_not_fail_the_warm(monkeypatch):
    """A full disk on one cover must not put a parse that succeeded into revalidation backoff."""
    warmed: list[str] = []

    async def warm(self, era_name, url):
        if era_name == "Bad":
            raise OSError("disk full")
        warmed.append(era_name)

    monkeypatch.setattr(api._EraArtWarm, "warm", warm)
    asyncio.run(api._warm_era_art(_artist(("Bad", _cover("a")), ("Good", _cover("b"))), TRACKER))
    assert warmed == ["Good"]


class TestTitleArt:
    """Some trackers put the era's title logo in the header row and no cover: a wide
    transparent banner shown as album art. Only the downloaded bytes reveal its shape:
    htmlview's =wW-hH suffix is the cell box, not the image."""

    @pytest.fixture
    def warmed(self, google, monkeypatch, tmp_path):
        monkeypatch.setattr(fetcher, "CACHE_DIR", tmp_path)

        def warm(era: str, width: int, height: int) -> None:
            url = _cover(f"{era}-{width}x{height}")
            google.alive.add(url)
            google.content[url] = _png(width, height)
            asyncio.run(api._warm_era_art(_artist((era, url)), TRACKER))

        return warm

    def _finalized(self, era: str) -> Era:
        artist = _artist((era, _cover(f"{era}-next-parse")))
        fetcher._finalize(artist, TRACKER)
        return artist.eras[0]

    def test_a_wide_logo_becomes_title_art_not_cover(self, warmed):
        warmed("Narcissist", 1600, 398)
        era = self._finalized("Narcissist")
        assert era.art_url is None
        assert era.title_art_url.startswith(api._era_art_base(TRACKER, "Narcissist") + "?v=")

    def test_a_square_cover_stays_the_cover(self, warmed):
        warmed("MUSIC", 1080, 1065)
        era = self._finalized("MUSIC")
        assert era.art_url.startswith(api._era_art_base(TRACKER, "MUSIC") + "?v=")
        assert era.title_art_url is None

    def test_a_landscape_photo_cover_stays_the_cover(self, warmed):
        warmed("Bodega", 320, 213)
        assert self._finalized("Bodega").title_art_url is None

    def test_exactly_two_to_one_is_title_art(self, warmed):
        warmed("Banner", 800, 400)
        assert self._finalized("Banner").title_art_url is not None

    def test_a_title_era_keeps_its_logo_warmed(self, warmed):
        """The logo slot must keep being refreshed, or its verdict and image expire."""
        warmed("Narcissist", 1600, 398)
        artist = _artist(("Narcissist", _cover("Narcissist-next-parse")))
        fetcher._finalize(artist, TRACKER)
        assert "Narcissist" in api._warm_covers(artist)

    def test_a_title_era_takes_its_cover_from_the_art_tab(self, warmed, google):
        warmed("Narcissist", 1600, 398)
        cover = _cover("art-tab-square")
        google.alive.add(cover)
        google.content[cover] = _drawn(7, 400)
        artist = _artist(("Narcissist", _cover("Narcissist-next-parse")))
        artist._art_candidates = {"Narcissist": cover}
        fetcher._finalize(artist, TRACKER)
        era = artist.eras[0]
        assert era.title_art_url.startswith(api._era_art_base(TRACKER, "Narcissist") + "?v=")
        assert era.art_url and era.art_url.split("?")[0] != era.title_art_url.split("?")[0]

        asyncio.run(api._warm_era_art(artist, TRACKER))
        google.alive.clear()  # both tokens die: each slot serves its own stored copy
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
