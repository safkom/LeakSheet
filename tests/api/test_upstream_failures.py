from __future__ import annotations

import logging

import httpx
import pytest

from leaksheet import covers, metadata
import leaksheet.streaming as streaming

_ENDPOINTS = {
    "stream-imgur": ("/stream", {"url": "https://imgur.gg/f/kYj3fdI"}),
    "stream-kraken": ("/stream", {"url": "https://krakenfiles.com/view/WS7wzkrklJ/file.html"}),
    "image-proxy": ("/image-proxy", {"url": "https://lh3.googleusercontent.com/abc=w120", "w": 320}),
    "metadata-imgur": ("/metadata", {"url": "https://imgur.gg/f/kYj3fdI"}),
    "metadata-froste": ("/metadata", {"url": "https://music.froste.lol/song/0123456789abcdef0123456789abcdef/play"}),
}

_UPSTREAM = {
    "404": (httpx.Response(404, text="gone"), 404),
    "410": (httpx.Response(410, text="gone"), 404),
    "429": (httpx.Response(429, text="slow down"), 429),
    "500": (httpx.Response(500, text="boom"), 503),
    "503": (httpx.Response(503, text="down"), 503),
    "html-200": (httpx.Response(200, text="<html>challenge</html>", headers={"content-type": "text/html"}), 503),
}

_METADATA_STATUS = {429: 503}


@pytest.fixture
def upstream(monkeypatch):
    def install(answer: httpx.Response) -> list[str]:
        hits: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            hits.append(str(request.url))
            return httpx.Response(answer.status_code, content=answer.content, headers=answer.headers)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        monkeypatch.setattr(metadata, "get_shared_client", lambda: client)
        monkeypatch.setattr(streaming, "get_shared_client", lambda: client)
        monkeypatch.setattr(covers, "_get_proxy_client", lambda: client)
        return hits

    return install


@pytest.mark.parametrize("answer", _UPSTREAM, ids=str)
@pytest.mark.parametrize("endpoint", _ENDPOINTS, ids=str)
def test_upstream_failure_maps_to_a_client_status_and_no_error_log(
    api_client, upstream, caplog, endpoint, answer
):
    path, params = _ENDPOINTS[endpoint]
    response, expected = _UPSTREAM[answer]
    if path == "/metadata":
        expected = _METADATA_STATUS.get(expected, expected)
    if endpoint == "metadata-imgur" and expected == 404:
        expected = 410
    if path == "/stream" and answer == "html-200" and endpoint == "stream-kraken":
        expected = 415
    hits = upstream(response)

    with caplog.at_level(logging.INFO):
        r = api_client.get(path, params=params)

    assert hits, "the request never reached the mocked upstream"
    assert r.status_code == expected, r.text
    errors = [rec.getMessage() for rec in caplog.records if rec.levelno >= logging.ERROR]
    assert not errors
