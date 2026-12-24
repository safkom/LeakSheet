from __future__ import annotations

import asyncio
import logging

import httpx

from leaksheet.fetcher import NetworkError

logger = logging.getLogger(__name__)

MIME_JSON = "application/json"

UPSTREAM_ERROR = "Upstream error"


CC_SHEET = "public, max-age=300"
CC_IMAGE = "public, max-age=86400"
CC_METADATA = "public, max-age=3600"
CC_TRACKERS_STALE = "public, max-age=600"

GZIP_LEVEL = 6


def parse_if_none_match(header_value: str) -> str:
    if not header_value:
        return ""
    first = header_value.split(",", 1)[0].strip()
    if not first or first == "*":
        return ""
    if first[:2] in ("W/", "w/"):
        first = first[2:].lstrip()
    return first.strip().strip('"')


def log_upstream_failure(what: str, url: str, exc: Exception) -> None:
    if isinstance(exc, (httpx.TransportError, NetworkError, TimeoutError)):
        logger.warning("%s: upstream unreachable for %s: %r", what, url[:80], exc)
    else:
        logger.error("%s for %s: %s", what, url[:80], exc, exc_info=exc)


_background_tasks: set[asyncio.Task] = set()


def spawn_detached(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


def ascii_int(text: str) -> int | None:
    return int(text) if text.isascii() and text.isdigit() and len(text) <= 19 else None


def parse_content_length(raw: str | None) -> int | None:
    if not raw:
        return None
    parts = {p.strip() for p in raw.split(",") if p.strip()}
    return ascii_int(parts.pop()) if len(parts) == 1 else None
