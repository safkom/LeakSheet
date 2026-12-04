"""Sheet bodies are read with a decoded-size cap, so a hostile host can't
stream or gzip-bomb a worker out of memory."""
import gzip

import httpx
import pytest

from leaksheet import fetcher


async def test_a_body_over_the_cap_is_refused(monkeypatch):
    monkeypatch.setattr(fetcher, "_MAX_SHEET_BYTES", 1000)
    bomb = gzip.compress(b"a" * 100_000)  # ~200 bytes on the wire
    transport = httpx.MockTransport(
        lambda r: httpx.Response(200, content=bomb, headers={"content-encoding": "gzip"})
    )
    async with httpx.AsyncClient(transport=transport) as client:
        # An httpx error, so a tab loop skips this one tab; the base-page
        # path maps it to NetworkError like any other upstream failure.
        with pytest.raises(fetcher.ResponseTooLarge):
            await fetcher._get_capped(client, "https://example.com/")


async def test_a_body_under_the_cap_reads_normally():
    transport = httpx.MockTransport(
        lambda r: httpx.Response(200, content=gzip.compress(b"<table>ok"), headers={"content-encoding": "gzip"})
    )
    async with httpx.AsyncClient(transport=transport) as client:
        r = await fetcher._get_capped(client, "https://example.com/")
    assert r.status_code == 200
    assert r.text == "<table>ok"
    r.raise_for_status()


@pytest.mark.parametrize("exc", [httpx.ReadError("x"), httpx.RemoteProtocolError("x"), httpx.DecodingError("x")])
def test_every_upstream_failure_is_a_network_error(exc):
    # These used to escape unmapped and surface as a 500 "Internal error".
    with pytest.raises(fetcher.NetworkError):
        fetcher._raise_fetch_error(exc, "https://example.com/")


@pytest.mark.parametrize(("status", "error"), [
    (404, fetcher.SourceGoneError),
    (410, fetcher.SourceGoneError),
    (403, fetcher.AccessDeniedError),
    (429, fetcher.NetworkError),
    (500, fetcher.NetworkError),
    (502, fetcher.NetworkError),
    (503, fetcher.NetworkError),
])
async def test_only_a_definitive_base_page_answer_means_the_source_is_gone(monkeypatch, status, error):
    """A background revalidation deletes the cached entry on SourceGoneError and
    AccessDeniedError, so a throttle or an outage must never map to either."""
    transport = httpx.MockTransport(lambda r: httpx.Response(status))
    client = httpx.AsyncClient(transport=transport)
    monkeypatch.setattr(fetcher, "_get_sheets_client", lambda: client)
    with pytest.raises(error):
        await fetcher.async_fetch_and_parse(
            "https://docs.google.com/spreadsheets/d/SHEETABC/htmlview", use_cache=False
        )
    await client.aclose()


SHEET = "https://docs.google.com/spreadsheets/d/SHEETABC/htmlview"
SIGN_IN = "https://accounts.google.com/ServiceLogin?continue=https%3A%2F%2Fdocs.google.com%2F"


def _signed_out_client() -> httpx.AsyncClient:
    """The shape Google gives a private sheet: a redirect to a 200 sign-in page."""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "accounts.google.com":
            return httpx.Response(200, html="<html><body>Sign in</body></html>")
        return httpx.Response(302, headers={"location": SIGN_IN})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)


async def test_get_capped_reports_where_the_redirect_chain_ended():
    async with _signed_out_client() as client:
        r = await fetcher._get_capped(client, SHEET)
    assert r.status_code == 200
    assert r.url.host == "accounts.google.com"


@pytest.mark.parametrize("fetch", ["async_fetch_and_parse", "async_fetch_sheet_html"])
async def test_a_private_google_sheet_is_access_denied(monkeypatch, fetch):
    """Google answers a private sheet with a redirect to the sign-in page, which
    comes back as an ordinary 200 with no table. Left unmapped it parsed as
    NoTablesError, which a background revalidation treats as transient."""
    client = _signed_out_client()
    monkeypatch.setattr(fetcher, "_get_sheets_client", lambda: client)
    fetch_fn = getattr(fetcher, fetch)
    with pytest.raises(fetcher.AccessDeniedError):
        await fetch_fn(SHEET, use_cache=False)
    await client.aclose()


@pytest.mark.parametrize("fetch", ["async_fetch_and_parse", "async_fetch_sheet_html"])
async def test_a_sign_in_redirect_from_a_mirror_is_not_access_denied(monkeypatch, fetch):
    from leaksheet.config import register_tracker_hosts

    register_tracker_hosts(["https://mirror.example/"])
    client = _signed_out_client()
    monkeypatch.setattr(fetcher, "_get_sheets_client", lambda: client)
    # NoTablesError: the fetch ran and found nothing, rather than being refused up front.
    fetch_fn = getattr(fetcher, fetch)
    with pytest.raises(fetcher.NoTablesError):
        await fetch_fn("https://mirror.example/tracker", use_cache=False)
    await client.aclose()


def test_a_disallowed_host_is_not_a_gone_source():
    assert not issubclass(fetcher.InvalidURLError, fetcher.SourceGoneError)


async def test_concurrent_unknown_hosts_share_one_feed_refresh(monkeypatch):
    import asyncio

    calls = []

    async def slow_fetch():
        calls.append(1)
        await asyncio.sleep(0.05)
        return []

    monkeypatch.setattr(fetcher, "fetch_artistgrid_entries", slow_fetch)
    monkeypatch.setattr(fetcher, "tracker_hosts_are_stale", lambda: True)
    monkeypatch.setattr(fetcher, "_host_refresh", None)
    await asyncio.gather(*(fetcher._refresh_tracker_hosts() for _ in range(5)))
    assert calls == [1]


@pytest.mark.parametrize("url,expected", [
    ("https://h:80/x", "https://h:80/x"),     # 80 is not https's default
    ("http://h:443/x", "http://h:443/x"),
    ("http://H:80/x", "http://h/x"),
    ("https://[::1]:8080/x", "https://[::1]:8080/x"),
])
def test_only_the_schemes_own_default_port_is_dropped(url, expected):
    assert fetcher._normalize_url(url) == expected


BASE_WITH_TABS = '<a href="#gid=1">A</a><a href="#gid=2">B</a>'


def _tab_client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _refuse(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("refused", request=request)


@pytest.mark.parametrize(
    "handler",
    [
        lambda r: httpx.Response(429),
        lambda r: httpx.Response(503),
        _refuse,
        # One tab answered without a table, the other never answered: still unknown.
        lambda r: httpx.Response(200, html="<p>empty</p>") if "gid=1" in str(r.url) else httpx.Response(429),
    ],
    ids=["429", "503", "transport", "mixed"],
)
async def test_tabs_that_failed_upstream_are_a_network_error_not_an_empty_sheet(handler):
    """An outage must reach the client as a 503, which keeps its cached copy; a 404 hides it."""
    async with _tab_client(handler) as client:
        with pytest.raises(fetcher.NetworkError):
            await fetcher._first_tab_with_table(client, SHEET, BASE_WITH_TABS, "T", timeout=5, use_cache=False)


async def test_tabs_that_all_answered_without_a_table_are_no_tables():
    async with _tab_client(lambda r: httpx.Response(200, html="<p>empty</p>")) as client:
        with pytest.raises(fetcher.NoTablesError):
            await fetcher._first_tab_with_table(client, SHEET, BASE_WITH_TABS, "T", timeout=5, use_cache=False)


def _too_large(request: httpx.Request) -> httpx.Response:
    raise fetcher.ResponseTooLarge("too big")


@pytest.mark.parametrize(
    "handler",
    [lambda r: httpx.Response(403), lambda r: httpx.Response(404), _too_large],
    ids=["403", "404", "oversized"],
)
async def test_tabs_that_answered_with_a_refusal_are_still_no_tables(handler):
    async with _tab_client(handler) as client:
        with pytest.raises(fetcher.NoTablesError):
            await fetcher._first_tab_with_table(client, SHEET, BASE_WITH_TABS, "T", timeout=5, use_cache=False)


async def test_a_table_in_a_later_tab_is_returned_after_an_earlier_tab_failed():
    def handler(r):
        return httpx.Response(429) if "gid=1" in str(r.url) else httpx.Response(200, html="<table><tr><td>x</td></tr></table>")

    async with _tab_client(handler) as client:
        html, _ = await fetcher._first_tab_with_table(client, SHEET, BASE_WITH_TABS, "T", timeout=5, use_cache=False)
    assert "<table>" in html


TABLE_PAGE = "<table><tr><td>x</td></tr></table>"


async def _first_table(handler, base_html=BASE_WITH_TABS, url=SHEET):
    async with _tab_client(handler) as client:
        return await fetcher._first_tab_with_table(client, url, base_html, "T", timeout=5, use_cache=False)


async def test_a_base_page_naming_no_tab_is_probed_as_gid_zero():
    seen = []

    def handler(r):
        seen.append(str(r.url))
        return httpx.Response(200, html=TABLE_PAGE)

    await _first_table(handler, base_html="<p>no tabs</p>")
    assert seen == [f"{SHEET}/sheet?headers=true&gid=0"]


async def test_the_switchers_own_page_paths_are_probed_when_no_gid_is_listed():
    seen = []

    def handler(r):
        seen.append(str(r.url))
        return httpx.Response(200, html=TABLE_PAGE)

    base = 'items.push({name: "A", pageUrl: "sub/77.html"});'
    await _first_table(handler, base_html=base, url="https://tracker.example/")
    assert seen == ["https://tracker.example/sub/77.html"]


async def test_every_probe_carries_the_request_timeout():
    seen = []

    def handler(r):
        seen.append(r.extensions["timeout"])
        return httpx.Response(200, html=TABLE_PAGE)

    # The client's own default differs, so only an explicit per-request timeout shows.
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=99) as client:
        await fetcher._first_tab_with_table(client, SHEET, BASE_WITH_TABS, "T", timeout=5, use_cache=False)
    assert seen == [{"connect": 5, "read": 5, "write": 5, "pool": 5}]


@pytest.mark.parametrize("status", [429, 500, 599])
async def test_an_upstream_outage_status_is_a_network_error_naming_it(status):
    with pytest.raises(fetcher.NetworkError) as raised:
        await _first_table(lambda r: httpx.Response(status))
    assert str(raised.value) == f"Could not load every tab of {SHEET}: HTTP {status}"


async def test_a_client_error_status_is_not_an_outage():
    with pytest.raises(fetcher.NoTablesError):
        await _first_table(lambda r: httpx.Response(499))


async def test_no_tables_names_the_tabs_tried_and_the_last_error():
    with pytest.raises(fetcher.NoTablesError) as raised:
        await _first_table(lambda r: httpx.Response(200, html="<p>empty</p>"))
    assert str(raised.value) == (
        f"No valid sheet data found at {SHEET}. Tried GIDs: ['1', '2']. Last error: None"
    )


async def test_an_oversized_tab_is_the_last_error_reported():
    with pytest.raises(fetcher.NoTablesError, match=r"Last error: too big$"):
        await _first_table(_too_large)
