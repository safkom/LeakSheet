
import httpx
import pytest
from fastapi.testclient import TestClient

from leaksheet import artist_photos, tracker_feed
from leaksheet.api import app
from leaksheet.models import ArtistPhoto
from leaksheet.parser import _clean_link, parse_artistgrid_csv

REDIRECT = (
    "https://www.google.com/url?q=https://docs.google.com/spreadsheets/d/"
    "1UBHQ067bIEDH3TapHIt3MCdwDNRe30Qv0VdBP9JLgFM/edit?gid%3D1520634709%23gid%3D1520634709"
    "&sa=D&source=editors&ust=1783979670067670&usg=AOvVaw2AtxBitQBaM7ebu87lrfom"
)

class TestUnwrapGoogleRedirect:
    def test_unwraps_q_param(self):
        assert _clean_link(REDIRECT) == (
            "https://docs.google.com/spreadsheets/d/"
            "1UBHQ067bIEDH3TapHIt3MCdwDNRe30Qv0VdBP9JLgFM/edit"
            "?gid=1520634709#gid=1520634709"
        )

    def test_passthrough_direct_url(self):
        url = "https://docs.google.com/spreadsheets/d/ABC/edit"
        assert _clean_link(url) == url

    def test_passthrough_google_non_redirect(self):
        url = "https://www.google.com/search?q=hello"
        assert _clean_link(url) == url


FIXTURE_CSV = """name,url,credit,links_work,updated,best
50 Cent,1UBHQ067bIEDH3TapHIt3MCdwDNRe30Qv0VdBP9JLgFM,G-Man Junior,1,1,true
Deftones,deftonestracker.net,troabroa,1,1,true
Plain Artist,PLAIN,someone,1,0,false
Flagless Artist,NOFLAGS,crew,,,false
"""


class TestParseArtistgridCsv:
    def test_fixture(self):
        entries = parse_artistgrid_csv(FIXTURE_CSV)
        names = [e.name for e in entries]
        assert names == ["50 Cent", "Deftones", "Flagless Artist", "Plain Artist"]

        fifty = entries[0]
        assert fifty.best is True
        assert fifty.url == (
            "https://docs.google.com/spreadsheets/d/"
            "1UBHQ067bIEDH3TapHIt3MCdwDNRe30Qv0VdBP9JLgFM/edit"
        )
        assert fifty.credit == "G-Man Junior"
        assert fifty.up_to_date is True
        assert fifty.working_links is True

        deftones = entries[1]
        assert deftones.best is True
        assert deftones.url == "https://deftonestracker.net/"

        assert [e.best for e in entries] == [True, True, False, False]

        plain = next(e for e in entries if e.name == "Plain Artist")
        assert plain.best is False
        assert plain.up_to_date is False
        assert plain.working_links is True

        flagless = next(e for e in entries if e.name == "Flagless Artist")
        assert flagless.up_to_date is None
        assert flagless.working_links is None

    def test_links_work_tristate_unknown_maps_to_none(self):
        csv_text = "name,url,credit,links_work,updated,best\nX,ID123,c,2,1,false\n"
        entries = parse_artistgrid_csv(csv_text)
        assert entries[0].working_links is None

    def test_empty_csv(self):
        assert parse_artistgrid_csv("name,url,credit,links_work,updated,best\n") == []
        assert parse_artistgrid_csv("") == []


class FakeResponse:
    def __init__(self, text: str, status_code: int = 200):
        self.text = text
        self.status_code = status_code
        self.headers = {"content-type": "text/csv"}


class FakeClient:
    def __init__(self):
        self.response: FakeResponse | None = FakeResponse(FIXTURE_CSV)
        self.calls = 0
        self.client = httpx.AsyncClient(transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.response is None:
            raise httpx.ConnectError("upstream down", request=request)
        return httpx.Response(self.response.status_code, text=self.response.text, headers=self.response.headers)


@pytest.fixture
def trackers_env(monkeypatch):
    fake = FakeClient()
    import leaksheet.fetcher as fetcher
    monkeypatch.setattr(fetcher, "_get_sheets_client", lambda: fake.client)
    monkeypatch.setattr(tracker_feed, "_trackers_cache", tracker_feed.TTLCache(ttl=3600.0, max_entries=1))
    monkeypatch.setattr(tracker_feed, "_trackers_stale", None)
    return TestClient(app), fake


class TestTrackersEndpoint:
    def test_miss_then_hit(self, trackers_env):
        client, fake = trackers_env
        r = client.get("/trackers")
        assert r.status_code == 200
        assert r.headers["X-Cache-Status"] == "miss"
        data = r.json()
        assert len(data) == 4
        assert data[0]["name"] == "50 Cent"

        r2 = client.get("/trackers")
        assert r2.headers["X-Cache-Status"] == "hit"
        assert fake.calls == 1
        assert r2.json() == data

    def test_stale_fallback_on_upstream_error(self, trackers_env, monkeypatch):
        client, fake = trackers_env
        assert client.get("/trackers").status_code == 200

        monkeypatch.setattr(tracker_feed, "_trackers_cache", tracker_feed.TTLCache(ttl=3600.0, max_entries=1))
        fake.response = None
        r = client.get("/trackers")
        assert r.status_code == 200
        assert r.headers["X-Cache-Status"] == "stale"
        assert len(r.json()) == 4

    def test_seed_fallback_without_stale(self, trackers_env):
        client, fake = trackers_env
        fake.response = None
        r = client.get("/trackers")
        assert r.status_code == 200
        assert r.headers["X-Cache-Status"] == "seed"
        assert len(r.json()) == len(tracker_feed.SEED_TRACKERS)

    def test_unparseable_page_falls_back_to_seed(self, trackers_env):
        client, fake = trackers_env
        fake.response = FakeResponse("<html><body>nothing here</body></html>")
        r = client.get("/trackers")
        assert r.status_code == 200
        assert r.headers["X-Cache-Status"] == "seed"

    def test_a_listed_artist_comes_with_a_photo_and_its_credit(self, trackers_env, monkeypatch):
        client, fake = trackers_env
        photo = {
            "url": "https://upload.wikimedia.org/wikipedia/commons/a.jpg",
            "page": "https://commons.wikimedia.org/wiki/File:A.jpg",
            "author": "Ann Example",
            "license": "CC BY 4.0",
            "license_url": "https://creativecommons.org/licenses/by/4.0",
        }
        seed_name = tracker_feed.SEED_TRACKERS[0][0]
        monkeypatch.setattr(artist_photos, "PHOTOS", {
            "plain artist": ArtistPhoto(**photo), artist_photos.photo_key(seed_name): ArtistPhoto(**photo),
        })
        photos = {t["name"]: t["photo"] for t in client.get("/trackers").json()}
        assert photos["Plain Artist"] == photo
        assert photos["Flagless Artist"] is None

        monkeypatch.setattr(tracker_feed, "_trackers_cache", tracker_feed.TTLCache(ttl=3600.0, max_entries=1))
        monkeypatch.setattr(tracker_feed, "_trackers_stale", None)
        fake.response = None
        r = client.get("/trackers")
        assert r.headers["X-Cache-Status"] == "seed"
        assert {t["name"]: t["photo"] for t in r.json()}[seed_name] == photo


class TestColdFetchIsSingleFlight:
    async def test_simultaneous_cold_requests_fetch_the_registry_once(self, monkeypatch):
        import asyncio

        calls = []

        async def slow_fetch():
            calls.append(1)
            await asyncio.sleep(0.05)
            return parse_artistgrid_csv(FIXTURE_CSV)

        monkeypatch.setattr(tracker_feed, "fetch_artistgrid_entries", slow_fetch)
        monkeypatch.setattr(tracker_feed, "_trackers_inflight", None, raising=False)
        responses = await asyncio.gather(*(tracker_feed.list_trackers() for _ in range(5)))
        assert len(calls) == 1
        assert {r.body for r in responses} == {responses[0].body}
