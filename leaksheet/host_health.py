from __future__ import annotations

import asyncio
import contextlib
import fcntl
import json
import logging
import time
from urllib.parse import urlparse

import httpx

from leaksheet import fetcher, streaming
from leaksheet.streaming import GdriveInterstitialError, NonMediaError, UpstreamStatusError, resolve_stream_url, stream_audio

logger = logging.getLogger(__name__)

PROVIDERS = {
    "pillows": "pillows.su",
    "imgur": "imgur.gg",
    "froste": "music.froste.lol",
    "kraken": "krakenfiles.com",
    "pixeldrain": "pixeldrain.com",
    "gdrive": "drive.google.com",
}
_RESOLVED_HOSTS = {
    "api.pillows.su": "pillows",
    "imgur.gg": "imgur",
    "temp.imgur.gg": "imgur",
    "music.froste.lol": "froste",
    "krakenfiles.com": "kraken",
    "pixeldrain.com": "pixeldrain",
    "drive.google.com": "gdrive",
}

_SOFT_WINDOW_S = 120.0
_SOFT_FAILURES = 3
_SOFT_DISTINCT_LINKS = 2
PROBE_INTERVAL_S = 60.0
HALF_OPEN_AFTER_S = 300
_PROBE_TIMEOUT_S = 15.0
_PROBE_LEASE_S = 30

# See docs/decisions.md::host_health.py::shared-state
_cache: tuple[str, int, int, dict] | None = None


def provider_for(link: str) -> str | None:
    resolved = resolve_stream_url(link)
    return provider_of(resolved) if resolved else None


def provider_of(stream_url: str) -> str | None:
    return _RESOLVED_HOSTS.get(urlparse(stream_url).hostname or "")


def _path():
    return fetcher.CACHE_DIR / "host_health.json"


def _read() -> dict:
    global _cache
    path = _path()
    try:
        st = path.stat()
    except OSError:
        return {}
    if _cache is not None and _cache[:3] == (str(path), st.st_ino, st.st_mtime_ns):
        return _cache[3]
    try:
        state = json.loads(path.read_text())
    except (OSError, ValueError):
        state = {}
    if not isinstance(state, dict):
        state = {}
    _cache = (str(path), st.st_ino, st.st_mtime_ns, state)
    return state


# See docs/decisions.md::host_health.py::shared-state
@contextlib.contextmanager
def _locked_state():
    global _cache
    fetcher.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with open(fetcher.CACHE_DIR / "host_health.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        _cache = None
        state = _read()
        yield state
        fetcher._atomic_write_bytes(_path(), json.dumps(state).encode())
        st = _path().stat()
        _cache = (str(_path()), st.st_ino, st.st_mtime_ns, state)


def down(provider: str) -> dict | None:
    entry = _read().get(provider)
    return {**entry, "host": PROVIDERS[provider]} if entry and entry.get("status") == "down" else None


# See docs/decisions.md::host_health.py::shared-state
def refusing(provider: str) -> dict | None:
    entry = down(provider)
    if not entry:
        return None
    if time.time() < entry.get("retry_at", 0):
        return entry
    with _locked_state() as state:
        current = state.get(provider)
        if not current or current.get("status") != "down":
            return None
        now = time.time()
        if now < current.get("retry_at", 0):
            return {**current, "host": PROVIDERS[provider]}
        current["retry_at"] = now + _PROBE_LEASE_S
    return None


def record_success(provider: str) -> None:
    entry = _read().get(provider)
    if not entry or (entry.get("status") != "down" and not entry.get("failures")):
        return
    with _locked_state() as state:
        state[provider] = {"status": "up", "since": time.time(), "checked": time.time()}
    logger.info("stream host %s is up", PROVIDERS[provider])


def record_failure(provider: str, link: str, *, hard: bool, error: str) -> None:
    now = time.time()
    with _locked_state() as state:
        entry = state.setdefault(provider, {"status": "up", "since": now})
        entry["checked"] = now
        if entry["status"] == "down":
            entry["retry_at"] = now + HALF_OPEN_AFTER_S
            return
        failures = [f for f in entry.get("failures", []) if now - f[0] <= _SOFT_WINDOW_S]
        failures.append([now, link])
        entry["failures"] = failures
        if hard or (
            len(failures) >= _SOFT_FAILURES
            and len({f[1] for f in failures}) >= _SOFT_DISTINCT_LINKS
        ):
            links = list(dict.fromkeys(f[1] for f in reversed(failures)))[:_SOFT_DISTINCT_LINKS + 1]
            state[provider] = {
                "status": "down", "since": now, "checked": now, "probe": links, "error": error,
                "retry_at": now + HALF_OPEN_AFTER_S,
            }
            logger.warning("stream host %s is down: %s", PROVIDERS[provider], error)


def snapshot() -> list[dict]:
    state = _read()
    out = []
    for provider, host in PROVIDERS.items():
        entry = state.get(provider, {})
        out.append({
            "provider": provider,
            "host": host,
            "status": entry.get("status", "up"),
            "since": entry.get("since"),
            "checked": entry.get("checked"),
        })
    return out


async def _answers(link: str) -> bool:
    stream_url = resolve_stream_url(link)
    if not stream_url:
        return False
    try:
        async with asyncio.timeout(_PROBE_TIMEOUT_S):
            async with contextlib.aclosing(await stream_audio(stream_url, range_header="bytes=0-0")) as resp:
                await anext(resp.aiter_bytes(), None)
        return True
    except UpstreamStatusError as e:
        return e.status_code < 500
    except (NonMediaError, GdriveInterstitialError):
        return True
    except (httpx.HTTPError, ValueError, OSError) as e:
        logger.debug("stream host probe of %s failed: %r", link[:80], e)
        return False


async def _probe(provider: str, links: list[str]) -> None:
    for link in links:
        if await _answers(link):
            await asyncio.to_thread(record_success, provider)
            return
    await asyncio.to_thread(_touch_checked, provider)


def _touch_checked(provider: str) -> None:
    with _locked_state() as state:
        state.get(provider, {})["checked"] = time.time()


async def probe_once() -> None:
    fetcher.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    lock = await asyncio.to_thread(open, fetcher.CACHE_DIR / "host_health.probe.lock", "a")
    with lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        targets = [(p, e.get("probe") or []) for p, e in _read().items() if e.get("status") == "down"]
        client = streaming.new_stream_client(max_connections=4, max_keepalive=0)
        token = streaming._client_override.set(client)
        try:
            await asyncio.gather(*(_probe(p, links) for p, links in targets if links), return_exceptions=True)
        finally:
            streaming._client_override.reset(token)
            await client.aclose()


async def probe_forever() -> None:
    while True:
        await asyncio.sleep(PROBE_INTERVAL_S)
        try:
            await probe_once()
        except Exception as e:
            logger.warning("stream host probe failed: %r", e)
