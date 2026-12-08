"""_ip_is_public refuses every non-global address, however an IPv6 form wraps an IPv4 one."""

from __future__ import annotations

import asyncio
import ipaddress
from unittest import mock

import httpx
from fastapi.testclient import TestClient
from hypothesis import example, given
from hypothesis import strategies as st

from leaksheet import config, fetcher, streaming
from leaksheet.api import app
from leaksheet.fetcher import InvalidURLError, _assert_sheet_host_allowed, _normalize_url
from leaksheet.streaming import PublicOnlyAsyncTransport, _ip_is_public

_V4_BLOCKED = [
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12",
    "192.0.2.0/24", "192.168.0.0/16", "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24",
    "224.0.0.0/4", "240.0.0.0/4",
]
_V6_BLOCKED = ["::/128", "::1/128", "fe80::/10", "fec0::/10", "fc00::/7", "ff00::/8", "2001:db8::/32"]
_GLOBAL = ["8.8.8.8", "1.1.1.1", "93.184.216.34", "151.101.1.69", "2606:4700:4700::1111", "2001:4860:4860::8888"]


def _blocked_v4():
    return st.sampled_from(_V4_BLOCKED).flatmap(lambda net: st.ip_addresses(v=4, network=net))


def _wrapped(v4: ipaddress.IPv4Address) -> list[str]:
    n = int(v4)
    return [f"::ffff:{v4}", str(ipaddress.IPv6Address(n)), str(ipaddress.IPv6Address(int(ipaddress.IPv6Address("64:ff9b::")) + n))]


@given(_blocked_v4() | st.sampled_from(_V6_BLOCKED).flatmap(lambda net: st.ip_addresses(v=6, network=net)))
def test_non_global_addresses_are_refused(ip):
    assert not _ip_is_public(str(ip))


@given(_blocked_v4())
def test_ipv6_forms_of_a_blocked_ipv4_are_refused(v4):
    for form in _wrapped(v4):
        assert not _ip_is_public(form), form


@given(st.sampled_from(_GLOBAL))
def test_known_global_addresses_are_allowed(ip):
    assert _ip_is_public(ip)
    if ":" not in ip:
        assert all(_ip_is_public(form) for form in _wrapped(ipaddress.IPv4Address(ip)))


# ---------------------------------------------------------------------------
# A redirect chain with a non-global hop at any position never connects to that hop
# ---------------------------------------------------------------------------

_PUBLIC_V4 = st.sampled_from(["8.8.8.8", "1.1.1.1", "93.184.216.34", "151.101.1.69"])
_BLOCKED_ANY = _blocked_v4().map(str) | st.sampled_from(_V6_BLOCKED).flatmap(lambda net: st.ip_addresses(v=6, network=net)).map(str)
_WRAPPED_BLOCKED = _blocked_v4().flatmap(lambda v4: st.sampled_from(_wrapped(v4)))


@st.composite
def _hop(draw):
    """(host as written in the Location, resolved addresses, is_public)."""
    kind = draw(st.sampled_from(["name", "v4", "v6"]))
    if kind == "name":
        addrs = draw(st.lists(_PUBLIC_V4 | _BLOCKED_ANY | _WRAPPED_BLOCKED, min_size=1, max_size=3))
        return f"h{draw(st.integers(0, 99))}.example", addrs, all(_ip_is_public(a) for a in addrs)
    ip = draw(_PUBLIC_V4 | _BLOCKED_ANY | _WRAPPED_BLOCKED | st.just("2606:4700:4700::1111"))
    host = f"[{ip}]" if ":" in ip else ip
    return host, [ip], _ip_is_public(ip)


async def _walk(hops):
    dns = {host: addrs for host, addrs, _ in hops if not host[0].isdigit() and host[0] != "["}
    sent: list[str] = []

    async def fake_getaddrinfo(host, port):
        return [(2, 1, 6, "", (a, 0)) for a in dns[host]]

    async def fake_send(self, request):
        host = request.url.host
        sent.append(host)
        step = len(sent)
        if step >= len(hops):
            return httpx.Response(200, request=request)
        nxt = hops[step][0]
        return httpx.Response(302, headers={"Location": f"https://{nxt}/x"}, request=request)

    first = hops[0][0]
    with (
        mock.patch.object(streaming, "_getaddrinfo", fake_getaddrinfo),
        mock.patch.object(httpx.AsyncHTTPTransport, "handle_async_request", fake_send),
    ):
        async with httpx.AsyncClient(transport=PublicOnlyAsyncTransport(), follow_redirects=True) as client:
            try:
                await client.get(f"https://{first}/x")
            except httpx.ConnectError:
                return sent, True
    return sent, False


@given(st.lists(_hop(), min_size=1, max_size=5))
@example([("a.example", ["8.8.8.8"], True), ("169.254.169.254", ["169.254.169.254"], False)])
@example([("a.example", ["8.8.8.8", "10.0.0.1"], False)])
@example([("a.example", ["8.8.8.8"], True), ("[::ffff:127.0.0.1]", ["::ffff:127.0.0.1"], False)])
def test_a_non_global_hop_is_refused_before_it_connects(hops):
    # One DNS answer per name: a repeated name would share one address list.
    hops = [(f"h{i}.example" if h.endswith(".example") else h, a, p) for i, (h, a, p) in enumerate(hops)]
    sent, refused = asyncio.run(_walk(hops))
    bad = next((i for i, (_, _, public) in enumerate(hops) if not public), None)
    if bad is None:
        assert not refused and len(sent) == len(hops)
    else:
        assert refused
        assert len(sent) == bad  # the first non-public hop never reaches the socket


# ---------------------------------------------------------------------------
# /sheet connects only to allowlisted hosts, whatever the URL's spelling
# ---------------------------------------------------------------------------

_SEED = config._SHEET_HOST_SEED
_LABEL = st.from_regex(r"[a-z][a-z0-9-]{0,10}", fullmatch=True)
_EVIL = st.builds(lambda a, b: f"{a}.{b}.example", _LABEL, _LABEL)
_HOSTS = st.one_of(
    _EVIL,
    _blocked_v4().map(str),
    st.sampled_from(["[::1]", "[::ffff:169.254.169.254]", "[fe80::1]", "2130706433", "0x7f.0.0.1", "0177.0.0.1", "localhost"]),
    st.sampled_from(sorted(_SEED)).flatmap(lambda h: st.sampled_from([h, h.upper(), f"x.{h}", f"{h}.", f"{h}.evil.example", f"evil.example/{h}"])),
)
_DECOR = st.sampled_from(["{}", "me@{}", "{}:443", "{}:8080", "{}?x=1", "{}#frag", "{}\\@evil.example", "evil.example\\@{}",
                          "docs.google.com@{}", "docs.google.com:pw@{}", "{}#@docs.google.com", "{}%2f@docs.google.com"])


def _no_refresh():
    async def noop():
        config.register_tracker_hosts([])

    return mock.patch.object(fetcher, "_refresh_tracker_hosts", noop)


@given(_HOSTS, _DECOR, st.sampled_from(["http", "https", "HTTPS"]))
@example("169.254.169.254", "{}", "http")
@example("docs.google.com", "evil.example\\@{}", "https")
@example("evil.example", "docs.google.com@{}", "https")
def test_sheet_fetch_host_is_always_an_allowlisted_one(host, decor, scheme):
    raw = f"{scheme}://{decor.format(host)}/spreadsheets/d/abcdefghij/htmlview"
    try:
        url = _normalize_url(raw)
        httpx_host = httpx.URL(url).host.lower()
    except (InvalidURLError, httpx.InvalidURL):
        return
    with _no_refresh():
        try:
            asyncio.run(_assert_sheet_host_allowed(url))
        except InvalidURLError:
            return
    # Admitted: the host httpx will connect to is one the allowlist names.
    assert httpx_host in _SEED, (raw, url)


_client = TestClient(app, raise_server_exceptions=False)


@given(_EVIL | _blocked_v4().map(str), st.sampled_from(["http", "https"]))
def test_sheet_endpoint_answers_400_for_an_unlisted_host(host, scheme):
    with _no_refresh():
        r = _client.post("/sheet", json={"url": f"{scheme}://{host}/spreadsheets/d/abcdefghij/htmlview", "use_cache": False})
    assert r.status_code == 400


@given(st.lists(_EVIL, min_size=1, max_size=3, unique=True), st.integers(0, 9))
def test_off_allowlist_tab_url_is_never_followed(evil_hosts, n):
    base = "https://docs.google.com/spreadsheets/d/SHEET/htmlview"
    for host in evil_hosts:
        for path in (f"https://{host}/{n}.html", f"https://me@{host}/{n}.html", f"//{host}/{n}.html"):
            url = fetcher._build_sheet_html_url(base, str(n), {str(n): path})
            assert httpx.URL(url).host == "docs.google.com", (path, url)
