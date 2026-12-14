"""A cached answer to a tracker URL is what a fresh parse of that same URL gives.

A gid can pick the content (one artist's tab in a shared workbook), so a gid URL shares the
plain URL's entry only when the gid provably resolves to the tracker:
docs/decisions.md::fetcher.py::gid-cache-entries.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import httpx
import pytest

import leaksheet.fetcher as fetcher
from leaksheet.fetcher import async_fetch_and_parse, get_cached_parsed_bytes, request_key
from tests.conftest import make_workbook_handler, read_synthetic

URL = "https://docs.google.com/spreadsheets/d/SYNTH123/htmlview"
MAIN, SIDE, MISC = read_synthetic("main_tab"), read_synthetic("recent_tab"), read_synthetic("misc_tab")
WORKBOOKS = {
    "no Unreleased tab": ({"100": MAIN, "400": SIDE}, {"100": "Songs", "400": "Snippets"}),
    "named Unreleased tab": ({"100": MAIN, "400": SIDE}, {"100": "Unreleased", "400": "Snippets"}),
    "content tab": ({"100": MAIN, "200": MISC}, {"100": "Songs", "200": "Misc"}),
}
SEQUENCES = [("gid", "plain"), ("plain", "gid"), ("gid", "plain", "gid"), ("plain", "gid", "plain")]


def _eras(raw: bytes) -> list[str]:
    return [e["name"] for e in json.loads(raw)["eras"]]


def _install(workbook_client, patch_sheets_client, workbook: str) -> None:
    tabs, names = WORKBOOKS[workbook]
    patch_sheets_client(workbook_client(tabs, tab_names=names))


@pytest.mark.parametrize("sequence", SEQUENCES)
@pytest.mark.parametrize("gid", ["100", "200", "400", "999"])
@pytest.mark.parametrize("workbook", WORKBOOKS)
async def test_every_url_is_answered_from_cache_only_with_its_own_fresh_parse(
    workbook_client, patch_sheets_client, workbook, gid, sequence
):
    _install(workbook_client, patch_sheets_client, workbook)
    urls = {"plain": URL, "gid": f"{URL}#gid={gid}"}
    for step in sequence:
        await async_fetch_and_parse(urls[step])
    for url in urls.values():
        fresh = await async_fetch_and_parse(url, use_cache=False, write_cache=False)
        cached = get_cached_parsed_bytes(url)
        assert cached is None or _eras(cached[0]) == [e.name for e in fresh.eras], url


@pytest.mark.parametrize(("workbook", "gid"), [("named Unreleased tab", "100"), ("named Unreleased tab", "400"),
                                               ("content tab", "200"), ("no Unreleased tab", "999")])
async def test_a_gid_that_resolves_to_the_tracker_shares_its_entry(
    workbook_client, patch_sheets_client, workbook, gid
):
    _install(workbook_client, patch_sheets_client, workbook)
    await async_fetch_and_parse(f"{URL}#gid={gid}")
    shared = get_cached_parsed_bytes(URL)
    assert shared is not None
    assert get_cached_parsed_bytes(f"{URL}#gid={gid}")[:2] == shared[:2]


async def test_a_tab_not_proven_the_tracker_gets_its_own_entry(workbook_client, patch_sheets_client):
    _install(workbook_client, patch_sheets_client, "no Unreleased tab")
    await async_fetch_and_parse(f"{URL}#gid=400")
    assert get_cached_parsed_bytes(URL) is None
    assert _eras(get_cached_parsed_bytes(f"{URL}?gid=400")[0]) == ["Recently Added"]


def test_a_gid_open_of_a_stale_tracker_never_rewrites_the_plain_entry(
    api_client, workbook_client, patch_sheets_client
):
    _install(workbook_client, patch_sheets_client, "no Unreleased tab")
    plain = _eras(api_client.post("/sheet", json={"url": URL}).content)
    key = fetcher._cache_key(fetcher._normalize_url(URL))
    meta_path = fetcher.CACHE_DIR / f"{key}.meta.json"
    meta = json.loads(meta_path.read_text())
    meta["parsed_timestamp"] = time.time() - 25 * 3600  # stale, past the collapse guard's window
    meta_path.write_text(json.dumps(meta))
    side = api_client.post("/sheet", json={"url": f"{URL}#gid=400"})
    assert _eras(side.content) == ["Recently Added"]
    assert _eras(api_client.post("/sheet", json={"url": URL}).content) == plain


def test_a_request_key_separates_trackers_and_gids_but_not_spellings():
    other = URL.replace("SYNTH123", "SYNTH456")
    keys = {request_key(URL), request_key(other), request_key(f"{URL}#gid=5"), request_key(f"{other}#gid=5")}
    assert len(keys) == 4
    assert request_key(URL.replace("htmlview", "edit") + "?gid=5#gid=5") == request_key(f"{URL}#gid=5")
    assert request_key(URL + "#") == URL
    assert request_key(f"{URL}#gid=6") != request_key(f"{URL}#gid=5")


def _listed():
    return fetcher._read_meta(fetcher._cache_key(URL)).get("gids")


def test_routing_lists_each_proven_gid_unlists_a_disproved_one_and_keeps_the_last_32():
    listed = _listed
    fetcher._route_gid(URL, "1", to_tracker=False)
    assert listed() is None  # nothing to unlist writes nothing
    fetcher._route_gid(URL, "1", to_tracker=True)
    fetcher._route_gid(URL, "2", to_tracker=True)
    assert listed() == ["1", "2"]
    fetcher._route_gid(URL, "1", to_tracker=False)
    assert listed() == ["2"]
    for gid in range(40):
        fetcher._route_gid(URL, str(gid), to_tracker=True)
    assert listed() == [str(g) for g in range(8, 40)]


def test_routing_rewrites_the_meta_only_when_it_changes():
    def inode():
        return (fetcher.CACHE_DIR / f"{fetcher._cache_key(URL)}.meta.json").stat().st_ino

    fetcher._route_gid(URL, None, to_tracker=True, tabs={"1", "2"})
    first = inode()
    fetcher._route_gid(URL, None, to_tracker=True, tabs={"2", "1"})
    assert inode() == first
    fetcher._route_gid(URL, "1", to_tracker=True, tabs={"1", "2"})
    assert inode() != first


def test_a_gid_longer_than_google_mints_is_no_gid():
    long = f"{URL}#gid={'9' * 11}"
    assert fetcher._extract_gid_from_url(long) is None
    assert request_key(long) == request_key(URL)


async def test_a_gid_no_tab_has_reads_the_tracker_and_is_never_listed(workbook_client, patch_sheets_client):
    _install(workbook_client, patch_sheets_client, "named Unreleased tab")
    await async_fetch_and_parse(f"{URL}#gid=100")
    for fake in ("777", "778"):
        await async_fetch_and_parse(f"{URL}#gid={fake}")
        assert get_cached_parsed_bytes(f"{URL}#gid={fake}")[:2] == get_cached_parsed_bytes(URL)[:2]
    assert _listed() == ["100"]


async def test_a_side_tab_that_failed_once_is_not_listed_as_the_tracker(workbook_client, patch_sheets_client):
    tabs, names = WORKBOOKS["no Unreleased tab"]
    patch_sheets_client(workbook_client(tabs, tab_names=names, fail_gids={"400"}))
    await async_fetch_and_parse(f"{URL}#gid=400")
    patch_sheets_client(workbook_client(tabs, tab_names=names))
    side = await async_fetch_and_parse(f"{URL}#gid=400")
    assert [e.name for e in side.eras] == ["Recently Added"]


async def test_a_failed_tab_listing_keeps_the_routing_and_stores_nothing(
    workbook_client, patch_sheets_client, monkeypatch, caplog
):
    _install(workbook_client, patch_sheets_client, "named Unreleased tab")
    await async_fetch_and_parse(f"{URL}#gid=100")
    before = get_cached_parsed_bytes(URL)

    async def unreachable(*args, **kwargs):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(fetcher, "_fetch_base_html", unreachable)
    with caplog.at_level(logging.WARNING, logger="leaksheet.fetcher"):
        await async_fetch_and_parse(f"{URL}#gid=100", use_cache=False, write_cache=True)
    assert _listed() == ["100"]
    assert get_cached_parsed_bytes(URL)[:2] == before[:2]
    assert any("tab listing" in r.getMessage() for r in caplog.records)


async def test_a_gid_proven_the_tracker_leaves_no_stale_own_entry(workbook_client, patch_sheets_client):
    _install(workbook_client, patch_sheets_client, "no Unreleased tab")
    await async_fetch_and_parse(f"{URL}#gid=400")
    patch_sheets_client(workbook_client({"100": SIDE, "400": MAIN}, tab_names={"100": "Songs", "400": "Unreleased"}))
    await async_fetch_and_parse(f"{URL}#gid=400", use_cache=False, write_cache=True)
    fetcher.drop_cached_entry(URL)  # the tracker's entry goes, and its listing with it
    assert get_cached_parsed_bytes(f"{URL}#gid=400") is None


async def test_an_own_tab_parse_never_touches_the_trackers_cover_slots(workbook_client, patch_sheets_client):
    cell = "<td>(2018) (SynthWave forms the group)</td><td></td>"
    assert cell in MAIN

    def with_cover(token: str) -> str:
        img = f'<td><img src="https://docs.google.com/sheets-images-rt/{token}=w340-h339"></td>'
        return MAIN.replace(cell, "<td>(2018) (SynthWave forms the group)</td>" + img, 1)

    tabs = {"100": with_cover("TRACKERPIC"), "400": with_cover("SIDEPIC")}
    patch_sheets_client(workbook_client(tabs, tab_names={"100": "Songs", "400": "Artist B"}))
    await async_fetch_and_parse(URL)
    slot = fetcher._era_art_base(URL, "Debut Era")
    before = fetcher.read_art_pointer(slot)
    side = await async_fetch_and_parse(f"{URL}#gid=400")
    assert fetcher.read_art_pointer(slot) == before
    assert not side.eras[0].art_url.startswith(slot)


async def test_a_gid_no_tab_has_gets_no_own_entry_when_google_answers_it(patch_sheets_client):
    tabs, names = WORKBOOKS["no Unreleased tab"]
    inner = make_workbook_handler(tabs, tab_names=names).handler

    def first_tab_for_unknown(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("gid") not in (None, *tabs):
            request = httpx.Request(request.method, request.url.copy_set_param("gid", "100"))
        return inner(request)

    transport = httpx.MockTransport(first_tab_for_unknown)
    patch_sheets_client(httpx.AsyncClient(transport=transport, follow_redirects=True))
    await async_fetch_and_parse(f"{URL}#gid=777")
    own = fetcher.CACHE_DIR / f"{fetcher._cache_key(fetcher._gid_entry_url(URL, '777'))}.parsed.json"
    assert not own.exists()
    assert get_cached_parsed_bytes(f"{URL}#gid=777")[:2] == get_cached_parsed_bytes(URL)[:2]


async def test_a_fallback_reread_of_the_requested_tab_is_that_tab_alone(workbook_client, patch_sheets_client):
    tabs = {"100": read_synthetic("hub_tab"), "200": MISC}
    patch_sheets_client(workbook_client(tabs, tab_names={"100": "Main", "200": "Misc"}))
    side = await async_fetch_and_parse(f"{URL}#gid=100")
    assert side._art_namespace == fetcher._gid_entry_url(URL, "100")

    def parsed(url: str) -> Path:
        return fetcher.CACHE_DIR / f"{fetcher._cache_key(url)}.parsed.json"

    assert parsed(fetcher._gid_entry_url(URL, "100")).exists()
    assert not parsed(URL).exists()
    assert not _listed()


async def test_a_cached_answer_is_served_without_a_fetch_until_it_expires(patch_sheets_client):
    tabs, names = WORKBOOKS["no Unreleased tab"]
    inner = make_workbook_handler(tabs, tab_names=names).handler
    requests: list[httpx.Request] = []

    def counting(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return inner(request)

    patch_sheets_client(httpx.AsyncClient(transport=httpx.MockTransport(counting), follow_redirects=True))
    urls = (URL, f"{URL}#gid=400")
    for url in urls:
        await async_fetch_and_parse(url)
    requests.clear()
    for url in urls:
        await async_fetch_and_parse(url)
    assert requests == []
    await async_fetch_and_parse(urls[1], cache_ttl=1e-9)
    assert requests
