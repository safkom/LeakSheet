"""Unit tests for the imgur cdnUrl SSRF guard in leaksheet.streaming.

The imgur.gg file-metadata API returns a ``cdnUrl`` that the backend fetches
server-side; a compromised/poisoned API could point it at an internal host
(cloud metadata, RFC1918) and turn the proxy into an SSRF pivot. The guard
requires https and rejects any host that resolves to a non-public address.
"""

import socket

import httpx
import pytest

from leaksheet import streaming
from leaksheet.streaming import (
    PublicOnlyAsyncTransport,
    _assert_public_https_url,
    assert_public_redirect_target,
)


def _fake_getaddrinfo(ip: str):
    def _inner(host, port, *args, **kwargs):
        return [(2, 1, 6, "", (ip, 0))]
    return _inner


def test_rejects_cloud_metadata_endpoint(monkeypatch):
    monkeypatch.setattr(streaming.socket, "getaddrinfo", _fake_getaddrinfo("169.254.169.254"))
    with pytest.raises(ValueError, match="non-public"):
        _assert_public_https_url("https://evil.example/x.mp3", source="test")


def test_rejects_loopback(monkeypatch):
    monkeypatch.setattr(streaming.socket, "getaddrinfo", _fake_getaddrinfo("127.0.0.1"))
    with pytest.raises(ValueError, match="non-public"):
        _assert_public_https_url("https://evil.example/x.mp3", source="test")


def test_rejects_private_rfc1918(monkeypatch):
    monkeypatch.setattr(streaming.socket, "getaddrinfo", _fake_getaddrinfo("10.0.0.5"))
    with pytest.raises(ValueError, match="non-public"):
        _assert_public_https_url("https://evil.example/x.mp3", source="test")


def test_rejects_non_https(monkeypatch):
    monkeypatch.setattr(streaming.socket, "getaddrinfo", _fake_getaddrinfo("1.2.3.4"))
    with pytest.raises(ValueError, match="non-https"):
        _assert_public_https_url("http://cdn.example/x.mp3", source="test")


def test_allows_public_https(monkeypatch):
    monkeypatch.setattr(streaming.socket, "getaddrinfo", _fake_getaddrinfo("8.8.8.8"))
    # Public IP, https — must not raise.
    _assert_public_https_url("https://cdn.example/x.mp3", source="test")


# ---------------------------------------------------------------------------
# Redirects: follow_redirects=True lets a public origin 30x to an internal host.
# The guarded transport checks every hop, so the hop to the internal host never
# connects; stream_audio only re-checks the final URL's scheme.
# ---------------------------------------------------------------------------

async def test_transport_rejects_a_redirect_hop_to_a_private_host(monkeypatch):
    async def fake_getaddrinfo(host, port):
        ip = "169.254.169.254" if host == "metadata.internal" else "8.8.8.8"
        return [(2, 1, 6, "", (ip, 0))]

    async def fake_send(self, request):
        assert request.url.host == "cdn.example", "the private hop must never connect"
        return httpx.Response(302, headers={"Location": "https://metadata.internal/x"})

    monkeypatch.setattr(streaming, "_getaddrinfo", fake_getaddrinfo)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", fake_send)
    async with httpx.AsyncClient(transport=PublicOnlyAsyncTransport(), follow_redirects=True) as client:
        with pytest.raises(httpx.ConnectError, match="non-public"):
            await client.get("https://cdn.example/x")


def test_stream_client_uses_the_guarded_transport():
    # stream_audio relies on this for every redirect hop.
    assert isinstance(streaming._get_shared_client()._transport, PublicOnlyAsyncTransport)


async def test_redirect_to_plain_http_is_rejected_and_closed():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.scheme == "https":
            return httpx.Response(302, headers={"Location": "http://cdn.example/x"})
        return httpx.Response(200, content=b"bytes")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True) as client:
        resp = await client.send(client.build_request("GET", "https://cdn.example/x"), stream=True)
        with pytest.raises(ValueError, match="non-https"):
            await assert_public_redirect_target(resp, source="test")
        assert resp.is_closed  # body never relayed


async def test_https_final_url_passes_without_a_dns_lookup(monkeypatch):
    def no_dns(*args, **kwargs):
        raise AssertionError("the transport already resolved and checked this host")

    monkeypatch.setattr(streaming.socket, "getaddrinfo", no_dns)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200))) as client:
        resp = await client.send(client.build_request("GET", "https://cdn.example/x"), stream=True)
        await assert_public_redirect_target(resp, source="test")
        await resp.aclose()


async def test_gdrive_request_asks_for_identity_encoding(monkeypatch):
    # Drive bytes are relayed under the upstream's Content-Length/Content-Range.
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("accept-encoding", ""))
        return httpx.Response(200, headers={"content-type": "audio/mpeg"}, content=b"ID3")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(streaming, "_get_shared_client", lambda: client)
    resp = await streaming.stream_audio("https://drive.google.com/uc?export=download&id=abc")
    await resp.aclose()
    await client.aclose()
    assert seen == ["identity"]


async def test_transport_blocks_literal_private_ip():
    # The connect-time transport guard rejects a literal private/loopback host
    # before any socket is opened (defence against DNS-rebind / direct SSRF).
    transport = PublicOnlyAsyncTransport()
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(httpx.ConnectError, match="non-public"):
            await client.get("http://127.0.0.1:9/x")


async def test_transport_wraps_dns_failure_as_connect_error(monkeypatch):
    # A DNS blip (socket.gaierror) must surface as an httpx error: raw, it slipped past
    # /sheet's `except httpx.HTTPError` and became a 500 "Internal error".
    def dns_down(*_args, **_kwargs):
        raise socket.gaierror(-3, "Temporary failure in name resolution")

    monkeypatch.setattr(streaming, "_DNS_RETRY_DELAY_S", 0)
    monkeypatch.setattr(streaming.socket, "getaddrinfo", dns_down)
    async with httpx.AsyncClient(transport=PublicOnlyAsyncTransport()) as client:
        with pytest.raises(httpx.ConnectError, match="name resolution"):
            await client.get("https://tracker.example/x")


async def test_transport_retries_a_transient_dns_failure_once(monkeypatch):
    calls = []

    def flaky(host, *_args, **_kwargs):
        calls.append(host)
        if len(calls) == 1:
            raise socket.gaierror(socket.EAI_AGAIN, "Temporary failure in name resolution")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.1", 443))]

    monkeypatch.setattr(streaming, "_DNS_RETRY_DELAY_S", 0)
    monkeypatch.setattr(streaming.socket, "getaddrinfo", flaky)
    async with httpx.AsyncClient(transport=PublicOnlyAsyncTransport()) as client:
        # The retry's answer is the one vetted: a private address, refused before connecting.
        with pytest.raises(httpx.ConnectError, match="non-public"):
            await client.get("https://tracker.example/x")
    assert len(calls) == 2


async def test_transport_does_not_retry_a_missing_host(monkeypatch):
    calls = []

    def missing(host, *_args, **_kwargs):
        calls.append(host)
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr(streaming, "_DNS_RETRY_DELAY_S", 0)
    monkeypatch.setattr(streaming.socket, "getaddrinfo", missing)
    async with httpx.AsyncClient(transport=PublicOnlyAsyncTransport()) as client:
        with pytest.raises(httpx.ConnectError, match="not known"):
            await client.get("https://tracker.example/x")
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_dns_lookups_do_not_use_the_default_executor(monkeypatch):
    """A resolver stall must not starve to_thread callers (cache reads, health I/O)."""
    import threading

    names = []

    def fake(host, port, *args, **kwargs):
        names.append(threading.current_thread().name)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]

    monkeypatch.setattr(streaming.socket, "getaddrinfo", fake)
    await streaming._getaddrinfo("example.com", 443)
    assert names[0].startswith("dns")


# --- mutation-killing: exact guard decisions, messages, client limits, headers ---------------


def test_the_resolved_host_is_the_one_looked_up_and_named_with_its_address(monkeypatch):
    seen = []

    def fake(host, port, *args, **kwargs):
        seen.append((host, port))
        return [(2, 1, 6, "", ("169.254.169.254", 443))]

    monkeypatch.setattr(streaming.socket, "getaddrinfo", fake)
    with pytest.raises(ValueError) as err:
        _assert_public_https_url("https://evil.example/x.mp3", source="mysrc")
    assert seen == [("evil.example", None)]
    assert str(err.value) == "mysrc resolved to non-public address 169.254.169.254 for host evil.example"


def test_a_non_https_url_is_quoted_to_80_characters(monkeypatch):
    url = "http://cdn.example/" + "a" * 100
    with pytest.raises(ValueError) as err:
        _assert_public_https_url(url, source="mysrc")
    assert str(err.value) == f"mysrc returned non-https URL: {url[:80]}"


async def test_a_non_https_redirect_is_quoted_to_80_characters():
    url = "http://cdn.example/" + "a" * 100
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200))) as client:
        resp = await client.send(client.build_request("GET", url), stream=True)
        with pytest.raises(ValueError) as err:
            await assert_public_redirect_target(resp, source="mysrc")
    assert str(err.value) == f"mysrc redirected to non-https URL: {url[:80]}"


def test_the_stream_client_defaults_follow_redirects_and_bound_the_pool():
    client = streaming.new_stream_client()
    pool = client._transport._pool
    assert (pool._max_connections, pool._max_keepalive_connections) == (50, 10)
    assert client.follow_redirects is True
    assert client.timeout == httpx.Timeout(30.0, connect=10.0, read=120.0)
    small = streaming.new_stream_client(max_connections=7, max_keepalive=3)
    assert (small._transport._pool._max_connections, small._transport._pool._max_keepalive_connections) == (7, 3)


async def test_closing_the_shared_client_closes_it_and_forgets_it(monkeypatch):
    client = streaming.new_stream_client()
    monkeypatch.setattr(streaming, "_shared_client", client)
    await streaming.close_shared_client()
    assert client.is_closed
    assert streaming._shared_client is None


@pytest.mark.parametrize("link", ["http://drive.google.com/open?id=abc123", "HTTP://DRIVE.GOOGLE.COM/open?id=abc123"])
def test_a_plain_http_drive_link_still_resolves(link):
    assert streaming._extract_gdrive_id(link) == "abc123"


def test_stream_headers_are_exact():
    froste = "https://music.froste.lol/song/abc123/file"
    cdn = "https://hs0.krakenfiles.com/uploads/01-01-2030/AbCdEf0123/music.m4a"
    plain = streaming._stream_headers("https://api.pillows.su/api/get/abc", None)
    assert plain == {"User-Agent": streaming._STREAM_USER_AGENT, "Accept-Encoding": "identity"}
    assert streaming._stream_headers("https://api.pillows.su/api/get/abc", "bytes=5-")["Range"] == "bytes=5-"
    assert streaming._stream_headers(froste, None)["Referer"] == "https://music.froste.lol/song/abc123"
    assert streaming._stream_headers(cdn, None)["Referer"] == "https://krakenfiles.com/"


def _resp(status, ct=None):
    return httpx.Response(status, headers={"content-type": ct} if ct else {})


def test_check_stream_response_status_and_content_type_rules():
    check = streaming._check_stream_response
    assert check(_resp(403), True) is None  # a private gdrive file is relayed
    for status, allow in ((403, False), (404, True), (417, False)):
        with pytest.raises(streaming.UpstreamStatusError) as err:
            check(_resp(status), allow)
        assert err.value.status_code == status
        assert str(err.value) == f"Upstream returned {status}"
    assert check(_resp(416, "text/html"), False) is None  # relayed as a real 416
    assert check(_resp(200), False) is None  # no content-type at all
    assert check(_resp(206, "audio/mpeg"), False) is None
    with pytest.raises(streaming.NonMediaError, match="non-audio content: text/html"):
        check(_resp(200, "text/html"), False)


async def test_checked_closes_a_refused_response_and_refuses_403_by_default():
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(403))) as client:
        resp = await client.send(client.build_request("GET", "https://cdn.example/x"), stream=True)
        with pytest.raises(streaming.UpstreamStatusError):
            await streaming._checked(resp)
        assert resp.is_closed


class _Endless(httpx.AsyncByteStream):
    async def __aiter__(self):
        import asyncio

        while True:
            yield b"x" * 1024
            await asyncio.sleep(0)


async def test_stream_audio_sends_a_streaming_get_with_its_headers_and_checks_the_redirect(monkeypatch):
    import asyncio

    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, headers={"content-type": "audio/mpeg"}, stream=_Endless())

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)
    monkeypatch.setattr(streaming, "_get_shared_client", lambda: client)
    async with asyncio.timeout(5):  # a non-streaming send would read the endless body
        resp = await streaming.stream_audio("https://api.pillows.su/api/get/abc", range_header="bytes=1-")
    await resp.aclose()
    (req,) = seen
    assert req.method == "GET"
    assert req.headers["range"] == "bytes=1-"
    assert req.headers["user-agent"] == streaming._STREAM_USER_AGENT


async def test_stream_audio_names_itself_when_the_final_url_is_plain_http(monkeypatch):
    def handler(request):
        if request.url.scheme == "https":
            return httpx.Response(302, headers={"Location": "http://cdn.example/x"})
        return httpx.Response(200, headers={"content-type": "audio/mpeg"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)
    monkeypatch.setattr(streaming, "_get_shared_client", lambda: client)
    with pytest.raises(ValueError, match="^stream upstream redirected to non-https URL"):
        await streaming.stream_audio("https://api.pillows.su/api/get/abc")


async def test_stream_audio_relays_a_private_gdrive_403_with_the_range(monkeypatch):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(403, headers={"content-type": "text/html"}, content=b"<html>denied</html>")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)
    monkeypatch.setattr(streaming, "_get_shared_client", lambda: client)
    resp = await streaming.stream_audio("https://drive.google.com/uc?export=download&id=abc123XYZ", range_header="bytes=9-")
    assert resp.status_code == 403
    assert seen[0].headers["range"] == "bytes=9-"
    await resp.aclose()
