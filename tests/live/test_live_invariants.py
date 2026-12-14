from __future__ import annotations

from pathlib import Path

import pytest

from leaksheet.fetcher import FetchError, async_fetch_and_parse
from tests._health import live_violations

pytestmark = pytest.mark.live

_URL_FILE = Path(__file__).resolve().parent.parent / "live_trackers.txt"


def _load_urls() -> list[str]:
    if not _URL_FILE.exists():
        return []
    return [
        ln.strip()
        for ln in _URL_FILE.read_text().splitlines()
        if ln.strip() and not ln.lstrip().startswith("#")
    ]


LIVE_URLS = _load_urls()
_SKIPPED: list[str] = []


@pytest.mark.skipif(not LIVE_URLS, reason="no URLs in tests/live_trackers.txt")
@pytest.mark.parametrize("url", LIVE_URLS)
async def test_live_tracker_parses_healthy(url):
    try:
        artist = await async_fetch_and_parse(url, use_cache=False, write_cache=False)
    except FetchError as e:
        _SKIPPED.append(url)
        pytest.skip(f"fetch failed (tracker availability / network): {e}")

    violations = live_violations(artist)
    assert not violations, (
        f"{url} → {artist.name!r} parsed with invariant violations:\n  - "
        + "\n  - ".join(violations)
    )


@pytest.mark.skipif(not LIVE_URLS, reason="no URLs in tests/live_trackers.txt")
def test_most_trackers_were_reachable():
    assert len(_SKIPPED) * 2 <= len(LIVE_URLS), f"{len(_SKIPPED)}/{len(LIVE_URLS)} fetches skipped: {_SKIPPED}"
