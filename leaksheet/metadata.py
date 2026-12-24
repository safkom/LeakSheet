from __future__ import annotations

import asyncio
import json
import logging
import re

import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from leaksheet.config import USER_AGENT
from leaksheet.http_helpers import ascii_int, CC_METADATA, log_upstream_failure, MIME_JSON
from leaksheet.media_types import is_non_media_mime
from leaksheet.streaming import (
    get_shared_client,
    get_capped,
    resolve_metadata_url,
    resolve_stream_url,
    TTLCache,
)

logger = logging.getLogger(__name__)
router = APIRouter()

_TAG_CODEC_PROFILE = "CODEC PROFILE"
_TAG_SAMPLE_RATE = "SAMPLE RATE"
_TAG_BITS = "BITS PER SAMPLE"
_TAG_CHANNELS = "NUMBER OF CHANNELS"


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
    return "not_media" if is_non_media_mime(m) else "unknown"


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
        n = ascii_int(val)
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


_GONE = (404, 410)
_FILE_INFO_PROVIDERS = frozenset({"imgur", "pixeldrain"})


async def _pillows_stream_head_fallback(file_url: str) -> dict | int | None:
    stream_url = resolve_stream_url(file_url)
    if not stream_url:
        return None
    statuses = []
    try:
        for url in (stream_url.replace("/api/get/", "/api/download/"), stream_url):
            resp = await get_shared_client().head(
                url,
                headers={"User-Agent": _METADATA_USER_AGENT, "Referer": "https://pillows.su/"},
                follow_redirects=True,
                timeout=_METADATA_TIMEOUT,
            )
            if resp.status_code == 200:
                return _file_from_headers(resp.headers)
            statuses.append(resp.status_code)
    except Exception as exc:
        logger.warning("pillows HEAD fallback failed for %s: %s", file_url[:80], exc)
        return None
    return 410 if all(status in _GONE for status in statuses) else None


def _file_from_headers(headers: httpx.Headers) -> dict:
    mime = headers.get("content-type")
    result: dict = {"provider": "pillows", "media_kind": _media_kind_from_mime(mime)}
    if mime:
        result["mime_type"] = mime.split(";")[0].strip()
    size = ascii_int(headers.get("content-length") or "")
    if size is not None:
        result["file_size"] = size
    return result


def _metadata_response(payload: str, status: str) -> Response:
    return Response(
        content=payload, media_type=MIME_JSON,
        headers={"Cache-Control": CC_METADATA, "X-Cache-Status": status},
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
        client = get_shared_client()
        resp = await get_capped(client, meta_url, _metadata_request_headers(provider, meta_url), timeout=_METADATA_TIMEOUT)
        if resp.status_code == 200:
            result = _parse_metadata(provider, resp, meta_url)
        else:
            result = await _pillows_stream_head_fallback(url) if provider == "pillows" else None
            if not isinstance(result, dict):
                gone = resp.status_code in _GONE
                logger.log(
                    logging.INFO if gone else logging.WARNING,
                    "Metadata provider %s answered %d for %s", provider, resp.status_code, meta_url[:120],
                )
                deleted = gone and (provider in _FILE_INFO_PROVIDERS or result == 410)
                raise HTTPException(
                    status_code=410 if deleted else 404 if gone else 503,
                    detail=f"Provider returned {resp.status_code}",
                )
        payload = json.dumps(result)
        _metadata_cache.set(meta_url, payload)
        return _metadata_response(payload, "miss")


@router.get("/metadata", responses={404: {"description": "Not Found"}, 410: {"description": "Gone"}, 503: {"description": "Service Unavailable"}})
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
        log_upstream_failure("Metadata proxy error", meta_url, e)
        raise HTTPException(status_code=503, detail="Metadata fetch failed") from e
