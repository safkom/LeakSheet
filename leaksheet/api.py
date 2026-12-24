
from __future__ import annotations

import asyncio
import bisect
import gzip
import hashlib
import hmac
import io
import json
import logging
import os
import re
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx
from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi.datastructures import Headers
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field, field_validator

from leaksheet.config import (
    ARTISTGRID_URL,
    USER_AGENT,
    COMMIT,
    VERSION,
    _image_host_allowed,
    _is_allowed_domain,
)
from leaksheet import host_health, prewarm
from leaksheet.models import Artist, TrackerEntry, slugify
from leaksheet.tracker_seed import SEED_TRACKERS
from leaksheet.fetcher import (
    AccessDeniedError,
    CACHE_DIR,
    _era_art_base,
    _image_cache_key,
    read_art_pointer,
    update_art_pointer,
    _atomic_write_bytes,
    _normalize_url,
    request_key,
    async_fetch_and_parse,
    cached_state,
    clear_cache,
    close_sheets_client,
    drop_cached_entry,
    fetch_artistgrid_entries,
    get_cached_parsed_bytes,
    read_packed,
    store_packed,
    serialize_artist,
    content_hash,
    DEFAULT_CACHE_TTL,
    InvalidURLError,
    NetworkError,
    NoTablesError,
    ParseError,
    PhaseTimer,
    SERVE_STALE_TTL,
    SignedOutError,
    SourceGoneError,
    unlink_if_older,
)
from leaksheet.streaming import (
    get_capped,
    ALLOWED_STREAM_HOSTS,
    GdriveInterstitialError,
    NonMediaError,
    PublicOnlyAsyncTransport,
    TTLCache,
    UpstreamStatusError,
    close_shared_client,
    resolve_metadata_url,
    resolve_stream_url,
    stream_audio,
    _get_shared_client,
)

_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s pid=%(process)d %(message)s"
_CONTROL_CHARS = {c: f"\\x{c:02x}" for c in (*range(32), 127, 0x85, 0x2028, 0x2029)}


class _OneLineFormatter(logging.Formatter):
    def formatMessage(self, record: logging.LogRecord) -> str:
        return super().formatMessage(record).translate(_CONTROL_CHARS)


_log_handler = logging.StreamHandler()
_log_handler.setFormatter(_OneLineFormatter(_LOG_FORMAT))
logging.basicConfig(handlers=[_log_handler])
logging.getLogger().setLevel((os.environ.get("LEAKSHEET_LOG_LEVEL") or "INFO").upper())
for _noisy in ("httpx", "httpcore", "uvicorn.access"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

_MIME_MP4 = "audio/mp4"
_MIME_OGG = "audio/ogg"
_MIME_FLAC = "audio/flac"
_MIME_WAV = "audio/wav"
_MIME_MPEG = "audio/mpeg"
_MIME_OCTET = "application/octet-stream"
_MIME_JSON = "application/json"
_UNEXPECTED_HEAD = "unexpected payload head"
_UPSTREAM_ERROR = "Upstream error"
_TAG_CODEC_PROFILE = "CODEC PROFILE"
_TAG_SAMPLE_RATE = "SAMPLE RATE"
_TAG_BITS = "BITS PER SAMPLE"
_TAG_CHANNELS = "NUMBER OF CHANNELS"


_SECRET_ENV = ("LEAKSHEET_GOOGLE_API_KEY", "LEAKSHEET_ADMIN_TOKEN")


def _redact(value, secrets: list[str]):
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, "[Filtered]")
        return value
    if isinstance(value, dict):
        return {k: _redact(v, secrets) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact(v, secrets) for v in value]
    return value


def _scrub_secrets(payload: dict, _hint: dict) -> dict:
    secrets = [v for name in _SECRET_ENV if len(v := os.environ.get(name, "").strip()) >= 8]
    return _redact(payload, secrets) if secrets else payload


def _sentry_options(dsn: str) -> dict:
    from sentry_sdk.integrations.fastapi import FastApiIntegration
    from sentry_sdk.integrations.starlette import StarletteIntegration
    from sentry_sdk.scrubber import DEFAULT_DENYLIST, EventScrubber

    return {
        "dsn": dsn,
        "release": f"leaksheet-api@{VERSION}",
        "dist": COMMIT,
        "enable_logs": True,
        "traces_sample_rate": 0.0,
        "send_default_pii": False,
        "event_scrubber": EventScrubber(
            denylist=DEFAULT_DENYLIST + ["cf-connecting-ip", "true-client-ip", "x-admin-token", "x-goog-api-key"]
        ),
        "before_send": _scrub_secrets,
        "before_send_log": _scrub_secrets,
        "integrations": [
            StarletteIntegration(failed_request_status_codes=set()),
            FastApiIntegration(failed_request_status_codes=set()),
        ],
    }


if _sentry_dsn := os.environ.get("SENTRY_DSN"):
    import sentry_sdk
    from sentry_sdk.integrations.logging import ignore_logger_for_sentry_logs

    for _server_logger in ("uvicorn.error", "gunicorn.error"):
        ignore_logger_for_sentry_logs(_server_logger)
    sentry_sdk.init(**_sentry_options(_sentry_dsn))

logger = logging.getLogger(__name__)


_MIME_CORRECTIONS: dict[str, str] = {
    "audio/m4a": _MIME_MP4,
    "audio/m4b": _MIME_MP4,
    "audio/x-m4a": _MIME_MP4,
}

_NON_MEDIA_SIGNATURES = (b"%PDF", b"PK\x03\x04", b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"Rar!", b"7z\xbc\xaf")


def _is_non_media(head: bytes) -> bool:
    if head.startswith(_NON_MEDIA_SIGNATURES):
        return True
    return head.lstrip()[:9].lower().startswith((b"<!doctype", b"<html"))


def _sniff_audio_format(header: bytes) -> str | None:
    if not header:
        return None

    if header[:4] == b"OggS":
        return _MIME_OGG
    if 0 < len(header) < 4 and b"OggS".startswith(header):
        return _MIME_OGG
    if 2 <= len(header) < 4:
        if b"fLaC".startswith(header):
            return _MIME_FLAC
        if b"ID3".startswith(header):
            return _MIME_MPEG

    if header[:4] == b"fLaC":
        return _MIME_FLAC

    if header[:4] == b"RIFF" and (len(header) < 12 or header[8:12] == b"WAVE"):
        return _MIME_WAV

    if header[:3] == b"ID3":
        return _MIME_MPEG

    if len(header) >= 2 and header[0] == 0xFF and (header[1] & 0xE0) == 0xE0:
        return _MIME_MPEG

    if len(header) >= 8 and header[4:8] == b"ftyp":
        return _MIME_MP4

    if len(header) >= 8 and header[4:8] in _MP4_BOXES:
        return _MIME_MP4

    return None

_MP4_BOXES = {b"moov", b"mdat", b"free", b"skip", b"wide", b"pnot"}

_SNIFF_BYTES = 16

_EXT_TO_MIME: dict[str, str] = {
    ".m4a": _MIME_MP4,
    ".m4b": _MIME_MP4,
    ".mp3": _MIME_MPEG,
    ".ogg": _MIME_OGG,
    ".oga": _MIME_OGG,
    ".flac": _MIME_FLAC,
    ".aac": "audio/aac",
    ".wav": _MIME_WAV,
}

_CD_FILENAME_RE = re.compile(
    r'filename\*?=(?:UTF-8\'\')?["\']?([^;\n"\']+)', re.IGNORECASE
)


def _ext_from_content_disposition(cd: str) -> str:
    m = _CD_FILENAME_RE.search(cd)
    if m:
        from posixpath import splitext
        _, ext = splitext(m.group(1).strip())
        return ext.lower()
    return ""


def _fix_audio_mime(
    ct: str | None,
    url: str | None = None,
    content_disposition: str | None = None,
) -> str:
    if not ct:
        base = ""
    else:
        base = ct.split(";")[0].strip().lower()

    if base in _MIME_CORRECTIONS:
        return _MIME_CORRECTIONS[base]

    if base in (_MIME_OCTET, "binary/octet-stream", ""):
        if content_disposition:
            ext = _ext_from_content_disposition(content_disposition)
            if ext in _EXT_TO_MIME:
                return _EXT_TO_MIME[ext]

        if url:
            from posixpath import splitext
            path = urlparse(url).path
            ext = splitext(path)[1].lower()
            if ext in _EXT_TO_MIME:
                return _EXT_TO_MIME[ext]

        return _MIME_MPEG

    return base


_CC_SHEET = "public, max-age=300"
_CC_IMAGE = "public, max-age=86400"
_CC_METADATA = "public, max-age=3600"
_CC_TRACKERS_STALE = "public, max-age=600"


_GOOGLE_IMAGE_DOMAINS = {
    "googleusercontent.com", "ggpht.com", "google.com", "gstatic.com",
}


_proxy_client: httpx.AsyncClient | None = None


# See docs/decisions.md::api.py::_get_proxy_client
def _get_proxy_client() -> httpx.AsyncClient:
    global _proxy_client
    if _proxy_client is None or _proxy_client.is_closed:
        _proxy_client = httpx.AsyncClient(
            timeout=15,
            follow_redirects=True,
            transport=PublicOnlyAsyncTransport(),
            headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept": "image/webp,image/apng,image/*,*/*;q=0.8",
            },
        )
    return _proxy_client


class _StreamSafeGZipMiddleware(GZipMiddleware):

    _GZIP_EXEMPT_PATHS = {"/stream", "/image-proxy"}

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("path", "").rstrip("/") in self._GZIP_EXEMPT_PATHS:
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


@asynccontextmanager
async def lifespan(app: FastAPI):
    loops = [asyncio.create_task(host_health.probe_forever())]
    if os.environ.get("LEAKSHEET_PREWARM") == "1":
        loops.append(asyncio.create_task(_prewarm_forever()))
    yield
    for loop in loops:
        loop.cancel()
    if _proxy_client is not None:
        await _proxy_client.aclose()
    await close_shared_client()
    await close_sheets_client()


app = FastAPI(
    title="LeakSheet",
    description="Parser + API for Google Spreadsheet-based music tracker documents",
    version=VERSION,
    lifespan=lifespan,
    openapi_url=None,
)

_GZIP_LEVEL = 6

app.add_middleware(_StreamSafeGZipMiddleware, minimum_size=1000, compresslevel=_GZIP_LEVEL)


_RATE_LIMIT_PATHS = ("/sheet", "/stream", "/metadata")
_IMAGE_RATE_LIMIT_MULTIPLIER = 10
_ADMIN_RATE_LIMIT_PER_MIN = 10
_RATE_LIMIT_WINDOW_S = 60.0
_rate_hits: dict[str, list[float]] = {}
_rate_last_prune = 0.0


# See docs/decisions.md::api.py::_client_ip
def _client_ip(scope) -> str:
    client = scope.get("client")
    peer = client[0] if client else "unknown"
    try:
        hops = int(os.environ.get("LEAKSHEET_TRUSTED_PROXY_HOPS", "0") or 0)
    except ValueError:
        hops = 0
    if hops <= 0:
        return peer
    forwarded = Headers(scope=scope).get("x-forwarded-for", "")
    chain = [p.strip() for p in forwarded.split(",") if p.strip()]
    return chain[-hops] if len(chain) >= hops else peer


def _admin_token_ok(scope) -> bool:
    expected = os.environ.get("LEAKSHEET_ADMIN_TOKEN", "").encode()
    provided = next((v for k, v in scope.get("headers", ()) if k == b"x-admin-token"), b"")
    return bool(expected) and hmac.compare_digest(provided, expected)


# See docs/decisions.md::api.py::_RateLimitMiddleware
class _RateLimitMiddleware:

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and self._should_limit(scope):
            resp = Response(
                status_code=429,
                content="Too Many Requests",
                headers={"Retry-After": str(int(_RATE_LIMIT_WINDOW_S))},
            )
            await resp(scope, receive, send)
            return
        await self.app(scope, receive, send)

    def _should_limit(self, scope) -> bool:
        path = scope.get("path", "").rstrip("/")
        if path.endswith("/cache/clear"):
            return not _admin_token_ok(scope) and self._over("|admin", _ADMIN_RATE_LIMIT_PER_MIN, scope)
        try:
            limit = int(os.environ.get("LEAKSHEET_RATE_LIMIT_PER_MIN", "0") or 0)
        except ValueError:
            limit = 0
        if limit <= 0:
            return False
        if path.endswith("/image-proxy"):
            key_suffix, limit = "|img", limit * _IMAGE_RATE_LIMIT_MULTIPLIER
        elif any(path.endswith(p) for p in _RATE_LIMIT_PATHS):
            key_suffix = ""
        else:
            return False
        return self._over(key_suffix, limit, scope)

    def _over(self, key_suffix: str, limit: int, scope) -> bool:
        key = _client_ip(scope) + key_suffix
        now = time.monotonic()
        cutoff = now - _RATE_LIMIT_WINDOW_S
        hits = _rate_hits.setdefault(key, [])
        del hits[: bisect.bisect_right(hits, cutoff)]
        if len(hits) >= limit:
            return True
        hits.append(now)
        self._maybe_prune(now, cutoff)
        return False

    @staticmethod
    def _maybe_prune(now: float, cutoff: float) -> None:
        global _rate_last_prune
        if now - _rate_last_prune <= _RATE_LIMIT_WINDOW_S:
            return
        _rate_last_prune = now
        for k in [k for k, v in _rate_hits.items() if not v or v[-1] < cutoff]:
            _rate_hits.pop(k, None)


app.add_middleware(_RateLimitMiddleware)

_PARSE_DEADLINE_S = 110.0

# See docs/decisions.md::api.py::_parses
_parses: dict[str, tuple[asyncio.Task, list[Callable[[dict], None]], PhaseTimer]] = {}


async def _parse_once(
    url: str,
    *,
    cache_ttl: float,
    use_cache: bool,
    write_cache: bool,
    timer: PhaseTimer | None = None,
) -> tuple[Artist, asyncio.Task]:
    key = request_key(url)
    entry = _parses.get(key)
    if entry is None:
        listeners: list[Callable[[dict], None]] = []

        def broadcast(event: dict) -> None:
            for listener in listeners:
                listener(event)

        shared = PhaseTimer(on_progress=broadcast)

        async def run() -> tuple[Artist, asyncio.Task]:
            async with asyncio.timeout(_PARSE_DEADLINE_S):
                artist = await async_fetch_and_parse(
                    url, artist_name=None, cache_ttl=cache_ttl,
                    use_cache=use_cache, write_cache=write_cache, timer=shared,
                )
            return artist, _spawn_detached(_warm_era_art(artist, url))

        entry = (asyncio.create_task(run()), listeners, shared)
        _parses[key] = entry
        entry[0].add_done_callback(
            lambda _task, mine=entry: _parses.pop(key) if _parses.get(key) is mine else None
        )

    task, listeners, shared = entry
    if timer is not None and timer.on_progress is not None:
        listeners.append(timer.on_progress)
    try:
        return await asyncio.shield(task)
    finally:
        if timer is not None:
            if timer.on_progress in listeners:
                listeners.remove(timer.on_progress)
            for name, seconds in shared.phases.items():
                timer.phases[name] = timer.phases.get(name, 0.0) + seconds
            timer.tabs.update(shared.tabs)
            timer.api_tabs_asked += shared.api_tabs_asked
            timer.api_tabs_served += shared.api_tabs_served


async def _background_revalidate(url: str) -> None:
    key = request_key(url)
    if time.monotonic() < _revalidate_backoff.get(key, 0.0):
        return
    _, age = await asyncio.to_thread(cached_state, url)
    if age is not None and age < DEFAULT_CACHE_TTL:
        return
    timer = PhaseTimer()
    try:
        artist, warm = await _parse_once(url, cache_ttl=0, use_cache=True, write_cache=True, timer=timer)
        await asyncio.shield(warm)
        if artist._wire is None:
            _revalidate_backoff[key] = time.monotonic() + _REVALIDATE_BACKOFF_S
        logger.info("sheet_timing url=%s status=refresh %s", url[:80], timer.log_line())
    except Exception as e:
        _revalidate_backoff[key] = time.monotonic() + _REVALIDATE_BACKOFF_S
        logger.warning("Background revalidation failed for %s: %r %s", url[:80], e, timer.log_line())
        if isinstance(e, (SignedOutError, SourceGoneError)):
            try:
                await asyncio.to_thread(drop_cached_entry, url)
            except OSError:
                logger.exception("Could not drop the cached entry for %s", url[:80])


async def _prewarm_once() -> None:
    listed = [TrackerEntry(**entry) for entry in json.loads((await list_trackers()).body)]
    url = await asyncio.to_thread(lambda: prewarm.claim_due(prewarm.popular(listed)))
    if url is not None:
        await _background_revalidate(url)


async def _prewarm_forever() -> None:
    while True:
        await asyncio.sleep(prewarm.TICK_S)
        try:
            await _prewarm_once()
        except Exception as e:
            logger.warning("prewarm round failed: %r", e)


# See docs/decisions.md::api.py::_background_revalidate
_REVALIDATE_BACKOFF_S = 15 * 60.0
_revalidate_backoff: dict[str, float] = {}


def _parse_if_none_match(header_value: str) -> str:
    if not header_value:
        return ""
    first = header_value.split(",", 1)[0].strip()
    if not first or first == "*":
        return ""
    if first[:2] in ("W/", "w/"):
        first = first[2:].lstrip()
    return first.strip().strip('"')


class SheetRequest(BaseModel):
    url: str = Field(..., description="Tracker URL (Google Sheets htmlview or custom domain)")
    artist_name: str | None = Field(None, max_length=300, description="Override inferred artist name")
    use_cache: bool = Field(True, description="Whether to use cached data")
    force_refresh: bool = Field(False, description="Force a fresh fetch, ignoring cache")

    @field_validator("url", "artist_name", mode="before")
    @classmethod
    def _replace_lone_surrogates(cls, value: object) -> object:
        return value.encode("utf-8", "replace").decode() if isinstance(value, str) else value


def _sheet_headers(etag: str, status: str, timer: PhaseTimer | None = None) -> dict[str, str]:
    headers = {
        "ETag": f'"{etag}"',
        "X-Cache-Status": status,
        "Cache-Control": _CC_SHEET,
        "Vary": "Accept",
    }
    if timer is not None:
        headers["Server-Timing"] = timer.server_timing_header()
    return headers


async def _validated_304(req: SheetRequest, request: Request, bg: BackgroundTasks) -> Response | None:
    if_none_match = _parse_if_none_match(request.headers.get("if-none-match", ""))
    if not if_none_match:
        return None
    server_etag, age = await asyncio.to_thread(cached_state, req.url)
    if not server_etag or _display_etag(server_etag, req.artist_name) != if_none_match:
        return None
    if age is None or age >= SERVE_STALE_TTL:
        return None
    if age > DEFAULT_CACHE_TTL:
        bg.add_task(_background_revalidate, req.url)
    return Response(status_code=304, headers=_sheet_headers(if_none_match, "validated"))


def _pack(body: bytes) -> bytes:
    return gzip.compress(body, _GZIP_LEVEL)


def _packed_hit(req: SheetRequest) -> tuple[bytes, str, float] | None:
    source_hash, age = cached_state(req.url)
    if source_hash is None or age is None or age > SERVE_STALE_TTL:
        return None
    etag = _display_etag(source_hash, req.artist_name)
    packed = read_packed(req.url, etag)
    return None if packed is None else (packed, etag, age)


def _pack_and_store(req: SheetRequest, raw: bytes, source_hash: str, etag: str) -> bytes:
    packed = _pack(raw)
    store_packed(req.url, source_hash, etag, packed)
    return packed


# See docs/decisions.md::api.py::swr-fast-path
async def _cached_sheet(req: SheetRequest, request: Request, bg: BackgroundTasks) -> Response | None:
    timer = PhaseTimer()
    wants_gzip = "gzip" in request.headers.get("accept-encoding", "")
    with timer.phase("cache_read"):
        hit = await asyncio.to_thread(_packed_hit, req) if wants_gzip else None
        cached = hit or await asyncio.to_thread(get_cached_parsed_bytes, req.url, SERVE_STALE_TTL)
    if cached is None:
        return None
    body, etag, age = cached
    if hit is None:
        source_hash = etag
        if req.artist_name:
            with timer.phase("rename"):
                body, etag = await asyncio.to_thread(_with_display_name, body, etag, req.artist_name)
        if wants_gzip:
            with timer.phase("pack"):
                body = await asyncio.to_thread(_pack_and_store, req, body, source_hash, etag)
    is_stale = age > DEFAULT_CACHE_TTL
    if is_stale:
        bg.add_task(_background_revalidate, req.url)
    headers = _sheet_headers(etag, "stale" if is_stale else "hit", timer)
    if wants_gzip:
        headers |= {"Content-Encoding": "gzip", "Vary": "Accept, Accept-Encoding"}
    return Response(content=body, media_type=_MIME_JSON, headers=headers)


@app.post("/sheet", responses={
    400: {"description": "Bad Request"},
    404: {"description": "Not Found"},
    503: {"description": "Service Unavailable"},
})
async def parse_sheet(
    req: SheetRequest,
    request: Request,
    bg: BackgroundTasks,
):
    """Fetch and parse a tracker spreadsheet."""
    use_cache = req.use_cache and not req.force_refresh
    try:
        _normalize_url(req.url)
    except InvalidURLError as e:
        raise _sheet_http_error(req, e) from e
    if use_cache:
        cached = await _validated_304(req, request, bg) or await _cached_sheet(req, request, bg)
        if cached is not None:
            return cached

    if _NDJSON in request.headers.get("accept", ""):
        return _stream_sheet(req)
    timer = PhaseTimer()
    try:
        body, etag = await _parse_for_response(req, timer)
    except Exception as e:
        raise _sheet_http_error(req, e) from e
    logger.info("sheet_timing url=%s status=miss %s", req.url[:80], timer.log_line())
    return Response(content=body, media_type=_MIME_JSON, headers=_sheet_headers(etag, "miss", timer))


_NDJSON = "application/x-ndjson"


async def _parse_for_response(req: SheetRequest, timer: PhaseTimer) -> tuple[bytes, str]:
    artist, _warm = await _parse_once(
        req.url,
        cache_ttl=0 if req.force_refresh else DEFAULT_CACHE_TTL,
        use_cache=req.use_cache and not req.force_refresh,
        write_cache=req.use_cache,
        timer=timer,
    )
    if not artist.total_versions:
        failed, total = timer.tab_counts()
        if failed or not any(t.entries for t in artist.tabs):
            logger.warning("sheet parsed empty for %s: failed_tabs=%d/%d", req.url[:120], failed, total)
            if failed:
                raise HTTPException(status_code=503, detail="This tracker's tabs did not load. Please try again.")
            raise HTTPException(status_code=404, detail="No songs found in this tracker.")

    wire = artist._wire
    if wire is None:
        with timer.phase("serialize"):
            wire = await asyncio.to_thread(serialize_artist, artist)
    if req.artist_name:
        with timer.phase("rename"):
            return await asyncio.to_thread(_with_display_name, *wire, req.artist_name)
    return wire


def _display_etag(etag: str, artist_name: str | None) -> str:
    return content_hash(f"{etag}:{artist_name}".encode()) if artist_name else etag


def _leading_name_and_slug(head: str) -> tuple[tuple[str, str], int]:
    if not head.startswith("{"):
        raise ValueError(_UNEXPECTED_HEAD)
    decoder = json.JSONDecoder()
    values = []
    i = 0
    for key in ("name", "slug"):
        i = _skip_json_ws(head, i + 1)
        found, i = decoder.raw_decode(head, i)
        i = _skip_json_ws(head, i)
        if found != key or head[i:i + 1] != ":":
            raise ValueError(_UNEXPECTED_HEAD)
        value, i = decoder.raw_decode(head, _skip_json_ws(head, i + 1))
        values.append(value)
        i = _skip_json_ws(head, i)
        if head[i:i + 1] != ",":
            raise ValueError(_UNEXPECTED_HEAD)
    return (values[0], values[1]), i


def _skip_json_ws(text: str, i: int) -> int:
    while i < len(text) and text[i] in " \t\n\r":
        i += 1
    return i


def _with_display_name(raw: bytes, etag: str, artist_name: str) -> tuple[bytes, str]:
    tagged = _display_etag(etag, artist_name)
    slug = slugify(artist_name)
    head = raw[:4096].decode("utf-8", errors="ignore")
    try:
        (name, old_slug), end = _leading_name_and_slug(head)
    except ValueError:
        data = json.loads(raw)
        data["name"], data["slug"] = artist_name, slug
        return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(), tagged
    if (name, old_slug) == (artist_name, slug):
        return raw, tagged
    rest = raw[len(head[:end].encode("utf-8")):]
    new_head = f'{{"name": {json.dumps(artist_name, ensure_ascii=False)}, "slug": {json.dumps(slug, ensure_ascii=False)}'
    return new_head.encode("utf-8") + rest, tagged


def _sheet_http_error(req: SheetRequest, e: Exception) -> HTTPException:
    if isinstance(e, HTTPException):
        return e
    if isinstance(e, InvalidURLError):
        logger.info("sheet link refused for %s: %s", req.url[:120], e)
        return HTTPException(status_code=400, detail=f"Invalid URL: {e}")
    if isinstance(e, AccessDeniedError):
        logger.info("sheet access denied for %s", req.url[:120])
        return HTTPException(
            status_code=403,
            detail="This tracker is private or has been taken down.",
        )
    if isinstance(e, (httpx.InvalidURL, UnicodeError)):
        logger.info("sheet link refused for %s: %r", req.url[:120], e)
        return HTTPException(status_code=400, detail="Invalid URL")
    if isinstance(e, TimeoutError):
        logger.warning("sheet parse exceeded %ss for %s", _PARSE_DEADLINE_S, req.url[:120])
        return HTTPException(status_code=503, detail="This tracker took too long to load. Please try again.")
    if isinstance(e, NetworkError):
        logger.warning("sheet network error for %s: %s", req.url[:120], e)
        return HTTPException(status_code=503, detail="Could not reach the tracker source.")
    if isinstance(e, NoTablesError):
        logger.warning("sheet has no table data at %s: %s", req.url[:120], e)
        return HTTPException(status_code=404, detail="No table data found at that URL.")
    if isinstance(e, (ParseError, ValueError)):
        logger.warning("sheet parse error for %s: %s", req.url[:120], e)
        return HTTPException(status_code=422, detail="Could not parse this tracker.")
    logger.error("Unhandled error during the parse of %s: %r", req.url[:120], e, exc_info=e)
    return HTTPException(status_code=500, detail="Internal error")


def _stream_sheet(req: SheetRequest) -> StreamingResponse:
    queue: asyncio.Queue[bytes | None] = asyncio.Queue()

    def emit(event: dict) -> None:
        queue.put_nowait(json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode() + b"\n")

    timer = PhaseTimer(on_progress=emit)

    async def run() -> None:
        try:
            body, etag = await _parse_for_response(req, timer)
            emit({
                "type": "artist",
                "etag": etag,
                "bytes": len(body),
                "timing": timer.server_timing_header(),
            })
            queue.put_nowait(body)
            queue.put_nowait(b"\n")
            logger.info("sheet_timing url=%s status=miss stream %s", req.url[:80], timer.log_line())
        except Exception as e:
            err = _sheet_http_error(req, e)
            emit({"type": "error", "status": err.status_code, "detail": err.detail})
        finally:
            queue.put_nowait(None)

    _spawn_detached(run())

    async def body_iter():
        while (item := await queue.get()) is not None:
            yield item

    headers = {
        "X-Cache-Status": "miss",
        "Cache-Control": "no-store",
        "Vary": "Accept",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(body_iter(), media_type=_NDJSON, headers=headers)


@app.post("/cache/clear", responses={
    401: {"description": "Unauthorized"},
    503: {"description": "Service Unavailable"},
})
async def clear_fetch_cache(request: Request):
    """Clear the URL fetch cache (privileged)."""
    admin_token = os.environ.get("LEAKSHEET_ADMIN_TOKEN")
    if not admin_token:
        raise HTTPException(
            status_code=503,
            detail="cache clear disabled: set LEAKSHEET_ADMIN_TOKEN to enable",
        )
    # See docs/decisions.md::api.py::clear_fetch_cache
    provided = request.headers.get("x-admin-token", "")
    if not hmac.compare_digest(provided.encode("utf-8"), admin_token.encode("utf-8")):
        raise HTTPException(status_code=401, detail="invalid or missing admin token")
    cleared, skipped = await asyncio.to_thread(clear_cache)
    return {"cleared": cleared, "skipped": skipped}


_IMAGE_SIZE_BUCKETS = (128, 320, 640, 1280, 1600)
_IMAGE_CACHE_TTL = 7 * 86400
_IMAGE_ALIAS_TTL = 30 * 86400
_IMAGE_CACHE_MAX_BYTES = 200 * 1024 * 1024
_IMAGE_ORIGINALS_MAX_BYTES = 2 * 1024 * 1024 * 1024
_IMAGE_ORIGINAL_MAX_BYTES = 3 * 1024 * 1024
_IMAGE_RESIZE_INPUT_CAP = 15 * 1024 * 1024
_IMAGE_RESIZE_CONCURRENCY = max(1, int(os.environ.get("LEAKSHEET_IMAGE_RESIZE_CONCURRENCY") or 3))
_resize_sem: asyncio.Semaphore | None = None


def _resize_slot() -> asyncio.Semaphore:
    global _resize_sem
    if _resize_sem is None:
        _resize_sem = asyncio.Semaphore(_IMAGE_RESIZE_CONCURRENCY)
    return _resize_sem
_IMAGE_DOWNLOAD_CAP = 25 * 1024 * 1024
_IMAGE_MAX_DECODE_PIXELS = 20_000_000

_GOOGLE_RESIZABLE_HOST_RE = re.compile(r"^lh[3-6]\.googleusercontent\.com\Z", re.IGNORECASE)
_GOOGLE_SIZE_SUFFIX_RE = re.compile(r"=[a-zA-Z]+\d*(-[a-zA-Z]+\d*)*$")


_RASTER_IMAGE_TYPES = frozenset({
    "image/jpeg", "image/jpg", "image/png", "image/webp", "image/gif",
    "image/avif", "image/heic", "image/heif", "image/bmp",
})


def _is_raster_image(content_type: str) -> bool:
    return content_type.split(";", 1)[0].strip().lower() in _RASTER_IMAGE_TYPES


def _snap_image_width(w: int) -> int:
    for bucket in _IMAGE_SIZE_BUCKETS:
        if w <= bucket:
            return bucket
    return _IMAGE_SIZE_BUCKETS[-1]


def _rewrite_google_size(url: str, w: int) -> str | None:
    hostname = urlparse(url).hostname or ""
    if not _GOOGLE_RESIZABLE_HOST_RE.match(hostname):
        return None
    return _GOOGLE_SIZE_SUFFIX_RE.sub("", url) + f"=s{w}"


def _image_cache_paths(key: str):
    return CACHE_DIR / f"img_{key}.bin", CACHE_DIR / f"img_{key}.meta.json"


def _read_image_cache(key: str) -> tuple[bytes, str, str] | None:
    bin_path, meta_path = _image_cache_paths(key)
    try:
        meta = json.loads(meta_path.read_text())
        if time.time() - meta["timestamp"] > _IMAGE_CACHE_TTL:
            return None
        return bin_path.read_bytes(), meta["content_type"], meta["etag"]
    except (OSError, ValueError, KeyError):
        return None


def _write_image_cache(
    key: str, data: bytes, content_type: str, *, original: bool = False
) -> str | None:
    try:
        CACHE_DIR.mkdir(exist_ok=True)
        bin_path, meta_path = _image_cache_paths(key)
        etag = f"{key}-{hashlib.sha256(data).hexdigest()[:16]}"
        meta_bytes = json.dumps({
            "content_type": content_type,
            "timestamp": time.time(),
            "etag": etag,
            **({"original": True} if original else {}),
        }).encode()
        _atomic_write_bytes(bin_path, data)
        _atomic_write_bytes(meta_path, meta_bytes)
        _maybe_evict_image_cache()
        return etag
    except OSError as e:
        logger.warning("Image cache write failed: %s", e)
        return None


_ART_SLOT_RE = re.compile(r"(leaksheet:art/v2/[0-9a-f]{32}/[0-9a-f]{32})(?:\?v=\d{1,9})?")


def _image_alias_path(url: str):
    return CACHE_DIR / f"imgalias_{hashlib.sha256(url.encode()).hexdigest()}.txt"


def _read_image_alias(url: str) -> str | None:
    try:
        base = _image_alias_path(url).read_text().strip()
    except OSError:
        return None
    return base if base.startswith("leaksheet:art/") else None


def _write_image_alias(url: str, base: str) -> None:
    try:
        CACHE_DIR.mkdir(exist_ok=True)
        _atomic_write_bytes(_image_alias_path(url), base.encode())
    except OSError as e:
        logger.warning("image alias write failed: %s", e)


def _drop_image_thumbnails(base: str) -> None:
    for width in _IMAGE_SIZE_BUCKETS:
        for path in _image_cache_paths(_image_cache_key(base, width)):
            path.unlink(missing_ok=True)


_IMAGE_EVICT_MIN_INTERVAL = 60.0
_last_image_evict = 0.0


def _maybe_evict_image_cache() -> None:
    global _last_image_evict
    now = time.time()
    if now - _last_image_evict < _IMAGE_EVICT_MIN_INTERVAL:
        return
    _last_image_evict = now
    _evict_image_cache()


def _image_meta_path(bin_path: Path) -> Path:
    return bin_path.with_name(bin_path.name[:-4] + ".meta.json")


def _image_entry_kind(bin_path: Path, expired_before: float) -> tuple[bool, bool]:
    try:
        meta = json.loads(_image_meta_path(bin_path).read_text())
        is_original = meta.get("original") is True
        return is_original, is_original and meta["timestamp"] < expired_before
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return False, False


def _unlink_unless_rewritten(bin_path: Path, mtime: float) -> None:
    try:
        if bin_path.stat().st_mtime == mtime:
            bin_path.unlink(missing_ok=True)
            _image_meta_path(bin_path).unlink(missing_ok=True)
    except OSError:
        pass


def _trim_image_entries(entries: list[tuple[float, int, Path]], cap: int) -> None:
    entries.sort()
    total = sum(size for _, size, _ in entries)
    while entries and total > cap:
        mtime, size, victim = entries.pop(0)
        total -= size
        _unlink_unless_rewritten(victim, mtime)


def _evict_image_cache() -> None:
    alias_cutoff = time.time() - _IMAGE_ALIAS_TTL
    for alias in [*CACHE_DIR.glob("imgalias_*.txt"), *CACHE_DIR.glob("imgsrc_*.json")]:
        unlink_if_older(alias, alias_cutoff)
    variants: list = []
    originals: list = []
    expired_before = time.time() - _IMAGE_CACHE_TTL
    for bin_path in CACHE_DIR.glob("img_*.bin"):
        try:
            stat = bin_path.stat()
        except OSError:
            continue
        is_original, expired = _image_entry_kind(bin_path, expired_before)
        if expired:
            _unlink_unless_rewritten(bin_path, stat.st_mtime)
        else:
            (originals if is_original else variants).append((stat.st_mtime, stat.st_size, bin_path))
    _trim_image_entries(variants, _IMAGE_CACHE_MAX_BYTES)
    _trim_image_entries(originals, _IMAGE_ORIGINALS_MAX_BYTES)


async def _cap_original(data: bytes, content_type: str, source: str = "") -> tuple[bytes, str]:
    if not data:
        return data, content_type
    async with _resize_slot():
        for width in reversed(_IMAGE_SIZE_BUCKETS):
            capped, capped_type = await asyncio.to_thread(
                _resize_image_bytes, data, width, content_type, _IMAGE_ORIGINAL_MAX_BYTES
            )
            if len(capped) <= _IMAGE_ORIGINAL_MAX_BYTES:
                return capped, capped_type
            if capped is data:
                break
    logger.info("era original not stored: %d bytes from %r", len(data), source[:120])
    return b"", ""


def _resize_image_bytes(
    data: bytes, w: int, content_type: str, max_bytes: int | None = None
) -> tuple[bytes, str]:
    if len(data) > _IMAGE_RESIZE_INPUT_CAP:
        return data, content_type

    from PIL import Image

    try:
        img = Image.open(io.BytesIO(data))
        if img.width * img.height > _IMAGE_MAX_DECODE_PIXELS:
            return data, content_type
        if img.width <= w and (max_bytes is None or len(data) <= max_bytes):
            return data, content_type
        img.load()
    except Exception as exc:
        logger.warning("image resize: decode failed (%s) — serving original", exc)
        return data, content_type

    img.thumbnail((w, 10 * w))
    see_through = "A" in img.getbands() and img.getchannel("A").getextrema()[0] < 255
    has_alpha = see_through or (img.mode == "P" and "transparency" in img.info)
    buf = io.BytesIO()
    if has_alpha:
        img.convert("RGBA").save(buf, format="PNG", optimize=True)
        return buf.getvalue(), "image/png"
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    img.save(buf, format="JPEG", quality=82)
    return buf.getvalue(), "image/jpeg"


def _fits_width(data: bytes, w: int) -> bool:

    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as img:
            return img.width <= w and img.width * img.height <= _IMAGE_MAX_DECODE_PIXELS
    except Exception:
        return False


def _image_request_headers(url: str) -> dict[str, str]:
    if _is_allowed_domain(url, set(), _GOOGLE_IMAGE_DOMAINS):
        return {"Referer": "https://docs.google.com/"}
    return {}


def _log_upstream_failure(what: str, url: str, exc: Exception) -> None:
    if isinstance(exc, (httpx.TransportError, NetworkError, TimeoutError)):
        logger.warning("%s: upstream unreachable for %s: %r", what, url[:80], exc)
    else:
        logger.error("%s for %s: %s", what, url[:80], exc, exc_info=exc)


def _is_sheet_image_token(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.hostname == "docs.google.com" and parsed.path.startswith("/sheets-images-rt/")


def _full_size_cover_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.hostname == "docs.google.com" and parsed.path.startswith("/sheets-images-rt/"):
        return _GOOGLE_SIZE_SUFFIX_RE.sub("", url) + "=w1600"
    return url


def _image_size(data: bytes) -> tuple[int, int]:

    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as img:
            return img.width, img.height
    except Exception:
        return 0, 0


_SAME_ART_MAX_ASPECT_DRIFT = 1.25


_SAME_ART_MAX_DISTANCE = 40


def _dhash(data: bytes, size: int = 16) -> int | None:
    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.width * img.height > _IMAGE_MAX_DECODE_PIXELS:
                return None
            img.draft("L", (size * 4, size * 4))
            pixels = img.convert("L").resize((size + 1, size)).tobytes()
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
    bits = 0
    for row in range(size):
        for col in range(size):
            left = pixels[row * (size + 1) + col]
            bits = (bits << 1) | (left > pixels[row * (size + 1) + col + 1])
    return bits


def _fingerprint(data: bytes) -> tuple[int, int | None, float]:
    width, height = _image_size(data)
    return width * height, _dhash(data), width / height if height else 0.0


def _same_fingerprint(a: tuple[int, int | None, float], b: tuple[int, int | None, float]) -> bool:
    if not (a[2] and b[2] and max(a[2], b[2]) / min(a[2], b[2]) <= _SAME_ART_MAX_ASPECT_DRIFT):
        return False
    return a[1] is not None and b[1] is not None and (a[1] ^ b[1]).bit_count() <= _SAME_ART_MAX_DISTANCE


_ERA_ART_WARM_CONCURRENCY = 3
_background_tasks: set[asyncio.Task] = set()
def _spawn_detached(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


def _warm_covers(artist) -> dict[str, str]:
    sources = artist._art_sources or {era.name: era.art_url or "" for era in artist.eras}
    covers: dict[str, str] = {}
    for name, url in sources.items():
        url = "https:" + url if url.startswith("//") else url
        if url.startswith(("http://", "https://")) and _image_host_allowed(url):
            covers[name] = url
    return covers


class _Fingerprints:

    def __init__(self) -> None:
        self._fps: dict[bytes, tuple[int, int | None, float]] = {}

    async def of(self, data: bytes) -> tuple[int, int | None, float]:
        if data not in self._fps:
            self._fps[data] = await asyncio.to_thread(_fingerprint, data)
        return self._fps[data]

    async def upgrades(self, current: bytes, other: bytes) -> bool:
        cur, oth = await self.of(current), await self.of(other)
        return oth[0] > cur[0] and _same_fingerprint(cur, oth)


class _EraArtWarm:

    def __init__(self, tracker_url: str, candidates: dict[str, str]):
        self.tracker_url = tracker_url
        self.candidates = candidates
        self.slots = asyncio.Semaphore(_ERA_ART_WARM_CONCURRENCY)

    async def _download(self, url: str) -> tuple[bytes, str]:
        async with self.slots:
            try:
                resp, data = await _get_image_capped(url, _image_request_headers(url))
                return data, resp.headers.get("content-type", "")
            except (httpx.HTTPError, httpx.InvalidURL, HTTPException, ValueError) as exc:
                logger.debug("era art warm: %s failed: %s", url[:80], exc)
                return b"", ""

    async def _download_full(self, url: str) -> tuple[bytes, str]:
        full = _full_size_cover_url(url)
        got = await self._download(full)
        got = got if got[0] or full == url else await self._download(url)
        return await _cap_original(*got, source=url)

    async def warm(self, era_name: str, url: str) -> None:
        fps = _Fingerprints()
        base = _era_art_base(self.tracker_url, era_name)
        key = _image_cache_key(base, None)
        await asyncio.to_thread(_write_image_alias, url, base)
        data, content_type = await self._download_full(url)
        stored = await asyncio.to_thread(_read_image_cache, key)
        data, content_type = await self._prefer_better(era_name, data, content_type, stored, fps)
        if not data:
            if not stored:
                return
            data, content_type = stored[0], stored[1]
        elif stored and stored[0] != data:
            await self._replace_version(base, stored[0], data, fps)
        await asyncio.to_thread(_write_image_cache, key, data, content_type, original=True)

    async def _prefer_better(self, era_name: str, data: bytes, content_type: str, stored, fps: _Fingerprints) -> tuple[bytes, str]:
        candidate = self.candidates.get(era_name)
        if data and candidate:
            better, better_type = await self._download_full(candidate)
            if better and await fps.upgrades(data, better):
                data, content_type = better, better_type
        if data and stored and await fps.upgrades(data, stored[0]):
            data, content_type = stored[0], stored[1]
        return data, content_type

    @staticmethod
    async def _replace_version(base: str, old: bytes, new: bytes, fps: _Fingerprints) -> None:
        await asyncio.to_thread(_drop_image_thumbnails, base)
        if not _same_fingerprint(await fps.of(old), await fps.of(new)) or await fps.upgrades(old, new):
            await asyncio.to_thread(update_art_pointer, base, bump=True)


async def _warm_era_art(artist, tracker_url: str) -> None:
    covers = _warm_covers(artist)
    if not covers:
        return
    warm = _EraArtWarm(artist._art_namespace or tracker_url, artist._art_candidates)
    results = await asyncio.gather(
        *(warm.warm(name, url) for name, url in covers.items()), return_exceptions=True
    )
    for name, result in zip(covers, results, strict=True):
        if isinstance(result, Exception):
            logger.warning("cover warm failed for %s / %s: %r", tracker_url[:80], name, result)


async def _store_slot_original(slot: str, data: bytes, ct: str) -> None:
    try:
        orig, orig_ct = await _cap_original(data, ct, source=slot)
        key = _image_cache_key(slot, None)
        if orig and not await asyncio.to_thread(_read_image_cache, key):
            await asyncio.to_thread(_write_image_cache, key, orig, orig_ct, original=True)
    except Exception as exc:
        logger.warning("slot original not stored: %s", exc)


async def _image_source(url: str) -> tuple[str, str | None]:
    slot = None
    if url.startswith("leaksheet:"):
        match = _ART_SLOT_RE.fullmatch(url)
        if match is None:
            raise HTTPException(status_code=400, detail="Invalid cover key")
        slot = match.group(1)
        url = (await asyncio.to_thread(read_art_pointer, slot)).get("src", "")
    if url.startswith("//"):
        url = "https:" + url
    if slot is None or url:
        if not url.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="Invalid URL scheme")
        if not _image_host_allowed(url):
            raise HTTPException(status_code=403, detail="Domain not allowed for image proxy")
    return url, slot


def _image_base_headers() -> dict[str, str]:
    return {
        "Cache-Control": _CC_IMAGE,
        "Access-Control-Allow-Origin": "*",
        "Content-Security-Policy": "sandbox; default-src 'none'",
    }


async def _google_resized(url: str, width: int, headers: dict, base_headers: dict) -> Response | None:
    google_url = _rewrite_google_size(url, width)
    if google_url is None:
        return None
    try:
        resp, gdata = await _get_image_capped(google_url, headers)
    except (httpx.HTTPError, HTTPException) as exc:
        logger.warning("image proxy: Google CDN resize failed for %s: %r", url[:80], exc)
        return None
    ct = resp.headers.get("content-type", "")
    if resp.status_code == 200 and _is_raster_image(ct):
        return Response(content=gdata, media_type=ct, headers={**base_headers, "X-Cache-Status": "origin"})
    return None


async def _original_image(url: str, slot: str | None, headers: dict, stored) -> tuple[bytes, str, int]:
    if stored is not None:
        return stored[0], stored[1], 200
    if not url:
        raise HTTPException(status_code=404, detail="Unknown cover")
    resp, data = await _get_image_capped(url, headers)
    ct = resp.headers.get("content-type", "")
    if slot is not None and resp.status_code == 200 and _is_raster_image(ct):
        _spawn_detached(_store_slot_original(slot, data, ct))
    return data, ct, resp.status_code


async def _resized_image_response(
    data: bytes, ct: str, width: int, cache_key: str, base_headers: dict
) -> Response:
    original_len = len(data)
    async with _resize_slot():
        data, ct = await asyncio.to_thread(_resize_image_bytes, data, width, ct)
    status = "origin"
    if len(data) < original_len or _fits_width(data, width):
        written_etag = await asyncio.to_thread(_write_image_cache, cache_key, data, ct)
        if written_etag:
            base_headers["ETag"] = f'"{written_etag}"'
        status = "miss"
    return Response(content=data, media_type=ct, headers={**base_headers, "X-Cache-Status": status})


def _image_failure(upstream_status: int, url: str) -> HTTPException:
    if upstream_status in (401, 403, 404, 410) and _is_sheet_image_token(url):
        logger.info("image proxy: expired cover token (%s) for %s", upstream_status, url[:80])
        return HTTPException(status_code=404, detail="Cover token expired")
    logger.info("image proxy: upstream %s for %s", upstream_status, url[:80])
    return HTTPException(
        status_code={404: 404, 410: 404, 429: 429}.get(upstream_status, 503),
        detail="Upstream image fetch failed",
    )


async def _serve_image(url: str, slot: str | None, width: int | None, cache_base: str, cache_key: str | None, base_headers: dict) -> Response:
    headers = _image_request_headers(url)
    stored = await asyncio.to_thread(_read_image_cache, _image_cache_key(cache_base, None))
    if width is not None and stored is None:
        resized = await _google_resized(url, width, headers, base_headers)
        if resized is not None:
            return resized
    data, ct, upstream_status = await _original_image(url, slot, headers, stored)
    if upstream_status != 200 or not _is_raster_image(ct):
        raise _image_failure(upstream_status, url)
    if width is not None:
        return await _resized_image_response(data, ct, width, cache_key, base_headers)
    return Response(content=data, media_type=ct, headers={**base_headers, "X-Cache-Status": "origin"})


@app.get("/image-proxy", responses={
    400: {"description": "Bad Request"},
    403: {"description": "Forbidden"},
    404: {"description": "Not Found"},
    503: {"description": "Service Unavailable"},
})
async def proxy_image(
    request: Request,
    url: str = Query(..., description="Image URL to proxy"),
    w: int | None = Query(None, ge=32, le=1600, description="Max width in pixels"),
):
    """Proxy an image through the backend to avoid CORS issues."""
    url, slot = await _image_source(url)
    width = _snap_image_width(w) if w else None
    base_headers = _image_base_headers()
    cache_base = slot or await asyncio.to_thread(_read_image_alias, url) or url

    # See docs/decisions.md::api.py::image-proxy-etag
    cache_key = None
    if width is not None:
        cache_key = _image_cache_key(cache_base, width)
        cached = await asyncio.to_thread(_read_image_cache, cache_key)
        if cached is not None:
            data, ct, entry_etag = cached
            base_headers["ETag"] = f'"{entry_etag}"'
            if _parse_if_none_match(request.headers.get("if-none-match", "")) == entry_etag:
                return Response(status_code=304, headers=base_headers)
            return Response(content=data, media_type=ct, headers={**base_headers, "X-Cache-Status": "hit"})
    try:
        return await _serve_image(url, slot, width, cache_base, cache_key, base_headers)
    except HTTPException:
        raise
    except Exception as e:
        _log_upstream_failure("Image proxy error", url, e)
        raise HTTPException(status_code=503, detail="Image proxy error") from e


def _ascii_int(text: str) -> int | None:
    return int(text) if text.isascii() and text.isdigit() and len(text) <= 19 else None


def _parse_content_length(raw: str | None) -> int | None:
    if not raw:
        return None
    parts = {p.strip() for p in raw.split(",") if p.strip()}
    return _ascii_int(parts.pop()) if len(parts) == 1 else None


# See docs/decisions.md::api.py::_get_image_capped
async def _get_image_capped(
    url: str, headers: dict[str, str]
) -> tuple[httpx.Response, bytes]:
    req = _get_proxy_client().build_request("GET", url, headers=headers)
    resp = await _get_proxy_client().send(req, stream=True)

    final_url = str(resp.url)
    if final_url != url and not _image_host_allowed(final_url):
        await resp.aclose()
        logger.warning("image proxy: redirect off allowlist -> %s", final_url[:120])
        raise HTTPException(status_code=503, detail="Upstream redirect not allowed")
    try:
        ct = resp.headers.get("content-type", "")
        if resp.status_code != 200 or not _is_raster_image(ct):
            return resp, b""

        chunks: list[bytes] = []
        total = 0
        async for chunk in resp.aiter_bytes():
            total += len(chunk)
            if total > _IMAGE_DOWNLOAD_CAP:
                raise HTTPException(status_code=503, detail="Upstream image too large")
            chunks.append(chunk)
        return resp, b"".join(chunks)
    finally:
        await resp.aclose()


_METADATA_USER_AGENT = USER_AGENT
_METADATA_DEADLINE_S = 10.0
_METADATA_TIMEOUT = httpx.Timeout(_METADATA_DEADLINE_S, connect=5.0)

_metadata_cache = TTLCache(ttl=3600.0, max_entries=500)


_PILLOWS_FIELDS = [
    "FILE FORMAT INFO", "COMMON INFO",
    _TAG_CODEC_PROFILE, "CODEC", "CONTAINER",
    "DURATION", "BITRATE", _TAG_SAMPLE_RATE, _TAG_BITS,
    "LOSSLESS", _TAG_CHANNELS,
    "CREATION TIME", "MODIFICATION TIME",
    "TRACK GAIN", "ALBUM GAIN",
    "ALBUM ARTIST", "ARTIST", "ALBUM", "TITLE", "TRACK",
    "GENRE", "DATE", "YEAR", "COMMENT",
]
_PILLOWS_SPLIT_RE = re.compile(
    r"(" + "|".join(re.escape(f) for f in _PILLOWS_FIELDS) + r"):\s*"
)


_VIDEO_CODEC_RE = re.compile(
    r"h\.?264|avc|hevc|h\.?265|av1|vp[89]|mpeg-?4 video|xvid|divx", re.IGNORECASE
)
_AUDIO_CODEC_RE = re.compile(
    r"aac|mp3|mpeg[- ]?\d? layer|flac|alac|opus|vorbis|pcm|wav|ac-?3|dts", re.IGNORECASE
)
_AUDIO_CONTAINER_RE = re.compile(
    r"flac|mp3|mpeg audio|wav|wave|ogg|aiff", re.IGNORECASE
)


def _media_kind_from_mime(mime: str | None) -> str:
    m = (mime or "").lower()
    if m.startswith("video/"):
        return "video"
    if m.startswith("audio/"):
        return "audio"
    return "unknown"


def _derive_media_kind(container: str | None, codec: str | None) -> str:
    if codec:
        if _VIDEO_CODEC_RE.search(codec):
            return "video"
        if _AUDIO_CODEC_RE.search(codec):
            return "audio"
    if container and _AUDIO_CONTAINER_RE.search(container):
        return "audio"
    return "unknown"


_PILLOWS_OUTPUT = (
    ("CONTAINER", "container"), ("CODEC", "codec"), (_TAG_CODEC_PROFILE, "codec_profile"),
    ("BITRATE", "bitrate"), (_TAG_SAMPLE_RATE, "sample_rate"), (_TAG_BITS, "bits_per_sample"),
    ("LOSSLESS", "lossless"), (_TAG_CHANNELS, "channels"), ("DURATION", "duration"),
    ("ARTIST", "artist"), ("TITLE", "title"),
)


def _pillows_value(key: str, val: str):
    if key == "LOSSLESS":
        return val.lower() == "true"
    if key == _TAG_CHANNELS:
        n = _ascii_int(val)
        return val if n is None else n
    return val


def _parse_pillows_metadata(text: str) -> dict:
    result: dict = {"provider": "pillows"}
    parts = _PILLOWS_SPLIT_RE.split(text.strip())
    pairs: dict[str, str] = {}
    for i in range(1, len(parts) - 1, 2):
        val = parts[i + 1].strip()
        if val and val.lower() not in ("unknown", "null", "[object object]"):
            pairs[parts[i].strip().upper()] = val
    for key, name in _PILLOWS_OUTPUT:
        if key in pairs:
            result[name] = _pillows_value(key, pairs[key])
    result["media_kind"] = _derive_media_kind(result.get("container"), result.get("codec"))
    return result


def _parse_froste_metadata(data: dict) -> dict:
    result: dict = {"provider": "froste"}
    if "estimatedBitrate" in data:
        result["estimated_bitrate"] = round(data["estimatedBitrate"])
        result["bitrate"] = f"{round(data['estimatedBitrate'])}kbps"
    if "frequencyCutoff" in data:
        result["frequency_cutoff"] = round(data["frequencyCutoff"], 1)
    if "qualityMismatch" in data:
        result["quality_mismatch"] = data["qualityMismatch"]
    return result


def _parse_imgur_metadata(data: dict) -> dict:
    result: dict = {"provider": "imgur"}
    mime = data.get("type") or data.get("mimeType")
    if data.get("size"):
        result["file_size"] = data["size"]
    if mime:
        result["mime_type"] = mime
    if data.get("name"):
        result["filename"] = data["name"]
    result["media_kind"] = _media_kind_from_mime(mime)
    return result


def _parse_pixeldrain_metadata(data: dict) -> dict:
    result: dict = {"provider": "pixeldrain"}
    if data.get("name"):
        result["filename"] = data["name"]
    if data.get("size") is not None:
        result["file_size"] = data["size"]
    if data.get("mime_type"):
        result["mime_type"] = data["mime_type"]
    result["media_kind"] = _media_kind_from_mime(data.get("mime_type"))
    return result


async def _pillows_stream_head_fallback(file_url: str) -> dict | None:
    stream_url = resolve_stream_url(file_url)
    if not stream_url:
        return None
    try:
        client = _get_shared_client()
        resp = await client.head(
            stream_url,
            headers={"User-Agent": _METADATA_USER_AGENT, "Referer": "https://pillows.su/"},
            follow_redirects=True,
            timeout=_METADATA_TIMEOUT,
        )
        if resp.status_code != 200:
            return None
        mime = resp.headers.get("content-type")
        result: dict = {
            "provider": "pillows",
            "media_kind": _media_kind_from_mime(mime),
        }
        if mime:
            result["mime_type"] = mime.split(";")[0].strip()
        size = _ascii_int(resp.headers.get("content-length") or "")
        if size is not None:
            result["file_size"] = size
        return result
    except Exception as exc:
        logger.warning("pillows HEAD fallback failed for %s: %s", file_url[:80], exc)
        return None


def _metadata_response(payload: str, status: str) -> Response:
    return Response(
        content=payload, media_type=_MIME_JSON,
        headers={"Cache-Control": _CC_METADATA, "X-Cache-Status": status},
    )


def _metadata_request_headers(provider: str, meta_url: str) -> dict[str, str]:
    headers: dict[str, str] = {"User-Agent": _METADATA_USER_AGENT}
    if provider == "pillows":
        headers["Referer"] = "https://pillows.su/"
    elif provider == "froste":
        headers["Referer"] = meta_url.rsplit("/analyze-quality", 1)[0]
    return headers


def _parse_metadata(provider: str, resp: httpx.Response, meta_url: str) -> dict:
    parsers = {
        "pillows": lambda: _parse_pillows_metadata(resp.text),
        "froste": lambda: _parse_froste_metadata(resp.json()),
        "imgur": lambda: _parse_imgur_metadata(resp.json()),
        "pixeldrain": lambda: _parse_pixeldrain_metadata(resp.json()),
    }
    try:
        parse = parsers.get(provider)
        return parse() if parse else {"provider": provider}
    except (ValueError, TypeError, KeyError, AttributeError) as e:
        logger.warning("Metadata from %s unreadable: %r", meta_url[:80], e)
        raise HTTPException(status_code=503, detail="Metadata fetch failed") from e


async def _fetch_metadata(url: str, meta_url: str, provider: str) -> Response:
    async with asyncio.timeout(_METADATA_DEADLINE_S):
        client = _get_shared_client()
        resp = await get_capped(client, meta_url, _metadata_request_headers(provider, meta_url), timeout=_METADATA_TIMEOUT)
        if resp.status_code == 200:
            result = _parse_metadata(provider, resp, meta_url)
        else:
            result = await _pillows_stream_head_fallback(url) if provider == "pillows" else None
            if result is None:
                gone = resp.status_code in (404, 410)
                logger.log(
                    logging.INFO if gone else logging.WARNING,
                    "Metadata provider %s answered %d for %s", provider, resp.status_code, meta_url[:120],
                )
                raise HTTPException(
                    status_code=404 if gone else 503, detail=f"Provider returned {resp.status_code}"
                )
        payload = json.dumps(result)
        _metadata_cache.set(meta_url, payload)
        return _metadata_response(payload, "miss")


@app.get("/metadata", responses={404: {"description": "Not Found"}, 503: {"description": "Service Unavailable"}})
async def proxy_metadata(
    url: str = Query(..., description="Original file-sharing link"),
):
    """Fetch audio file metadata from provider APIs."""
    meta_info = resolve_metadata_url(url)
    if not meta_info:
        raise HTTPException(status_code=404, detail="No metadata API for this provider")
    meta_url = meta_info["url"]
    cached = _metadata_cache.get(meta_url)
    if cached is not None:
        return _metadata_response(cached, "hit")
    try:
        return await _fetch_metadata(url, meta_url, meta_info["provider"])
    except HTTPException:
        raise
    except Exception as e:
        _log_upstream_failure("Metadata proxy error", meta_url, e)
        raise HTTPException(status_code=503, detail="Metadata fetch failed") from e


_trackers_cache = TTLCache(ttl=3600.0, max_entries=1)
_trackers_stale: str | None = None
_TRACKERS_FAIL_BACKOFF_S = 60.0
_trackers_fail_until = 0.0

_SEED_PAYLOAD = json.dumps([
    TrackerEntry(name=name, url=url).model_dump() for name, url in SEED_TRACKERS
])


@app.get("/health")
async def health() -> Response:
    """Liveness probe for the container HEALTHCHECK."""
    return Response(
        content=json.dumps({"status": "ok", "version": VERSION, "commit": COMMIT}, separators=(",", ":")),
        media_type=_MIME_JSON,
        headers={"Cache-Control": "no-store"},
    )


@app.get("/trackers")
async def list_trackers():
    """List artist trackers from the ArtistGrid registry CSV (cached 1h)."""
    global _trackers_fail_until

    if time.monotonic() < _trackers_fail_until:
        return _trackers_fallback_response()

    cached = _trackers_cache.get("trackers")
    if cached is not None:
        return Response(
            content=cached,
            media_type=_MIME_JSON,
            headers={
                "Cache-Control": _CC_METADATA,
                "X-Cache-Status": "hit",
            },
        )

    try:
        payload = await _load_trackers_once()
        return Response(
            content=payload,
            media_type=_MIME_JSON,
            headers={
                "Cache-Control": _CC_METADATA,
                "X-Cache-Status": "miss",
            },
        )
    except Exception:
        _trackers_fail_until = time.monotonic() + _TRACKERS_FAIL_BACKOFF_S
        return _trackers_fallback_response()


_trackers_inflight: asyncio.Task[str] | None = None


async def _load_trackers_once() -> str:
    global _trackers_inflight
    if _trackers_inflight is None or _trackers_inflight.done():
        _trackers_inflight = asyncio.create_task(_fetch_trackers_payload())
    return await asyncio.shield(_trackers_inflight)


async def _fetch_trackers_payload() -> str:
    global _trackers_stale
    try:
        entries = await fetch_artistgrid_entries()
    except Exception as e:
        _log_upstream_failure("ArtistGrid fetch failed", ARTISTGRID_URL, e)
        raise
    payload = json.dumps([e.model_dump() for e in entries])
    _trackers_cache.set("trackers", payload)
    _trackers_stale = payload
    return payload


def _trackers_fallback_response() -> Response:
    if _trackers_stale is not None:
        return Response(
            content=_trackers_stale,
            media_type=_MIME_JSON,
            headers={
                "Cache-Control": _CC_TRACKERS_STALE,
                "X-Cache-Status": "stale",
            },
        )
    return Response(
        content=_SEED_PAYLOAD,
        media_type=_MIME_JSON,
        headers={
            "Cache-Control": _CC_TRACKERS_STALE,
            "X-Cache-Status": "seed",
        },
    )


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


@app.get("/hosts")
async def list_stream_hosts() -> Response:
    """Health of each streaming provider, from real /stream traffic and recovery probes."""
    hosts = await asyncio.to_thread(host_health.snapshot)
    return Response(
        content=json.dumps({"hosts": hosts}),
        media_type=_MIME_JSON,
        headers={"Cache-Control": "public, max-age=30"},
    )


async def _stream_target(url: str) -> tuple[str, str | None]:
    stream_url = resolve_stream_url(url)
    if stream_url is None:
        raise HTTPException(status_code=400, detail="URL is not from a supported streaming host")
    if not _is_allowed_domain(stream_url, ALLOWED_STREAM_HOSTS):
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
    return HTTPException(status_code=503, detail=_UPSTREAM_ERROR)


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
        raise HTTPException(status_code=503, detail=_UPSTREAM_ERROR) from e
    except Exception as e:
        _log_upstream_failure("Stream error", stream_url, e)
        await _record_stream_outcome(provider, url, e)
        raise HTTPException(status_code=503, detail=_UPSTREAM_ERROR) from e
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
            while len(self.prepend) < _SNIFF_BYTES:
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
        cl = _parse_content_length(resp.headers.get("content-length"))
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
    headers = {"Accept-Ranges": "bytes", "Content-Type": ct or _MIME_OCTET}
    if plan.kind == "full":
        return StreamingResponse(body.stream(), status_code=200, headers=headers, media_type=ct or _MIME_OCTET)
    headers["Content-Length"] = str(plan.end - plan.start + 1)
    headers["Content-Range"] = f"bytes {plan.start}-{plan.end}/{total_size}"
    return StreamingResponse(
        body.slice(plan.start, plan.end), status_code=206, headers=headers, media_type=ct or _MIME_OCTET,
    )


@app.get("/stream", responses={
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

    ct = _fix_audio_mime(
        resp.headers.get("content-type"), url=str(resp.url), content_disposition=resp.headers.get("content-disposition")
    )
    total_size = _parse_content_length(resp.headers.get("content-length"))
    body = _UpstreamBody(resp)
    if sniffs:
        try:
            head = await body.sniff(url)
        except HTTPException:
            await _record_stream_outcome(provider, url, httpx.ReadError("no first chunk"))
            raise
        await _record_stream_outcome(provider, url, None)
        sniffed = _sniff_audio_format(head[:_SNIFF_BYTES])
        if sniffed:
            ct = sniffed
        elif _is_non_media(head):
            await resp.aclose()
            logger.warning("stream is not media: %s starts with %r", url[:120], head[:16])
            raise HTTPException(status_code=415, detail="Not an audio or video file")

    if resp.status_code == 206:
        headers = _passthrough_206_headers(resp, ct)
        return StreamingResponse(body.stream(), status_code=206, headers=headers, media_type=ct or _MIME_OCTET)
    if not range_header:
        headers = _full_body_headers(ct, total_size)
        return StreamingResponse(body.stream(), status_code=200, headers=headers, media_type=ct or _MIME_OCTET)
    return await _synthesized_range_response(body, range_header, total_size, ct)
