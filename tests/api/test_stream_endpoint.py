"""Contract tests for GET /stream (audio proxy) with a fake upstream.

``leaksheet.api.stream_audio`` is stubbed with a fake streaming response so the
endpoint's own logic is what's under test: host resolution + allowlist, 206
passthrough, 200 full body, locally-synthesised 206 for a range an upstream
ignored, 416 relay, magic-byte MIME correction, and the download disposition.
"""

from __future__ import annotations

import asyncio
import logging

import httpx
import pytest

import leaksheet.api as api

# A real supported link → resolve_stream_url maps it to api.pillows.su (allowed).
PILLOWS = "https://pillows.su/f/abc123"


class FakeStreamResponse:
    """Minimal stand-in for the httpx streaming response stream_audio returns."""

    def __init__(self, status_code, headers, chunks, url="https://api.pillows.su/api/get/abc123"):
        self.status_code = status_code
        self.headers = headers
        self._chunks = list(chunks)
        self.url = url

    async def aiter_bytes(self, chunk_size=65536):
        for c in self._chunks:
            yield c

    async def aclose(self):
        pass


def _patch_stream(monkeypatch, resp):
    async def fake_stream_audio(stream_url, *, range_header=None):
        fake_stream_audio.last_range = range_header
        return resp

    fake_stream_audio.last_range = None
    monkeypatch.setattr(api, "stream_audio", fake_stream_audio)
    return fake_stream_audio


class TestHostResolution:
    def test_unsupported_host_is_400(self, api_client):
        r = api_client.get("/stream", params={"url": "https://example.com/x.mp3"})
        assert r.status_code == 400

    @pytest.mark.parametrize("tail", ["%0A", "%0D%0A", "%09"])
    def test_a_drive_id_with_trailing_control_characters_is_400(self, api_client, tail):
        # `$` matched before a trailing newline, so the id passed and httpx then failed: a 503.
        r = api_client.get("/stream", params={"url": f"https://drive.google.com/open?id=1AbC{tail}"})
        assert r.status_code == 400

    def test_disallowed_resolved_domain_is_403(self, api_client, monkeypatch):
        # Defence in depth: if the resolver ever yields a non-allowlisted host,
        # the endpoint must still refuse it.
        monkeypatch.setattr(api, "resolve_stream_url", lambda u: "https://evil.example/x.mp3")
        r = api_client.get("/stream", params={"url": PILLOWS})
        assert r.status_code == 403

    def test_upstream_valueerror_is_503(self, api_client, monkeypatch):
        async def raiser(stream_url, *, range_header=None):
            raise ValueError("upstream returned non-audio content")

        monkeypatch.setattr(api, "stream_audio", raiser)
        r = api_client.get("/stream", params={"url": PILLOWS})
        assert r.status_code == 503


class TestUpstreamFailureLogging:
    """An unreachable upstream is a WARNING; only our own bugs reach ERROR, which
    GlitchTip's logging integration files as an issue."""

    def _api_levels(self, api_client, monkeypatch, caplog, exc):
        async def raiser(stream_url, *, range_header=None):
            raise exc

        monkeypatch.setattr(api, "stream_audio", raiser)
        with caplog.at_level(logging.WARNING, logger="leaksheet.api"):
            r = api_client.get("/stream", params={"url": PILLOWS})
        assert r.status_code == 503
        return [rec for rec in caplog.records if rec.name == "leaksheet.api"]

    def test_connect_timeout_is_a_warning(self, api_client, monkeypatch, caplog):
        records = self._api_levels(api_client, monkeypatch, caplog, httpx.ConnectTimeout("timed out"))
        assert [rec.levelno for rec in records] == [logging.WARNING]

    def test_unexpected_error_is_an_error_with_traceback(self, api_client, monkeypatch, caplog):
        records = self._api_levels(api_client, monkeypatch, caplog, RuntimeError("our bug"))
        assert [rec.levelno for rec in records] == [logging.ERROR]
        assert records[0].exc_info is not None


class TestPassthroughAndFull:
    def test_206_passthrough_derives_content_length_from_range(self, api_client, monkeypatch):
        _patch_stream(monkeypatch, FakeStreamResponse(
            206,
            {"content-type": "audio/mpeg", "content-range": "bytes 0-4/10", "content-length": "10"},
            [b"hello"],
        ))
        r = api_client.get("/stream", params={"url": PILLOWS}, headers={"Range": "bytes=0-4"})
        assert r.status_code == 206
        assert r.headers["content-range"] == "bytes 0-4/10"
        # Upstream reported the *total* (10) in content-length; endpoint corrects
        # it to the slice length (5) so iOS Safari seeking works.
        assert r.headers["content-length"] == "5"
        assert r.content == b"hello"

    def test_200_full_body_no_range(self, api_client, monkeypatch):
        _patch_stream(monkeypatch, FakeStreamResponse(
            200, {"content-type": "audio/mpeg", "content-length": "10"}, [b"hello", b"world"],
        ))
        r = api_client.get("/stream", params={"url": PILLOWS})
        assert r.status_code == 200
        assert r.content == b"helloworld"
        assert r.headers["accept-ranges"] == "bytes"


class TestSynthesizedRange:
    def test_200_upstream_plus_client_range_synthesises_206(self, api_client, monkeypatch):
        _patch_stream(monkeypatch, FakeStreamResponse(
            200, {"content-type": "audio/mpeg", "content-length": "10"}, [b"0123456789"],
        ))
        r = api_client.get("/stream", params={"url": PILLOWS}, headers={"Range": "bytes=2-5"})
        assert r.status_code == 206
        assert r.content == b"2345"
        assert r.headers["content-range"] == "bytes 2-5/10"
        assert r.headers["content-length"] == "4"

    def test_an_inverted_range_is_not_forwarded_upstream(self, api_client, monkeypatch):
        fake = _patch_stream(monkeypatch, FakeStreamResponse(
            200, {"content-type": "audio/mpeg", "content-length": "10"}, [b"0123456789"],
        ))
        r = api_client.get("/stream", params={"url": PILLOWS}, headers={"Range": "bytes=5-3"})
        assert fake.last_range is None
        assert r.status_code == 200

    def test_a_206_with_an_inverted_content_range_gets_no_derived_length(self, api_client, monkeypatch):
        _patch_stream(monkeypatch, FakeStreamResponse(
            206, {"content-type": "audio/mpeg", "content-range": "bytes 9-2/10", "content-length": "4"},
            [b"0123"],
        ))
        r = api_client.get("/stream", params={"url": PILLOWS}, headers={"Range": "bytes=0-3"})
        assert "-" not in r.headers.get("content-length", "")

    def test_a_206_with_a_junk_content_length_forwards_none(self, api_client, monkeypatch):
        _patch_stream(monkeypatch, FakeStreamResponse(
            206, {"content-type": "audio/mpeg", "content-length": "4, 7"}, [b"0123"],
        ))
        r = api_client.get("/stream", params={"url": PILLOWS}, headers={"Range": "bytes=0-3"})
        assert r.headers.get("content-length") != "4, 7"

    def test_upstream_416_is_relayed(self, api_client, monkeypatch):
        _patch_stream(monkeypatch, FakeStreamResponse(
            416, {"content-range": "bytes */10"}, [],
        ))
        r = api_client.get("/stream", params={"url": PILLOWS}, headers={"Range": "bytes=1000-"})
        assert r.status_code == 416
        assert r.headers["content-range"] == "bytes */10"


class TestMimeAndDisposition:
    def test_ogg_magic_bytes_override_wrong_content_type(self, api_client, monkeypatch):
        # pillows.su always says audio/mp4; the real bytes are Ogg. Safari would
        # reject audio/mp4 for Ogg data, so the endpoint sniffs and corrects it.
        _patch_stream(monkeypatch, FakeStreamResponse(
            200, {"content-type": "audio/mp4", "content-length": "16"},
            [b"OggS\x00\x02\x00\x00realaudio"],
        ))
        r = api_client.get("/stream", params={"url": PILLOWS})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("audio/ogg")

    def test_download_sets_content_disposition(self, api_client, monkeypatch):
        _patch_stream(monkeypatch, FakeStreamResponse(
            200, {"content-type": "audio/mpeg", "content-length": "5"}, [b"hello"],
        ))
        r = api_client.get("/stream", params={"url": PILLOWS, "download": "true"})
        assert r.status_code == 200
        assert r.headers["content-disposition"] == 'attachment; filename="track.mp3"'


# ---------------------------------------------------------------------------
# Google Drive error mapping (ported from PR #10's test_stream_hosts.py)
# ---------------------------------------------------------------------------

GDRIVE_SHARE_URL = "https://drive.google.com/file/d/abc123XYZ/view?usp=sharing"


class FakeUpstreamResponse:
    """Bare stand-in for the httpx.Response stream_audio() returns (no body)."""

    def __init__(self, status_code, headers=None):
        self.status_code = status_code
        self.headers = headers or {}

    async def aclose(self):
        pass


class TestStreamEndpointGdriveMapping:
    def test_persistent_interstitial_maps_to_409(self, api_client, monkeypatch):
        from leaksheet.streaming import GdriveInterstitialError

        async def fake_stream_audio(url, *, range_header=None):
            raise GdriveInterstitialError("interstitial persisted after confirm retry")

        monkeypatch.setattr(api, "stream_audio", fake_stream_audio)
        r = api_client.get("/stream", params={"url": GDRIVE_SHARE_URL})
        assert r.status_code == 409
        assert r.json()["detail"] == "gdrive_interstitial"

    def test_an_interstitial_counts_as_the_host_answering(self, api_client, monkeypatch):
        from leaksheet import host_health
        from leaksheet.streaming import GdriveInterstitialError

        recorded = []
        monkeypatch.setattr(host_health, "record_success", lambda provider: recorded.append(provider))

        async def fake_stream_audio(url, *, range_header=None):
            raise GdriveInterstitialError("interstitial persisted after confirm retry")

        monkeypatch.setattr(api, "stream_audio", fake_stream_audio)
        api_client.get("/stream", params={"url": GDRIVE_SHARE_URL})
        assert recorded == ["gdrive"]

    def test_permission_denied_maps_to_424_upstream_forbidden(self, api_client, monkeypatch):
        async def fake_stream_audio(url, *, range_header=None):
            return FakeUpstreamResponse(403)

        monkeypatch.setattr(api, "stream_audio", fake_stream_audio)
        r = api_client.get("/stream", params={"url": GDRIVE_SHARE_URL})
        assert r.status_code == 424
        assert r.json()["detail"] == "upstream_forbidden"

    def test_generic_upstream_error_still_maps_to_503(self, api_client, monkeypatch):
        # Non-gdrive failures keep their 503 mapping — the 409/403 branches
        # must not swallow other ValueErrors.
        async def fake_stream_audio(url, *, range_header=None):
            raise ValueError("Upstream returned 500")

        monkeypatch.setattr(api, "stream_audio", fake_stream_audio)
        r = api_client.get("/stream", params={"url": GDRIVE_SHARE_URL})
        assert r.status_code == 503

    def test_unresolvable_url_still_400s(self, api_client):
        r = api_client.get("/stream", params={"url": "https://not-a-supported-host.example/x"})
        assert r.status_code == 400


class TestMalformedContentLength:
    """A Content-Length we cannot read must not be fatal.

    The parse was a bare int() outside the try that guards the rest of
    proxy_stream, so a malformed header raised ValueError, returned 500, and
    left the streamed response unclosed — every other early exit in that
    handler aclose()s it, so this one leaked a pooled connection until timeout.
    """

    def test_garbage_length_still_streams(self, api_client, monkeypatch):
        _patch_stream(monkeypatch, FakeStreamResponse(
            200, {"content-type": "audio/mpeg", "content-length": "not-a-number"},
            [b"hello"],
        ))
        r = api_client.get("/stream", params={"url": PILLOWS})
        assert r.status_code == 200
        assert r.content == b"hello"

    def test_duplicated_identical_length_is_still_usable(self, api_client, monkeypatch):
        # httpx joins repeated headers with ", " — two agreeing values still
        # describe one length.
        _patch_stream(monkeypatch, FakeStreamResponse(
            200, {"content-type": "audio/mpeg", "content-length": "5, 5"}, [b"hello"],
        ))
        r = api_client.get("/stream", params={"url": PILLOWS})
        assert r.status_code == 200
        assert r.headers.get("content-length") == "5"

    def test_conflicting_lengths_are_discarded(self, api_client, monkeypatch):
        _patch_stream(monkeypatch, FakeStreamResponse(
            200, {"content-type": "audio/mpeg", "content-length": "5, 9"}, [b"hello"],
        ))
        r = api_client.get("/stream", params={"url": PILLOWS})
        assert r.status_code == 200


class TestUpstreamStatusIsRelayed:
    """404 and 429 were both collapsed into 502, so a client could not tell a
    deleted file from a throttled host and had no basis for retrying."""

    def _raise(self, monkeypatch, code):
        from leaksheet.streaming import UpstreamStatusError

        async def raiser(stream_url, *, range_header=None):
            raise UpstreamStatusError(code)

        monkeypatch.setattr(api, "stream_audio", raiser)

    def test_gone_becomes_404(self, api_client, monkeypatch):
        self._raise(monkeypatch, 404)
        assert api_client.get("/stream", params={"url": PILLOWS}).status_code == 404

    def test_410_also_becomes_404(self, api_client, monkeypatch):
        self._raise(monkeypatch, 410)
        assert api_client.get("/stream", params={"url": PILLOWS}).status_code == 404

    def test_throttled_becomes_429_with_retry_after(self, api_client, monkeypatch):
        self._raise(monkeypatch, 429)
        r = api_client.get("/stream", params={"url": PILLOWS})
        assert r.status_code == 429
        assert r.headers["Retry-After"] == "30"

    def test_anything_else_stays_503(self, api_client, monkeypatch):
        self._raise(monkeypatch, 500)
        assert api_client.get("/stream", params={"url": PILLOWS}).status_code == 503

    def test_non_media_upstream_is_415_not_media(self, api_client, monkeypatch):
        from leaksheet.streaming import NonMediaError

        async def raiser(stream_url, *, range_header=None):
            raise NonMediaError("Upstream returned non-audio content: application/zip")

        monkeypatch.setattr(api, "stream_audio", raiser)
        r = api_client.get("/stream", params={"url": PILLOWS})
        assert r.status_code == 415
        assert r.json()["detail"] == "not_media"

    def test_no_upstream_detail_leaks_to_the_client(self, api_client, monkeypatch):
        self._raise(monkeypatch, 404)
        body = api_client.get("/stream", params={"url": PILLOWS}).text.lower()
        assert "pillows" not in body
        assert "api.pillows.su" not in body


class TestNonMediaBodyIsRefused:
    """A tracker link can point at a PDF or an archive; relaying it as audio/mpeg
    made the player fail on bytes that were never audio."""

    @pytest.mark.parametrize("head", [
        b"%PDF-1.2\n", b"PK\x03\x04\x14\x00", b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff\xe0",
        b"GIF89a", b"Rar!\x1a\x07", b"7z\xbc\xaf\x27\x1c", b"<!DOCTYPE html>", b"<HTML><body>",
    ])
    def test_known_non_media_signature_is_415(self, api_client, monkeypatch, head):
        resp = FakeStreamResponse(200, {"content-type": "application/octet-stream"}, [head + b"x" * 64])
        _patch_stream(monkeypatch, resp)
        r = api_client.get("/stream", params={"url": PILLOWS})
        assert r.status_code == 415

    @pytest.mark.parametrize("head", [
        b"ID3\x03\x00", b"\xff\xfb\x90\x00", b"\x00\x00\x00\x18ftypmp42", b"OggS\x00\x02", b"fLaC\x00",
    ])
    def test_media_still_streams(self, api_client, monkeypatch, head):
        resp = FakeStreamResponse(200, {"content-type": "application/octet-stream"}, [head + b"x" * 64])
        _patch_stream(monkeypatch, resp)
        assert api_client.get("/stream", params={"url": PILLOWS}).status_code == 200


def _split(data: bytes, n: int) -> list[bytes]:
    return [data[i : i + n] for i in range(0, len(data), n)]


# (name, leading bytes, MIME the sniff must set, a wrong MIME the upstream claims)
_FORMATS = [
    ("flac", b"fLaC\x00\x00\x00\x22", "audio/flac", "audio/mp4"),
    ("mp4", b"\x00\x00\x00\x18ftypM4A ", "audio/mp4", "audio/mpeg"),
    ("id3", b"ID3\x04\x00\x00\x00\x00\x00\x00", "audio/mpeg", "audio/mp4"),
    ("mp3-sync", b"\xff\xfb\x90\x00\x00\x00\x00\x00", "audio/mpeg", "audio/mp4"),
    ("wav", b"RIFF\x24\x00\x00\x00WAVEfmt ", "audio/wav", "audio/mp4"),
    ("ogg", b"OggS\x00\x02\x00\x00\x00\x00\x00\x00", "audio/ogg", "audio/mp4"),
]


class TestSniffSurvivesTinyChunks:
    """The sniff reads the first 16 bytes, so an upstream that trickles them in
    1-5 byte reads must still be classified (and refused) correctly."""

    @pytest.mark.parametrize("chunk", [1, 2, 3, 4, 5, 1000])
    @pytest.mark.parametrize("name,head,mime,wrong", _FORMATS, ids=[f[0] for f in _FORMATS])
    def test_content_type_is_corrected(self, api_client, monkeypatch, name, head, mime, wrong, chunk):
        body = head + b"x" * 40
        _patch_stream(monkeypatch, FakeStreamResponse(
            200, {"content-type": wrong, "content-length": str(len(body))}, _split(body, chunk),
        ))
        r = api_client.get("/stream", params={"url": PILLOWS})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith(mime)
        assert r.content == body

    @pytest.mark.parametrize("head", [b"%PDF-1.2\n", b"PK\x03\x04\x14\x00", b"<!DOCTYPE html>", b"<HTML><body>"])
    def test_non_media_is_415(self, api_client, monkeypatch, head):
        body = head + b"x" * 40
        _patch_stream(monkeypatch, FakeStreamResponse(
            200, {"content-type": "application/octet-stream"}, _split(body, 1),
        ))
        assert api_client.get("/stream", params={"url": PILLOWS}).status_code == 415

    def test_synthesised_range_slices_after_a_trickled_sniff(self, api_client, monkeypatch):
        body = b"fLaC" + bytes(range(60))
        _patch_stream(monkeypatch, FakeStreamResponse(
            200, {"content-type": "audio/mp4", "content-length": str(len(body))}, _split(body, 1),
        ))
        r = api_client.get("/stream", params={"url": PILLOWS}, headers={"Range": "bytes=2-30"})
        assert r.status_code == 206
        assert r.content == body[2:31]
        assert r.headers["content-type"].startswith("audio/flac")

    def test_two_byte_ogg_probe_is_still_ogg(self, api_client, monkeypatch):
        # Safari's bytes=0-1 probe: the whole body is a prefix of "OggS".
        _patch_stream(monkeypatch, FakeStreamResponse(
            206, {"content-type": "audio/mp4", "content-range": "bytes 0-1/100"}, [b"O", b"g"],
        ))
        r = api_client.get("/stream", params={"url": PILLOWS}, headers={"Range": "bytes=0-1"})
        assert r.status_code == 206
        assert r.headers["content-type"].startswith("audio/ogg")


def test_a_host_that_sends_headers_then_fails_the_body_counts_against_it(api_client, monkeypatch):
    """Success is recorded on headers; a body that never starts must take that back."""
    class Stalling(FakeStreamResponse):
        async def aiter_bytes(self, chunk_size=65536):
            raise httpx.ReadTimeout("no first chunk")
            yield b""

    outcomes = []

    async def record(provider, link, exc):
        outcomes.append(type(exc).__name__ if exc else None)

    monkeypatch.setattr(api, "_record_stream_outcome", record)
    _patch_stream(monkeypatch, Stalling(200, {"content-type": "audio/mp4"}, []))
    r = api_client.get("/stream", params={"url": PILLOWS})
    assert r.status_code == 503
    assert outcomes == [None, "ReadError"]


class _TrickleThenHang(httpx.AsyncByteStream):
    """Yields *chunks*, then blocks: a download still in flight."""

    def __init__(self, chunks):
        self._chunks = chunks

    async def __aiter__(self):
        for c in self._chunks:
            yield c
        await asyncio.Event().wait()


class TestFirstByteDoesNotWaitForABuffer:
    def test_first_chunks_are_relayed_as_they_arrive(self, monkeypatch):
        # A real httpx.Response: a fixed aiter_bytes(chunk_size=...) would hold the
        # 30 bytes below until 64 KiB had arrived, which on a stalled download is never.
        first, second = b"ID3\x04" + b"a" * 26, b"b" * 10
        upstream = httpx.Response(
            200,
            headers={"content-type": "audio/mpeg"},
            stream=_TrickleThenHang([first, second]),
            request=httpx.Request("GET", "https://api.pillows.su/api/get/abc123"),
        )
        _patch_stream(monkeypatch, upstream)

        async def run():
            request = api.Request({"type": "http", "method": "GET", "headers": [], "query_string": b""})
            resp = await api.proxy_stream(request, url=PILLOWS, download=False)
            got = [await anext(resp.body_iterator), await anext(resp.body_iterator)]
            await resp.body_iterator.aclose()
            return got

        assert asyncio.run(asyncio.wait_for(run(), timeout=3)) == [first, second]
