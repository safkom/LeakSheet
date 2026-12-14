import asyncio
from pathlib import Path

from leaksheet.config import ROOT_DIR
from leaksheet.fetcher import async_fetch_and_parse, close_sheets_client
from leaksheet.models import Artist
from leaksheet.parser import parse_sheet

TRACKERS_DIR = ROOT_DIR / "Trackers"

KNOWN_TRACKERS: dict[str, str] = {
    "Baby Keem Music Tracker - Google Drive": "Baby Keem",
    "Kendrick Lamar Music Tracker - Google Drive": "Kendrick Lamar",
    "Playboi Carti Tracker [Currently in Use] - Google Drive": "Playboi Carti",
    "Ye Tracker - Google Drive": "Ye",
}

_SHEET_FILE = "sheet.html"


def _unknown_tracker_dirs(directory: Path) -> list[tuple[str, Path]]:
    results = []
    for child in sorted(directory.iterdir()) if directory.exists() else ():
        sheet_path = child / _SHEET_FILE
        base_name = child.name.removesuffix("_files")
        if child.is_dir() and child.name.endswith("_files") and base_name not in KNOWN_TRACKERS and sheet_path.exists():
            results.append((base_name.replace(" - Google Drive", "").strip(), sheet_path))
    return results


def discover_trackers(trackers_dir: Path | None = None) -> list[tuple[str, Path]]:
    directory = trackers_dir or TRACKERS_DIR
    results = [
        (artist_name, directory / f"{tracker_name}_files" / _SHEET_FILE)
        for tracker_name, artist_name in KNOWN_TRACKERS.items()
        if (directory / f"{tracker_name}_files" / _SHEET_FILE).exists()
    ]
    return results + _unknown_tracker_dirs(directory)


def parse_file(path: Path | str, artist_name: str) -> Artist:
    path = Path(path)
    try:
        html_content = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        html_content = path.read_text(encoding="cp1252", errors="replace")
    return parse_sheet(html_content, artist_name)


def fetch_and_parse(url: str, **kwargs) -> Artist:
    async def _run():
        try:
            return await async_fetch_and_parse(url, **kwargs)
        finally:
            await close_sheets_client()
    return asyncio.run(_run())
