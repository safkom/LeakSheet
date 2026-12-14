"""LeakSheet — URL fetcher for live Google Sheets tracker data.

Fetches HTML table data from Google Sheets /htmlview URLs and custom
tracker domains (e.g. yetracker.net).

Strategy (async pipeline; the sync entry points are thin wrappers over it):
1. Serve from the parsed-JSON disk cache when fresh.
2. If the URL carries an explicit GID, try that tab first — unless the
   workbook's tab listing classifies it as a content tab (Misc etc.), in
   which case fall through to discovery.
3. Otherwise fetch the base htmlview page and discover all GIDs plus named
   tabs. The "Unreleased" tab is tried alone first; the other candidates
   only if it has no songs, consumed in priority order until a winner parses.
4. Load secondary tabs concurrently: Art and every
   content tab; badge tabs stamp highlights onto existing songs.
5. Cache both the winning HTML and the parsed result; a size-capped eviction
   keeps the cache directory bounded.
"""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
from html import unescape as _html_unescape
import io
import json
import logging
import os
import re
import tempfile
import time
import weakref
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, NoReturn
from urllib.parse import urljoin, urlparse, urlencode

import httpx


from leaksheet.config import (
    ARTISTGRID_URL,
    USER_AGENT,
    _image_host_allowed,
    register_tracker_hosts,
    sheet_host_allowed,
    tracker_hosts_are_stale,
)
from leaksheet import sheets_api
from leaksheet.models import Artist, Era, Section, Song, TabSection, TrackerEntry
from leaksheet.streaming import PublicOnlyAsyncTransport
from leaksheet.parser import (
    apply_badge_tabs,
    art_tab_candidates,
    parse_art_tab,
    parse_artistgrid_csv,
    parse_misc_tab,
    parse_sheet,
    _MAX_UNMATCHED_ROWS,
    _disambiguate_era_names,
    _era_match_key,
)

# Literals used in several places.
_HTTPS = "https://"
_HTTP = "http://"  # NOSONAR(S5332)
_TABLE_OPEN = "<table"


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_TIMEOUT = 60.0  # Large trackers (Ye: 10MB) need time
DEFAULT_CACHE_TTL = 3600  # 1 hour default cache
# How long a larger cached parse outranks a smaller new one; not the serve window.
# See docs/decisions.md::api.py::serve-stale-window
COLLAPSE_GUARD_TTL = 86400
SERVE_STALE_TTL = 7 * 86400  # max age served stale (and 304'd) while a revalidation runs
CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"

# Sheet HTML + parsed-JSON cache cap: see docs/decisions.md::fetcher.py — sheet cache size cap
_SHEET_CACHE_MAX_BYTES = int(
    os.environ.get("LEAKSHEET_SHEET_CACHE_MAX_BYTES", str(1024 * 1024 * 1024))
)
_SHEET_EVICT_MIN_INTERVAL = 60.0  # scan the dir at most once a minute
_last_sheet_evict = 0.0
# tempfile.mkstemp(prefix=f"{name}.tmp") → "abc.html.tmpQ7z1zK".
_TMP_SUFFIX_RE = re.compile(r"\.tmp\w{6,}$", re.ASCII)
# A live atomic write lasts milliseconds; one this old was abandoned by a killed worker.
_ORPHAN_TMP_AGE_S = 3600.0

# Concurrent sub-page fetches across ALL callers. Each holds a body of up to
# ~12 MB, so one semaphore in _fetch_gid_page bounds every fan-out site.
_GID_FETCH_CONCURRENCY = int(
    os.environ.get("LEAKSHEET_GID_FETCH_CONCURRENCY", "6") or 6
)
_gid_fetch_sems: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    weakref.WeakKeyDictionary()
)
# Hub-workbook tabs are fetched AND parsed, so they need a tighter bound.
_HUB_LOAD_CONCURRENCY = int(
    os.environ.get("LEAKSHEET_HUB_LOAD_CONCURRENCY", "3") or 3
)


def _gid_fetch_slot() -> asyncio.Semaphore:
    """One semaphore per running loop: a second asyncio.run must not reuse the first's."""
    loop = asyncio.get_running_loop()
    sem = _gid_fetch_sems.get(loop)
    if sem is None:
        sem = _gid_fetch_sems[loop] = asyncio.Semaphore(_GID_FETCH_CONCURRENCY)
    return sem


def _megabytes(text: str) -> str:
    """"12.3 MB" for a fetched page, for progress messages."""
    return f"{len(text) / 1_048_576:.1f} MB"


class PhaseTimer:
    """Collects per-phase wall-clock durations across one request.

    Phases repeat (e.g. one ``gid_fetch`` per tab) and accumulate. Exposed to
    clients via the ``Server-Timing`` response header so slow requests can be
    diagnosed from curl or the app without server log access.
    """

    def __init__(self, on_progress: "Callable[[dict], None] | None" = None) -> None:
        self.phases: dict[str, float] = {}
        # gid → whether its latest fetch loaded. A hub sibling is fetched twice (probe,
        # then merge); the merge's page is the one kept, so the last result counts.
        self.tabs: dict[str, bool] = {}
        # Content tabs asked of the Sheets API / answered by it: a key that silently stops
        # working shows as 0/N in the timing log.
        self.api_tabs_asked = 0
        self.api_tabs_served = 0
        # Progress events for a client waiting on a cold parse (NDJSON /sheet). Rides on
        # the timer because the timer already reaches every stage of the pipeline.
        self.on_progress = on_progress

    def report(
        self, stage: str, message: str, *, done: int | None = None, total: int | None = None
    ) -> None:
        """Tell a waiting client what is happening. A no-op with no listener.

        Call only from the event loop: listeners are not thread-safe.
        """
        if self.on_progress is None:
            return
        event: dict = {"type": "progress", "stage": stage, "message": message}
        if total:
            event["done"], event["total"] = done or 0, total
        self.on_progress(event)

    def tab_loaded(self, gid: str, ok: bool) -> None:
        self.tabs[gid] = ok

    def tab_counts(self) -> tuple[int, int]:
        """(failed, total) tab pages of this parse."""
        return sum(not ok for ok in self.tabs.values()), len(self.tabs)

    @contextmanager
    def phase(self, name: str):
        start = time.perf_counter()
        try:
            yield
        finally:
            self.phases[name] = self.phases.get(name, 0.0) + time.perf_counter() - start

    def server_timing_header(self) -> str:
        return ", ".join(
            f"{name};dur={dur * 1000:.1f}" for name, dur in self.phases.items()
        )

    def log_line(self) -> str:
        total = sum(self.phases.values())
        parts = " ".join(f"{n}={d * 1000:.0f}ms" for n, d in self.phases.items())
        line = f"{parts} total={total * 1000:.0f}ms failed_tabs={'/'.join(map(str, self.tab_counts()))}"
        if self.api_tabs_asked:
            line += f" api_tabs={self.api_tabs_served}/{self.api_tabs_asked}"
        return line

# ---------------------------------------------------------------------------
# Shared async HTTP client (connection-pooled, reused across requests)
# ---------------------------------------------------------------------------

_sheets_client: httpx.AsyncClient | None = None


def _get_sheets_client() -> httpx.AsyncClient:
    """Return (or lazily create) the module-level shared httpx.AsyncClient."""
    global _sheets_client
    if _sheets_client is None or _sheets_client.is_closed:
        _sheets_client = httpx.AsyncClient(
            follow_redirects=True,
            # Client-level default so a future call site that forgets an
            # explicit timeout= doesn't silently get httpx's 5s default.
            timeout=DEFAULT_TIMEOUT,
            headers={"User-Agent": USER_AGENT},
            # Rejects non-public destinations at connect on every redirect hop. Redirects are
            # not re-checked against the allowlist: docs/decisions.md::fetcher.py::_get_sheets_client
            transport=PublicOnlyAsyncTransport(retries=1),
        )
    return _sheets_client


async def close_sheets_client() -> None:
    """Close the shared sheet-fetch client. Call on application shutdown."""
    global _sheets_client
    if _sheets_client is not None and not _sheets_client.is_closed:
        await _sheets_client.aclose()
    _sheets_client = None


# Largest decoded sheet body we accept (the Ye main tab is ~11 MB). A feed-listed
# host is third-party and could otherwise stream or gzip-bomb the worker out of memory.
_MAX_SHEET_BYTES = 64 * 1024 * 1024


class ResponseTooLarge(httpx.HTTPError):
    """A body over _MAX_SHEET_BYTES. An httpx error, so a tab loop skips the
    one oversized tab instead of failing the whole parse."""


async def _get_capped(client: httpx.AsyncClient, url: str, **kwargs) -> httpx.Response:
    """client.get, but the decoded body stops at _MAX_SHEET_BYTES."""
    request = client.build_request("GET", url, **kwargs)
    resp = await client.send(request, stream=True)
    try:
        body = bytearray()
        async for chunk in resp.aiter_bytes():
            body.extend(chunk)
            if len(body) > _MAX_SHEET_BYTES:
                raise ResponseTooLarge(f"{urlparse(url).hostname} sent more than {_MAX_SHEET_BYTES} bytes")
    finally:
        await resp.aclose()
    # Already decoded, so the encoding headers no longer describe the body.
    headers = [(k, v) for k, v in resp.headers.multi_items()
               if k.lower() not in ("content-encoding", "content-length")]
    # The final request, so .url says where a redirect chain ended.
    return httpx.Response(resp.status_code, headers=headers, content=bytes(body), request=resp.request)


async def fetch_artistgrid_entries() -> list[TrackerEntry]:
    """GET the ArtistGrid registry, parse it, and register its hosts.

    The only path to the feed. Raises on any upstream or parse failure, so each
    caller keeps its own fallback.
    """
    resp = await _get_capped(
        _get_sheets_client(), ARTISTGRID_URL, headers={"Accept": "text/csv"}, timeout=DEFAULT_TIMEOUT
    )
    if resp.status_code != 200:
        raise NetworkError(f"ArtistGrid returned {resp.status_code}")
    entries = await asyncio.to_thread(parse_artistgrid_csv, resp.text)
    if not entries:
        raise ParseError("No tracker rows parsed from ArtistGrid")
    await asyncio.to_thread(register_tracker_hosts, [e.url for e in entries])
    return entries


async def _refresh_tracker_hosts() -> None:
    """Harvest fetchable hosts from the ArtistGrid feed (best effort).

    Lets a tracker added to the community feed work without a redeploy.
    Self-throttled by ``TRACKER_HOST_REFRESH_INTERVAL`` so a flood of bogus
    hosts can't turn this into an amplifier.
    """
    global _host_refresh
    if _host_refresh is None or _host_refresh.done():
        if not tracker_hosts_are_stale():
            return
        # One refresh at a time: the throttle is stamped only when a fetch finishes, so
        # concurrent unknown-host requests must share this task.
        _host_refresh = asyncio.create_task(_fetch_tracker_hosts())
    await asyncio.shield(_host_refresh)


_host_refresh: asyncio.Task | None = None


async def _fetch_tracker_hosts() -> None:
    try:
        entries = await fetch_artistgrid_entries()
        logger.info("ArtistGrid host refresh: %d trackers listed", len(entries))
    except Exception as e:
        # Never let feed trouble turn a valid tracker URL into a hard error
        # any earlier than it already would be.
        logger.warning("ArtistGrid host refresh failed: %s", e)
        register_tracker_hosts([])  # stamp the attempt so we don't hot-loop


async def _assert_sheet_host_allowed(url: str) -> None:
    """Reject a sheet URL whose host isn't an allowed tracker host.

    Raises :class:`InvalidURLError`, which the API maps to 400.
    """
    host = urlparse(url).hostname
    if sheet_host_allowed(host):
        return
    await _refresh_tracker_hosts()
    if sheet_host_allowed(host):
        return
    raise InvalidURLError(
        f"host not allowed for tracker fetching: {host}. Trackers listed on "
        f"ArtistGrid are accepted automatically; add others via "
        f"LEAKSHEET_EXTRA_SHEET_HOSTS."
    )


# Regex to extract sheet GIDs from the htmlview page JS
GID_PATTERN = re.compile(r"gid[=:]\s*[\"']?(\d+)")

# Regex to extract (name, gid) pairs from the items.push() JS in htmlview pages.
# Google Sheets embeds tab metadata as:
#   items.push({name: "Tab Name", pageUrl: "...", gid: "12345", ...});
_TAB_ITEMS_PATTERN = re.compile(
    r'\{name:\s*"((?:[^"\\]|\\.)+)"[^{}]*?gid:\s*"(\d+)"',
)

# The same items.push() switcher, keyed on pageUrl ("\/htmlview\/sheet\/1.html"):
# see docs/decisions.md::fetcher.py::_build_sheet_html_url — advertised tab paths
_TAB_PAGEURL_PATTERN = re.compile(
    r'\{name:\s*"((?:[^"\\]|\\.)+)"[^{}]*?pageUrl:\s*"((?:[^"\\]|\\.)+)"',
)

# Trailing gid in a page-switcher path: "/htmlview/sheet/554276433.html".
_PAGEURL_GID_PATTERN = re.compile(r"/(\d+)\.html?$")

# Art tab name keywords (after stripping emojis and normalising whitespace)
_ART_TAB_NAMES = frozenset({"art", "album art", "cover art", "artwork", "arts", "album arts"})

# Secondary content tabs parsed into Artist.misc_entries. Keys are cleaned
# tab names (emoji stripped, lowercased); values are the source_tab kind.
_MISC_TAB_NAMES = frozenset({"misc", "misc.", "miscellaneous"})
_MUSIC_VIDEO_TAB_NAMES = frozenset({"music videos", "music video", "videos", "mvs"})

# Extra content tabs — see docs/decisions.md::fetcher.py::extra-tab-grammars
_RELEASED_TAB_NAMES = frozenset({"released"})
_BEST_OF_TAB_NAMES = frozenset({"best of"})
_WORST_OF_TAB_NAMES = frozenset({"worst of"})
_STEMS_TAB_NAMES = frozenset({"stems"})
_SPECIAL_TAB_NAMES = frozenset({"special", "notable"})
# On-streaming catalogues, split out from the unreleased tab (Smino).
_STREAMING_TAB_NAMES = frozenset({"streaming", "on streaming"})
# Slash spacing is normalized to " / " by _clean_tab_name before matching.
_GRAILS_TAB_NAMES = frozenset({"grails", "grails / wanted", "grails & wanted"})
_WANTED_TAB_NAMES = frozenset({"wanted"})
_FAKES_TAB_NAMES = frozenset({"fakes"})

# Content-bearing tabs without a dedicated kind — parsed generically and
# exposed with kind="other" plus the tab's display name.
_OTHER_CONTENT_TAB_NAMES = frozenset({
    "live performances", "performances",
    "ai tracks", "remixes", "edits", "edits/remasters", "edits / remasters",
})

# Badge tab kinds — see docs/decisions.md::fetcher.py::badge-tab-kinds
_BADGE_TAB_KINDS = frozenset({"best_of", "worst_of", "special", "grails", "wanted"})

# Tabs deliberately NOT parsed: see docs/decisions.md::fetcher.py — content-tab keyword sets
_EXCLUDED_TAB_NAMES = frozenset({
    "recent", "recents", "recent additions", "what's new", "whats new",
    "tracklists", "tracklist", "album copies", "compilations",
    "groupbuys", "group buys", "buys", "tours", "tour",
    "samples", "og files", "og snippets",
    "key", "legend", "socials", "bpm & keys", "bpm and keys",
    "template", "templates", "credits", "changelog", "changelogs",
    "guidelines", "tracker guidelines", "info", "about", "rules", "faq",
    "planned", "shared", "form", "forms",
})

# Main tab identification, fetch priority — see docs/decisions.md::fetcher.py::unreleased-tab-priority
_UNRELEASED_TAB_NAMES = frozenset({
    "unreleased", "leaks", "leaked", "unreleased songs",
    "leaked songs", "all unreleased", "all unreleased songs",
    "all leaks", "main", "tracker",
    # Trackers that split streaming from non-streaming name the primary tab
    # for the split rather than plainly "Unreleased" (Smino).
    "off-streaming / unreleased", "unreleased / off-streaming",
    "off streaming / unreleased", "unreleased / off streaming",
})

# Regex to extract the spreadsheet ID from Google Sheets URLs: /d/ID, /u/N/d/ID (user-scoped)
# and /d/e/ID (published; group 1 is the "e/"). See docs/decisions.md::fetcher.py::published-sheets
SHEET_ID_PATTERN = re.compile(
    r"docs\.google\.com/spreadsheets(?:/u/\d+)?/d/(e/)?([A-Za-z0-9_-]+)"
)

# Regex to extract GID from URL fragment (#gid=...) or query param (?gid=...)
# Google mints gids as int32: a longer run of digits names no tab.
_URL_GID_PATTERN = re.compile(r"[#?&]gid=(\d{1,10})(?!\d)")

TITLE_PATTERN = re.compile(r"<title>([^<]+)</title>", re.IGNORECASE)

# Common title suffixes to strip when inferring artist name. Compared
# case-insensitively — yetracker.net titles itself " - Google disk" (sic).
TITLE_SUFFIXES = [
    " - Google Drive",
    " - Google Disk",
    " - Google Sheets",
    " - Google Docs",
    " Music Tracker",
    " Tracker [Currently in Use]",
    " Tracker",
    " Leak Tracker",
    " Leaks Tracker",
]

# Emoji pattern for stripping decorative emoji from tab names.
# Ranges include Enclosed Alphanumeric Supplement (\ud83c\udd95 U+1F195) and
# Miscellaneous Technical (⏭ U+23ED) — both appear in real tab names.
_EMOJI_RE = re.compile(
    r"[\U0001f170-\U0001f9ff\U00002300-\U000023ff\U00002600-\U000027bf\U00002b50\ufe0f\u200d]+"  # NOSONAR(S5869)
)

# Minimum era count required before accepting a GID as the primary tracker tab.
# Prevents small "Recent" or landing tabs from being chosen over the main sheet.
_MIN_ERAS_FOR_VALID_GID = 5

# Prefixes to strip from inferred artist names (e.g. "Updated Lil Uzi Vert")
# A bare "New " is not stripped: it is the first word of "New Order".
TITLE_PREFIXES = [
    "Updated ",
    "Official ",
]

# Longest first, so " Leak Tracker" wins over its own tail " Tracker".
_SUFFIXES_LONGEST_FIRST = sorted(TITLE_SUFFIXES, key=len, reverse=True)


def _strip_title_suffixes(name: str) -> str:
    while True:  # stacked suffixes ("... Tracker [x] - Google Drive"); each pass shortens
        before = name
        for suffix in _SUFFIXES_LONGEST_FIRST:
            if name.lower().endswith(suffix.lower()):
                name = name[: -len(suffix)].strip()
        if name == before:
            return name


# ---------------------------------------------------------------------------
# URL normalization
# ---------------------------------------------------------------------------

def _normalize_url(url: str) -> str:
    """Ensure URL has a scheme and normalize Google Sheets paths to /htmlview (/pubhtml if published).

    Google Sheets URLs come in many forms (/edit, /view, /pubhtml, etc.).
    The /htmlview endpoint is the only one that:
      1. Returns lightweight HTML (no heavy JS app shell)
      2. Exposes GIDs for all sheet tabs in the page source
    Without this normalization, /edit URLs return the default tab's HTML
    directly, bypassing GID discovery and missing the main tracker tab.
    """
    url = url.strip()
    if not url.lower().startswith((_HTTP, _HTTPS)):
        url = _HTTPS + url
    # urlparse and .port raise ValueError on an unclosed "[" or an out-of-range port.
    try:
        parsed = urlparse(url)
        port = parsed.port
    except ValueError as exc:
        raise InvalidURLError(f"Invalid URL: {url}") from exc
    # One key per resource: userinfo, a default port, host case and the fragment don't
    # change what is fetched, so they must not mint separate cache/single-flight keys.
    host = (parsed.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"  # IPv6 literal
    scheme = parsed.scheme.lower()
    default = port is None or (scheme, port) in (("https", 443), ("http", 80))
    netloc = host if default else f"{host}:{port}"

    # Normalize Google Sheets URLs to their tab-listing page (htmlview, or pubhtml if published)
    if host == "docs.google.com":
        page_path = _sheet_page_path(f"docs.google.com{parsed.path}")
        if page_path:
            return f"https://docs.google.com{page_path}"
    url = parsed._replace(scheme=scheme, netloc=netloc, fragment="").geturl()
    # 'host' and 'host/' are the same resource.
    if not parsed.path and not parsed.query:
        url += "/"
    return url


def _is_google_sheets_url(url: str) -> bool:
    """Check if URL is a Google Sheets URL."""
    parsed = urlparse(url)
    return (parsed.hostname or "").lower() == "docs.google.com" and parsed.path.startswith("/spreadsheets")


def _sheet_page_path(url: str) -> str | None:
    """Path of the page that lists a Google Sheet's tabs, or None for another URL.

    A published sheet (/d/e/) has its own id space that htmlview 404s for.
    """
    m = SHEET_ID_PATTERN.search(url)
    if not m:
        return None
    published, sheet_id = m.groups()
    return f"/spreadsheets/d/e/{sheet_id}/pubhtml" if published else f"/spreadsheets/d/{sheet_id}/htmlview"


def _same_site(host: str | None, base_host: str | None) -> bool:
    """True when *host* belongs to the same site as *base_host*.

    Either direction counts, so a base of ``x.net`` reaches ``cdn.x.net`` and a
    base of ``www.x.net`` reaches ``x.net``.
    """
    if not host or not base_host:
        return False
    host, base_host = host.lower(), base_host.lower()
    return (
        host == base_host
        or host.endswith("." + base_host)
        or base_host.endswith("." + host)
    )


def _build_sheet_html_url(
    base_url: str, gid: str, page_paths: dict[str, str] | None = None
) -> str:
    """Build the URL that returns this tab's server-rendered HTML.

    When the base page carried a switcher naming this gid's path, use it —
    that is the URL the host actually serves. Otherwise fall back to the
    query form:

    For Google Sheets: /spreadsheets/d/{id}/htmlview/sheet?headers=true&gid={gid}
    (published sheets: /spreadsheets/d/e/{id}/pubhtml/sheet?...)
    For custom domains: /htmlview/sheet?headers=true&gid={gid}
    """
    parsed = urlparse(base_url)

    if page_paths and (path := page_paths.get(gid)):
        if path.startswith((_HTTP, _HTTPS)):
            # page_paths come from the fetched page's own JS, so an absolute entry is untrusted:
            # only allow-listed hosts or the sheet's own site (docs/decisions.md::config.py — the /sheet host allowlist).
            tab_host = urlparse(path).hostname
            if sheet_host_allowed(tab_host) or _same_site(tab_host, parsed.hostname):
                return path
            logger.warning(
                "ignoring off-allowlist tab URL from page switcher: %s", path[:120]
            )
        else:
            return f"{parsed.scheme}://{parsed.netloc}/{path.lstrip('/')}"

    if _is_google_sheets_url(base_url):
        page_path = _sheet_page_path(base_url)
        if not page_path:
            raise ValueError(f"Cannot extract sheet ID from URL: {base_url}")
        path = f"{page_path}/sheet"
    else:
        # Custom domain — append /htmlview/sheet
        path = "/htmlview/sheet"

    query = urlencode({"headers": "true", "gid": gid})
    return f"{parsed.scheme}://{parsed.netloc}{path}?{query}"


# Trailing-text regexes below start with (?<!\s) or exclude the opener from their
# inner class, so no run of spaces or brackets is rescanned from every character.
_TRACKER_QUALIFIER_RE = re.compile(
    r"(?<!\s)\s+Tracker\s+(?:[\d.v]+|PUBLIC|PRIVATE|OFFICIAL|UNOFFICIAL|BACKUP|ARCHIVE"
    r"|\[[^\]]*\]|\([^)]*\))\s*$",
    re.IGNORECASE,
)
_TRAILING_BRACKET_RE = re.compile(r"(?<!\s)\s*[\(\[][^()\[\]]*[\)\]]\s*$")  # NOSONAR(S8786)
_TAB_QUALIFIER_RE = re.compile(r"[\(\[][^()\[\]]*[\)\]]\s*$")
_SLASH_SPACING_RE = re.compile(r"(?<!\s)\s*/\s*")  # NOSONAR(S8786)


# No artist name is this long; the cap keeps the strip-until-unchanged loops below linear.
_MAX_TITLE_CHARS = 300


def _infer_artist_name(title: str) -> str:
    """Infer artist name from a page title.

    E.g. "Ye Tracker - Google Drive" → "Ye"
         "Baby Keem Music Tracker - Google Drive" → "Baby Keem"
         "Playboi Carti Tracker [Currently in Use] - Google Drive" → "Playboi Carti"
         "Updated Lil Uzi Vert Tracker - Google Drive" → "Lil Uzi Vert"
         "The Guy From Degrassi Tracker (reup 12.29.25) - Google Drive" → "Drake"
    """
    name = _html_unescape(title).strip()[:_MAX_TITLE_CHARS]

    # Step 1: Strip known suffixes (" - Google Drive", " Tracker", etc.).
    name = _strip_title_suffixes(name)

    # Steps 1b and 2 repeat: stripping a trailing "(WIP)" can expose a "Tracker [Official]".
    while True:
        before = name
        # Step 1b: strip qualifiers after the word Tracker ("Tracker 2.0", "Tracker v3",
        # "Tracker PUBLIC", "Tracker [Official]"), then re-apply suffix stripping.
        name = _strip_title_suffixes(_TRACKER_QUALIFIER_RE.sub("", name).strip())

        # Step 2: Strip trailing parenthetical/bracketed metadata like
        # "(reup 12.29.25)" or "[Official]" that prevents suffix stripping
        paren_match = _TRAILING_BRACKET_RE.search(name)
        if paren_match:
            stripped = _strip_title_suffixes(name[: paren_match.start()].strip())
            if stripped:
                name = stripped
        if name == before:
            break

    # Step 3: Strip known prefixes ("Updated ", etc.)
    for prefix in TITLE_PREFIXES:
        if name.lower().startswith(prefix.lower()):
            name = name[len(prefix):].strip()

    # Step 4: Strip leading emoji
    name = re.sub(r"^[\U0001f300-\U0001f9ff\s]+", "", name).strip()  # NOSONAR(S5869)

    # Step 5: Map well-known tracker aliases to real artist names
    _TRACKER_ALIASES = {
        "the guy from degrassi": "Drake",
        # Some trackers flip the comma order as a joke.
        "creator, the tyler": "Tyler, The Creator",
    }
    name_lower = name.lower()
    if name_lower in _TRACKER_ALIASES:
        name = _TRACKER_ALIASES[name_lower]

    return name or title.strip()


# ---------------------------------------------------------------------------
# GID discovery
# ---------------------------------------------------------------------------

def _extract_gid_from_url(url: str) -> str | None:
    """Extract a sheet GID from the URL fragment or query params.

    Handles: #gid=123, ?gid=123, &gid=123
    """
    m = _URL_GID_PATTERN.search(url)
    return m.group(1) if m else None


def _gid_entry_url(url_norm: str, gid: str) -> str:
    """The cache entry of a requested tab not proven to be the tracker (gid-cache-entries)."""
    return f"{url_norm}#gid={gid}"  # a normalized URL has no fragment, so no plain URL is this


def request_key(url: str) -> str:
    """The key a request parses and backs off under: the gid stays, as it may pick the tab."""
    url_norm = _normalize_url(url)
    gid = _extract_gid_from_url(url)
    return _gid_entry_url(url_norm, gid) if gid else url_norm


def _discover_gids(html: str) -> list[str]:
    """Extract sheet GIDs from the htmlview page HTML/JS.

    Returns list of GID strings found. The first one is typically the main sheet.
    """
    gids = GID_PATTERN.findall(html)
    # Deduplicate while preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for gid in gids:
        if gid not in seen:
            seen.add(gid)
            unique.append(gid)
    return unique


_JS_ESCAPE_RE = re.compile(r"\\u[0-9a-fA-F]{4}|\\x[0-9a-fA-F]{2}|\\.")


def _decode_js_string(s: str) -> str:
    """Decode JS string-literal escapes in captured tab names.

    Real tab names arrive escaped inside the htmlview JS: "Grails \\/ Wanted",
    "BPM \\x26 Keys" (\\x26 == "&"), emoji as \\uD83C\\uDFC6 surrogate pairs.
    Without decoding, these names never match any keyword set.
    """

    def _sub(m: re.Match) -> str:
        esc = m.group(0)
        if esc.startswith(("\\u", "\\x")):
            return chr(int(esc[2:], 16))
        return esc[1]  # \/ → /, \\ → \, \" → "

    decoded = _JS_ESCAPE_RE.sub(_sub, s)
    # Recombine UTF-16 surrogate pairs produced by 🏆-style emoji. A lone
    # (truncated) surrogate can't round-trip — keep the raw string rather
    # than aborting tab discovery for the whole tracker.
    try:
        return decoded.encode("utf-16", "surrogatepass").decode("utf-16")
    except UnicodeDecodeError:
        return "".join(c for c in decoded if not 0xD800 <= ord(c) <= 0xDFFF)


def _discover_named_tabs(html: str) -> dict[str, str]:
    """Extract {gid: tab_name} mapping from htmlview page HTML/JS.

    Google Sheets htmlview embeds tab metadata as JS items.push() calls:
      items.push({name: "Art", pageUrl: "...", gid: "1234", ...});
    Tab names may contain leading emoji (e.g. "\U0001f5bc\ufe0f Art") and
    JS string escapes, which are decoded before use.
    """
    result: dict[str, str] = {}
    for name, gid in _TAB_ITEMS_PATTERN.findall(html):
        name = _decode_js_string(name).strip()
        if name and gid:
            result.setdefault(gid, name)
    # Switcher entries without a `gid:` key still name their tab; merge them in so
    # art/content/unreleased detection works for those hosts too.
    for gid, (name, _path) in _discover_page_urls(html).items():
        if name:
            result.setdefault(gid, name)
    return result


def _discover_page_urls(html: str) -> dict[str, tuple[str, str]]:
    """Extract {gid: (tab_name, page_path)} from the page-switcher JS.

    The switcher is authoritative: it is what the page's own tab bar uses, so
    it gives both the exact tab name and a URL known to serve that tab.
    """
    result: dict[str, tuple[str, str]] = {}
    for name, raw_path in _TAB_PAGEURL_PATTERN.findall(html):
        path = _decode_js_string(raw_path).strip()
        m = _PAGEURL_GID_PATTERN.search(path)
        if m:
            result.setdefault(m.group(1), (_decode_js_string(name).strip(), path))
    return result


def _page_path_map(html: str) -> dict[str, str]:
    """{gid: page_path} — the subset of `_discover_page_urls` the fetcher needs."""
    return {gid: path for gid, (_name, path) in _discover_page_urls(html).items()}


def _clean_tab_name(name: str) -> str:
    """Normalize a sheet tab name for keyword MATCHING (strip emoji, lower).

    Also strips trailing '(WIP)'-style qualifiers and normalizes slash spacing.
    The one normalizer for matching: see docs/decisions.md::fetcher.py::_clean_tab_name.
    Use _display_tab_name for anything a user sees.
    """
    clean = _EMOJI_RE.sub(" ", name).strip().lower()
    while (stripped := _TAB_QUALIFIER_RE.sub("", clean).strip()) != clean:  # each pass shortens
        clean = stripped
    clean = _SLASH_SPACING_RE.sub(" / ", clean)
    return re.sub(r"\s+", " ", clean).strip()


def _display_tab_name(name: str) -> str:
    """Tab name fit for display — emoji stripped, the tracker's casing kept.

    `_clean_tab_name` lowercases, and .title() over it mangles real names
    ("OG Files" → "Og Files").
    """
    return re.sub(r"\s+", " ", _EMOJI_RE.sub(" ", name)).strip()


# A trailing qualifier saying a tab replaced, or was replaced by, its namesake.
# See docs/decisions.md::fetcher.py::tab-qualifier-rank
# The whole qualifier must be the marker: "(New Leaks)" names a subset, not a successor.
# Version marks count from 2 up: "(1.0)" or "(v1)" names the original.
_NEW_TAB_QUALIFIER_RE = re.compile(r"^[\(\[]\s*([a-z]+|v?\d+(?:\.0)?)\s*(?:!+\s*)?[\)\]]$", re.ASCII)
_NEW_TAB_WORDS = frozenset({"new", "updated", "current", "latest"})
_VERSION_MARK_RE = re.compile(r"(v)?(\d+)(\.0)?", re.ASCII)


def _is_newer_qualifier(qualifier: str) -> bool:
    """A "new"-style word, or a version mark from 2 up: "v2" or "2.0", never both forms."""
    m = _NEW_TAB_QUALIFIER_RE.search(qualifier)
    if m is None:
        return False
    mark = _VERSION_MARK_RE.fullmatch(m.group(1))
    if mark is None:
        return m.group(1) in _NEW_TAB_WORDS
    v, number, dot_zero = mark.groups()
    return bool(v) != bool(dot_zero) and (len(number) >= 2 or number >= "2")
_STALE_TAB_QUALIFIER_RE = re.compile(
    r"\b(?:old|archived?|outdated|deprecated|backup|legacy|unused|do ?n[o']?t use)\b"
)


def _tab_qualifier_rank(name: str) -> int:
    """0 a newer copy, 1 the plain name, 2 any other qualifier, 3 a stale copy."""
    plain = re.sub(r"\s+", " ", _EMOJI_RE.sub(" ", name)).strip().lower()
    # The worst stacked qualifier ranks the tab, as _clean_tab_name strips them all: "X [Old] (WIP)"
    # is stale, "X [NEW] (WIP)" a work copy. Slash spacing alone must not demote a plain name.
    qualifiers = []
    while m := _TAB_QUALIFIER_RE.search(plain):  # each pass shortens
        qualifiers.append(m.group(0))
        plain = plain[: m.start()]
    if not qualifiers:
        return 1
    return max(3 if _STALE_TAB_QUALIFIER_RE.search(q) else 0 if _is_newer_qualifier(q) else 2 for q in qualifiers)


def _first_tab_gid(named_tabs: dict[str, str], names: frozenset) -> str | None:
    """GID of the tab named in *names*, ranked by its trailing qualifier, then tab order.

    "Unreleased (Old)" and "Unreleased [NEW]" both clean to "unreleased"; the new one
    wins over the plain name and the old one loses to everything.
    """
    best: tuple[int, str] | None = None
    for gid, name in named_tabs.items():
        clean = _clean_tab_name(name)
        if clean not in names:
            continue
        rank = _tab_qualifier_rank(name)
        if best is None or rank < best[0]:
            best = (rank, gid)
    return best[1] if best else None


def _get_unreleased_tab_gid(named_tabs: dict[str, str]) -> str | None:
    """Return the GID of the main unreleased/leaks tab if one exists.

    Used to prefer the primary tracker sheet over landing/recent tabs like
    Travis Scott's "Recent" sheet. Normalises through _clean_tab_name.
    """
    return _first_tab_gid(named_tabs, _UNRELEASED_TAB_NAMES)


def _get_art_tab_gid(named_tabs: dict[str, str]) -> str | None:
    """Return the GID of the Art tab if one is present, else None.

    Strips emoji and normalises whitespace before comparing against the
    known art-tab keyword set ({"art", "album art", "cover art", ...}).
    """
    return _first_tab_gid(named_tabs, _ART_TAB_NAMES)


# Kind resolution order for content tabs; earlier entries sort first in the
# API's tabs list (misc first).
_CONTENT_TAB_KINDS: list[tuple[frozenset, str]] = [
    (_MISC_TAB_NAMES, "misc"),
    (_MUSIC_VIDEO_TAB_NAMES, "music_videos"),
    (_RELEASED_TAB_NAMES, "released"),
    (_BEST_OF_TAB_NAMES, "best_of"),
    (_WORST_OF_TAB_NAMES, "worst_of"),
    (_SPECIAL_TAB_NAMES, "special"),
    (_STREAMING_TAB_NAMES, "streaming"),
    (_GRAILS_TAB_NAMES, "grails"),
    (_WANTED_TAB_NAMES, "wanted"),
    (_STEMS_TAB_NAMES, "stems"),
    (_FAKES_TAB_NAMES, "fakes"),
    (_OTHER_CONTENT_TAB_NAMES, "other"),
]


def _excluded_tab_gids(named_tabs: dict[str, str]) -> set[str]:
    """GIDs of the tabs deliberately never parsed (Recent, Tracklist, …)."""
    return {gid for gid, name in named_tabs.items() if _clean_tab_name(name) in _EXCLUDED_TAB_NAMES}


def _get_content_tabs(named_tabs: dict[str, str]) -> list[tuple[str, str, str]]:
    """Return [(gid, kind, display_name)] for every parseable content tab.

    Tabs not in any keyword set — the main tracker, Art, and the
    deliberately-excluded non-song tabs — are omitted. Sorted by kind
    resolution order (misc first), then by gid for stability.
    """
    order = {kind: i for i, (_, kind) in enumerate(_CONTENT_TAB_KINDS)}
    tabs: list[tuple[str, str, str]] = []
    for gid, name in named_tabs.items():
        clean = _clean_tab_name(name)
        for names, kind in _CONTENT_TAB_KINDS:
            if clean in names:
                tabs.append((gid, kind, name))
                break
    tabs.sort(key=lambda t: (order[t[1]], t[0]))
    return tabs


# ---------------------------------------------------------------------------
# File-based cache
# ---------------------------------------------------------------------------


def content_hash(body: bytes) -> str:
    """ETag for a serialized payload: a short SHA-256 of the exact bytes served.

    The bytes are deterministic (model_dump field order is fixed), so they are
    the fingerprint.
    """
    return hashlib.sha256(body).hexdigest()[:16]


def serialize_artist(artist: "Artist") -> tuple[bytes, str]:
    """The artist as response bytes, with their ETag."""
    body = json.dumps(artist.model_dump(), ensure_ascii=False).encode()
    return body, content_hash(body)


def _cache_key(url: str) -> str:
    """SHA-256 hash of URL as cache filename."""
    return hashlib.sha256(url.encode()).hexdigest()


def _get_cached(url: str, cache_ttl: float = DEFAULT_CACHE_TTL) -> tuple[str, str] | None:
    """Return (html, title) from cache if fresh, else None."""
    key = _cache_key(url)
    cache_file = CACHE_DIR / f"{key}.html"
    meta_file = CACHE_DIR / f"{key}.meta.json"

    if cache_file.exists() and meta_file.exists():
        try:
            meta = json.loads(meta_file.read_text())
            if time.time() - meta.get("timestamp", 0) < cache_ttl:
                return cache_file.read_text(encoding="utf-8"), meta.get("title", "")
        except (json.JSONDecodeError, OSError) as e:
            logger.warning("Cache read failed for %s: %s", url[:80], e)
    return None


def _is_sheet_entry_file(path: Path) -> bool:
    """A sheet-cache entry file: img_* is the image cache (own cap), imgalias_*/imgsrc_* are
    the pointers covers resolve through (evicting them brings back expired-token failures),
    and host_health.json is shared state."""
    return (
        path.is_file()
        and not path.name.startswith(("img_", "imgalias_", "imgsrc_"))
        and not path.name.endswith(".lock")
        and path.name != "host_health.json"
    )


def _scan_sheet_cache(orphan_cutoff: float) -> tuple[dict[str, list[tuple[float, int, Path]]], list[Path], int]:
    """(entry files grouped by hash stem, meta locks, total bytes); ages out orphan temp files."""
    groups: dict[str, list[tuple[float, int, Path]]] = {}
    locks: list[Path] = []
    total = 0
    for path in CACHE_DIR.iterdir():
        # Never group an atomic write (`abc.html.tmpQ7z1` would join entry "abc" and be
        # unlinked mid-write); only age out the orphans, image-cache ones included.
        if _TMP_SUFFIX_RE.search(path.name):
            unlink_if_older(path, orphan_cutoff)
        elif path.name.endswith(".meta.lock"):
            locks.append(path)
        elif _is_sheet_entry_file(path):
            try:
                stat = path.stat()
            except OSError:
                continue
            groups.setdefault(path.name.split(".", 1)[0], []).append((stat.st_mtime, stat.st_size, path))
            total += stat.st_size
    return groups, locks, total


def _evict_sheet_cache() -> None:
    """Drop the oldest sheet-cache entries once the cache exceeds the cap.

    Entries are grouped per hash stem (.html / .meta.json / .parsed.json
    evicted together, so no orphan meta or parsed files survive) and ranked
    by their most recent mtime. ``img_*`` files belong to the image cache,
    which has its own cap — never touched here.
    """
    if not CACHE_DIR.exists():
        return
    orphan_cutoff = time.time() - _ORPHAN_TMP_AGE_S
    groups, locks, total = _scan_sheet_cache(orphan_cutoff)
    for lock in locks:
        if lock.name.split(".", 1)[0] not in groups:
            _remove_idle_lock(lock, orphan_cutoff)
    ranked = sorted(groups.values(), key=lambda files: max(m for m, _, _ in files))
    for files in ranked:
        if total <= _SHEET_CACHE_MAX_BYTES:
            break
        for _, size, victim in files:
            total -= size
            try:
                victim.unlink()
            except OSError:
                pass


def _remove_idle_lock(path: Path, cutoff: float) -> None:
    """Unlink an entry-less, old lock file nobody holds; _entry_lock re-checks the inode."""
    try:
        if path.stat().st_mtime >= cutoff:
            return
        with open(path, "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            path.unlink()
    except OSError:
        pass


def unlink_if_older(path: Path, cutoff: float) -> None:
    """Delete *path* if its mtime is before *cutoff*; a vanished file is fine."""
    try:
        if path.stat().st_mtime < cutoff:
            path.unlink()
    except OSError:
        pass


def _maybe_evict_sheet_cache() -> None:
    """Throttled eviction — a full dir scan at most every minute."""
    global _last_sheet_evict
    now = time.time()
    if now - _last_sheet_evict < _SHEET_EVICT_MIN_INTERVAL:
        return
    _last_sheet_evict = now
    try:
        _evict_sheet_cache()
    except OSError as e:
        logger.warning("Sheet-cache eviction failed: %s", e)


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write via a same-directory temp file + rename, so a concurrent
    reader never observes a truncated/partial file mid-write."""
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _atomic_write_text(path: Path, text: str) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"))


def _set_cache(url: str, html: str, title: str) -> None:
    """Write HTML and metadata to cache."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = _cache_key(url)
    # Atomic: these files are read without a lock while a background revalidation
    # may be rewriting them.
    _atomic_write_text(CACHE_DIR / f"{key}.html", html)
    # Merge, don't overwrite: `.html` and `.parsed.json` share one meta file but have
    # independent lifecycles, so the parse's freshness and content_hash must survive.
    _write_meta(key, {"url": url, "title": title, "timestamp": time.time()})
    _maybe_evict_sheet_cache()


def _read_meta(key: str) -> dict:
    """Read a cache entry's metadata, or {} when absent/corrupt."""
    try:
        return json.loads((CACHE_DIR / f"{key}.meta.json").read_text())
    except (OSError, json.JSONDecodeError):
        return {}


@contextmanager
def _entry_lock(key: str, *, shared: bool = False):
    """Exclusive across the gunicorn workers, which share this cache.

    Held around every meta read-modify-write, and around a parsed body plus
    the content_hash describing it: two revalidations of one tracker could
    otherwise leave one's hash over the other's bytes (a false 304 for every
    client holding the old ones). A reader of that pair holds it *shared*.
    Not re-entrant — flock on a second fd of the same file blocks even within one process.
    """
    CACHE_DIR.mkdir(exist_ok=True)
    path = CACHE_DIR / f"{key}.meta.lock"
    while True:
        with open(path, "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
            # Eviction may have unlinked this file while we waited: lock the live one.
            try:
                if os.stat(path).st_ino != os.fstat(lock.fileno()).st_ino:
                    continue
            except FileNotFoundError:
                continue
            yield
            return


def _merge_meta(key: str, updates: dict) -> None:
    """Merge `updates` into the entry's metadata. Caller holds _entry_lock."""
    meta = _read_meta(key)
    meta.update(updates)
    _atomic_write_text(CACHE_DIR / f"{key}.meta.json", json.dumps(meta, ensure_ascii=False))


def _write_meta(key: str, updates: dict) -> None:
    """Merge `updates` into the entry's metadata and write it atomically."""
    with _entry_lock(key):
        _merge_meta(key, updates)


def _parsed_timestamp(meta: dict) -> float:
    """Freshness of the PARSED cache (`timestamp` tracks the HTML); 0 if never parsed.

    Written with `content_hash` in one meta merge, so an entry with one has both.
    """
    return float(meta.get("parsed_timestamp") or 0)


def _get_cached_parsed(url: str, cache_ttl: float = DEFAULT_CACHE_TTL) -> Artist | None:
    """Return cached Artist from parsed JSON if fresh, else None."""
    key = _cache_key(url)
    parsed_file = CACHE_DIR / f"{key}.parsed.json"
    meta_file = CACHE_DIR / f"{key}.meta.json"
    if parsed_file.exists() and meta_file.exists():
        try:
            meta = json.loads(meta_file.read_text())
            if _current_wire(meta) and time.time() - _parsed_timestamp(meta) < cache_ttl:
                data = json.loads(parsed_file.read_text(encoding="utf-8"))
                return Artist.model_validate(data)
        except Exception as e:
            # Any unreadable/invalid cache entry (corrupt JSON, IO error,
            # pydantic schema drift after a model change) is a cache miss —
            # never let cache corruption break a request.
            logger.warning("Parsed cache read failed for %s: %s", url[:80], e)
    return None


# Bump when a stored parse must not be served any more: a field removed or renamed, or a
# value's meaning changed. See docs/decisions.md::fetcher.py::WIRE_VERSION.
WIRE_VERSION = 1


def _current_wire(meta: dict) -> bool:
    # Entries written before the version existed are version 1.
    return meta.get("wire_version", 1) == WIRE_VERSION


# A parse returning less than this share of the cached entry's tracks is
# treated as a partial fetch rather than a real edit to the sheet.
CACHE_COLLAPSE_RATIO = 0.8


def _guard_ttl(failed_tabs: int) -> int:
    """How long an entry is protected from a smaller parse: longer when tab loads failed."""
    return SERVE_STALE_TTL if failed_tabs else COLLAPSE_GUARD_TTL


def _refuses_collapse(
    new: int, failed_tabs: int, tab_entries: int, age: float, old: int, old_tab_entries: int
) -> bool:
    """The decision of _collapse_reason against a current entry, without I/O: docs/invariants.md #1."""
    if age > _guard_ttl(failed_tabs):
        return False
    # Failed tabs with the songs intact: the content tabs are what went missing. Only inside
    # the short window: a tab that fails forever must not freeze a real edit for the week.
    lost_tabs = (
        failed_tabs and age <= COLLAPSE_GUARD_TTL
        and tab_entries < old_tab_entries * CACHE_COLLAPSE_RATIO
    )
    return not ((old <= 0 or new >= old * CACHE_COLLAPSE_RATIO) and not lost_tabs)


def _collapse_reason(
    key: str, new: int, new_eras: int, failed_tabs: int, tab_entries: int = 0
) -> str | None:
    """Why a parse of *new* versions must not be cached, or None if it may.

    An empty parse is never cached, whatever the entry. A partial fetch parses cleanly
    and looks like any other result: see docs/decisions.md::fetcher.py::cache-collapse-guard.
    Past ``COLLAPSE_GUARD_TTL`` (``SERVE_STALE_TTL`` when tab loads failed) the old entry is
    never preferred, so a tracker that genuinely shrank recovers.
    """
    if new <= 0 and (not tab_entries or failed_tabs):  # a tabs-only tracker is a real one
        return f"empty parse, {new_eras} eras"
    entry = _guarded_entry(key)
    if entry is None:
        return None
    meta, age = entry
    old, old_tab_entries = _peak(meta)
    old_eras = meta["era_count"]
    if not _refuses_collapse(new, failed_tabs, tab_entries, age, old, old_tab_entries):
        return None

    return (
        f"{new} tracks / {new_eras} eras / {tab_entries} tab entries vs cached "
        f"{old} / {old_eras} / {old_tab_entries}, {failed_tabs} failed tabs"
    )


def _guarded_entry(key: str) -> tuple[dict, float] | None:
    """The meta and age of the parse the collapse guard protects, or None when there is none."""
    if not (CACHE_DIR / f"{key}.parsed.json").exists():
        return None
    meta = _read_meta(key)
    # The counts live in the small meta sidecar, sparing a multi-MB json.loads per write.
    if not _current_wire(meta) or meta.get("total_versions") is None or meta.get("era_count") is None:
        return None
    try:
        return meta, time.time() - _parsed_timestamp(meta)
    except TypeError:
        return meta, 0.0


def _peak(meta: dict) -> tuple[int, int]:
    """(versions, tab entries) a parse is checked against: the best written since the guard
    window last expired, so accepted partials cannot ratchet an entry down (docs/invariants.md #2)."""
    # Never below the totals: a worker without peaks merges new totals and keeps the old peak.
    return (max(meta.get("peak_versions", 0), meta["total_versions"]),
            max(meta.get("peak_tab_entries", 0), meta.get("tab_entries", 0)))


def _set_cached_parsed(url: str, artist: Artist, failed_tabs: int = 0) -> None:
    """Write parsed Artist JSON to cache, with content hash in metadata.

    On success the written bytes and ETag are left on ``artist._wire``, so the
    request that produced this parse can respond without serializing again.
    """
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = _cache_key(url)
    try:
        tab_entries = sum(len(t.entries) for t in artist.tabs)
        body, etag = serialize_artist(artist)
        with _entry_lock(key):
            # Checked under the lock, so a better parse written meanwhile is the one compared with.
            reason = _collapse_reason(key, artist.total_versions, len(artist.eras), failed_tabs, tab_entries)
            if reason is not None:
                # Served to this caller, but not persisted: the good copy stays,
                # and the next request is not poisoned by a transient failure.
                logger.warning("Refusing to cache a collapsed parse for %s (%s)", url[:80], reason)
                return
            peak_versions, peak_tabs = artist.total_versions, tab_entries
            entry = _guarded_entry(key)
            if entry is not None:
                (old_versions, old_tabs), age = _peak(entry[0]), entry[1]
                # Each peak lasts as long as the refusal it feeds; lost tabs only count inside the short window.
                if age <= _guard_ttl(failed_tabs):
                    peak_versions = max(old_versions, peak_versions)
                if age <= COLLAPSE_GUARD_TTL:
                    peak_tabs = max(old_tabs, peak_tabs)
            # parsed_timestamp: the parse's own freshness. force_refresh skips _set_cache, so
            # without it a refreshed parse would inherit the old timestamp, or have none.
            _atomic_write_bytes(CACHE_DIR / f"{key}.parsed.json", body)
            _merge_meta(key, {
                "content_hash": etag,
                "wire_version": WIRE_VERSION,
                "parsed_timestamp": time.time(),
                # Read back by _collapse_reason, so the collapse check costs a
                # small sidecar read instead of re-parsing the whole entry.
                "total_versions": artist.total_versions,
                "era_count": len(artist.eras),
                "tab_entries": tab_entries,
                "peak_versions": peak_versions,
                "peak_tab_entries": peak_tabs,
            })
        artist._wire = (body, etag)
        _maybe_evict_sheet_cache()
    except (OSError, TypeError) as e:
        logger.warning("Failed to cache parsed result: %s", e)


async def _async_get_cached(url: str, cache_ttl: float = DEFAULT_CACHE_TTL) -> tuple[str, str] | None:
    return await asyncio.to_thread(_get_cached, url, cache_ttl)


async def _async_set_cache(url: str, html: str, title: str) -> None:
    await asyncio.to_thread(_set_cache, url, html, title)


async def _async_get_cached_parsed(url: str, cache_ttl: float = DEFAULT_CACHE_TTL) -> "Artist | None":
    return await asyncio.to_thread(_get_cached_parsed, url, cache_ttl)


async def _async_set_cached_parsed(url: str, artist: "Artist", *, t: PhaseTimer) -> None:
    await asyncio.to_thread(_set_cached_parsed, url, artist, t.tab_counts()[0])


def clear_cache() -> tuple[int, int]:
    """Remove all cached files (sheet HTML/parsed JSON and resized images).

    Returns ``(cleared, skipped)``. A file that can't be unlinked
    (permissions, a race with concurrent eviction) is skipped and logged
    rather than aborting the sweep partway through.
    """
    if not CACHE_DIR.exists():
        return 0, 0
    cleared = 0
    skipped = 0
    for f in CACHE_DIR.iterdir():
        # Same reasons as the eviction scan: unlinking another thread's in-flight
        # atomic write makes its os.replace raise, and a held .lock stops locking.
        if f.is_file() and not _TMP_SUFFIX_RE.search(f.name) and not f.name.endswith(".lock"):
            try:
                f.unlink()
                cleared += 1
            except OSError as exc:
                skipped += 1
                logger.warning("cache clear: could not delete %s: %s", f.name, exc)
    return cleared, skipped


# ---------------------------------------------------------------------------
# Public cache info helpers (used by API layer for ETag / stale-while-revalidate)
# ---------------------------------------------------------------------------

def _servable(meta: dict) -> bool:
    """False for an empty parse on disk (docs/decisions.md::fetcher.py::cache-collapse-guard)
    and for one stored under another wire version (docs/decisions.md::fetcher.py::WIRE_VERSION)."""
    return _current_wire(meta) and (meta.get("total_versions") != 0 or meta.get("tab_entries", 0) > 0)


# Bounds the meta of a workbook whose many tabs each open the tracker.
_MAX_ROUTED_GIDS = 32


def _entry_url(url: str, gid: str | None = None) -> str:
    """The URL whose cache entry answers a request for *url*: see
    docs/decisions.md::fetcher.py::gid-cache-entries."""
    url_norm = _normalize_url(url)
    gid = gid or _extract_gid_from_url(url)
    if gid is None:
        return url_norm
    meta = _read_meta(_cache_key(url_norm))
    if gid in meta.get("gids", ()) or gid not in meta.get("tabs", (gid,)):
        return url_norm
    return _gid_entry_url(url_norm, gid)


def _route_gid(url_norm: str, gid: str | None, *, to_tracker: bool, tabs: set[str] | None = None) -> None:
    """List *gid* in the tracker's meta when it opens the tracker's entry, else unlist it,
    and record the workbook's *tabs* when known."""
    key = _cache_key(url_norm)
    with _entry_lock(key):
        meta = _read_meta(key)
        updates = {"tabs": sorted(tabs)} if tabs and meta.get("tabs") != sorted(tabs) else {}
        listed = meta.get("gids", [])
        gids = [g for g in listed if g != gid] + ([gid] if gid is not None and to_tracker else [])
        if gids[-_MAX_ROUTED_GIDS:] != listed:
            updates["gids"] = gids[-_MAX_ROUTED_GIDS:]
        if updates:
            _merge_meta(key, updates)
    if gid is not None and to_tracker:
        _unlink_entry(_cache_key(_gid_entry_url(url_norm, gid)))


def get_cached_etag(url: str) -> str | None:
    """Return the content hash (ETag) for a cached parsed result, or None."""
    key = _cache_key(_entry_url(url))
    meta_file = CACHE_DIR / f"{key}.meta.json"
    if meta_file.exists():
        try:
            meta = json.loads(meta_file.read_text())
            return meta.get("content_hash") if _servable(meta) else None
        except (json.JSONDecodeError, OSError):
            pass
    return None


def get_cached_age(url: str) -> float | None:
    """Return seconds since the URL was last fetched, or None if not cached."""
    key = _cache_key(_entry_url(url))
    meta_file = CACHE_DIR / f"{key}.meta.json"
    if meta_file.exists():
        try:
            meta = json.loads(meta_file.read_text())
            ts = _parsed_timestamp(meta)
            if ts > 0:
                return time.time() - ts
        except (json.JSONDecodeError, OSError):
            pass
    return None


def get_cached_parsed_bytes(
    url: str, max_age: float = SERVE_STALE_TTL
) -> tuple[bytes, str, float] | None:
    """Return (raw parsed-cache JSON bytes, stored content hash, age seconds)
    for a cache entry within ``max_age``, or None.

    Serving the raw file bytes skips pydantic validation and re-serialization
    of multi-MB artists on the warm path. The stored content hash equals the
    ETag the full path would compute for the same data (both hash the bytes
    written at cache time).
    """
    key = _cache_key(_entry_url(url))
    parsed_file = CACHE_DIR / f"{key}.parsed.json"
    meta_file = CACHE_DIR / f"{key}.meta.json"
    if not parsed_file.exists() or not meta_file.exists():
        return None
    try:
        # Shared: a writer between the meta read and the body read would pair new bytes with the
        # old hash, a 304 for bytes the client never got (docs/invariants.md #4a).
        with _entry_lock(key, shared=True):
            meta = json.loads(meta_file.read_text())
            ts = _parsed_timestamp(meta)
            if ts <= 0 or not meta.get("content_hash") or not _servable(meta):
                return None
            age = time.time() - ts
            if age > max_age:
                return None
            return parsed_file.read_bytes(), meta["content_hash"], age
    except (OSError, json.JSONDecodeError):
        return None


def drop_cached_entry(url: str) -> None:
    """Delete a tracker's cached HTML, parse and metadata.

    For a source that is gone or private: see docs/decisions.md::api.py::serve-stale-window.
    """
    _unlink_entry(_cache_key(_entry_url(url)))


def _unlink_entry(key: str) -> None:
    # The meta goes first: every reader needs it, so none sees a half-deleted entry.
    with _entry_lock(key):
        for suffix in (".meta.json", ".parsed.json", ".html"):
            (CACHE_DIR / f"{key}{suffix}").unlink(missing_ok=True)


async def async_get_cached_parsed_bytes(
    url: str, max_age: float = SERVE_STALE_TTL
) -> tuple[bytes, str, float] | None:
    """Async variant of get_cached_parsed_bytes."""
    return await asyncio.to_thread(get_cached_parsed_bytes, url, max_age)


async def async_get_cached_etag(url: str) -> str | None:
    """Async variant of get_cached_etag."""
    return await asyncio.to_thread(get_cached_etag, url)


async def async_get_cached_age(url: str) -> float | None:
    """Async variant of get_cached_age."""
    return await asyncio.to_thread(get_cached_age, url)


# ---------------------------------------------------------------------------
# Shared parse helpers
# ---------------------------------------------------------------------------

def _resolve_artist_name(title: str, artist_name_override: str | None) -> str:
    """Determine the artist name, with an optional caller override.

    Priority:
    1. ``artist_name_override`` if provided.
    2. Name inferred from the page ``<title>`` after stripping common
       suffixes/prefixes (see ``_infer_artist_name``).
    """
    if artist_name_override:
        return artist_name_override
    return _infer_artist_name(title)


def _prioritize_gids(
    base_html: str, gids: list[str]
) -> tuple[list[str], str | None, str | None, list[tuple[str, str, str]], dict[str, str]]:
    """Reorder GIDs so the main tracker tab is tried first.

    Returns (reordered_gids, art_gid, unreleased_gid, content_tabs, named_tabs),
    where content_tabs is [(gid, kind, display_name)] for every parseable
    secondary tab. The "Unreleased" tab moves to the front so landing/recent tabs
    (Travis Scott 2.0) don't win; Art and content tabs are never candidates.
    """
    named_tabs = _discover_named_tabs(base_html)
    art_gid = _get_art_tab_gid(named_tabs)
    unreleased_gid = _get_unreleased_tab_gid(named_tabs)
    content_tabs = _get_content_tabs(named_tabs)

    exclude = {gid for gid, _, _ in content_tabs} | _excluded_tab_gids(named_tabs)
    if art_gid:
        exclude.add(art_gid)
    filtered = [g for g in gids if g not in exclude]
    if filtered:
        gids = filtered

    if unreleased_gid and unreleased_gid in gids:
        logger.debug("Unreleased tab detected (gid=%s) — trying first", unreleased_gid)
        gids = [unreleased_gid] + [g for g in gids if g != unreleased_gid]
    return gids, art_gid, unreleased_gid, content_tabs, named_tabs


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def _run_sync(coro_factory):
    """Run an async-pipeline coroutine from synchronous code (CLI scripts).

    Creates a private event loop via ``asyncio.run`` and closes the shared
    AsyncClient inside that loop afterwards — the pooled client is loop-bound
    once used, so leaving it open would break the next sync call. Never call
    this from async code; use the ``async_*`` functions directly.
    """
    async def _runner():
        try:
            return await coro_factory()
        finally:
            await close_sheets_client()
    return asyncio.run(_runner())


def fetch_and_parse(
    url: str,
    *,
    artist_name: str | None = None,
    gid: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    cache_ttl: float = DEFAULT_CACHE_TTL,
    use_cache: bool = True,
    write_cache: bool | None = None,
) -> Artist:
    """Synchronous wrapper around :func:`async_fetch_and_parse` (CLI scripts)."""
    return _run_sync(lambda: async_fetch_and_parse(
        url, artist_name=artist_name, gid=gid, timeout=timeout,
        cache_ttl=cache_ttl, use_cache=use_cache, write_cache=write_cache,
    ))


# ---------------------------------------------------------------------------
# Typed fetch errors for granular API error handling
# ---------------------------------------------------------------------------

class FetchError(Exception):
    """Base class for fetch errors."""
    pass


class NetworkError(FetchError):
    """URL is unreachable or timed out."""
    pass


class NoTablesError(FetchError):
    """HTML was fetched but contains no <table> elements."""
    pass


class ParseError(FetchError):
    """HTML parsed but produced 0 eras or otherwise invalid data."""
    pass


class InvalidURLError(FetchError):
    """URL is malformed or not a valid tracker URL."""
    pass


class SourceGoneError(InvalidURLError):
    """The source answered 404 or 410: the tracker no longer exists there."""
    pass


class AccessDeniedError(FetchError):
    """Sheet is private, banned, or access-restricted (HTTP 403)."""
    pass


class SignedOutError(AccessDeniedError):
    """Google redirected to its sign-in page: the sheet is private, not a transient 403."""
    pass


def _raise_fetch_error(exc: httpx.HTTPError, url: str) -> "NoReturn":
    """Map an httpx exception onto the typed FetchError hierarchy."""
    if isinstance(exc, httpx.TimeoutException):
        raise NetworkError(f"Request timed out: {exc}") from exc
    if isinstance(exc, httpx.ConnectError):
        raise NetworkError(f"Cannot connect to {url}: {exc}") from exc
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code == 403:
            raise AccessDeniedError(f"Access denied (403): {url}") from exc
        if code in (404, 410):
            raise SourceGoneError(f"URL not found ({code}): {url}") from exc
        raise NetworkError(f"HTTP {code}: {exc}") from exc
    # ReadError, RemoteProtocolError, TooManyRedirects, DecodingError: all the
    # upstream failing, none of them a server bug worth a 500.
    raise NetworkError(f"Upstream error from {url}: {exc}") from exc


# ---------------------------------------------------------------------------
# Async variants
# ---------------------------------------------------------------------------

def _raise_if_signed_out(r: httpx.Response, url: str) -> None:
    """A private Google sheet redirects to the sign-in page, which answers 200 with no table."""
    if _is_google_sheets_url(url) and r.url.host == "accounts.google.com":
        raise SignedOutError(f"Sign-in required: {url}")


async def _fetch_base_html(
    client: httpx.AsyncClient, url_norm: str, *, timeout: float  # NOSONAR(S7483)
) -> tuple[str, str]:
    """Base page HTML + title, always from the network.

    Not read from the HTML cache: the entry under ``url_norm`` holds the winning
    TAB's page, which has no tab switcher.
    """
    r = await _get_capped(client, url_norm, timeout=timeout)
    _raise_if_signed_out(r, url_norm)
    r.raise_for_status()
    html = r.text
    title_match = TITLE_PATTERN.search(html)
    title = title_match.group(1) if title_match else ""
    return html, title


def _page_title(html: str) -> str:
    title_match = TITLE_PATTERN.search(html)
    return title_match.group(1) if title_match else ""


async def _fetch_one_tab(
    client: httpx.AsyncClient, url: str, gid: str, *, timeout: float, cache_ttl: float, use_cache: bool,  # NOSONAR(S7483)
) -> tuple[str, str]:
    sheet_url = _build_sheet_html_url(url, gid)
    # Read the SAME key the write below uses; a base-keyed entry may hold a different tab.
    if use_cache and cache_ttl > 0:
        cached = await _async_get_cached(sheet_url, cache_ttl)
        if cached is not None:
            return cached
    r = await _get_capped(client, sheet_url, timeout=timeout)
    _raise_if_signed_out(r, sheet_url)
    r.raise_for_status()
    if _TABLE_OPEN not in r.text.lower():
        raise NoTablesError(f"No table in tab gid={gid} of {url}")
    title = _page_title(r.text)
    if use_cache:
        # Key by the URL actually fetched (as _fetch_gid_page does), never the base `url`,
        # or a later gid-less read would get this tab back as the whole sheet.
        await _async_set_cache(sheet_url, r.text, title)
    return r.text, title


async def _first_tab_with_table(
    client: httpx.AsyncClient, url: str, base_html: str, title: str, *, timeout: float, use_cache: bool,  # NOSONAR(S7483)
) -> tuple[str, str]:
    """Discover the GIDs and return the first tab holding a table."""
    page_paths = _page_path_map(base_html)
    gids = _discover_gids(base_html) or list(page_paths) or ["0"]
    last_error = None
    unreachable = None
    for try_gid in gids:
        try:
            sheet_url = _build_sheet_html_url(url, try_gid, page_paths)
            r = await _get_capped(client, sheet_url, timeout=timeout)
            if r.status_code == 200 and _TABLE_OPEN in r.text.lower():
                if use_cache:
                    await _async_set_cache(url, r.text, title)
                return r.text, title
            if r.status_code == 429 or r.status_code >= 500:
                unreachable = f"HTTP {r.status_code}"
        except ResponseTooLarge as e:
            last_error = e
        except httpx.HTTPError as e:
            last_error = unreachable = e
        except (ValueError, KeyError) as e:
            last_error = e
    if unreachable is not None:
        # A tab that never answered may hold the table: an outage is not an empty sheet.
        raise NetworkError(f"Could not load every tab of {url}: {unreachable}")
    raise NoTablesError(
        f"No valid sheet data found at {url}. "
        f"Tried GIDs: {gids}. Last error: {last_error}"
    )


async def _fetch_base_sheet(
    client: httpx.AsyncClient, url: str, *, timeout: float, cache_ttl: float, use_cache: bool,  # NOSONAR(S7483)
) -> tuple[str, str]:
    # The base page is cached under the base URL, which this path both reads and writes.
    if use_cache and cache_ttl > 0:
        cached = await _async_get_cached(url, cache_ttl)
        if cached is not None:
            return cached
    r = await _get_capped(client, url, timeout=timeout)
    _raise_if_signed_out(r, url)
    r.raise_for_status()
    base_html = r.text
    title = _page_title(base_html)
    if _TABLE_OPEN not in base_html.lower():
        return await _first_tab_with_table(client, url, base_html, title, timeout=timeout, use_cache=use_cache)
    if use_cache:
        await _async_set_cache(url, base_html, title)
    return base_html, title


async def async_fetch_sheet_html(
    url: str,
    *,
    gid: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,  # NOSONAR(S7483)
    cache_ttl: float = DEFAULT_CACHE_TTL,
    use_cache: bool = True,
) -> tuple[str, str]:
    """Fetch a sheet's HTML, with on-disk caching and gid fallback."""
    # Extract GID from original URL BEFORE normalization strips query/fragment
    gid = gid or _extract_gid_from_url(url)
    url = _normalize_url(url)
    await _assert_sheet_host_allowed(url)
    client = _get_sheets_client()
    try:
        if gid:
            return await _fetch_one_tab(client, url, gid, timeout=timeout, cache_ttl=cache_ttl, use_cache=use_cache)
        return await _fetch_base_sheet(client, url, timeout=timeout, cache_ttl=cache_ttl, use_cache=use_cache)
    except httpx.HTTPError as e:
        _raise_fetch_error(e, url)


async def _fetch_gid_page(
    url_norm: str,
    gid_val: str,
    title: str,
    *,
    client: httpx.AsyncClient,
    timeout: float,  # NOSONAR(S7483)
    cache_ttl: float,
    use_cache: bool,
    t: PhaseTimer,
    page_paths: dict[str, str] | None = None,
) -> tuple[str, str] | None:
    """Fetch a single GID sheet page. Returns (gid, html) or None."""
    try:
        async with _gid_fetch_slot():
            with t.phase("gid_fetch"):
                sheet_url = _build_sheet_html_url(url_norm, gid_val, page_paths)
                if use_cache and cache_ttl > 0:
                    cached = await _async_get_cached(sheet_url, cache_ttl)
                    if cached is not None:
                        t.tab_loaded(gid_val, True)
                        return (gid_val, cached[0])
                resp = await _get_capped(client, sheet_url, timeout=timeout)
                if resp.status_code != 200 or _TABLE_OPEN not in resp.text.lower():
                    t.tab_loaded(gid_val, False)
                    return None
                if use_cache and cache_ttl > 0:
                    await _async_set_cache(sheet_url, resp.text, title)
                t.tab_loaded(gid_val, True)
                return (gid_val, resp.text)
    except (httpx.HTTPError, ValueError, KeyError):
        t.tab_loaded(gid_val, False)
        return None


def _start_api_tabs(
    url_norm: str,
    content_tabs: list[tuple[str, str, str]],
    client: httpx.AsyncClient,
    timeout: float,
) -> asyncio.Task | None:
    """Content tabs from one Sheets API call, started early to overlap the main tab's fetch.

    Main, Art and hub tabs stay on htmlview: the API has no in-cell images.
    See docs/decisions.md::sheets_api.py.
    """
    m = SHEET_ID_PATTERN.search(url_norm) if _is_google_sheets_url(url_norm) else None
    # A published (/d/e/) id is not a spreadsheet id the API accepts.
    sheet_id = m.group(2) if m and not m.group(1) else None
    if not sheet_id or not content_tabs or not sheets_api.api_key():
        return None
    return asyncio.create_task(sheets_api.fetch_tabs(
        client, sheet_id, {gid: name for gid, _kind, name in content_tabs},
        timeout=timeout, max_bytes=sheets_api.MAX_BODY_BYTES,
    ))


def _warn_failed_tabs(url_norm: str, t: PhaseTimer) -> None:
    """One WARNING per parse that lost tab pages; see docs/decisions.md::fetcher.py::cache-collapse-guard."""
    failed, total = t.tab_counts()
    if failed:
        logger.warning("Partial load for %s: failed_tabs=%d/%d", url_norm[:80], failed, total)


async def _load_secondary_tabs(
    artist: Artist,
    art_gid: str | None,
    content_tabs: list[tuple[str, str, str]],
    url_norm: str,
    title: str,
    *,
    client: httpx.AsyncClient,
    timeout: float,  # NOSONAR(S7483)
    cache_ttl: float,
    use_cache: bool,
    t: PhaseTimer,
    page_paths: dict[str, str] | None = None,
    api_tabs: asyncio.Task | None = None,
) -> None:
    """Fetch + parse the Art tab and all content tabs into *artist* (see _load_secondary_tabs_with)."""
    if not art_gid and not content_tabs:
        return
    created = api_tabs is None
    if created:
        api_tabs = _start_api_tabs(url_norm, content_tabs, client, timeout)
    try:
        await _load_secondary_tabs_with(
            artist, art_gid, content_tabs, url_norm, title, client=client, timeout=timeout,
            cache_ttl=cache_ttl, use_cache=use_cache, t=t, page_paths=page_paths, api_tabs=api_tabs,
        )
    finally:
        # A task this call started must not outlive an error or a cancel.
        if created and api_tabs is not None and not api_tabs.done():
            api_tabs.cancel()


class _SecondaryTabs:
    """Fetch + parse of the Art tab and the content tabs for one tracker, with progress."""

    def __init__(self, artist: Artist, url_norm: str, title: str, total: int, api_tabs: asyncio.Task | None, fetch_kw: dict):
        self.artist = artist
        self.url_norm = url_norm
        self.title = title
        self.total = total
        self.done = 0
        self.api_tabs = api_tabs
        self.fetch_kw = fetch_kw
        self.t: PhaseTimer = fetch_kw["t"]
        self.tab_results: dict[str, list] = {}
        # gid -> {era header name: its first image}; API rows have none, so those gids are kept.
        self.tab_art: dict[str, dict[str, str]] = {}
        self.api_served: list[tuple[str, str]] = []

    def _finished(self, name: str) -> None:
        self.done += 1
        self.t.report("tabs", f"Read {name}", done=self.done, total=self.total)

    async def _fetch(self, gid_val: str) -> tuple[str, str] | None:
        return await _fetch_gid_page(self.url_norm, gid_val, self.title, **self.fetch_kw)

    async def load_art(self, art_gid: str) -> None:
        try:
            with self.t.phase("art_fetch"):
                art_result = await self._fetch(art_gid)
            if art_result:
                with self.t.phase("art_parse"):
                    art_map = await asyncio.to_thread(parse_art_tab, art_result[1], self.url_norm)
                # Compared after the response, by the cover warm: see
                # docs/decisions.md::fetcher.py::art-tab-identity.
                self.artist._art_candidates = art_tab_candidates(self.artist, art_map) if art_map else {}
        except Exception as e:
            # Art tab optional — keep existing art_url on failure. WARNING so
            # a systematically broken tab is visible at default log level.
            logger.warning("Art tab load failed for %s: %s", self.url_norm[:80], e)
        self._finished("Art")

    async def title_era_covers(self, content_tabs: list[tuple[str, str, str]]) -> dict[str, str]:
        """{era: a content tab's header image} for eras whose own header image is a title logo.

        see docs/decisions.md::fetcher.py::_is_title_art
        """
        eras = [era for era in self.artist.eras if era.art_url]
        if not content_tabs or not eras:
            return {}
        verdicts = await asyncio.to_thread(
            lambda: [_is_title_art(_era_art_base(self.artist._art_namespace or self.url_norm, era.name)) for era in eras]
        )
        titles = [era for era, title in zip(eras, verdicts, strict=True) if title]
        # API rows carry no images: reread from htmlview only the tabs whose header names a
        # title era without one.
        reread = [
            (gid_val, kind) for gid_val, kind in self.api_served
            if any(self._tab_image(era, [(gid_val, kind, "")]) == "" for era in titles)
        ]
        if reread:
            await asyncio.gather(*(self._reread_art(gid_val, kind) for gid_val, kind in reread))
        return {era.name: url for era in titles if (url := self._tab_image(era, content_tabs))}

    async def _reread_art(self, gid_val: str, kind: str) -> None:
        # The tab's content came from the API: a failed reread must not mark it failed.
        loaded = self.t.tabs.get(gid_val)
        try:
            result = await self._fetch(gid_val)
            if result:
                art = self.tab_art[gid_val] = {}
                await asyncio.to_thread(parse_misc_tab, result[1], kind, [era.name for era in self.artist.eras], art)
        except Exception as e:  # a cover is never worth failing the parse
            logger.warning("Content tab %s art reread failed: %s", gid_val, e)
        finally:
            if loaded is not None:
                self.t.tabs[gid_val] = loaded

    def _tab_image(self, era: Era, content_tabs: list[tuple[str, str, str]]) -> str | None:
        """The first content tab (in tab order) whose header names this era: its image, ""
        when that header has none, None when no header names it."""
        keys = {_era_match_key(name, keep_discriminators=True) for name in (era.name, *era.alt_names)} - {""}
        found = None
        for gid_val, _kind, _name in content_tabs:
            for header, url in self.tab_art.get(gid_val, {}).items():
                if _era_match_key(header, keep_discriminators=True) not in keys:
                    continue
                if not url:
                    found = ""
                    continue
                try:
                    return urljoin(self.url_norm, url)
                except ValueError:  # a malformed src on a self-hosted tracker
                    continue
        return found

    async def _api_rows(self, gid_val: str) -> list | None:
        if self.api_tabs is None:
            return None
        self.t.api_tabs_asked += 1
        try:
            rows = ((await self.api_tabs) or {}).get(gid_val)
        except Exception as e:  # the API never costs a tab: htmlview can still read it
            logger.warning("Sheets API tabs failed for %s: %s", self.url_norm[:80], e)
            return None
        if rows is not None:
            self.t.api_tabs_served += 1
            self.t.tab_loaded(gid_val, True)  # a tab htmlview then fetches is counted by that fetch
        return rows

    async def load_tab(self, gid_val: str, kind: str, display_name: str) -> None:
        try:
            source = await self._api_rows(gid_val)
            if source is None:
                with self.t.phase("misc_fetch"):
                    result = await self._fetch(gid_val)
                source = result[1] if result else None
            else:
                self.api_served.append((gid_val, kind))
            if source is not None:
                art = self.tab_art[gid_val] = {}
                with self.t.phase("misc_parse"):
                    self.tab_results[gid_val] = await asyncio.to_thread(
                        parse_misc_tab, source, kind, [era.name for era in self.artist.eras], art,
                    )
        except Exception as e:
            # Content tabs optional; WARNING keeps systematic failures visible.
            logger.warning("Content tab %s load failed: %s", gid_val, e)
            self.t.tab_loaded(gid_val, False)  # fetched or not, its content is missing
        self._finished(display_name)


def _file_content_tabs(
    artist: Artist, content_tabs: list[tuple[str, str, str]], tab_results: dict[str, list]
) -> list[tuple[str, list]]:
    """Content tabs land on *artist* in declared tab order (misc first) for stable output;
    returns the highlight tabs, which annotate existing songs and are not pages."""
    badge_tabs: list[tuple[str, list]] = []
    for gid_val, kind, display_name in content_tabs:
        entries = tab_results.get(gid_val, [])
        if entries and kind in ("misc", "music_videos"):
            artist.misc_entries.extend(entries)
        if entries and kind in _BADGE_TAB_KINDS:
            badge_tabs.append((kind, entries))
        elif entries:
            artist.tabs.append(TabSection(kind=kind, name=display_name, entries=entries))
    return badge_tabs


async def _load_secondary_tabs_with(
    artist: Artist,
    art_gid: str | None,
    content_tabs: list[tuple[str, str, str]],
    url_norm: str,
    title: str,
    *,
    client: httpx.AsyncClient,
    timeout: float,  # NOSONAR(S7483)
    cache_ttl: float,
    use_cache: bool,
    t: PhaseTimer,
    page_paths: dict[str, str] | None = None,
    api_tabs: asyncio.Task | None = None,
) -> None:
    """Fetch + parse the Art tab and all content tabs into *artist*.

    Everything here is optional — a failure never fails the request. Misc/MV
    entries also stay in the flat ``misc_entries`` list for backward
    compatibility; every non-empty tab lands in ``Artist.tabs``. Content tabs
    come from ``api_tabs`` when it has them, else from htmlview.
    """
    total = len(content_tabs) + (1 if art_gid else 0)
    t.report("tabs", f"Reading {total} extra tabs", done=0, total=total)
    fetch_kw = {"client": client, "timeout": timeout, "cache_ttl": cache_ttl, "use_cache": use_cache, "t": t,
                "page_paths": page_paths}
    loader = _SecondaryTabs(artist, url_norm, title, total, api_tabs, fetch_kw)
    secondary = [loader.load_tab(g, k, n) for g, k, n in content_tabs]
    if art_gid:
        secondary.append(loader.load_art(art_gid))
    if secondary:
        await asyncio.gather(*secondary)
    artist._tab_art = await loader.title_era_covers(content_tabs)
    badge_tabs = _file_content_tabs(artist, content_tabs, loader.tab_results)
    if badge_tabs:
        # One O(songs) index build for all badge tabs, off the event loop.
        with t.phase("badge_annotate"):
            applied = await asyncio.to_thread(apply_badge_tabs, artist, badge_tabs)
        logger.debug(
            "Badge tabs %s: %d entries matched songs",
            [k for k, _ in badge_tabs], applied,
        )


# Largest 16x16 dHash distance (of 256 bits) still counted as the same artwork:
# docs/decisions.md::fetcher.py::art-tab-identity.
_SAME_ART_MAX_DISTANCE = 40
# Decoded pixels, checked from the header before any decode: a small PNG can decode to
# hundreds of MB, far below Pillow's own bomb limit. Shared with the image proxy.
MAX_DECODE_PIXELS = 20_000_000


def _dhash(data: bytes, size: int = 16) -> int | None:
    """Difference hash of an image's grayscale gradient; None if it will not decode."""
    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.width * img.height > MAX_DECODE_PIXELS:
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


def same_artwork(a: bytes, b: bytes) -> bool:
    """True when two images are the same picture, whatever their size or encoding."""
    ha, hb = _dhash(a), _dhash(b)
    return ha is not None and hb is not None and (ha ^ hb).bit_count() <= _SAME_ART_MAX_DISTANCE


def _hub_workbook_candidates(
    named_tabs: dict[str, str], skip_gids: set[str | None]
) -> list[tuple[str, str]]:
    """Sibling tabs worth parsing as extra catalogue pages, in tab order.

    ``skip_gids`` is everything already handled elsewhere — the winning tab,
    the hub itself, Art, every classified content tab. What is left, minus
    the deliberately-excluded non-song tabs, is unclassified — which in a hub
    workbook is exactly where the songs live.
    """
    return [
        (gid, name)
        for gid, name in named_tabs.items()
        if gid not in skip_gids
        and _clean_tab_name(name) not in _EXCLUDED_TAB_NAMES
    ]


_PARSE_METADATA_COUNTERS = (
    "total_rows", "song_rows", "skipped_rows", "footer_rows",
    "other_rows", "fuzzy_matched_rows", "unmatched_rows_total",
)


def _merge_parse_metadata(artist: Artist, extra: Artist) -> None:
    """Fold a sibling tab's row accounting into the artist's.

    Keeps the identity total == song + skipped + footer + other true across
    tabs, which the skipped-ratio health check relies on.
    """
    base, more = artist.parse_metadata, extra.parse_metadata
    if more is None:
        return
    if base is None:
        artist.parse_metadata = more.model_copy(deep=True)
        return
    for f in _PARSE_METADATA_COUNTERS:
        setattr(base, f, getattr(base, f) + getattr(more, f))
    # unmatched_rows is a capped sample, not a total — keep the same cap.
    room = _MAX_UNMATCHED_ROWS - len(base.unmatched_rows)
    if room > 0:
        base.unmatched_rows.extend(more.unmatched_rows[:room])
    for col in more.dropped_columns:
        if col not in base.dropped_columns:
            base.dropped_columns.append(col)


def _add_tab_section(target: Era, tab_name: str, songs: list[Song]) -> None:
    """Reuse a same-named section rather than adding a second one: the iOS row id is
    era+group+name, so a duplicate name silently drops rows from the list."""
    existing = next((s for s in target.sections if s.name == tab_name and not s.group), None)
    if existing is not None:
        existing.songs.extend(songs)
    else:
        target.sections.append(Section(name=tab_name, songs=songs))


def _merge_aggregated_eras(artist: Artist, tab_name: str, extra: Artist) -> int:
    """Fold one sibling tab's eras into *artist*. Returns songs merged.

    An existing era gains a `Section` named after the tab; a new era is appended
    whole. See docs/decisions.md::fetcher.py::_aggregate_hub_workbook.
    """
    by_key = {_era_match_key(era.name): era for era in artist.eras}
    merged = 0
    for era in extra.eras:
        songs = [song for section in era.sections for song in section.songs]
        target = by_key.get(_era_match_key(era.name)) if songs else None
        if songs and target is None:
            artist.eras.append(era)
            by_key[_era_match_key(era.name)] = era
        elif songs:
            _add_tab_section(target, tab_name, songs)
        merged += len(songs)
    if merged:
        _merge_parse_metadata(artist, extra)
    return merged


def _hub_song_keys(a: Artist) -> set[tuple[str, str]]:
    """(era key, song key) of every song. Placeholder tracks have an empty key and never match."""
    return {
        (_era_match_key(era.name), song.song_key)
        for era in a.eras
        for section in era.sections
        for song in section.songs
        if song.song_key
    }


def _drop_known_songs(extra: Artist, main_keys: set[tuple[str, str]]) -> None:
    """Keep only the songs main lacks: a superset tab after a subset merges only those,
    whatever the tab order."""
    for era in extra.eras:
        era_key = _era_match_key(era.name)
        for section in era.sections:
            section.songs = [s for s in section.songs if not s.song_key or (era_key, s.song_key) not in main_keys]
        era.sections = [sec for sec in era.sections if sec.songs]
    extra.eras = [era for era in extra.eras if era.sections]


async def _load_hub_tab(
    sem: asyncio.Semaphore, artist: Artist, gid_val: str, display: str, url_norm: str, title: str, fetch_kw: dict,
) -> tuple[str, Artist] | None:
    async with sem:
        try:
            result = await _fetch_gid_page(url_norm, gid_val, title, **fetch_kw)
            if result is None:
                return None
            with fetch_kw["t"].phase("hub_parse"):
                parsed = await asyncio.to_thread(parse_sheet, result[1], artist.name, url_norm)
            return display, parsed
        except Exception as e:
            logger.warning("Hub tab %s (%s) failed: %s", gid_val, display, e)
            fetch_kw["t"].tab_loaded(gid_val, False)  # fetched or not, its content is missing
            return None


async def _aggregate_hub_workbook(
    artist: Artist,
    candidates: list[tuple[str, str]],
    url_norm: str,
    title: str,
    *,
    client: httpx.AsyncClient,
    timeout: float,  # NOSONAR(S7483)
    cache_ttl: float,
    use_cache: bool,
    t: PhaseTimer,
    page_paths: dict[str, str] | None = None,
) -> int:
    """Merge sibling catalogue tabs into a hub workbook's era tree.

    See docs/decisions.md::fetcher.py::_aggregate_hub_workbook. Only reached when
    the main tab is a hub (the `hub_gid` gate in async_fetch_and_parse).
    Best-effort: a failure is logged and the winning tab's result still returns.
    """
    if not candidates:
        return 0
    t.report("tabs", f"Merging {len(candidates)} catalogue tabs")
    # A second, smaller bound around fetch+parse together (the gid-fetch semaphore is
    # released once the body is in hand). Always acquired outside it: no deadlock.
    sem = asyncio.Semaphore(_HUB_LOAD_CONCURRENCY)
    fetch_kw = {"client": client, "timeout": timeout, "cache_ttl": cache_ttl, "use_cache": use_cache, "t": t,
                "page_paths": page_paths}
    loaded = await asyncio.gather(*[
        _load_hub_tab(sem, artist, g, n, url_norm, title, fetch_kw) for g, n in candidates
    ])
    # Duplicate-tab filtering — see docs/decisions.md::fetcher.py::duplicate-tab-keys
    main_keys = _hub_song_keys(artist)
    total = 0
    for display, extra in (entry for entry in loaded if entry is not None):
        keys = _hub_song_keys(extra)
        if keys and keys <= main_keys:
            logger.debug("Hub tab %r adds nothing new — skipped", display)
            continue
        _drop_known_songs(extra, main_keys)
        merged = _merge_aggregated_eras(artist, _display_tab_name(display), extra)
        main_keys |= keys
        total += merged
        logger.debug("Hub tab %r merged %d songs", display, merged)
    if total:
        logger.info(
            "Hub workbook %s: merged %d songs from %d sibling tabs",
            url_norm[:80], total, len(candidates),
        )
    return total


# Covers are keyed by the stable (tracker_url, era_name), with an alias per token URL:
# see docs/decisions.md::api.py::_era_art_base — covers keyed by tracker and era
def _era_art_base(tracker_url: str, era_name: str) -> str:
    """The stable cache identity of one era's cover, as a synthetic URL.

    Shaped like a URL so it drops straight into ``_image_cache_key`` and keeps
    the width-keyed thumbnail stable too — a resize is done once, not hourly.
    """
    tracker = hashlib.sha256(request_key(tracker_url).encode()).hexdigest()[:32]
    era = hashlib.sha256(era_name.encode()).hexdigest()[:32]
    # The version segment retires slots filled under older adoption rules.
    return f"leaksheet:art/v2/{tracker}/{era}"


def _image_cache_key(url: str, w: int | None) -> str:
    return hashlib.sha256(f"{url}|{w or 0}".encode()).hexdigest()


# Wider than any cover seen (photo covers reach 3:2); a title logo banner is 4:1.
_TITLE_ART_MIN_ASPECT = 2.0


def _is_title_art(base: str) -> bool:
    """True when the slot's warmed original is a wide title logo, not a cover. Blocking.

    see docs/decisions.md::fetcher.py::_is_title_art
    """
    from PIL import Image

    try:
        with Image.open(CACHE_DIR / f"img_{_image_cache_key(base, None)}.bin") as img:
            return img.width >= _TITLE_ART_MIN_ASPECT * img.height
    except Exception:  # not warmed yet, or unreadable: keep it as the cover
        return False


def _art_pointer_key(base: str) -> str:
    return "imgsrc_" + hashlib.sha256(base.encode()).hexdigest()


def read_art_pointer(base: str) -> dict:
    """A cover slot's latest source URL (``src``) and picture version (``v``). Blocking."""
    try:
        return json.loads((CACHE_DIR / f"{_art_pointer_key(base)}.json").read_text())
    except (OSError, ValueError):
        return {}


def update_art_pointer(base: str, *, src: str | None = None, bump: bool = False) -> dict:
    """Record a slot's newest source and/or a new picture version. Blocking."""
    key = _art_pointer_key(base)
    with _entry_lock(key):
        pointer = read_art_pointer(base)
        if src:
            pointer["src"] = src
        pointer["v"] = pointer.get("v", 1) + (1 if bump else 0)
        _atomic_write_text(CACHE_DIR / f"{key}.json", json.dumps(pointer))
    return pointer


def _finalize(artist: Artist, url_norm: str) -> None:
    """The last step of every parse path, before its cache write. Blocking.

    The parse is shared by every URL variant, so ``source_url`` is the normalized
    one; sibling-tab merges may have duplicated era names. Each cover becomes its
    stable slot key, as Google re-signs token URLs on every fetch: see
    docs/decisions.md::api.py::_era_art_base.
    """
    artist.source_url = url_norm
    artist._art_namespace = slots = artist._art_namespace or url_norm
    artist.eras = _disambiguate_era_names(artist.eras)
    sources: dict[str, str] = {}
    for era in artist.eras:
        url = era.art_url or ""
        if url.startswith("//"):
            url = "https:" + url
        if not url.startswith((_HTTP, _HTTPS)) or not _image_host_allowed(url):
            continue
        base = _era_art_base(slots, era.name)
        try:
            version = update_art_pointer(base, src=url)["v"]
        except OSError as e:  # a cover must never fail the parse: keep the token URL
            logger.warning("cover pointer write failed for %s: %s", base, e)
            continue
        sources[era.name] = url
        era.art_url = f"{base}?v={version}"
        if _is_title_art(base):
            era.title_art_url, era.art_url = era.art_url, _title_era_cover(artist, era.name, slots, sources)
    artist._art_sources = sources


def _title_era_cover(artist: Artist, era_name: str, slots: str, sources: dict[str, str]) -> str | None:
    """A cover slot for an era whose header image is its title logo. Blocking.

    A content tab's header image first, then the Art tab; each in its own slot, so one
    that turns out to be the logo again is skipped without flapping. See
    docs/decisions.md::fetcher.py::_is_title_art
    """
    for slot_name, url in (
        (f"{era_name}\0cover", artist._tab_art.get(era_name, "")),
        (f"{era_name}\0art", artist._art_candidates.get(era_name, "")),
    ):
        url = "https:" + url if url.startswith("//") else url
        if not url.startswith((_HTTP, _HTTPS)) or not _image_host_allowed(url):
            continue
        base = _era_art_base(slots, slot_name)
        if _is_title_art(base):
            continue
        try:
            version = update_art_pointer(base, src=url)["v"]
        except OSError as e:
            logger.warning("cover pointer write failed for %s: %s", base, e)
            return None
        sources[slot_name] = url
        return f"{base}?v={version}"
    return None


class _FetchRun:
    """The settings one `async_fetch_and_parse` call threads through its stages."""

    def __init__(
        self, url: str, url_norm: str, artist_name: str | None, client: httpx.AsyncClient, *,
        timeout: float, cache_ttl: float, use_cache: bool, write_cache: bool, t: PhaseTimer,
        gid: str | None = None,
    ):
        self.url = url
        self.url_norm = url_norm
        self.gid = gid
        # The workbook's tab gids once a base page was read; listable is False once the
        # requested tab failed, as a failure proves nothing about where it leads.
        self.tabs: set[str] | None = None
        self.listable = True
        self.artist_name = artist_name
        self.client = client
        self.timeout = timeout
        self.cache_ttl = cache_ttl
        self.use_cache = use_cache
        self.write_cache = write_cache
        self.t = t

    def name(self, title: str) -> str:
        return _resolve_artist_name(title, self.artist_name)

    def entry(self, own_tab: bool) -> str:
        """The URL a parse is cached and keeps its covers under: *own_tab* when it is the
        requested tab, not proven the tracker (docs/decisions.md::fetcher.py::gid-cache-entries)."""
        return _gid_entry_url(self.url_norm, self.gid) if own_tab and self.gid else self.url_norm

    async def store(self, artist: Artist, *, own_tab: bool = False) -> None:
        if not self.write_cache:
            return
        gid = self.gid if self.listable else None
        if gid or self.tabs:
            await asyncio.to_thread(_route_gid, self.url_norm, gid, to_tracker=not own_tab, tabs=self.tabs)
        await _async_set_cached_parsed(self.entry(own_tab), artist, t=self.t)

    async def load_secondary(
        self, artist: Artist, art_gid: str | None, content_tabs: list, title: str,
        page_paths: dict[str, str], api_tabs: asyncio.Task | None = None,
    ) -> None:
        await _load_secondary_tabs(
            artist, art_gid, content_tabs, self.url_norm, title,
            client=self.client, timeout=self.timeout, cache_ttl=self.cache_ttl,
            use_cache=self.use_cache, t=self.t, page_paths=page_paths, api_tabs=api_tabs,
        )


def _song_count(artist: Artist) -> int:
    return sum(len(s.songs) for era in artist.eras for s in era.sections)


async def _base_tab_listing(run: _FetchRun) -> tuple[dict[str, str], dict[str, str]] | None:
    """Named tabs and page paths of the base page, and ``run.tabs``; None when it can't be fetched."""
    try:
        with run.t.phase("base_fetch"):
            base_html, _ = await _fetch_base_html(run.client, run.url_norm, timeout=run.timeout)
    except httpx.HTTPError as e:
        logger.warning("tab listing for %s failed: %r", run.url_norm[:80], e)
        return None
    named_tabs, page_paths = _discover_named_tabs(base_html), _page_path_map(base_html)
    run.tabs = {*_discover_gids(base_html), *named_tabs, *page_paths} or None
    return named_tabs, page_paths


async def _parse_requested_gid(run: _FetchRun, gid: str) -> Artist | None:
    """The requested tab when it is the tracker; None falls through to GID discovery."""
    t = run.t
    with t.phase("gid_fetch"), t.phase("stage_select"):
        html, title = await async_fetch_sheet_html(
            run.url, gid=gid, timeout=run.timeout, cache_ttl=run.cache_ttl, use_cache=run.use_cache
        )
    # Base-page tab listing needed — see docs/decisions.md::fetcher.py::gid-subpage-discovery
    listing = await _base_tab_listing(run)
    named_tabs, base_page_paths = listing or ({}, {})
    if run.tabs is not None and gid not in run.tabs:
        return None  # no such tab: discovery answers it as the tracker
    # A content or excluded tab is never the tracker; its parse would be cached
    # under the gid-less URL every user reads (docs/decisions.md::fetcher.py::gid-subpage-discovery).
    side_tabs = {g for g, _kind, _n in _get_content_tabs(named_tabs)}
    if gid in side_tabs | _excluded_tab_gids(named_tabs):
        return None
    t.report("parsing", f"Parsing {named_tabs.get(gid, 'the tab')} ({_megabytes(html)})")
    with t.phase("parse"), t.phase("stage_select"):
        artist = await asyncio.to_thread(parse_sheet, html, run.name(title), run.url_norm)
    # Eras alone aren't enough — a hub tab parses to eras with no
    # songs, and accepting it here would skip discovery entirely.
    if not (artist.eras and _song_count(artist)):
        return None
    # This page may reveal a better "Unreleased" tab (e.g. Travis Scott's "Recents" landing tab).
    unreleased_tab_gid = _get_unreleased_tab_gid(named_tabs)
    if unreleased_tab_gid and unreleased_tab_gid != gid:
        return None
    # Only a tab named Unreleased is proven the tracker; any other is the asker's tab alone.
    own_tab = unreleased_tab_gid != gid
    artist._art_namespace = run.entry(own_tab)
    # Load Art + content tabs here too, so a gid URL returns the same content as discovery.
    with t.phase("stage_enrich"):
        await run.load_secondary(
            artist, _get_art_tab_gid(named_tabs), _get_content_tabs(named_tabs), title, base_page_paths
        )
    _warn_failed_tabs(run.url_norm, t)
    await asyncio.to_thread(_finalize, artist, run.url_norm)
    if listing is not None:  # without a listing, which entry this is stays unknown
        await run.store(artist, own_tab=own_tab)
    return artist


async def _parse_base_page(run: _FetchRun, base_html: str, title: str) -> Artist | None:
    """A base page with tables is parsed directly; None unless it holds songs."""
    run.t.report("parsing", f"Parsing the tracker ({_megabytes(base_html)})")
    with run.t.phase("parse"):
        artist = await asyncio.to_thread(parse_sheet, base_html, run.name(title), run.url_norm)
    # As in the gid path: eras without songs are a hub, and discovery may find more.
    if not artist.total_versions:
        return None
    await asyncio.to_thread(_finalize, artist, run.url_norm)
    if run.write_cache:
        await _async_set_cache(run.url_norm, base_html, title)
    await run.store(artist)
    return artist


class _TabRanking:
    """Parses fetched tabs as they arrive and keeps the best one.

    Rank tuple order — see docs/decisions.md::fetcher.py::gid-fetch-priority"""

    def __init__(self, run: _FetchRun, title: str, named_tabs: dict[str, str], unreleased_gid: str | None):
        self.run = run
        self.title = title
        self.named_tabs = named_tabs
        self.unreleased_gid = unreleased_gid
        self.best_artist: Artist | None = None
        self.best_score = (0, 0, 0)
        self.best_gid: str | None = None
        self.hub_gid: str | None = None
        self.best_html = ""

    async def consider(self, task: asyncio.Task) -> bool:
        """Parse one fetched tab and fold it into the ranking. True = stop."""
        result = await task
        if result is None:
            return False
        result_gid, sheet_html = result
        try:
            self.run.t.report(
                "parsing", f"Parsing {self.named_tabs.get(result_gid, 'a tab')} ({_megabytes(sheet_html)})",
            )
            with self.run.t.phase("parse"):
                candidate = await asyncio.to_thread(parse_sheet, sheet_html, self.run.name(self.title), self.run.url_norm)
            return self._fold(result_gid, candidate, sheet_html)
        except (ValueError, KeyError):
            return False

    def _fold(self, result_gid: str, candidate: Artist, sheet_html: str) -> bool:
        n_eras = len(candidate.eras)
        n_songs = _song_count(candidate)
        logger.debug("GID %s → %d eras, %d songs", result_gid, n_eras, n_songs)
        if n_eras >= 1 and n_songs == 0 and result_gid == self.unreleased_gid:
            self.hub_gid = result_gid
        # Songs outrank eras: flat-era tabs yield real era counts, so a small badge sub-tab
        # could otherwise outrank the main tab (docs/decisions.md::fetcher.py::gid-fetch-priority).
        score = (1 if n_songs else 0, n_songs, n_eras)
        if score > self.best_score:
            self.best_score = score
            self.best_artist = candidate
            self.best_gid = result_gid
            self.best_html = sheet_html
        if n_songs == 0:
            return False  # never short-circuit on a song-less tab
        # Unreleased tab wins as long as it has at least 1 era —
        # prevents Recents/landing tabs from outcompeting it on era count.
        if result_gid == self.unreleased_gid:
            logger.debug("Selected unreleased GID %s (%d eras)", result_gid, n_eras)
            return True
        # Only stop early on a tab that is actually leading: stopping abandons every
        # gid still in flight.
        return n_eras >= _MIN_ERAS_FOR_VALID_GID and score == self.best_score


async def _rank_tabs(
    run: _FetchRun, ranking: _TabRanking, gids: list[str], title: str, page_paths: dict[str, str]
) -> None:
    """Priority-ordered concurrent fetch with cancellation — see
    docs/decisions.md::fetcher.py::gid-fetch-priority"""
    fetch_tasks: list[asyncio.Task] = []

    def start(gid_list: list[str]) -> list[asyncio.Task]:
        started = [
            asyncio.create_task(_fetch_gid_page(
                run.url_norm, g, title, client=run.client, timeout=run.timeout, cache_ttl=run.cache_ttl,
                use_cache=run.use_cache, t=run.t, page_paths=page_paths,
            ))
            for g in gid_list
        ]
        fetch_tasks.extend(started)
        return started

    # A tab NAMED Unreleased with songs decides the result alone, so fetch it first and
    # fan out only if it is empty or missing (docs/decisions.md::fetcher.py::gid-fetch-priority).
    if ranking.unreleased_gid and gids and gids[0] == ranking.unreleased_gid:
        waves = [gids[:1], gids[1:]]
    else:
        waves = [gids]
    try:
        for wave in waves:
            if await _first_stop(ranking, start(wave)):
                break
    finally:
        for task in fetch_tasks:
            task.cancel()
        await asyncio.gather(*fetch_tasks, return_exceptions=True)


async def _first_stop(ranking: _TabRanking, tasks: list[asyncio.Task]) -> bool:
    for task in tasks:
        if await ranking.consider(task):
            return True
    return False


async def _finish_best(
    run: _FetchRun, ranking: _TabRanking, title: str, named_tabs: dict[str, str], art_gid: str | None,
    content_tabs: list, page_paths: dict[str, str], api_tabs: asyncio.Task | None,
) -> Artist:
    best_artist = ranking.best_artist
    t = run.t
    t.report("parsing", f"Found {ranking.best_score[1]:,} songs in {ranking.best_score[2]:,} eras")
    with t.phase("stage_enrich"):
        # Hub workbook: the main tab held no songs, so the catalogue is spread across
        # unclassified sibling tabs. Gated, so a healthy tracker never pays for the fetches.
        if ranking.hub_gid is not None:
            await _aggregate_hub_workbook(
                best_artist,
                _hub_workbook_candidates(
                    named_tabs,
                    {ranking.best_gid, ranking.hub_gid, art_gid} | {g for g, _k, _n in content_tabs},
                ),
                run.url_norm, title,
                client=run.client, timeout=run.timeout, cache_ttl=run.cache_ttl,
                use_cache=run.use_cache, t=t, page_paths=page_paths,
            )
        # Secondary tabs (Art + content tabs) — fetched concurrently,
        # all optional: a failure never fails the request.
        await run.load_secondary(best_artist, art_gid, content_tabs, title, page_paths, api_tabs)
    _warn_failed_tabs(run.url_norm, t)
    await asyncio.to_thread(_finalize, best_artist, run.url_norm)
    if run.write_cache:
        t.report("saving", "Saving")
    with t.phase("cache_write"):
        if run.write_cache and ranking.best_html:
            await _async_set_cache(run.url_norm, ranking.best_html, title)
        await run.store(best_artist)
    return best_artist


async def _parse_fallback(
    run: _FetchRun, art_gid: str | None, content_tabs: list, page_paths: dict[str, str],
    api_tabs: asyncio.Task | None,
) -> Artist:
    """No tab yielded songs, often because the tabs that held them failed."""
    try:
        html, title = await async_fetch_sheet_html(
            run.url, timeout=run.timeout, cache_ttl=run.cache_ttl, use_cache=run.use_cache
        )
        artist = await asyncio.to_thread(parse_sheet, html, run.name(title), run.url_norm)
        artist._art_namespace = run.entry(True)
        # A workbook of content tabs only (Misc, Music Videos) has no song tab to win discovery.
        await run.load_secondary(artist, art_gid, content_tabs, title, page_paths, api_tabs)
    finally:
        _warn_failed_tabs(run.url_norm, run.t)  # also when the fallback itself fails
    await asyncio.to_thread(_finalize, artist, run.url_norm)
    await run.store(artist, own_tab=True)  # the requested tab, when there is one
    return artist


async def async_fetch_and_parse(
    url: str,
    *,
    artist_name: str | None = None,
    gid: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,  # NOSONAR(S7483)
    cache_ttl: float = DEFAULT_CACHE_TTL,
    use_cache: bool = True,
    write_cache: bool | None = None,
    timer: PhaseTimer | None = None,
) -> Artist:
    """Fetch and parse a tracker, trying multiple GIDs when the first result
    produces 0 eras (handles landing-page sheets).

    ``source_url`` is the normalized URL: the parse is shared by every variant of it.

    ``use_cache`` gates cache *reads*; ``write_cache`` gates cache *writes* and
    defaults to ``use_cache``. A force-refresh passes ``use_cache=False`` but
    ``write_cache=True`` so the fresh parse still populates the cache.
    """
    t = timer if timer is not None else PhaseTimer()
    # Extract GID from original URL BEFORE normalization strips query/fragment
    gid = gid or _extract_gid_from_url(url)
    url_norm = _normalize_url(url)
    await _assert_sheet_host_allowed(url_norm)
    t.report("fetching", "Opening the tracker")

    # Check parsed result cache first (skip entire parse pipeline)
    if use_cache and cache_ttl > 0:
        with t.phase("cache_read"):
            cached_artist = await asyncio.to_thread(
                lambda: _get_cached_parsed(_entry_url(url_norm, gid), cache_ttl)
            )
        if cached_artist is not None:
            cached_artist.source_url = url_norm
            return cached_artist

    run = _FetchRun(
        url, url_norm, artist_name, _get_sheets_client(), timeout=timeout, cache_ttl=cache_ttl,
        use_cache=use_cache, write_cache=use_cache if write_cache is None else write_cache, t=t, gid=gid,
    )
    # A requested GID is tried first; a miss falls through to GID discovery.
    if gid:
        try:
            artist = await _parse_requested_gid(run, gid)
            if artist is not None:
                return artist
        except AccessDeniedError:
            # "This tracker is private" is an answer, not a failure: let the API's dedicated
            # 403 through instead of falling back to discovery.
            raise
        except (FetchError, httpx.HTTPError, ValueError):
            run.listable = False  # GID failed — fall through to GID discovery
    return await _discover_and_parse(run)


async def _discover_and_parse(run: _FetchRun) -> Artist:
    """Discover all GIDs and parse the best tab."""
    t = run.t
    api_tabs: asyncio.Task | None = None
    try:
        with t.phase("base_fetch"):
            base_html, title = await _fetch_base_html(run.client, run.url_norm, timeout=run.timeout)
        if _TABLE_OPEN in base_html.lower():
            artist = await _parse_base_page(run, base_html, title)
            if artist is not None:
                return artist

        # The page-switcher is authoritative for both tab names and sub-page
        # URLs — see _discover_page_urls.
        page_paths = _page_path_map(base_html)
        found = _discover_gids(base_html)
        gids = found or list(page_paths) or ["0"]
        # Prioritize the "Unreleased" tab; identify Art and content-tab GIDs
        gids, art_gid, unreleased_gid, content_tabs, named_tabs = _prioritize_gids(base_html, gids)
        run.tabs = {*found, *page_paths, *named_tabs} or None
        if run.gid and run.tabs and run.gid not in run.tabs:
            run.gid, run.url = None, run.url_norm  # no such tab: the request is the tracker's
        api_tabs = _start_api_tabs(run.url_norm, content_tabs, run.client, run.timeout)
        first_tab = named_tabs.get(gids[0]) if gids else None
        t.report(
            "fetching",
            f"Found {len(named_tabs)} tabs — downloading {first_tab}"
            if named_tabs and first_tab else "Downloading the tracker",
        )
        ranking = _TabRanking(run, title, named_tabs, unreleased_gid)
        with t.phase("stage_select"):
            await _rank_tabs(run, ranking, gids, title, page_paths)
        if ranking.best_artist and ranking.best_score[1] > 0:
            return await _finish_best(run, ranking, title, named_tabs, art_gid, content_tabs, page_paths, api_tabs)
        return await _parse_fallback(run, art_gid, content_tabs, page_paths, api_tabs)
    except httpx.HTTPError as e:
        _raise_fetch_error(e, run.url)
    finally:
        if api_tabs is not None:
            api_tabs.cancel()  # a no-op once consumed; frees the request on every other exit
