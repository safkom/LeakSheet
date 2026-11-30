"""Shared fixtures for the LeakSheet test suite.

One place for the things every layer needs:

* **Cache isolation** — the file-based cache (``leaksheet.fetcher.CACHE_DIR``, re-bound
  in ``leaksheet.api``) is redirected to a per-test tmp dir so tests never read or
  write the real ``.cache/`` and never leak state into each other.
* **Mock sheets transport** — ``workbook_client`` builds a real
  ``httpx.AsyncClient`` backed by ``httpx.MockTransport`` that serves a synthetic
  multi-tab Google-Sheets workbook, and ``patch_sheets_client`` injects it into
  the production async fetch path (``leaksheet.fetcher._get_sheets_client``). This lets
  the *real* ``async_fetch_and_parse`` — tab discovery, prioritization, misc
  merge, art application — run end-to-end offline.
* **Synthetic fixtures** — ``read_synthetic`` loads the DMCA-safe HTML under
  ``tests/fixtures/synthetic/`` (invented artists, real tracker grammar).
* **TestClient** — ``api_client`` wraps the FastAPI app.

Nothing here hits the network; the ``live`` marker owns that.
"""

from __future__ import annotations

import html as _html
import os
import socket
from pathlib import Path

import httpx
import weakref

import pytest
from hypothesis import settings

from leaksheet.fetcher import PhaseTimer, _FetchRun
from leaksheet.models import Artist, Era, Section, Song, SongVersion

settings.register_profile("dev", max_examples=100, deadline=None)
settings.register_profile("nightly", max_examples=2000, deadline=None, print_blob=True)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE") or ("ci" if os.environ.get("CI") else "dev"))

SYNTHETIC_DIR = Path(__file__).parent / "fixtures" / "synthetic"


# ---------------------------------------------------------------------------
# Cache isolation — never touch the real .cache/ during tests
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _isolate_cache(tmp_path_factory, monkeypatch):
    """Redirect the file cache to a tmp dir for every test.

    ``CACHE_DIR`` is a module global in ``leaksheet.fetcher`` and a re-exported name in
    ``leaksheet.api`` (image cache); both must point at the tmp dir so no test reads or
    writes the developer's real cache.

    The dir comes from ``tmp_path_factory`` (its own unique location), NOT the
    per-test ``tmp_path`` — tests that glob their own ``tmp_path`` for leftover
    files must not see this cache dir show up inside it.
    """
    import leaksheet.api as api
    import leaksheet.config as config
    import leaksheet.fetcher as fetcher
    import leaksheet.sheets_api as sheets_api
    import leaksheet.streaming as streaming

    cache_dir = tmp_path_factory.mktemp("leaksheet-cache")
    monkeypatch.setattr(fetcher, "CACHE_DIR", cache_dir)
    monkeypatch.setattr(api, "CACHE_DIR", cache_dir)
    # Every process-global the app keeps between requests, reset here and only here:
    # a test that leaves one behind changes the outcome of whichever test runs next.
    monkeypatch.setattr(api, "_revalidate_backoff", {})
    monkeypatch.setattr(api, "_rate_hits", {})
    monkeypatch.setattr(api, "_rate_last_prune", 0.0)
    monkeypatch.setattr(api, "_metadata_cache", api.TTLCache(ttl=3600.0, max_entries=500))
    monkeypatch.setattr(api, "_trackers_cache", api.TTLCache(ttl=3600.0, max_entries=1))
    monkeypatch.setattr(api, "_trackers_stale", None)
    monkeypatch.setattr(api, "_trackers_fail_until", 0.0)
    monkeypatch.setattr(fetcher, "_host_refresh", None)
    monkeypatch.setattr(fetcher, "_last_sheet_evict", 0.0)
    monkeypatch.setattr(fetcher, "_gid_fetch_sems", weakref.WeakKeyDictionary())
    monkeypatch.setattr(config, "_tracker_hosts", set())
    monkeypatch.setattr(config, "_tracker_hosts_at", 0.0)
    monkeypatch.setattr(streaming, "_cdn_url_cache", streaming.TTLCache(ttl=streaming._CDN_URL_TTL, max_entries=500))
    monkeypatch.setattr(streaming, "_inflight_resolves", {})
    monkeypatch.setattr(sheets_api, "_backoff_until", 0.0)
    # A developer's real key must never turn an offline test into an API call.
    monkeypatch.delenv("LEAKSHEET_GOOGLE_API_KEY", raising=False)
    return cache_dir


@pytest.fixture(autouse=True)
def _no_network(request, monkeypatch):
    """The offline gate never reaches the network; only ``-m live`` tests may.

    Attempts are recorded as well as refused: app code often catches the error and
    falls back quietly, which would hide the leak.
    """
    if request.node.get_closest_marker("live"):
        yield
        return
    attempts: list[str] = []

    def refuse(*args, **_kwargs):
        attempts.append(repr(args[:2]))
        raise OSError("network access in an offline test; mark it live")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket.socket, "connect", lambda self, *a: refuse(*a))
    yield
    assert not attempts, f"offline test tried the network: {attempts}"


@pytest.fixture(autouse=True)
def _fresh_shared_clients(monkeypatch):
    """Reset the module-global httpx clients before every test.

    pytest-asyncio runs each coroutine on a FRESH event loop, but the fetch /
    stream / proxy stacks cache module-global ``httpx.AsyncClient``s bound to
    whichever loop first created them (fine under uvicorn's single loop). Without
    a reset, an async test that touches the real client after an earlier test
    instantiated it dies with "RuntimeError: Event loop is closed". Applied
    suite-wide (not just ``-m live``) so an offline async test can't hit the same
    latent flake.
    """
    import leaksheet.api as api
    import leaksheet.fetcher as fetcher
    import leaksheet.streaming as streaming

    monkeypatch.setattr(fetcher, "_sheets_client", None)
    monkeypatch.setattr(streaming, "_shared_client", None)
    monkeypatch.setattr(api, "_proxy_client", None)


# ---------------------------------------------------------------------------
# Synthetic fixture loading
# ---------------------------------------------------------------------------

def read_synthetic(name: str) -> str:
    """Return the text of a synthetic fixture file (``.html`` suffix optional)."""
    if not name.endswith(".html"):
        name += ".html"
    return (SYNTHETIC_DIR / name).read_text(encoding="utf-8")


@pytest.fixture
def synthetic():
    """Callable that loads a synthetic fixture by name."""
    return read_synthetic


# ---------------------------------------------------------------------------
# Mock Google-Sheets transport — drives the real async fetch pipeline offline
# ---------------------------------------------------------------------------

def build_htmlview_base(tabs: dict[str, str], *, title: str = "Synth Tracker - Google Drive") -> str:
    """Build a Google-Sheets ``/htmlview`` base page for a {gid: tab_name} map.

    The real base page carries no ``<table>`` — only the JS ``items.push({...})``
    tab listing the fetcher scrapes for gids and tab names. Mirroring that shape
    is what makes ``_discover_gids`` / ``_discover_named_tabs`` /
    ``_prioritize_gids`` exercise their real code paths.
    """
    # JS-string escaping, not HTML escaping: the listing lives inside a
    # <script>, where browsers do not decode entities, and Google emits tab
    # names raw there ("Rare & Lost", not "Rare &amp; Lost").
    def _js(s: str) -> str:
        return s.replace("\\", "\\\\").replace('"', '\\"')

    pushes = "\n".join(
        f'items.push({{name: "{_js(name)}", '
        f'pageUrl: "/htmlview/sheet?headers=true&gid={gid}", gid: "{gid}"}});'
        for gid, name in tabs.items()
    )
    return (
        f"<html><head><title>{_html.escape(title)}</title></head><body>"
        f"<script>var items = [];\n{pushes}\n</script>"
        f"</body></html>"
    )


def make_workbook_handler(
    tab_html_by_gid: dict[str, str],
    *,
    base_html: str | None = None,
    tab_names: dict[str, str] | None = None,
    fail_gids: set[str] | None = None,
):
    """Return a ``httpx.MockTransport`` handler serving a synthetic workbook.

    * base page (request with no ``gid`` query) → ``base_html`` (auto-built from
      ``tab_names`` when not supplied), which contains the tab-listing JS.
    * ``…/htmlview/sheet?gid=N`` → the tab HTML for gid ``N`` (404 if unknown,
      503 if ``N`` is in ``fail_gids`` — for exercising fallback paths).
    """
    fail_gids = fail_gids or set()
    if base_html is None:
        names = tab_names or {gid: f"Tab {gid}" for gid in tab_html_by_gid}
        base_html = build_htmlview_base(names)

    def handler(request: httpx.Request) -> httpx.Response:
        gid = request.url.params.get("gid")
        if gid is None:
            return httpx.Response(200, html=base_html)
        if gid in fail_gids:
            return httpx.Response(503, text="upstream error")
        tab = tab_html_by_gid.get(gid)
        if tab is None:
            return httpx.Response(404, text="no such gid")
        return httpx.Response(200, html=tab)

    return httpx.MockTransport(handler)


@pytest.fixture
def workbook_client():
    """Factory → an ``httpx.AsyncClient`` backed by a synthetic workbook.

    Usage::

        client = workbook_client({"100": main_html, "200": misc_html},
                                 tab_names={"100": "Unreleased", "200": "Misc"})
    """
    created: list[httpx.AsyncClient] = []

    def _make(tab_html_by_gid, *, base_html=None, tab_names=None, fail_gids=None):
        transport = make_workbook_handler(
            tab_html_by_gid, base_html=base_html, tab_names=tab_names, fail_gids=fail_gids
        )
        client = httpx.AsyncClient(transport=transport, follow_redirects=True)
        created.append(client)
        return client

    yield _make
    # AsyncClient close is async; the event loop is gone by teardown, but the
    # MockTransport holds no sockets, so dropping the reference is sufficient.
    created.clear()


@pytest.fixture
def patch_sheets_client(monkeypatch):
    """Return an installer that makes ``async_fetch_and_parse`` use ``client``."""
    import leaksheet.fetcher as fetcher

    def _install(client: httpx.AsyncClient):
        monkeypatch.setattr(fetcher, "_get_sheets_client", lambda: client)
        return client

    return _install


# ---------------------------------------------------------------------------
# FastAPI TestClient
# ---------------------------------------------------------------------------

@pytest.fixture
def api_client():
    """A ``TestClient`` for the FastAPI app (context-managed for lifespan)."""
    from fastapi.testclient import TestClient

    from leaksheet.api import app

    with TestClient(app) as client:
        yield client


# ---------------------------------------------------------------------------
# Pipeline-stage builders — a parsed artist and the run settings the stages share
# ---------------------------------------------------------------------------

FETCH_CLIENT = object()


def synthetic_artist(songs: int = 1, eras: int = 1) -> Artist:
    """An invented artist whose first era holds *songs* songs; the other eras are empty."""
    made = [Song(base_name=f"s{i}", versions=[SongVersion(name=f"s{i}")]) for i in range(songs)]
    return Artist(
        name="SynthWave", slug="synthwave",
        eras=[Era(name=f"e{i}", sections=[Section(songs=made if i == 0 else [])]) for i in range(eras)],
    )


def fetch_run(events: list | None = None, *, url: str = "https://tracker.example/", **kw) -> _FetchRun:
    """A `_FetchRun` with distinguishable settings; *events* collects its progress reports."""
    settings = {
        "timeout": 7.5, "cache_ttl": 123.0, "use_cache": False, "write_cache": True,
        "t": PhaseTimer(on_progress=events.append if events is not None else None),
    } | kw
    return _FetchRun(url, "https://tracker.example/", "Given Name", FETCH_CLIENT, **settings)
