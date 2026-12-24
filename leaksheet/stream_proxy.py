from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse

from leaksheet import host_health
from leaksheet.config import is_allowed_domain
from leaksheet.http_helpers import log_upstream_failure, MIME_JSON, parse_content_length, UPSTREAM_ERROR
from leaksheet.media_types import fix_audio_mime, is_non_media, MIME_OCTET, sniff_audio_format, SNIFF_BYTES
from leaksheet.streaming import (
    ALLOWED_STREAM_HOSTS,
    GdriveInterstitialError,
    NonMediaError,
    resolve_stream_url,
    stream_audio,
    UpstreamStatusError,
)

logger = logging.getLogger(__name__)
router = APIRouter()


@dataclass(slots=True)
class _RangePlan:

    kind: str
    start: int = 0
    end: int | None = None


_RANGE_SPEC = re.compile(r"^bytes=(?:(\d{1,19})-(\d{0,19})|-(\d{1,19}))$", re.ASCII)

_DISCARD_WARN_BYTES = 8 * 1024 * 1024


def _plan_synthesized_range(range_header: str | None, total_size: int | None) -> _RangePlan:
    if not range_header:
        return _RangePlan("full")
    m = _RANGE_SPEC.match(range_header.strip())
    if not m:
        return _RangePlan("full")

    first, last, suffix = m.groups()
    return _plan_range(
        None if first is None else int(first), int(last) if last else None,
        None if suffix is None else int(suffix), total_size,
    )


def _plan_range(first: int | None, last: int | None, suffix: int | None, total_size: int | None) -> _RangePlan:
    if suffix is not None:
        n = suffix
        if n == 0 or total_size == 0:
            return _RangePlan("unsatisfiable")
        if total_size is None:
            return _RangePlan("full")
        start = max(0, total_size - n)
        return _RangePlan("partial", start, total_size - 1)

    start = first
    if total_size is not None and start >= total_size:
        return _RangePlan("unsatisfiable")
    if last is None:
        if total_size is None:
            return _RangePlan("full")
        return _RangePlan("partial", start, total_size - 1)

    end = last
    if end < start:
        return _RangePlan("full")
    if total_size is None:
        return _RangePlan("full")
    end = min(end, total_size - 1)
    return _RangePlan("partial", start, end)


async def _slice_byte_stream(source, range_start: int, range_end: int):
    if range_start > _DISCARD_WARN_BYTES:
        logger.warning(
            "Synthesising a 206 by discarding %.1f MB of upstream body — "
            "this host ignores Range",
            range_start / 1_048_576,
        )
    skipped = 0
    async for chunk in source:
        chunk_end = skipped + len(chunk)
        if chunk_end <= range_start:
            skipped += len(chunk)
            continue
        start_in_chunk = max(0, range_start - skipped)
        end_in_chunk = min(len(chunk), range_end + 1 - skipped)
        portion = chunk[start_in_chunk:end_in_chunk]
        if portion:
            yield portion
        skipped += len(chunk)
        if skipped > range_end:
            break


async def _health(fn, *args, **kwargs):
    try:
        return await asyncio.to_thread(fn, *args, **kwargs)
    except OSError as e:
        logger.warning("host health unavailable: %s", e)
        return None


async def _record_stream_outcome(provider: str | None, link: str, exc: Exception | None) -> None:
    if provider is None:
        return
    if exc is None or isinstance(exc, NonMediaError) or (
        isinstance(exc, UpstreamStatusError) and exc.status_code < 500
    ):
        await _health(host_health.record_success, provider)
        return
    if isinstance(exc, httpx.PoolTimeout):
        return
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
        hard = True
    elif isinstance(exc, (httpx.TransportError, ValueError)):
        hard = False
    else:
        return
    await _health(host_health.record_failure, provider, link, hard=hard, error=type(exc).__name__)


@router.get("/hosts")
async def list_stream_hosts() -> Response:
    """Health of each streaming provider, from real /stream traffic and recovery probes."""
    hosts = await asyncio.to_thread(host_health.snapshot)
    return Response(
        content=json.dumps({"hosts": hosts}),
        media_type=MIME_JSON,
        headers={"Cache-Control": "public, max-age=30"},
    )


async def _stream_target(url: str) -> tuple[str, str | None]:
    stream_url = resolve_stream_url(url)
    if stream_url is None:
        raise HTTPException(status_code=400, detail="URL is not from a supported streaming host")
    if not is_allowed_domain(stream_url, ALLOWED_STREAM_HOSTS):
        raise HTTPException(status_code=403, detail="Domain not allowed for audio streaming")
    provider = host_health.provider_of(stream_url)
    if provider and (outage := await _health(host_health.refusing, provider)):
        raise HTTPException(
            status_code=503,
            detail=f"{outage['host']} is temporarily unavailable",
            headers={"Retry-After": "60"},
        )
    return stream_url, provider


def _client_range(range_header: str | None) -> tuple[str | None, int, bool]:
    spec = _RANGE_SPEC.match(range_header.strip()) if range_header else None
    if range_header and (not spec or (spec[1] and spec[2] and int(spec[2]) < int(spec[1]))):
        return None, 0, False
    if not range_header:
        return None, 0, False
    start = re.match(r"bytes=(\d{1,19})-", range_header, re.ASCII)
    if start:
        return range_header, int(start.group(1)), False
    return range_header, 0, bool(re.match(r"bytes=-\d+", range_header, re.ASCII))


def _upstream_status_exception(e: UpstreamStatusError) -> HTTPException:
    if e.status_code in (404, 410):
        return HTTPException(status_code=404, detail="Upstream file not found")
    if e.status_code == 429:
        return HTTPException(status_code=429, detail="Upstream rate limited", headers={"Retry-After": "30"})
    if e.status_code in (401, 403):
        return HTTPException(status_code=424, detail="upstream_forbidden")
    if 400 <= e.status_code < 500:
        return HTTPException(status_code=e.status_code, detail="Upstream refused the request")
    return HTTPException(status_code=503, detail=UPSTREAM_ERROR)


async def _open_stream(url: str, stream_url: str, provider: str | None, range_header: str | None) -> httpx.Response:
    try:
        resp = await stream_audio(stream_url, range_header=range_header)
    except GdriveInterstitialError as e:
        logger.warning("gdrive interstitial for %s: %s", stream_url, e)
        await _record_stream_outcome(provider, url, None)
        raise HTTPException(status_code=409, detail="gdrive_interstitial") from e
    except UpstreamStatusError as e:
        logger.warning("Stream upstream %s for %s", e.status_code, stream_url)
        await _record_stream_outcome(provider, url, e)
        raise _upstream_status_exception(e) from e
    except NonMediaError as e:
        logger.warning("Stream non-media for %s: %s", stream_url, e)
        await _record_stream_outcome(provider, url, e)
        raise HTTPException(status_code=415, detail="not_media") from e
    except ValueError as e:
        logger.warning("Stream error for %s: %s", stream_url, e)
        await _record_stream_outcome(provider, url, e)
        raise HTTPException(status_code=503, detail=UPSTREAM_ERROR) from e
    except Exception as e:
        log_upstream_failure("Stream error", stream_url, e)
        await _record_stream_outcome(provider, url, e)
        raise HTTPException(status_code=503, detail=UPSTREAM_ERROR) from e
    return resp


async def _refusal_response(resp: httpx.Response) -> Response | None:
    if resp.status_code == 403:
        await resp.aclose()
        raise HTTPException(status_code=424, detail="upstream_forbidden")
    if resp.status_code == 416:
        cr = resp.headers.get("content-range")
        await resp.aclose()
        return Response(status_code=416, headers={"Content-Range": cr or "bytes */*"})
    return None


class _UpstreamBody:

    def __init__(self, resp: httpx.Response):
        self.resp = resp
        self.iterator = resp.aiter_bytes()
        self.prepend = b""

    async def sniff(self, url: str) -> bytes:
        try:
            while len(self.prepend) < SNIFF_BYTES:
                self.prepend += await self.iterator.__anext__()
        except StopAsyncIteration:
            pass
        except Exception as exc:
            await self.resp.aclose()
            logger.warning("stream first-chunk read failed for %s: %s", url[:80], exc)
            raise HTTPException(status_code=503, detail="Upstream read error") from exc
        return self.prepend

    async def _chunks(self):
        if self.prepend:
            yield self.prepend
        async for chunk in self.iterator:
            yield chunk

    async def _closing(self, iterator):
        try:
            async for chunk in iterator:
                yield chunk
        finally:
            await self.resp.aclose()

    def stream(self):
        return self._closing(self._chunks())

    def slice(self, start: int, end: int):
        return self._closing(_slice_byte_stream(self._chunks(), start, end))


def _passthrough_206_headers(resp: httpx.Response, ct: str | None) -> dict[str, str]:
    headers: dict[str, str] = {"Accept-Ranges": "bytes"}
    if ct:
        headers["Content-Type"] = ct
    cr = resp.headers.get("content-range")
    if cr:
        headers["Content-Range"] = cr
        cr_match = re.match(r"bytes (\d{1,18})-(\d{1,18})/", cr, re.ASCII)
        if cr_match and int(cr_match.group(2)) >= int(cr_match.group(1)):
            headers["Content-Length"] = str(int(cr_match.group(2)) - int(cr_match.group(1)) + 1)
    if "Content-Length" not in headers:
        cl = parse_content_length(resp.headers.get("content-length"))
        if cl is not None:
            headers["Content-Length"] = str(cl)
    return headers


def _full_body_headers(ct: str | None, total_size: int | None) -> dict[str, str]:
    headers = {"Accept-Ranges": "bytes"}
    if ct:
        headers["Content-Type"] = ct
    if total_size is not None:
        headers["Content-Length"] = str(total_size)
    return headers


async def _synthesized_range_response(
    body: _UpstreamBody, range_header: str, total_size: int | None, ct: str | None,
) -> Response:
    plan = _plan_synthesized_range(range_header, total_size)
    if plan.kind == "unsatisfiable":
        await body.resp.aclose()
        cr_total = str(total_size) if total_size is not None else "*"
        return Response(status_code=416, headers={"Content-Range": f"bytes */{cr_total}"})
    headers = {"Accept-Ranges": "bytes", "Content-Type": ct or MIME_OCTET}
    if plan.kind == "full":
        return StreamingResponse(body.stream(), status_code=200, headers=headers, media_type=ct or MIME_OCTET)
    headers["Content-Length"] = str(plan.end - plan.start + 1)
    headers["Content-Range"] = f"bytes {plan.start}-{plan.end}/{total_size}"
    return StreamingResponse(
        body.slice(plan.start, plan.end), status_code=206, headers=headers, media_type=ct or MIME_OCTET,
    )


@router.get("/stream", responses={
    400: {"description": "Bad Request"},
    403: {"description": "Forbidden"},
    404: {"description": "Not Found"},
    409: {"description": "Conflict"},
    415: {"description": "Unsupported Media Type"},
    424: {"description": "Failed Dependency"},
    429: {"description": "Too Many Requests"},
    503: {"description": "Service Unavailable"},
})
async def proxy_stream(
    request: Request,
    url: str = Query(..., description="Original file-sharing link"),
):
    """Proxy an audio stream from a supported file-sharing host."""
    stream_url, provider = await _stream_target(url)
    range_header, range_start, is_suffix_range = _client_range(request.headers.get("range"))
    resp = await _open_stream(url, stream_url, provider, range_header)
    sniffs = resp.status_code == 200 or (resp.status_code == 206 and range_start == 0 and not is_suffix_range)
    if not sniffs:
        await _record_stream_outcome(provider, url, None)
    refusal = await _refusal_response(resp)
    if refusal is not None:
        return refusal

    ct = fix_audio_mime(
        resp.headers.get("content-type"), url=str(resp.url), content_disposition=resp.headers.get("content-disposition")
    )
    total_size = parse_content_length(resp.headers.get("content-length"))
    body = _UpstreamBody(resp)
    if sniffs:
        try:
            head = await body.sniff(url)
        except HTTPException:
            await _record_stream_outcome(provider, url, httpx.ReadError("no first chunk"))
            raise
        await _record_stream_outcome(provider, url, None)
        sniffed = sniff_audio_format(head[:SNIFF_BYTES])
        if sniffed:
            ct = sniffed
        elif is_non_media(head):
            await resp.aclose()
            logger.warning("stream is not media: %s starts with %r", url[:120], head[:16])
            raise HTTPException(status_code=415, detail="Not an audio or video file")

    if resp.status_code == 206:
        headers = _passthrough_206_headers(resp, ct)
        return StreamingResponse(body.stream(), status_code=206, headers=headers, media_type=ct or MIME_OCTET)
    if not range_header:
        headers = _full_body_headers(ct, total_size)
        return StreamingResponse(body.stream(), status_code=200, headers=headers, media_type=ct or MIME_OCTET)
    return await _synthesized_range_response(body, range_header, total_size, ct)
