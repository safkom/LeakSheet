from __future__ import annotations

import fcntl
import json
import logging
import time

from leaksheet import fetcher
from leaksheet.models import TrackerEntry
from leaksheet.tracker_seed import SEED_TRACKERS

logger = logging.getLogger(__name__)

TICK_S = 300.0
REFRESH_AGE_S = 20 * 3600.0
MAX_TRACKERS = 150


def _attempts(path) -> dict[str, float]:
    try:
        return {str(key): float(at) for key, at in json.loads(path.read_text()).items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def _by_key(urls: list[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    for url in urls:
        try:
            found.setdefault(fetcher.request_key(url), url)
        except (ValueError, fetcher.InvalidURLError):
            continue
    return found


def popular(entries: list[TrackerEntry]) -> list[str]:
    best = _by_key([e.url for e in entries if e.best])
    listed = _by_key([e.url for e in entries])
    workbooks = {fetcher._normalize_url(url) for _name, url in SEED_TRACKERS}
    seeds = [key for key, url in listed.items() if fetcher._normalize_url(url) in workbooks]
    opened = [key for key, url in listed.items() if fetcher.cached_state(url)[0] is not None]
    ranked = dict.fromkeys([*best, *(key for key in opened if key not in seeds), *seeds])
    return [listed[key] for key in ranked][:MAX_TRACKERS]


def _last_refresh(url: str, now: float) -> float:
    content_hash, age = fetcher.cached_state(url)
    return 0.0 if content_hash is None or age is None else now - age


def claim_due(urls: list[str]) -> str | None:
    fetcher.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = fetcher.CACHE_DIR / "prewarm.json"
    with open(fetcher.CACHE_DIR / "prewarm.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        now = time.time()
        attempts = _attempts(path)
        if attempts and now - max(attempts.values()) < TICK_S:
            return None
        listed = _by_key(urls)
        last = {key: max(_last_refresh(url, now), attempts.get(key, 0.0)) for key, url in listed.items()}
        due = [key for key, at in last.items() if now - at >= REFRESH_AGE_S]
        if not due:
            return None
        key = min(due, key=last.__getitem__)
        kept = {k: at for k, at in attempts.items() if k in listed}
        fetcher._atomic_write_bytes(path, json.dumps({**kept, key: now}).encode())
    logger.info("prewarm: %d of %d trackers due, refreshing %s", len(due), len(listed), listed[key][:80])
    return listed[key]
