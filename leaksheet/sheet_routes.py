from __future__ import annotations

import asyncio
import gzip
import hmac
import json
import logging
import os
import time
from collections.abc import Callable

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field, field_validator

from leaksheet import prewarm
from leaksheet.covers import warm_era_art
from leaksheet.fetcher import (
    normalize_url,
    AccessDeniedError,
    async_fetch_and_parse,
    cached_state,
    clear_cache,
    content_hash,
    DEFAULT_CACHE_TTL,
    drop_cached_entry,
    get_cached_parsed_bytes,
    InvalidURLError,
    NetworkError,
    NoTablesError,
    ParseError,
    PhaseTimer,
    read_packed,
    request_key,
    serialize_artist,
    SERVE_STALE_TTL,
    SignedOutError,
    SourceGoneError,
    store_packed,
)
from leaksheet.http_helpers import CC_SHEET, GZIP_LEVEL, MIME_JSON, parse_if_none_match, spawn_detached
from leaksheet.models import Artist, slugify, TrackerEntry
from leaksheet.tracker_feed import list_trackers

logger = logging.getLogger(__name__)
router = APIRouter()

_UNEXPECTED_HEAD = "unexpected payload head"

_PARSE_DEADLINE_S = 110.0

# See docs/decisions.md::sheet_routes.py::_parses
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
            return artist, spawn_detached(warm_era_art(artist, url))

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


async def prewarm_forever() -> None:
    while True:
        await asyncio.sleep(prewarm.TICK_S)
        try:
            await _prewarm_once()
        except Exception as e:
            logger.warning("prewarm round failed: %r", e)


# See docs/decisions.md::sheet_routes.py::_background_revalidate
_REVALIDATE_BACKOFF_S = 15 * 60.0
_revalidate_backoff: dict[str, float] = {}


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
        "Cache-Control": CC_SHEET,
        "Vary": "Accept",
    }
    if timer is not None:
        headers["Server-Timing"] = timer.server_timing_header()
    return headers


async def _validated_304(req: SheetRequest, request: Request, bg: BackgroundTasks) -> Response | None:
    if_none_match = parse_if_none_match(request.headers.get("if-none-match", ""))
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
    return gzip.compress(body, GZIP_LEVEL)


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


# See docs/decisions.md::sheet_routes.py::swr-fast-path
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
    return Response(content=body, media_type=MIME_JSON, headers=headers)


@router.post("/sheet", responses={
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
        normalize_url(req.url)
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
    return Response(content=body, media_type=MIME_JSON, headers=_sheet_headers(etag, "miss", timer))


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

    spawn_detached(run())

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


@router.post("/cache/clear", responses={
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
    # See docs/decisions.md::sheet_routes.py::clear_fetch_cache
    provided = request.headers.get("x-admin-token", "")
    if not hmac.compare_digest(provided.encode("utf-8"), admin_token.encode("utf-8")):
        raise HTTPException(status_code=401, detail="invalid or missing admin token")
    cleared, skipped = await asyncio.to_thread(clear_cache)
    return {"cleared": cleared, "skipped": skipped}
