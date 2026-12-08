"""Golden oracle: wire-byte hashes of the parser and fetcher over captured trackers.

Two layers, hashes and counts only (tracker content never leaves the untracked corpus):

* ``pages``: ``parse_sheet`` over every cached ``.html`` page with a ``.meta.json``.
* ``replay``: ``async_fetch_and_parse`` end to end over HTTP answers recorded once with
  ``record`` (tab discovery, ranking, hub aggregation, secondary tabs, Sheets API).

    uv run python -m tests.tools.golden pages --out pages.json [--corpus .cache]
    uv run python -m tests.tools.golden record [--replay-dir .cache/replay]
    uv run python -m tests.tools.golden replay --out replay.json
    uv run python -m tests.tools.golden pages --check pages.json
    uv run python -m tests.tools.golden time
"""

from __future__ import annotations

import argparse
import asyncio
import glob
import hashlib
import json
import os
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from leaksheet import fetcher, sheets_api
from leaksheet.parser import extract_table, parse_sheet
from leaksheet.streaming import PublicOnlyAsyncTransport
from leaksheet.tracker_seed import SEED_TRACKERS

_REPO = Path(__file__).resolve().parents[2]


def _digest(artist) -> dict:
    body, _etag = fetcher.serialize_artist(artist)
    return {
        "sha": hashlib.sha256(body).hexdigest(),
        "eras": len(artist.eras),
        "versions": artist.total_versions,
        "tab_entries": sum(len(t.entries) for t in artist.tabs),
    }


def _page(path: str) -> tuple[str, dict]:
    meta = json.loads(Path(path[:-5] + ".meta.json").read_text())
    html = Path(path).read_text(encoding="utf-8", errors="replace")
    try:
        return os.path.basename(path), _digest(parse_sheet(html, meta.get("title", ""), meta.get("url") or None))
    except Exception as e:  # a page that raises is a result too: the oracle must pin it
        return os.path.basename(path), {"error": type(e).__name__}


def pages(corpus: str) -> dict:
    paths = sorted(p for p in glob.glob(os.path.join(corpus, "*.html")) if os.path.exists(p[:-5] + ".meta.json"))
    with ProcessPoolExecutor() as pool:
        return dict(pool.map(_page, paths, chunksize=8))


def _request_key(request: httpx.Request) -> str:
    # The API key never reaches the recording, and a replay with any key finds its answer.
    parts = urlsplit(str(request.url))
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "key"])
    return hashlib.sha256(f"{request.method} {urlunsplit(parts._replace(query=query))}".encode()).hexdigest()


class _Recording(httpx.AsyncBaseTransport):
    def __init__(self, inner: httpx.AsyncBaseTransport, out: Path) -> None:
        self.inner, self.out = inner, out

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        resp = await self.inner.handle_async_request(request)
        body = await resp.aread()
        key = _request_key(request)
        headers = [(k, v) for k, v in resp.headers.multi_items() if k.lower() not in ("content-encoding", "content-length", "set-cookie")]
        (self.out / f"{key}.body").write_bytes(body)
        (self.out / f"{key}.json").write_text(json.dumps({"status": resp.status_code, "headers": headers}))
        return httpx.Response(resp.status_code, headers=headers, content=body, request=request)


def _replaying(src: Path) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        key = _request_key(request)
        meta = src / f"{key}.json"
        if not meta.exists():
            raise httpx.ConnectError("not recorded", request=request)
        m = json.loads(meta.read_text())
        return httpx.Response(m["status"], headers=m["headers"], content=(src / f"{key}.body").read_bytes())
    return httpx.MockTransport(handler)


async def _run_fetches(transport: httpx.AsyncBaseTransport, concurrency: int) -> dict:
    # The Sheets API pause is process-wide: one tracker's refusal would change how the next ones load.
    sheets_api._pause = lambda _seconds: None
    fetcher._sheets_client = httpx.AsyncClient(
        follow_redirects=True, timeout=fetcher.DEFAULT_TIMEOUT,
        headers={"User-Agent": fetcher.USER_AGENT}, transport=transport,
    )
    sem = asyncio.Semaphore(concurrency)
    out: dict = {}

    async def one(name: str, url: str) -> None:
        async with sem:
            try:
                artist = await fetcher.async_fetch_and_parse(url, use_cache=False, write_cache=False)
                out[url] = _digest(artist)
            except Exception as e:
                out[url] = {"error": type(e).__name__}
            print(f"{name}: {out[url]}", file=sys.stderr)

    await asyncio.gather(*(one(name, url) for name, url in SEED_TRACKERS))
    await fetcher.close_sheets_client()
    return dict(sorted(out.items()))


def _isolated_cache() -> None:
    fetcher.CACHE_DIR = Path(tempfile.mkdtemp(prefix="golden-cache-"))


def record(replay_dir: Path) -> dict:
    if not sheets_api.api_key():
        key_file = _REPO / "google-key.txt"
        if key_file.exists():
            os.environ["LEAKSHEET_GOOGLE_API_KEY"] = key_file.read_text().strip()
    replay_dir.mkdir(parents=True, exist_ok=True)
    _isolated_cache()
    return asyncio.run(_run_fetches(_Recording(PublicOnlyAsyncTransport(retries=1), replay_dir), 4))


def replay(replay_dir: Path) -> dict:
    os.environ["LEAKSHEET_GOOGLE_API_KEY"] = "replay"  # any key: the Sheets API path runs, the key is stripped
    _isolated_cache()
    return asyncio.run(_run_fetches(_replaying(replay_dir), 8))


def timings(corpus: str, n: int = 8) -> list[dict]:
    seen, rows = set(), []
    for path in sorted(glob.glob(os.path.join(corpus, "*.html")), key=os.path.getsize, reverse=True):
        size = os.path.getsize(path)
        if size in seen:
            continue
        seen.add(size)
        html = Path(path).read_text(encoding="utf-8", errors="replace")
        t0 = time.perf_counter()
        extract_table(html)
        t1 = time.perf_counter()
        parse_sheet(html, "X")
        t2 = time.perf_counter()
        rows.append({"mb": round(size / 1e6, 1), "extract_s": round(t1 - t0, 3), "parse_s": round(t2 - t1, 3)})
        if len(rows) == n:
            break
    return rows


def check(now: dict, base: dict) -> int:
    moved = sorted(k for k in base.keys() | now.keys() if base.get(k) != now.get(k))
    for k in moved:
        print(f"MOVED {k}: {base.get(k)} -> {now.get(k)}")
    print(f"{len(moved)} of {len(base)} moved")
    return 1 if moved else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["pages", "record", "replay", "time"])
    ap.add_argument("--corpus", default=os.environ.get("LEAKSHEET_CORPUS", str(_REPO / ".cache")))
    ap.add_argument("--replay-dir", default=str(_REPO / ".cache" / "replay"))
    ap.add_argument("--out")
    ap.add_argument("--check")
    args = ap.parse_args()
    if args.mode == "time":
        result = timings(args.corpus)
    elif args.mode == "pages":
        result = pages(args.corpus)
    elif args.mode == "record":
        result = record(Path(args.replay_dir))
    else:
        result = replay(Path(args.replay_dir))
    if args.out:
        Path(args.out).write_text(json.dumps(result, indent=1, sort_keys=True))
    if args.check:
        return check(result, json.loads(Path(args.check).read_text()))
    if not args.out:
        print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
