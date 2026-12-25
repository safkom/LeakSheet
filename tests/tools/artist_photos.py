from __future__ import annotations

import argparse
import asyncio
import html
import json
import re
import sys
import time

import httpx

from leaksheet.artist_photos import clean_name, photo_key, PHOTO_LIST
from leaksheet.config import USER_AGENT
from leaksheet.fetcher import fetch_artistgrid_entries
from leaksheet.tracker_seed import SEED_TRACKERS

OUTDATED = 76
PAUSE_S = 1
BUSY_WAIT_S = 10
TRIES = 5
BATCH = 50
PHOTO_WIDTH = 330
WIKIPEDIA = "https://en.wikipedia.org/w/api.php"
COMMONS = "https://commons.wikimedia.org/w/api.php"
NO_CREDIT_NEEDED = ("public domain", "cc0")
MUSIC = re.compile(
    r"rapper|singer|music|band|producer|\bdj\b|songwriter|hip.?hop|duo|group\b(?! of)|vocalist|composer|record"
    r"|\bpop\b|artist|entertainer|collective|guitarist",
    re.IGNORECASE,
)
DRAWING = re.compile(r"\.svg$|signature|logo", re.IGNORECASE)
_HIDDEN = re.compile(r"<(\w+)[^>]*display: ?none[^>]*>.*?</\1>", re.DOTALL)
_TAG = re.compile(r"<[^>]+>")


def wikimedia_client() -> httpx.Client:
    return httpx.Client(timeout=25, headers={"User-Agent": USER_AGENT})


def titles(name: str) -> list[str]:
    whole = clean_name(name)
    first = re.split(r"[/|&]", whole)[0].strip()
    bases = [base for base in (whole, first, first.title()) if base and "|" not in base]
    return list(dict.fromkeys(
        base + kind for base in bases for kind in ("", " (rapper)", " (musician)", " (singer)", " (band)")
    ))


def _get(client: httpx.Client, url: str, params: dict) -> dict:
    for _ in range(TRIES):
        response = client.get(url, params=params)
        if response.status_code != httpx.codes.TOO_MANY_REQUESTS:
            break
        time.sleep(int(response.headers.get("Retry-After", BUSY_WAIT_S)))
    response.raise_for_status()
    return response.json()["query"]


def _ask(client: httpx.Client, url: str, wanted: list[str], **params) -> dict[str, dict]:
    found = {}
    for start in range(0, len(wanted), BATCH):
        part = wanted[start:start + BATCH]
        query = _get(client, url, {
            "action": "query", "format": "json", "formatversion": 2, "titles": "|".join(part), **params,
        })
        moved = {m["from"]: m["to"] for kind in ("normalized", "redirects") for m in query.get(kind, [])}
        pages = {page["title"]: page for page in query["pages"]}
        for title in part:
            target = moved.get(title, title)
            found[title] = pages.get(moved.get(target, target), {})
        time.sleep(PAUSE_S)
    return found


def _is_musician(page: dict) -> bool:
    return "disambiguation" not in page.get("pageprops", {}) and bool(MUSIC.search(page.get("description", "")))


def _musicians(client: httpx.Client, names: list[str]) -> dict[str, dict]:
    options = {name: titles(name) for name in names}
    found: dict[str, dict] = {}
    for turn in range(max(map(len, options.values()), default=0)):
        asked = {name: tried[turn] for name, tried in options.items() if name not in found and turn < len(tried)}
        pages = _ask(
            client, WIKIPEDIA, list(dict.fromkeys(asked.values())), redirects=1,
            prop="pageimages|pageprops|description", piprop="name", pilicense="free", pilimit=BATCH,
            ppprop="disambiguation",
        )
        found |= {name: pages[title] for name, title in asked.items() if _is_musician(pages[title])}
    return found


def _has_photo(page: dict) -> bool:
    return "pageimage" in page and not DRAWING.search(page["pageimage"])


def _plain(value: str) -> str:
    return " ".join(html.unescape(_TAG.sub("", _HIDDEN.sub("", value))).split())


def _photo(file: dict) -> dict | None:
    info = next(iter(file.get("imageinfo", [])), None)
    if info is None:
        return None
    meta = {key: _plain(field["value"]) for key, field in info["extmetadata"].items()}
    licence, author = meta.get("LicenseShortName", ""), meta.get("Artist", "")
    if not licence or not (author or licence.lower().startswith(NO_CREDIT_NEEDED)):
        return None
    link = meta.get("LicenseUrl", "").replace("http://", "https://", 1)
    return {
        "url": info["thumburl"].split("?")[0],
        "page": info["descriptionurl"].split("?")[0],
        "author": author,
        "license": licence,
        "license_url": link or None,
    }


def look_up(client: httpx.Client, names: list[str]) -> dict[str, dict | None]:
    pages = _musicians(client, names)
    files = {name: f"File:{page['pageimage']}" for name, page in pages.items() if _has_photo(page)}
    infos = _ask(
        client, COMMONS, list(dict.fromkeys(files.values())), prop="imageinfo", iiprop="url|extmetadata",
        iiurlwidth=PHOTO_WIDTH, iiextmetadatafilter="LicenseShortName|LicenseUrl|Artist",
    )
    for name, page in pages.items():
        print(f"{name} | {page['title']} | {page['description']} | {'photo' if name in files else 'no free photo'}")
    return {name: _photo(infos[files[name]]) if name in files else None for name in names}


def _new_names(listed: dict) -> list[str]:
    feed = [entry.name for entry in asyncio.run(fetch_artistgrid_entries())] + [name for name, _ in SEED_TRACKERS]
    names = {photo_key(name): clean_name(name) for name in reversed(feed)}
    return sorted(name for key, name in names.items() if key and key not in listed)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Look up a free photo for every tracker that has no line in leaksheet/artist_photos.json.",
        epilog="Check each printed match. Set a wrong one to null; delete a line to look it up again.",
    )
    parser.add_argument("--check", action="store_true", help="only name the trackers without a line")
    check = parser.parse_args(argv).check
    listed = json.loads(PHOTO_LIST.read_text())
    new = _new_names(listed)
    if check:
        print(f"{len(new)} without a line in {PHOTO_LIST.name}: {', '.join(new)}")
        return OUTDATED if new else 0
    with wikimedia_client() as client:
        listed |= {photo_key(name): photo for name, photo in look_up(client, new).items()}
    PHOTO_LIST.write_text(json.dumps(dict(sorted(listed.items())), ensure_ascii=False, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
