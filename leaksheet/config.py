
import os
import time
import tomllib
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse

ROOT_DIR = Path(__file__).resolve().parent.parent

VERSION = tomllib.loads((ROOT_DIR / "pyproject.toml").read_text())["project"]["version"]

USER_AGENT = f"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) LeakSheet/{VERSION}"

TRACKERS_DIR = ROOT_DIR / "Trackers"

ARTISTGRID_URL = "https://artists.artistgrid.cx/artists.csv"

# See docs/decisions.md::config.py
_SHEET_HOST_SEED = frozenset({
    "docs.google.com",
    "yetracker.net",
    "deftonestracker.net",
    "franktracker.net",
    "tylertracker.net",
    "asaprockytracker.net",
})

_tracker_hosts: set[str] = set()
_tracker_hosts_at: float = 0.0

TRACKER_HOST_REFRESH_INTERVAL = 900.0


def _env_sheet_hosts() -> set[str]:
    raw = os.environ.get("LEAKSHEET_EXTRA_SHEET_HOSTS", "")
    return {h.strip().lower() for h in raw.split(",") if h.strip()}


def register_tracker_hosts(urls: Iterable[str]) -> int:
    global _tracker_hosts_at
    for url in urls:
        host = urlparse(url).hostname
        if host:
            _tracker_hosts.add(host.lower())
    _tracker_hosts_at = time.time()
    return len(_tracker_hosts)


def tracker_hosts_are_stale() -> bool:
    return time.time() - _tracker_hosts_at > TRACKER_HOST_REFRESH_INTERVAL


# See docs/decisions.md::config.py::curated_host_allowed
def curated_host_allowed(host: str | None) -> bool:
    if not host:
        return False
    host = host.lower()
    return host in _SHEET_HOST_SEED or host in _env_sheet_hosts()

# See docs/decisions.md::config.py::_IMAGE_ALLOWED_DOMAINS
_IMAGE_ALLOWED_DOMAINS = {
    "img.youtube.com",
    "i.ytimg.com",
    "i.imgur.com",
    "i.ibb.co",
    "i.postimg.cc",
    "lh3.googleusercontent.com",
    "lh4.googleusercontent.com",
    "lh5.googleusercontent.com",
    "lh6.googleusercontent.com",
    "lh7-rt.googleusercontent.com",
    "ggpht.com",
    "gstatic.com",
}

_IMAGE_ALLOWED_PARENT_DOMAINS = {
    "googleusercontent.com",
    "ggpht.com",
    "gstatic.com",
    "google.com",
}


def _url_host(url: str) -> str | None:
    try:
        parsed = urlparse(url)
        if parsed.port == 0:
            return None
    except ValueError:
        return None
    return parsed.hostname


# See docs/decisions.md::config.py::curated_host_allowed
def _image_host_allowed(url: str) -> bool:
    if _is_allowed_domain(url, _IMAGE_ALLOWED_DOMAINS, _IMAGE_ALLOWED_PARENT_DOMAINS):
        return True
    host = _url_host(url)
    return host is not None and curated_host_allowed(host)


def _is_allowed_domain(url: str, allowed: set[str], parent_domains: set[str] | None = None) -> bool:
    hostname = _url_host(url)
    if hostname is None:
        return False
    if hostname in allowed:
        return True
    return bool(parent_domains) and any(hostname == d or hostname.endswith("." + d) for d in parent_domains)


def sheet_host_allowed(host: str | None) -> bool:
    if not host:
        return False
    host = host.lower()
    return (
        host in _SHEET_HOST_SEED
        or host in _tracker_hosts
        or host in _env_sheet_hosts()
    )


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


COLUMN_ALIASES: dict[str, str] = {
    "эра": "era",
    "название": "name",
    "примечания": "notes",
    "длина": "track_length",
    "дата слива": "leak_date",
    "дата cлива": "leak_date",
    "категория": "type",
    "доступная длина": "available_length",
    "качество": "quality",
    "ссылка": "links",
    "ссылки": "links",

    "nombre": "name",
    "notas": "notes",
    "tipo": "type",
    "disponible": "available_length",
    "disponible?": "available_length",
    "calidad": "quality",
    "duración": "track_length",
    "enlace": "links",
    "enlaces": "links",

    "category": "type",
    "availablity": "available_length",
    "availablitity": "available_length",
    "available lenght": "available_length",
    "available type": "available_length",
    '"avaliability!"': "available_length",
    "track lenght": "track_length",
    "song length": "track_length",
    "release / leak date": "leak_date",
    "release/leak date": "leak_date",
    "recorded date": "date_of_recording",
    "download link": "links",
    "download links": "links",
    "track notes": "notes",
    "notes and information": "notes",
    "description / notes": "notes",
    "original youtube/soundcloud link": "links",

    "era": "era",
    "project": "era",
    "rel. era": "era",
    "rec. era": "era",
    "name": "name",
    "title": "name",
    "song name": "name",
    "song title": "name",
    "song": "name",
    "track titles": "name",
    "track title": "name",
    "notes": "notes",
    "notes & information": "notes",
    "track number / info": "notes",
    "info": "notes",
    "description": "notes",
    "additional information": "notes",
    "info / notes": "notes",

    "track length": "track_length",
    "length": "track_length",
    "track duration": "track_length",
    "duration": "track_length",
    "full length": "track_length",
    "lenght": "track_length",


    "file date": "file_date",
    "creation date": "file_date",
    "date created": "file_date",
    "year": "file_date",
    "date made": "file_date",
    "date": "leak_date",
    "leak date": "leak_date",
    "release date": "leak_date",
    "release/leaked date": "leak_date",
    "obtained on:": "leak_date",
    "obtained on": "leak_date",
    "surface date": "leak_date",
    "surfaced date": "leak_date",
    "og file leak date": "leak_date",
    "leaked": "leak_date",
    "date leaked": "leak_date",
    "date added": "leak_date",
    "date of release": "leak_date",
    "date or art": "leak_date",

    "first preview": "preview_date",
    "preview date": "preview_date",
    "previewed": "preview_date",

    "available length": "available_length",
    "currently available": "available_length",
    "available?": "available_length",
    "what's available?": "available_length",
    "available": "available_length",
    "song status": "available_length",
    "status": "available_length",
    "availability": "available_length",
    "portion": "available_length",

    "quality": "quality",

    "link(s)": "links",
    "links": "links",
    "link": "links",
    "download(s)": "links",
    "downloads": "links",
    "download": "links",
    "download / link": "links",
    "snippet/song link": "links",
    "og link(s)": "links",
    "main link": "links",
    "alternate links": "alt_links",
    "alternate link": "alt_links",
    "alt links": "alt_links",
    "alt link": "alt_links",
    "alt. links": "alt_links",
    "alt. link": "alt_links",
    "mirror links": "alt_links",
    "mirror link": "alt_links",
    "mirrors": "alt_links",
    "mirror": "alt_links",

    "streaming": "streaming",
    "streaming?": "streaming",
    "on streaming": "streaming",
    "on streaming?": "streaming",
    "in circulation": "available_length",
    "currently avalible": "available_length",

    "sources": "sources",
    "source": "sources",
    "source(s)": "sources",

    "type": "type",
    "track type": "type",
    "song type": "type",

    "date of recording": "date_of_recording",
    "recording date": "date_of_recording",
    "record date": "date_of_recording",
    "shoot date": "date_of_recording",
    "date recorded": "date_of_recording",
    "recorded": "date_of_recording",

    "producer": "producers_col",
    "producers": "producers_col",
    "artist": "credited_artists",
    "artists": "credited_artists",
    "credited artist": "credited_artists",
    "credited artists": "credited_artists",
    "engineer": "engineer",
    "engineers": "engineer",
    "engineer(s)": "engineer",
    "recording location": "recording_location",
    "recorded at": "recording_location",
    "studio": "recording_location",

    "file name": "og_filename_col",
    "filename": "og_filename_col",
    "instrumental name": "og_filename_col",
    "instrumental file": "og_filename_col",
}

