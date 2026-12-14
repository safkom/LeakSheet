from __future__ import annotations

import asyncio

import httpx
import pytest

from leaksheet.parser import parse_artistgrid_csv
from leaksheet.config import ARTISTGRID_URL
from leaksheet.fetcher import FetchError, async_fetch_and_parse
from tests._health import live_violations

pytestmark = [pytest.mark.live, pytest.mark.slow]

_CONCURRENCY = 4


async def _sweep() -> tuple[list[str], list[str], int]:
    async with httpx.AsyncClient(follow_redirects=True, timeout=30) as hub_client:
        resp = await hub_client.get(ARTISTGRID_URL, headers={"Accept": "text/csv"})
        resp.raise_for_status()
    entries = parse_artistgrid_csv(resp.text)
    targets = [e for e in entries if e.up_to_date] or entries
    assert targets, "ArtistGrid parsed to zero entries — endpoint or parser broke"

    sem = asyncio.Semaphore(_CONCURRENCY)
    violations: list[str] = []
    skips: list[str] = []
    ok = 0

    async def _one(entry) -> None:
        nonlocal ok
        async with sem:
            try:
                artist = await async_fetch_and_parse(
                    entry.url, artist_name=entry.name, use_cache=True, cache_ttl=86400
                )
            except FetchError as e:
                skips.append(f"{entry.name}: fetch failed: {str(e)[:120]}")
                return
            except Exception as e:
                violations.append(f"{entry.name} ({entry.url}): parser crashed: {type(e).__name__}: {e}")
                return
        found = live_violations(artist)
        if found:
            violations.append(
                f"{entry.name} ({entry.url}):\n    - " + "\n    - ".join(found)
            )
        else:
            ok += 1

    await asyncio.gather(*[_one(e) for e in targets])
    return violations, skips, ok


async def test_artistgrid_trackers_parse_healthy():
    violations, skips, ok = await _sweep()
    print(f"\nArtistGrid sweep: {ok} healthy, {len(violations)} violating, {len(skips)} unfetchable")
    for s in skips:
        print(f"  [skip] {s}")
    assert not violations, (
        f"{len(violations)} tracker(s) violate parse-health invariants "
        f"({ok} healthy, {len(skips)} skipped):\n" + "\n".join(violations)
    )
