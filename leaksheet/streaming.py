
from __future__ import annotations

import asyncio
import contextvars
import functools
import ipaddress
import json
import logging
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Awaitable, Callable
from urllib.parse import parse_qs, urlencode, urlparse, urlsplit

import httpx

from leaksheet.config import USER_AGENT

_DRIVE_HOST = "drive.google.com"


logger = logging.getLogger(__name__)


# See docs/decisions.md::streaming.py::_ip_is_public
def _ip_is_public(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    if ip.version == 6:
        embedded = ip.ipv4_mapped
        if embedded is None and int(ip) >> 32 == 0:
            embedded = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if embedded is None and ip in _NAT64:
            embedded = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if embedded is not None:
            return _ip_is_public(str(embedded))
    return ip.is_global and not (
        ip.is_private or ip.is_loopback or ip.is_link_local
        or ip.is_reserved or ip.is_multicast or ip.is_unspecified
        or getattr(ip, "is_site_local", False)
    )


_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _assert_public_host(host: str, *, source: str) -> None:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise ValueError(f"{source} host does not resolve: {host}") from exc
    for info in infos:
        if not _ip_is_public(info[4][0]):
            raise ValueError(
                f"{source} resolved to non-public address {info[4][0]} for host {host}"
            )


def _assert_public_https_url(url: str, *, source: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ValueError(f"{source} returned non-https URL: {url[:80]}")
    host = parsed.hostname
    if not host:
        raise ValueError(f"{source} returned URL with no host: {url[:80]}")
    _assert_public_host(host, source=source)


# See docs/decisions.md::streaming.py::redirect-vetting
async def assert_public_redirect_target(resp: httpx.Response, *, source: str) -> None:
    final = str(resp.url)
    if urlparse(final).scheme != "https":
        await resp.aclose()
        raise ValueError(f"{source} redirected to non-https URL: {final[:80]}")


_DNS_RETRY_DELAY_S = 0.3


_DNS_EXECUTOR = ThreadPoolExecutor(max_workers=8, thread_name_prefix="dns")


async def _run_dns(func, *args, **kwargs):
    return await asyncio.get_running_loop().run_in_executor(
        _DNS_EXECUTOR, functools.partial(func, *args, **kwargs)
    )


async def _getaddrinfo(host: str, port: int | None) -> list:
    try:
        return await _run_dns(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        if exc.errno != socket.EAI_AGAIN:
            raise
    await asyncio.sleep(_DNS_RETRY_DELAY_S)
    return await _run_dns(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM)


# See docs/decisions.md::streaming.py::PublicOnlyAsyncTransport
class PublicOnlyAsyncTransport(httpx.AsyncHTTPTransport):

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        try:
            ipaddress.ip_address(host)
            is_literal = True
        except ValueError:
            is_literal = False
        try:
            if is_literal:
                if not _ip_is_public(host):
                    raise ValueError(f"blocked non-public literal IP {host}")
            else:
                infos = await _getaddrinfo(host, request.url.port)
                for info in infos:
                    if not _ip_is_public(info[4][0]):
                        raise ValueError(
                            f"blocked non-public address {info[4][0]} for host {host}"
                        )
        except (ValueError, OSError) as exc:
            raise httpx.ConnectError(str(exc), request=request) from exc
        return await super().handle_async_request(request)


# See docs/decisions.md::streaming.py::scraper-read-cap
_SCRAPER_READ_CAP = 512 * 1024


async def _get_text_capped(
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
    *,
    cap: int = _SCRAPER_READ_CAP,
    timeout: httpx.Timeout | float | None = None,  # NOSONAR(S7483)
) -> tuple[int, str]:
    extra = {} if timeout is None else {"timeout": timeout}
    request = client.build_request("GET", url, headers=headers, **extra)
    resp = await client.send(request, stream=True)
    try:
        buf = bytearray()
        async for chunk in resp.aiter_bytes():
            buf.extend(chunk)
            if len(buf) >= cap:
                break
        raw = bytes(buf[:cap])
        try:
            text = raw.decode(getattr(resp, "encoding", None) or "utf-8", errors="ignore")
        except LookupError:
            text = raw.decode("utf-8", errors="ignore")
        return resp.status_code, text
    finally:
        await resp.aclose()


class CappedResponse:

    def __init__(self, status_code: int, text: str) -> None:
        self.status_code = status_code
        self.text = text

    def json(self):
        return json.loads(self.text)


async def get_capped(
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
    *,
    timeout: httpx.Timeout | float | None = None,  # NOSONAR(S7483)
) -> CappedResponse:
    return CappedResponse(*await _get_text_capped(client, url, headers, timeout=timeout))


_PILLOWS_PATTERN = re.compile(
    r"https?://(?:www\.)?(pillows\.su|pillowcase\.su|plwcse\.top)/f/([a-z0-9_-]+)",
    re.IGNORECASE | re.ASCII,
)

_IMGUR_PATTERN = re.compile(
    r"https?://(?:www\.)?((?:temp\.)?imgur\.gg)/f/([a-z0-9_-]+)",
    re.IGNORECASE | re.ASCII,
)
_FROSTE_PATTERN = re.compile(
    r"https?://music\.froste\.lol/song/([a-f0-9]+)(?![a-z0-9])",
    re.IGNORECASE | re.ASCII,
)

_KRAKEN_PATTERN = re.compile(
    r"https?://(?:www\.)?krakenfiles\.com/view/([a-z0-9_-]+)/file\.html",
    re.IGNORECASE | re.ASCII,
)

_KRAKEN_CDN_AUDIO_PATTERN = re.compile(
    r"https://[a-z0-9]+\.krakenfiles\.com/uploads/[^\s\"'<>]+"
    r"/music\.(?:m4a|mp3|ogg|flac|wav|aac)",
    re.IGNORECASE,
)

_PIXELDRAIN_PATTERN = re.compile(
    r"https?://(?:www\.)?pixeldrain\.com/u/([a-z0-9]+)",
    re.IGNORECASE | re.ASCII,
)

_GDRIVE_FILE_D_PATTERN = re.compile(
    r"https?://(?:www\.)?drive\.google\.com/file/d/([a-z0-9_-]+)",
    re.IGNORECASE | re.ASCII,
)
_GDRIVE_ID_RE = re.compile(r"[A-Za-z0-9_-]+")

# See docs/decisions.md::streaming.py::ALLOWED_STREAM_HOSTS
ALLOWED_STREAM_HOSTS = frozenset({
    "api.pillows.su",
    "imgur.gg",
    "temp.imgur.gg",
    "music.froste.lol",
    "krakenfiles.com",
    "pixeldrain.com",
    _DRIVE_HOST,
})


_STREAM_TIMEOUT = 30.0
_STREAM_USER_AGENT = USER_AGENT


class TTLCache:

    def __init__(self, ttl: float, max_entries: int) -> None:
        self.ttl = ttl
        self.max_entries = max_entries
        self._data: dict[str, tuple[float, object]] = {}

    def get(self, key: str) -> object | None:
        entry = self._data.get(key)
        if entry is None:
            return None
        ts, value = entry
        if time.monotonic() - ts > self.ttl:
            self._data.pop(key, None)
            return None
        return value

    def set(self, key: str, value: object) -> None:
        if key not in self._data and len(self._data) >= self.max_entries:
            oldest = min(self._data, key=lambda k: self._data[k][0])
            self._data.pop(oldest, None)
        self._data[key] = (time.monotonic(), value)


_CDN_URL_TTL = 1800.0
_cdn_url_cache = TTLCache(ttl=_CDN_URL_TTL, max_entries=500)

_inflight_resolves: dict[str, asyncio.Task[str]] = {}


# See docs/decisions.md::streaming.py::resolve-coalescing
async def _cached_resolve(key: str, resolve: Callable[[], Awaitable[str]]) -> str:
    cached = _cdn_url_cache.get(key)
    if isinstance(cached, str):
        return cached

    task = _inflight_resolves.get(key)
    if task is None:
        ctx = contextvars.copy_context()
        ctx.run(_client_override.set, None)
        task = asyncio.create_task(resolve(), context=ctx)
        _inflight_resolves[key] = task

        def _store(done: asyncio.Task[str]) -> None:
            _inflight_resolves.pop(key, None)
            if done.cancelled():
                return
            if done.exception() is None:
                _cdn_url_cache.set(key, done.result())

        task.add_done_callback(_store)

    return await asyncio.shield(task)

_AUDIO_MIMES = {
    "audio/",
    "video/",
    "application/octet-stream",
    "application/ogg",
    "binary/octet-stream",
}


_shared_client: httpx.AsyncClient | None = None
_client_override: contextvars.ContextVar[httpx.AsyncClient | None] = contextvars.ContextVar(
    "stream_client_override", default=None
)


def new_stream_client(max_connections: int = 50, max_keepalive: int = 10) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        follow_redirects=True,
        timeout=httpx.Timeout(_STREAM_TIMEOUT, connect=10.0, read=120.0),
        transport=PublicOnlyAsyncTransport(
            limits=httpx.Limits(max_connections=max_connections, max_keepalive_connections=max_keepalive),
        ),
    )


def _get_shared_client() -> httpx.AsyncClient:
    global _shared_client
    if (override := _client_override.get()) is not None:
        return override
    if _shared_client is None or _shared_client.is_closed:
        _shared_client = new_stream_client()
    return _shared_client


async def close_shared_client() -> None:
    global _shared_client
    if _shared_client and not _shared_client.is_closed:
        await _shared_client.aclose()
        _shared_client = None

def _extract_gdrive_id(link: str) -> str | None:
    m = _GDRIVE_FILE_D_PATTERN.match(link)
    if m:
        return m.group(1)

    if any(c in link for c in "\t\r\n") or not link.lower().startswith(("http://", "https://")):
        return None
    try:
        parsed = urlsplit(link)
    except ValueError:
        return None
    if parsed.netloc.lower() not in (_DRIVE_HOST, "www.drive.google.com"):
        return None
    if parsed.path.lower() not in ("/open", "/uc"):
        return None
    ids = parse_qs(parsed.query).get("id")
    if not ids:
        return None
    file_id = ids[0]
    return file_id if _GDRIVE_ID_RE.fullmatch(file_id) else None


def resolve_metadata_url(link: str) -> dict[str, str] | None:
    m = _PILLOWS_PATTERN.match(link)
    if m:
        file_id = m.group(2)
        return {
            "url": f"https://api.pillows.su/api/metadata/{file_id}.txt",
            "provider": "pillows",
        }

    m = _FROSTE_PATTERN.match(link)
    if m:
        song_hash = m.group(1)
        return {
            "url": f"https://music.froste.lol/song/{song_hash}/analyze-quality",
            "provider": "froste",
        }

    m = _IMGUR_PATTERN.match(link)
    if m:
        file_id = m.group(2)
        return {
            "url": f"https://imgur.gg/api/file/{file_id}",
            "provider": "imgur",
        }

    m = _PIXELDRAIN_PATTERN.match(link)
    if m:
        file_id = m.group(1)
        return {
            "url": f"https://pixeldrain.com/api/file/{file_id}/info",
            "provider": "pixeldrain",
        }

    return None


def resolve_stream_url(link: str) -> str | None:
    m = _PILLOWS_PATTERN.match(link)
    if m:
        file_id = m.group(2)
        resolved = f"https://api.pillows.su/api/get/{file_id}"
        logger.debug("Resolved pillows.su link %s → %s", link, resolved)
        return resolved

    m = _IMGUR_PATTERN.match(link)
    if m:
        file_id = m.group(2)
        resolved = f"https://imgur.gg/api/file/{file_id}"
        logger.debug("Resolved imgur.gg link %s → metadata API %s", link, resolved)
        return resolved

    m = _FROSTE_PATTERN.match(link)
    if m:
        song_hash = m.group(1)
        resolved = f"https://music.froste.lol/song/{song_hash}/file"
        logger.debug("Resolved froste.lol link %s → %s", link, resolved)
        return resolved

    m = _KRAKEN_PATTERN.match(link)
    if m:
        resolved = f"https://krakenfiles.com/view/{m.group(1)}/file.html"
        logger.debug("Resolved krakenfiles.com link %s → %s", link, resolved)
        return resolved

    m = _PIXELDRAIN_PATTERN.match(link)
    if m:
        file_id = m.group(1)
        resolved = f"https://pixeldrain.com/api/file/{file_id}"
        logger.debug("Resolved pixeldrain.com link %s → %s", link, resolved)
        return resolved

    gdrive_id = _extract_gdrive_id(link)
    if gdrive_id:
        resolved = f"https://drive.google.com/uc?export=download&id={gdrive_id}"
        logger.debug("Resolved drive.google.com link %s → %s", link, resolved)
        return resolved

    logger.debug("No stream host matched for link: %s", link)
    return None


def is_kraken_view_url(url: str) -> bool:
    return bool(_KRAKEN_PATTERN.match(url))


async def resolve_kraken_cdn_url(view_url: str) -> str:
    async def _do() -> str:
        client = _get_shared_client()
        status, html = await _get_text_capped(
            client,
            view_url,
            {
                "User-Agent": _STREAM_USER_AGENT,
                "Referer": "https://krakenfiles.com/",
            },
        )
        if 400 <= status < 500:
            raise UpstreamStatusError(status)
        if status != 200:
            raise ValueError(f"krakenfiles.com returned {status} for {view_url}")

        m = _KRAKEN_CDN_AUDIO_PATTERN.search(html)
        if not m:
            raise NonMediaError(f"No audio URL found in krakenfiles.com page: {view_url}")
        return m.group(0)

    return await _cached_resolve(view_url, _do)


_IMGUR_API_PATTERN = re.compile(
    r"https?://(?:www\.)?((?:temp\.)?imgur\.gg)/api/file/([A-Za-z0-9_-]+)$",
)


def is_imgur_api_url(url: str) -> bool:
    return _IMGUR_API_PATTERN.match(url) is not None


def _imgur_hosts(api_url: str) -> list[str]:
    if "://imgur.gg/" not in api_url and "://www.imgur.gg/" not in api_url:
        return [api_url]
    return [api_url, api_url.replace("://imgur.gg/", "://temp.imgur.gg/").replace("://www.imgur.gg/", "://temp.imgur.gg/")]


async def _imgur_cdn_url_from(url: str, statuses: list[int]) -> str:
    try:
        resp = await get_capped(_get_shared_client(), url, {"User-Agent": _STREAM_USER_AGENT})
    except httpx.PoolTimeout:
        raise
    except httpx.HTTPError as exc:
        raise ValueError(f"imgur.gg API request failed: {exc}") from exc
    if resp.status_code != 200:
        statuses.append(resp.status_code)
        raise ValueError(f"imgur.gg API returned {resp.status_code} for {url}")
    try:
        data = resp.json()
    except ValueError as exc:
        logger.warning("imgur API returned non-JSON response (status %s): %s", resp.status_code, exc)
        raise ValueError(f"imgur API non-JSON response: {exc}") from exc
    cdn_url = data.get("cdnUrl")
    if not cdn_url:
        raise ValueError(f"imgur.gg API response missing cdnUrl: {url}")
    # See docs/decisions.md::streaming.py::imgur-cdnurl-guard
    await _run_dns(_assert_public_https_url, cdn_url, source="imgur.gg cdnUrl")
    return cdn_url


async def resolve_imgur_cdn_url(api_url: str) -> str:
    async def _do() -> str:
        urls_to_try = _imgur_hosts(api_url)
        last_err: Exception | None = None
        statuses: list[int] = []
        for url in urls_to_try:
            try:
                return await _imgur_cdn_url_from(url, statuses)
            except ValueError as exc:
                last_err = exc
        if len(statuses) == len(urls_to_try) and all(400 <= s < 500 for s in statuses):
            raise UpstreamStatusError(max(statuses, key=lambda s: (s in _RELAYED_STATUSES, s)))
        raise last_err  # type: ignore[misc]

    return await _cached_resolve(api_url, _do)


# See docs/decisions.md::streaming.py::gdrive-interstitial-bypass
_GDRIVE_ALLOWED_HOSTS = {_DRIVE_HOST, "drive.usercontent.google.com"}
_GDRIVE_USERCONTENT_RE = re.compile(r"^[a-z0-9][a-z0-9.-]*\.googleusercontent\.com\Z")


_RELAYED_STATUSES = frozenset({404, 410, 429})


class NonMediaError(ValueError):
    pass


class UpstreamStatusError(ValueError):

    def __init__(self, status_code: int) -> None:
        super().__init__(f"Upstream returned {status_code}")
        self.status_code = status_code


class GdriveInterstitialError(Exception):
    pass


_GDRIVE_INPUT_TAG_RE = re.compile(r"<input\b[^>]*>", re.IGNORECASE)
_GDRIVE_INPUT_NAME_RE = re.compile(r'name=["\']([^"\']*)["\']', re.IGNORECASE)
_GDRIVE_INPUT_VALUE_RE = re.compile(r'value=["\']([^"\']*)["\']', re.IGNORECASE)
_GDRIVE_INPUT_HIDDEN_RE = re.compile(r'type=["\']hidden["\']', re.IGNORECASE)


def parse_gdrive_confirm_form(html: str) -> dict[str, str] | None:
    fields: dict[str, str] = {}
    for tag in _GDRIVE_INPUT_TAG_RE.findall(html):
        if not _GDRIVE_INPUT_HIDDEN_RE.search(tag):
            continue
        name_m = _GDRIVE_INPUT_NAME_RE.search(tag)
        if not name_m:
            continue
        value_m = _GDRIVE_INPUT_VALUE_RE.search(tag)
        fields[name_m.group(1)] = value_m.group(1) if value_m else ""

    if "id" not in fields or "confirm" not in fields:
        return None
    return fields


def build_gdrive_confirm_url(fields: dict[str, str]) -> str:
    return f"https://drive.usercontent.google.com/download?{urlencode(fields)}"


def is_gdrive_stream_url(url: str) -> bool:
    try:
        return (urlparse(url).hostname or "").lower() == _DRIVE_HOST
    except Exception:
        return False


def _is_gdrive_host_allowed(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    return host in _GDRIVE_ALLOWED_HOSTS or bool(_GDRIVE_USERCONTENT_RE.match(host))


_GDRIVE_MAX_REDIRECTS = 5


async def _gdrive_get(client: httpx.AsyncClient, url: str, headers: dict[str, str]) -> httpx.Response:
    for _ in range(_GDRIVE_MAX_REDIRECTS + 1):
        if not _is_gdrive_host_allowed(url):
            raise ValueError(f"gdrive request targets disallowed host: {url[:80]}")
        request = client.build_request("GET", url, headers=headers)
        resp = await client.send(request, stream=True, follow_redirects=False)
        if resp.status_code not in (301, 302, 303, 307, 308) or "location" not in resp.headers:
            return resp
        location = resp.headers["location"]
        await resp.aclose()
        try:
            url = str(resp.url.join(location))
        except httpx.InvalidURL as exc:
            raise ValueError("gdrive redirect with a malformed Location") from exc
    raise ValueError("gdrive request redirected too many times")


def _is_html_page(resp: httpx.Response) -> bool:
    return resp.status_code == 200 and resp.headers.get("content-type", "").split(";")[0].strip().lower() == "text/html"


async def _gdrive_confirm_url(resp: httpx.Response) -> str:
    buf = bytearray()
    try:
        async for chunk in resp.aiter_bytes():
            buf.extend(chunk)
            if len(buf) >= _SCRAPER_READ_CAP:
                break
    finally:
        await resp.aclose()
    fields = parse_gdrive_confirm_form(bytes(buf[:_SCRAPER_READ_CAP]).decode("utf-8", errors="ignore"))
    if not fields:
        raise GdriveInterstitialError("drive.google.com returned HTML with no recognisable confirm form")
    return build_gdrive_confirm_url(fields)


async def _fetch_gdrive(stream_url: str, headers: dict[str, str]) -> httpx.Response:
    client = _get_shared_client()
    resp = await _gdrive_get(client, stream_url, headers)
    if resp.status_code == 403 or not _is_html_page(resp):
        return resp
    resp = await _gdrive_get(client, await _gdrive_confirm_url(resp), headers)
    if _is_html_page(resp):
        await resp.aclose()
        raise GdriveInterstitialError("drive.google.com interstitial persisted after confirm retry")
    return resp


def _is_audio_content_type(ct: str) -> bool:
    ct = ct.lower()
    return any(ct.startswith(m) for m in _AUDIO_MIMES)


def _check_stream_response(resp: httpx.Response, allow_403: bool) -> None:
    if allow_403 and resp.status_code == 403:
        return
    if resp.status_code not in (200, 206, 416):
        raise UpstreamStatusError(resp.status_code)
    ct = resp.headers.get("content-type", "")
    if resp.status_code != 416 and ct and not _is_audio_content_type(ct):
        raise NonMediaError(f"Upstream returned non-audio content: {ct}")


async def _checked(resp: httpx.Response, allow_403: bool = False) -> httpx.Response:
    try:
        _check_stream_response(resp, allow_403)
    except Exception:
        await resp.aclose()
        raise
    return resp


def _stream_headers(stream_url: str, range_header: str | None) -> dict[str, str]:
    req_headers = {"User-Agent": _STREAM_USER_AGENT, "Accept-Encoding": "identity"}
    if range_header:
        req_headers["Range"] = range_header
    if "music.froste.lol/song/" in stream_url:
        req_headers["Referer"] = re.sub(r"/(?:file|download)$", "", stream_url)
    if _KRAKEN_CDN_AUDIO_PATTERN.match(stream_url):
        req_headers["Referer"] = "https://krakenfiles.com/"
    return req_headers


async def stream_audio(
    stream_url: str, *, range_header: str | None = None
) -> httpx.Response:
    if is_imgur_api_url(stream_url):
        stream_url = await resolve_imgur_cdn_url(stream_url)
    if is_kraken_view_url(stream_url):
        stream_url = await resolve_kraken_cdn_url(stream_url)
    # See docs/decisions.md::streaming.py::gdrive-interstitial-bypass
    if is_gdrive_stream_url(stream_url):
        return await _checked(await _fetch_gdrive(stream_url, _stream_headers(stream_url, range_header)), allow_403=True)
    client = _get_shared_client()
    request = client.build_request("GET", stream_url, headers=_stream_headers(stream_url, range_header))
    resp = await client.send(request, stream=True)
    # See docs/decisions.md::streaming.py::redirect-vetting
    await assert_public_redirect_target(resp, source="stream upstream")
    return await _checked(resp)
