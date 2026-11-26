"""_fetch_gdrive: every redirect hop is vetted, and only a 200 can be an interstitial."""

from __future__ import annotations

import httpx
import pytest

from leaksheet import streaming

URL = "https://drive.google.com/uc?export=download&id=abc123XYZ"
FORM = (
    '<form action="https://drive.usercontent.google.com/download">'
    '<input type="hidden" name="id" value="abc123XYZ">'
    '<input type="hidden" name="confirm" value="t"></form>'
)
HTML = {"content-type": "text/html"}


def _serve(monkeypatch, handler):
    seen: list[str] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        return handler(request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(record), follow_redirects=True)
    monkeypatch.setattr(streaming, "_get_shared_client", lambda: client)
    return seen


async def test_a_redirect_off_the_allowlist_is_never_requested(monkeypatch):
    seen = _serve(monkeypatch, lambda r: httpx.Response(302, headers={"location": "https://evil.example/x"}))
    with pytest.raises(ValueError, match="disallowed host"):
        await streaming._fetch_gdrive(URL, {})
    assert "evil.example" not in seen


async def test_an_allowed_redirect_hop_is_followed(monkeypatch):
    def handler(r):
        if r.url.host == "drive.google.com":
            return httpx.Response(302, headers={"location": "https://drive.usercontent.google.com/f"})
        return httpx.Response(200, headers={"content-type": "audio/mpeg"}, content=b"ID3")

    _serve(monkeypatch, handler)
    resp = await streaming._fetch_gdrive(URL, {})
    assert resp.status_code == 200
    await resp.aclose()


@pytest.mark.parametrize("status", [404, 500, 503])
async def test_an_error_page_after_the_confirm_retry_is_not_an_interstitial(monkeypatch, status):
    def handler(r):
        if r.url.host == "drive.google.com":
            return httpx.Response(200, headers=HTML, content=FORM.encode())
        return httpx.Response(status, headers=HTML, content=b"<html>nope</html>")

    _serve(monkeypatch, handler)
    resp = await streaming._fetch_gdrive(URL, {})
    assert resp.status_code == status
    await resp.aclose()


async def test_html_after_the_retry_with_a_200_is_still_an_interstitial(monkeypatch):
    def handler(r):
        return httpx.Response(200, headers=HTML, content=FORM.encode())

    _serve(monkeypatch, handler)
    with pytest.raises(streaming.GdriveInterstitialError):
        await streaming._fetch_gdrive(URL, {})


async def test_a_malformed_location_closes_the_response(monkeypatch):
    closed = []

    class Tracking(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b""

        async def aclose(self):
            closed.append(1)

    _serve(monkeypatch, lambda r: httpx.Response(302, headers={"location": "http://[bad"}, stream=Tracking()))
    with pytest.raises(ValueError):
        await streaming._fetch_gdrive(URL, {})
    assert closed


# --- mutation-killing: redirect budget, statuses, interstitial parsing ---------------------


def _chain(hops, status=302):
    """drive.google.com redirects to itself *hops* times, then answers audio."""
    def handler(request):
        n = int(request.url.params.get("n", 0))
        if n < hops:
            return httpx.Response(status, headers={"location": f"https://drive.google.com/uc?n={n + 1}"})
        return httpx.Response(200, headers={"content-type": "audio/mpeg"}, content=b"ID3")

    return handler


async def test_five_redirects_are_followed_and_a_sixth_is_refused(monkeypatch):
    seen = _serve(monkeypatch, _chain(5))
    resp = await streaming._gdrive_get(streaming._get_shared_client(), URL, {})
    assert resp.status_code == 200
    assert len(seen) == 6
    await resp.aclose()
    seen = _serve(monkeypatch, _chain(6))
    with pytest.raises(ValueError, match="too many times"):
        await streaming._gdrive_get(streaming._get_shared_client(), URL, {})
    assert len(seen) == 6  # the budget caps requests, not just the final answer


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
async def test_every_redirect_status_is_followed(monkeypatch, status):
    _serve(monkeypatch, _chain(1, status))
    resp = await streaming._gdrive_get(streaming._get_shared_client(), URL, {})
    assert resp.status_code == 200
    await resp.aclose()


@pytest.mark.parametrize(("status", "headers"), [
    (302, {}),  # a redirect with nowhere to go
    (304, {"location": "https://drive.google.com/uc?n=1"}),
    (200, {"location": "https://drive.google.com/uc?n=1"}),
])
async def test_only_a_redirect_with_a_location_is_followed(monkeypatch, status, headers):
    seen = _serve(monkeypatch, lambda r: httpx.Response(status, headers=headers))
    resp = await streaming._gdrive_get(streaming._get_shared_client(), URL, {})
    assert resp.status_code == status
    assert len(seen) == 1
    await resp.aclose()


async def test_the_gdrive_request_is_a_streaming_get_with_the_given_headers(monkeypatch):
    import asyncio

    reqs = []

    class Endless(httpx.AsyncByteStream):
        async def __aiter__(self):
            while True:
                yield b"x" * 1024
                await asyncio.sleep(0)

    def handler(request):
        reqs.append(request)
        return httpx.Response(200, headers={"content-type": "audio/mpeg"}, stream=Endless())

    _serve(monkeypatch, handler)
    async with asyncio.timeout(5):
        resp = await streaming._gdrive_get(streaming._get_shared_client(), URL, {"Range": "bytes=3-"})
    await resp.aclose()
    assert (reqs[0].method, reqs[0].headers["range"]) == ("GET", "bytes=3-")


async def test_a_disallowed_hop_is_quoted_to_80_characters(monkeypatch):
    long_url = "https://evil.example/" + "a" * 100
    _serve(monkeypatch, lambda r: httpx.Response(200))
    with pytest.raises(ValueError) as err:
        await streaming._gdrive_get(streaming._get_shared_client(), long_url, {})
    assert str(err.value) == f"gdrive request targets disallowed host: {long_url[:80]}"


@pytest.mark.parametrize(("status", "ct", "expected"), [
    (200, "text/html", True),
    (200, "text/html; charset=utf-8", True),
    (200, "TEXT/HTML ;charset=x", True),
    (200, "audio/mpeg", False),
    (404, "text/html", False),
    (200, None, False),
])
def test_is_html_page(status, ct, expected):
    resp = httpx.Response(status, headers={"content-type": ct} if ct else {})
    assert streaming._is_html_page(resp) is expected


def test_the_confirm_form_needs_both_id_and_confirm_and_tolerates_a_missing_value():
    parse = streaming.parse_gdrive_confirm_form
    assert parse('<input type="hidden" name="id" value="x"><input type="hidden" name="confirm">') == {"id": "x", "confirm": ""}
    assert parse('<input type="hidden" name="confirm" value="t">') is None
    assert parse('<input type="hidden" name="id" value="x">') is None


@pytest.mark.parametrize(("url", "expected"), [
    ("https://drive.google.com/uc?id=a", True),
    ("https://DRIVE.Google.com/uc?id=a", True),
    ("https://drive.usercontent.google.com/download", False),
    ("https://evil.example/uc", False),
    ("not a url", False),
])
def test_is_gdrive_stream_url(url, expected):
    assert streaming.is_gdrive_stream_url(url) is expected


class _Chunks(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks
        self.pulled = 0

    async def __aiter__(self):
        for chunk in self.chunks:
            self.pulled += 1
            yield chunk


async def test_the_confirm_read_stops_at_the_cap_and_survives_invalid_utf8():
    form = FORM.encode() + b"\xff\xfe"
    stream = _Chunks([form + b" " * (streaming._SCRAPER_READ_CAP - len(form)), b"never read"])
    resp = httpx.Response(200, headers=HTML, stream=stream)
    url = await streaming._gdrive_confirm_url(resp)
    assert url.startswith("https://drive.usercontent.google.com/download?")
    assert stream.pulled == 1


async def test_the_confirm_retry_keeps_the_request_headers_and_a_persistent_page_names_itself(monkeypatch):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, headers=HTML, content=FORM.encode())

    _serve(monkeypatch, handler)
    with pytest.raises(streaming.GdriveInterstitialError, match="^drive.google.com interstitial persisted after confirm retry$"):
        await streaming._fetch_gdrive(URL, {"Range": "bytes=7-"})
    assert [r.headers.get("range") for r in seen] == ["bytes=7-", "bytes=7-"]
