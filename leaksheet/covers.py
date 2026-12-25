from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import os
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

from leaksheet.config import image_host_allowed, is_allowed_domain, USER_AGENT
from leaksheet.fetcher import (
    atomic_write_bytes,
    era_art_base,
    image_cache_key,
    CACHE_DIR,
    read_art_pointer,
    unlink_if_older,
    update_art_pointer,
)
from leaksheet.http_helpers import CC_IMAGE, log_upstream_failure, parse_if_none_match, spawn_detached
from leaksheet.streaming import PublicOnlyAsyncTransport

logger = logging.getLogger(__name__)
router = APIRouter()

_GOOGLE_IMAGE_DOMAINS = {
    "googleusercontent.com", "ggpht.com", "google.com", "gstatic.com",
}


_proxy_client: httpx.AsyncClient | None = None


# See docs/decisions.md::covers.py::_get_proxy_client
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


async def close_proxy_client() -> None:
    if _proxy_client is not None:
        await _proxy_client.aclose()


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
        atomic_write_bytes(bin_path, data)
        atomic_write_bytes(meta_path, meta_bytes)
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
        atomic_write_bytes(_image_alias_path(url), base.encode())
    except OSError as e:
        logger.warning("image alias write failed: %s", e)


def _drop_image_thumbnails(base: str) -> None:
    for width in _IMAGE_SIZE_BUCKETS:
        for path in _image_cache_paths(image_cache_key(base, width)):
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
    if is_allowed_domain(url, set(), _GOOGLE_IMAGE_DOMAINS):
        return {"Referer": "https://docs.google.com/"}
    if is_allowed_domain(url, set(), {"wikimedia.org"}):
        return {"User-Agent": USER_AGENT}
    return {}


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


def _warm_covers(artist) -> dict[str, str]:
    sources = artist._art_sources or {era.name: era.art_url or "" for era in artist.eras}
    covers: dict[str, str] = {}
    for name, url in sources.items():
        url = "https:" + url if url.startswith("//") else url
        if url.startswith(("http://", "https://")) and image_host_allowed(url):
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
        base = era_art_base(self.tracker_url, era_name)
        key = image_cache_key(base, None)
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


async def warm_era_art(artist, tracker_url: str) -> None:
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
        key = image_cache_key(slot, None)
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
        if not image_host_allowed(url):
            raise HTTPException(status_code=403, detail="Domain not allowed for image proxy")
    return url, slot


def _image_base_headers() -> dict[str, str]:
    return {
        "Cache-Control": CC_IMAGE,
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
        spawn_detached(_store_slot_original(slot, data, ct))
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
    stored = await asyncio.to_thread(_read_image_cache, image_cache_key(cache_base, None))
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


@router.get("/image-proxy", responses={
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

    # See docs/decisions.md::covers.py::image-proxy-etag
    cache_key = None
    if width is not None:
        cache_key = image_cache_key(cache_base, width)
        cached = await asyncio.to_thread(_read_image_cache, cache_key)
        if cached is not None:
            data, ct, entry_etag = cached
            base_headers["ETag"] = f'"{entry_etag}"'
            if parse_if_none_match(request.headers.get("if-none-match", "")) == entry_etag:
                return Response(status_code=304, headers=base_headers)
            return Response(content=data, media_type=ct, headers={**base_headers, "X-Cache-Status": "hit"})
    try:
        return await _serve_image(url, slot, width, cache_base, cache_key, base_headers)
    except HTTPException:
        raise
    except Exception as e:
        log_upstream_failure("Image proxy error", url, e)
        raise HTTPException(status_code=503, detail="Image proxy error") from e


# See docs/decisions.md::covers.py::_get_image_capped
async def _get_image_capped(
    url: str, headers: dict[str, str]
) -> tuple[httpx.Response, bytes]:
    req = _get_proxy_client().build_request("GET", url, headers=headers)
    resp = await _get_proxy_client().send(req, stream=True)

    final_url = str(resp.url)
    if final_url != url and not image_host_allowed(final_url):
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
