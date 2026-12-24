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


@pytest.fixture(autouse=True)
def _isolate_cache(tmp_path_factory, monkeypatch):
    from leaksheet import covers, metadata, rate_limit, sheet_routes, tracker_feed
    import leaksheet.config as config
    import leaksheet.fetcher as fetcher
    import leaksheet.sheets_api as sheets_api
    import leaksheet.streaming as streaming

    cache_dir = tmp_path_factory.mktemp("leaksheet-cache")
    monkeypatch.setattr(fetcher, "CACHE_DIR", cache_dir)
    monkeypatch.setattr(covers, "CACHE_DIR", cache_dir)
    monkeypatch.setattr(sheet_routes, "_revalidate_backoff", {})
    monkeypatch.setattr(rate_limit, "_rate_hits", {})
    monkeypatch.setattr(rate_limit, "_rate_last_prune", 0.0)
    monkeypatch.setattr(metadata, "_metadata_cache", metadata.TTLCache(ttl=3600.0, max_entries=500))
    monkeypatch.setattr(tracker_feed, "_trackers_cache", tracker_feed.TTLCache(ttl=3600.0, max_entries=1))
    monkeypatch.setattr(tracker_feed, "_trackers_stale", None)
    monkeypatch.setattr(tracker_feed, "_trackers_fail_until", 0.0)
    monkeypatch.setattr(fetcher, "_host_refresh", None)
    monkeypatch.setattr(fetcher, "_last_sheet_evict", 0.0)
    monkeypatch.setattr(fetcher, "_gid_fetch_sems", weakref.WeakKeyDictionary())
    monkeypatch.setattr(config, "_tracker_hosts", set())
    monkeypatch.setattr(config, "_tracker_hosts_at", 0.0)
    monkeypatch.setattr(streaming, "_cdn_url_cache", streaming.TTLCache(ttl=streaming._CDN_URL_TTL, max_entries=500))
    monkeypatch.setattr(streaming, "_inflight_resolves", {})
    monkeypatch.setattr(sheets_api, "_backoff_until", 0.0)
    monkeypatch.delenv("LEAKSHEET_GOOGLE_API_KEY", raising=False)
    return cache_dir


@pytest.fixture(autouse=True)
def _no_network(request, monkeypatch):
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
    from leaksheet import covers
    import leaksheet.fetcher as fetcher
    import leaksheet.streaming as streaming

    monkeypatch.setattr(fetcher, "_sheets_client", None)
    monkeypatch.setattr(streaming, "_shared_client", None)
    monkeypatch.setattr(covers, "_proxy_client", None)


def read_synthetic(name: str) -> str:
    if not name.endswith(".html"):
        name += ".html"
    return (SYNTHETIC_DIR / name).read_text(encoding="utf-8")


@pytest.fixture
def synthetic():
    return read_synthetic


HEADER = ["Era", "Name", "Notes", "Length", "Leak Date", "Available", "Quality", "Link(s)"]


def tr(*cells: str) -> str:
    return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"


def table(rows: list[list[str]]) -> str:
    return "<table>" + "".join(tr(*r) for r in rows) + "</table>"


def build_htmlview_base(tabs: dict[str, str], *, title: str = "Synth Tracker - Google Drive") -> str:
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
    created: list[httpx.AsyncClient] = []

    def _make(tab_html_by_gid, *, base_html=None, tab_names=None, fail_gids=None):
        transport = make_workbook_handler(
            tab_html_by_gid, base_html=base_html, tab_names=tab_names, fail_gids=fail_gids
        )
        client = httpx.AsyncClient(transport=transport, follow_redirects=True)
        created.append(client)
        return client

    yield _make
    created.clear()


@pytest.fixture
def patch_sheets_client(monkeypatch):
    import leaksheet.fetcher as fetcher

    def _install(client: httpx.AsyncClient):
        monkeypatch.setattr(fetcher, "_get_sheets_client", lambda: client)
        return client

    return _install


@pytest.fixture
def api_client():
    from fastapi.testclient import TestClient

    from leaksheet.api import app

    with TestClient(app) as client:
        yield client


FETCH_CLIENT = object()


def synthetic_artist(songs: int = 1, eras: int = 1) -> Artist:
    made = [Song(base_name=f"s{i}", versions=[SongVersion(name=f"s{i}")]) for i in range(songs)]
    return Artist(
        name="SynthWave", slug="synthwave",
        eras=[Era(name=f"e{i}", sections=[Section(songs=made if i == 0 else [])]) for i in range(eras)],
    )


def fetch_run(events: list | None = None, *, url: str = "https://tracker.example/", **kw) -> _FetchRun:
    settings = {
        "timeout": 7.5, "cache_ttl": 123.0, "use_cache": False, "write_cache": True,
        "t": PhaseTimer(on_progress=events.append if events is not None else None),
    } | kw
    return _FetchRun(url, "https://tracker.example/", "Given Name", FETCH_CLIENT, **settings)
