from __future__ import annotations

import asyncio
import json
import time

from fastapi import APIRouter
from fastapi.responses import Response

from leaksheet.artist_photos import photo_for
from leaksheet.config import ARTISTGRID_URL
from leaksheet.fetcher import fetch_artistgrid_entries
from leaksheet.http_helpers import CC_METADATA, CC_TRACKERS_STALE, log_upstream_failure, MIME_JSON
from leaksheet.models import TrackerEntry
from leaksheet.streaming import TTLCache
from leaksheet.tracker_seed import SEED_TRACKERS

router = APIRouter()

_trackers_cache = TTLCache(ttl=3600.0, max_entries=1)
_trackers_stale: str | None = None
_TRACKERS_FAIL_BACKOFF_S = 60.0
_trackers_fail_until = 0.0


def _payload(entries: list[TrackerEntry]) -> str:
    return json.dumps([entry.model_copy(update={"photo": photo_for(entry.name)}).model_dump() for entry in entries])


@router.get("/trackers")
async def list_trackers():
    """List artist trackers from the ArtistGrid registry CSV (cached 1h)."""
    global _trackers_fail_until

    if time.monotonic() < _trackers_fail_until:
        return _trackers_fallback_response()

    cached = _trackers_cache.get("trackers")
    if cached is not None:
        return Response(
            content=cached,
            media_type=MIME_JSON,
            headers={
                "Cache-Control": CC_METADATA,
                "X-Cache-Status": "hit",
            },
        )

    try:
        payload = await _load_trackers_once()
        return Response(
            content=payload,
            media_type=MIME_JSON,
            headers={
                "Cache-Control": CC_METADATA,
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
        log_upstream_failure("ArtistGrid fetch failed", ARTISTGRID_URL, e)
        raise
    payload = _payload(entries)
    _trackers_cache.set("trackers", payload)
    _trackers_stale = payload
    return payload


def _trackers_fallback_response() -> Response:
    if _trackers_stale is not None:
        return Response(
            content=_trackers_stale,
            media_type=MIME_JSON,
            headers={
                "Cache-Control": CC_TRACKERS_STALE,
                "X-Cache-Status": "stale",
            },
        )
    return Response(
        content=_payload([TrackerEntry(name=name, url=url) for name, url in SEED_TRACKERS]),
        media_type=MIME_JSON,
        headers={
            "Cache-Control": CC_TRACKERS_STALE,
            "X-Cache-Status": "seed",
        },
    )
