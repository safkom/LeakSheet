from __future__ import annotations

import itertools
import json

from fastapi.testclient import TestClient
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from leaksheet import api, sheet_routes
from leaksheet.fetcher import normalize_url, _set_cache, _set_cached_parsed, serialize_artist
from leaksheet.models import Artist, slugify
from leaksheet.parser import parse_sheet
from tests.conftest import read_synthetic
from tests.property.test_parse_sheet_invariants import _TABLE

URL = "https://docs.google.com/spreadsheets/d/INVARIANTS/htmlview"
_NAMES = st.none() | st.text(st.characters(blacklist_categories=("Cs",)), max_size=40)


def _seed(name: str = "Moon Tape") -> None:
    url = normalize_url(URL)
    _set_cache(url, "<html></html>", "Moon Tape Tracker")
    _set_cached_parsed(url, parse_sheet(read_synthetic("main_tab"), name))


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(_NAMES)
@example("")
@example('Ana "Vex" \\  ')
def test_a_served_etag_always_validates(name):
    _seed()
    body = {"url": URL, "artist_name": name}
    with TestClient(api.app) as client:
        first = client.post("/sheet", json=body)
        assert first.status_code == 200
        again = client.post("/sheet", json=body, headers={"If-None-Match": first.headers["etag"]})
        assert again.status_code == 304, (name, first.headers["etag"])
        assert again.headers["etag"] == first.headers["etag"]


@given(_NAMES.filter(bool), st.text(max_size=30))
@example("Ana Vex", "x" * 5000)
def test_display_name_splice_equals_a_json_round_trip(display, page_name):
    raw, etag = serialize_artist(Artist(name=page_name or "Moon Tape", slug=slugify(page_name or "Moon Tape"), eras=[]))
    spliced, tagged = sheet_routes._with_display_name(raw, etag, display)
    want = {**json.loads(raw), "name": display, "slug": slugify(display)}
    assert json.loads(spliced) == want
    assert tagged == sheet_routes._display_etag(etag, display)
    assert sheet_routes._with_display_name(spliced, etag, display)[0] == spliced


@given(_TABLE)
def test_serialization_is_a_fixed_point(html):
    body, etag = serialize_artist(parse_sheet(html, "Moon Tape"))
    again, again_etag = serialize_artist(Artist.model_validate(json.loads(body)))
    assert (again, again_etag) == (body, etag)


_COLD = itertools.count()


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=30)
@given(_NAMES)
@example("Ana Vex")
def test_a_request_name_never_reaches_the_shared_parse(monkeypatch, name):
    seen = []

    async def fetch(url, *, artist_name=None, **_kwargs):
        seen.append(artist_name)
        return parse_sheet(read_synthetic("main_tab"), artist_name or "Moon Tape")

    async def no_covers(*_args):
        return None

    monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fetch)
    monkeypatch.setattr(sheet_routes, "warm_era_art", no_covers)
    url = f"https://docs.google.com/spreadsheets/d/COLD{next(_COLD)}/htmlview"
    with TestClient(api.app) as client:
        response = client.post("/sheet", json={"url": url, "artist_name": name})
    assert response.status_code == 200
    assert seen == [None]
