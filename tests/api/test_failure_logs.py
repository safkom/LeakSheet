from __future__ import annotations

import logging

import httpx
import pytest

from leaksheet import metadata, sheet_routes, stream_proxy
from leaksheet.fetcher import InvalidURLError, NetworkError
from tests.conftest import synthetic_artist

URL = "https://docs.google.com/spreadsheets/d/LOGGED123/htmlview"
PILLOWS = "https://pillows.su/f/abc123"


@pytest.fixture
def api_lines(caplog):
    caplog.set_level(logging.INFO, logger="leaksheet")
    return lambda: [r.getMessage() for r in caplog.records if r.name.startswith("leaksheet")]


def _parse_raises(monkeypatch, exc: Exception):
    async def fail(*args, **kwargs):
        raise exc

    monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", fail)


@pytest.mark.parametrize("exc", [RuntimeError(), KeyError("era"), NetworkError("reset"), TimeoutError(), InvalidURLError("no")])
@pytest.mark.parametrize("accept", ["application/json", "application/x-ndjson"])
def test_every_failed_load_names_its_tracker(api_client, monkeypatch, api_lines, exc, accept):
    _parse_raises(monkeypatch, exc)
    api_client.post("/sheet", json={"url": URL, "force_refresh": True}, headers={"Accept": accept})
    assert any("LOGGED123" in line for line in api_lines())


def test_a_link_that_is_no_url_is_logged(api_client, api_lines):
    assert api_client.post("/sheet", json={"url": "https://sheets.example.org:port/x"}).status_code == 400
    assert any("sheets.example.org" in line for line in api_lines())


def test_a_body_that_is_not_media_is_logged(api_client, monkeypatch, api_lines):
    async def page(url, *, range_header=None):
        return httpx.Response(200, content=b"%PDF-1.2\n" + b"x" * 64, request=httpx.Request("GET", url))

    monkeypatch.setattr(stream_proxy, "stream_audio", page)
    assert api_client.get("/stream", params={"url": PILLOWS}).status_code == 415
    assert any("not media" in line and "abc123" in line for line in api_lines())


async def test_a_failed_refresh_without_a_message_names_the_exception(monkeypatch, api_lines):
    _parse_raises(monkeypatch, httpx.ReadTimeout(""))
    await sheet_routes._background_revalidate(URL)
    assert any("LOGGED123" in line and "ReadTimeout" in line for line in api_lines())


async def test_a_refresh_logs_its_phases_like_a_first_load(monkeypatch, api_lines):
    async def parse(*args, timer, **kwargs):
        with timer.phase("parse"):
            return synthetic_artist()

    monkeypatch.setattr(sheet_routes, "async_fetch_and_parse", parse)
    await sheet_routes._background_revalidate(URL)
    timed = [line for line in api_lines() if line.startswith("sheet_timing") and "LOGGED123" in line]
    assert len(timed) == 1
    assert "status=refresh" in timed[0] and "parse" in timed[0]


@pytest.mark.parametrize(("answer", "status", "level"), [(429, 503, "WARNING"), (404, 404, "INFO")])
def test_a_refusing_metadata_provider_is_logged(api_client, monkeypatch, caplog, answer, status, level):
    async def refused(client, url, headers, **kwargs):
        assert headers["Referer"] == "https://pillows.su/"
        return httpx.Response(answer, request=httpx.Request("GET", url))

    async def no_fallback(url):
        assert url == PILLOWS

    caplog.set_level(logging.INFO, logger="leaksheet")
    monkeypatch.setattr(metadata, "get_capped", refused)
    monkeypatch.setattr(metadata, "_pillows_stream_head_fallback", no_fallback)
    r = api_client.get("/metadata", params={"url": PILLOWS})
    assert (r.status_code, r.json()["detail"]) == (status, f"Provider returned {answer}")
    lines = [(rec.levelname, rec.getMessage()) for rec in caplog.records if rec.name.startswith("leaksheet.")]
    assert [(lv, "pillows" in m and str(answer) in m and "abc123" in m) for lv, m in lines] == [(level, True)]
