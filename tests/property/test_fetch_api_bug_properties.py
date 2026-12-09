"""Properties for bug classes in the HTTP layer and the stream resolver: limiter, admin token, client input, hosts, covers."""

from __future__ import annotations

import asyncio
import io
import itertools
import os
import threading
import time as real_time
from types import SimpleNamespace
from unittest import mock

import httpx
from fastapi.testclient import TestClient
from hypothesis import example, given
from hypothesis import strategies as st
from PIL import Image, ImageDraw

import leaksheet.api as api
from leaksheet import fetcher
from leaksheet.api import _client_ip, _admin_token_ok, _parse_content_length, _plan_synthesized_range, app
from leaksheet.models import Artist, Era, Section, Song, SongVersion
from leaksheet.streaming import (
    _KRAKEN_CDN_AUDIO_PATTERN,
    ALLOWED_STREAM_HOSTS,
    resolve_stream_url,
)

_client = TestClient(app, raise_server_exceptions=False)


def _scope(path="/sheet", ip="10.0.0.1", headers=()):
    return {"type": "http", "path": path, "client": (ip, 1234), "headers": list(headers)}


# ---------------------------------------------------------------------------
# Rate limiter: a bucket admits at most its budget per window, and refuses only when it is spent
# ---------------------------------------------------------------------------

_PATHS = ["/sheet", "/stream", "/metadata", "/image-proxy", "/health", "/trackers"]
_EVENT = st.tuples(st.integers(0, 90), st.sampled_from(["10.0.0.1", "10.0.0.2", "unknown"]), st.sampled_from(_PATHS))


def _fake_clock(state):
    return mock.patch.object(api, "time", mock.Mock(wraps=real_time, **{"monotonic.side_effect": lambda: state["now"]}))


@given(st.lists(_EVENT, max_size=40), st.integers(1, 6))
def test_limiter_admits_exactly_the_budget_per_bucket(events, limit):
    state = {"now": 1000.0}
    admitted: dict[tuple[str, bool], list[float]] = {}
    with (
        mock.patch.dict(os.environ, {"LEAKSHEET_RATE_LIMIT_PER_MIN": str(limit)}),
        mock.patch.object(api, "_rate_hits", {}),
        mock.patch.object(api, "_rate_last_prune", 0.0),
        _fake_clock(state),
    ):
        mw = api._RateLimitMiddleware(None)
        for dt, ip, path in events:
            state["now"] += dt
            refused = mw._should_limit(_scope(path, ip))
            if path not in ("/sheet", "/stream", "/metadata", "/image-proxy"):
                assert not refused  # cheap endpoints are never throttled
                continue
            image = path == "/image-proxy"
            budget = limit * api._IMAGE_RATE_LIMIT_MULTIPLIER if image else limit
            hits = admitted.setdefault((ip, image), [])
            live = [t for t in hits if t > state["now"] - api._RATE_LIMIT_WINDOW_S]
            assert refused == (len(live) >= budget)
            if not refused:
                hits.append(state["now"])
                assert len([t for t in hits if t > state["now"] - api._RATE_LIMIT_WINDOW_S]) <= budget


# ---------------------------------------------------------------------------
# X-Forwarded-For is trusted only by the declared hop count, counted from the right
# ---------------------------------------------------------------------------

_ADDR = st.from_regex(r"[0-9a-f.:]{1,12}", fullmatch=True)
_PAD = st.sampled_from(["", " ", "  "])


@given(st.lists(_ADDR, max_size=6), st.integers(-1, 4), _PAD, st.lists(_ADDR, max_size=3))
def test_forwarded_for_is_trusted_only_by_hop_count(chain, hops, pad, forged):
    header = f",{pad}".join(chain).encode()
    scope = _scope(ip="peer", headers=[(b"x-forwarded-for", header)])
    with mock.patch.dict(os.environ, {"LEAKSHEET_TRUSTED_PROXY_HOPS": str(hops)}):
        got = _client_ip(scope)
        if hops <= 0 or len(chain) < hops:
            assert got == "peer"
        else:
            assert got == chain[-hops]
            # Whatever a client put to the left of the trusted proxies' entries changes nothing.
            forged_scope = _scope(ip="peer", headers=[(b"x-forwarded-for", ",".join([*forged, *chain]).encode())])
            assert _client_ip(forged_scope) == chain[-hops]


@given(st.lists(_ADDR, max_size=4), st.sampled_from(["", "x", "1.5", "two", " "]))
def test_forwarded_for_is_ignored_unless_hops_is_a_positive_int(chain, hops):
    scope = _scope(ip="peer", headers=[(b"x-forwarded-for", ",".join(chain).encode())])
    with mock.patch.dict(os.environ, {"LEAKSHEET_TRUSTED_PROXY_HOPS": hops}):
        assert _client_ip(scope) == "peer"


# ---------------------------------------------------------------------------
# Admin token: only the exact token passes; wrong tokens of any bytes are throttled, never the right one
# ---------------------------------------------------------------------------

_TOKEN = st.text(st.characters(blacklist_categories=("Cs",), blacklist_characters="\0"), min_size=1, max_size=30)


@given(_TOKEN, st.binary(max_size=60))
@example("secret", b"secret")
@example("sécrét", "sécrét".encode("latin-1"))
def test_admin_token_ok_only_for_the_exact_bytes(expected, provided):
    with mock.patch.dict(os.environ, {"LEAKSHEET_ADMIN_TOKEN": expected}):
        scope = _scope(headers=[(b"x-admin-token", provided)])
        assert _admin_token_ok(scope) == (provided == expected.encode())


@given(st.binary(max_size=40))
def test_admin_endpoint_is_closed_when_no_token_is_configured(provided):
    with mock.patch.dict(os.environ, {"LEAKSHEET_ADMIN_TOKEN": ""}):
        assert not _admin_token_ok(_scope(headers=[(b"x-admin-token", provided)]))
        assert not _admin_token_ok(_scope())


@given(_TOKEN, st.lists(st.one_of(st.just(None), st.binary(max_size=30)), max_size=30))
def test_wrong_tokens_lock_themselves_out_but_never_the_right_one(token, attempts):
    right = token.encode()
    with (
        mock.patch.dict(os.environ, {"LEAKSHEET_ADMIN_TOKEN": token}),
        mock.patch.object(api, "_rate_hits", {}),
        mock.patch.object(api, "_rate_last_prune", 0.0),
    ):
        mw = api._RateLimitMiddleware(None)
        wrong = 0
        for attempt in attempts:
            if attempt is None:  # the operator, mid-attack
                assert not mw._should_limit(_scope("/cache/clear", headers=[(b"x-admin-token", right)]))
                continue
            headers = [(b"x-admin-token", attempt)] if attempt != right else []
            refused = mw._should_limit(_scope("/cache/clear", headers=headers))
            assert refused == (wrong >= api._ADMIN_RATE_LIMIT_PER_MIN)
            wrong += not refused


@given(st.binary(max_size=40).filter(lambda b: all(32 <= c < 127 or c >= 128 for c in b)))
def test_a_wrong_admin_token_over_http_is_401_or_429(provided):
    with mock.patch.dict(os.environ, {"LEAKSHEET_ADMIN_TOKEN": "s3cret-token"}), mock.patch.object(api, "_rate_hits", {}):
        r = _client.post("/cache/clear", headers={"X-Admin-Token": provided})
    if provided != b"s3cret-token":
        assert r.status_code in (401, 429)


# ---------------------------------------------------------------------------
# _entry_lock: concurrent read-modify-writes of one entry's meta lose no update
# ---------------------------------------------------------------------------

_KEYS = itertools.count()


@given(st.integers(2, 4), st.integers(3, 8))
def test_concurrent_meta_merges_lose_nothing(threads, writes):
    key = f"lockprop{next(_KEYS)}"
    errors: list[BaseException] = []

    def work(t: int) -> None:
        try:
            for n in range(writes):
                fetcher._write_meta(key, {f"t{t}n{n}": n})
        except BaseException as exc:
            errors.append(exc)

    pool = [threading.Thread(target=work, args=(t,)) for t in range(threads)]
    for th in pool:
        th.start()
    for th in pool:
        th.join(10)
    assert not errors
    assert set(fetcher._read_meta(key)) == {f"t{t}n{n}" for t in range(threads) for n in range(writes)}


# ---------------------------------------------------------------------------
# Range plans: a valid 206 inside the file, a 416, or the full 200
# ---------------------------------------------------------------------------

_DIGITS = st.integers(0, 10**12).map(str) | st.integers(1, 6000).map(lambda n: "9" * n)
_RANGE = st.one_of(
    st.builds(lambda a, b: f"bytes={a}-{b}", _DIGITS, _DIGITS | st.just("")),
    st.builds(lambda n: f"bytes=-{n}", _DIGITS),
    st.builds(lambda a, b, c: f"bytes={a}-{b},{c}-", _DIGITS, _DIGITS, _DIGITS),
    st.text(max_size=30),
    st.sampled_from(["bytes=", "bytes=-", "bytes=--1", "bytes=1-2-3", "items=0-1", "bytes= 0-1", "BYTES=0-1", "bytes=-0", "bytes=0-"]),
)


@given(st.none() | _RANGE, st.none() | st.integers(0, 10**13))
@example("bytes=-5", 0)
@example("bytes=-0", None)
@example("bytes=" + "9" * 5000 + "-", 10)
@example("bytes=-" + "9" * 5000, 10)
def test_every_range_plan_is_valid(header, total):
    plan = _plan_synthesized_range(header, total)
    assert plan.kind in ("full", "partial", "unsatisfiable")
    if plan.kind == "partial":
        assert total is not None
        assert 0 <= plan.start <= plan.end <= total - 1
    if plan.kind == "unsatisfiable":
        assert header is not None


@given(st.integers(1, 10**12), st.integers(0, 10**12), st.integers(0, 10**12))
def test_a_range_wholly_past_the_end_is_416_and_one_inside_is_206(total, a, b):
    plan = _plan_synthesized_range(f"bytes={a}-{max(a, b)}", total)
    assert (plan.kind == "unsatisfiable") == (a >= total)
    if a < total:
        assert (plan.kind, plan.start) == ("partial", a)
        assert plan.end == min(max(a, b), total - 1)


# ---------------------------------------------------------------------------
# Content-Length: a repeated header is one length, a conflicting or unreadable one is none
# ---------------------------------------------------------------------------


@given(st.integers(0, 10**12), st.integers(1, 4), st.sampled_from([", ", ",", " , "]))
def test_a_repeated_content_length_is_one_length(n, copies, sep):
    assert _parse_content_length(sep.join([str(n)] * copies)) == n


@given(st.integers(0, 10**12), st.integers(0, 10**12))
def test_conflicting_content_lengths_are_unreadable(a, b):
    if a != b:
        assert _parse_content_length(f"{a}, {b}") is None


@given(st.text(max_size=20))
@example("-5")
@example("1_000")
@example("+5")
def test_content_length_is_ascii_digits_or_none(raw):
    got = _parse_content_length(raw)
    parts = {p.strip() for p in raw.split(",") if p.strip()}
    assert got is None or (len(parts) == 1 and next(iter(parts)).isascii() and next(iter(parts)).isdigit())


# Every place that turns header text into a number: only ASCII digits count, never a sign,
# an underscore, another script's digits or a digit-like symbol ("²" is isdigit() but not int()).
_NUMERIC = st.text(st.sampled_from("0123456789-+_ ٣５²¹ⅷ"), min_size=1, max_size=8)


def _ascii_digits(text: str) -> bool:
    return text.isascii() and text.isdigit()


@given(
    st.integers(0, 10**12), st.integers(-3, 10**6), st.integers(1, 10**12), st.booleans(),
    st.sampled_from([None, "audio/mpeg"]), st.sampled_from([None, 'attachment; filename="a.mp3"']),
)
@example(7, 0, 100, True, None, None)  # a one-byte range: end == start
@example(10, 9, 100, True, "audio/mpeg", None)  # start > 0: the length is end - start + 1
def test_a_206_passthrough_states_the_length_of_the_range_it_forwards(start, span, total, ranged, ct, disposition):
    upstream = {"content-length": str(total)}  # pillows.su sends the total size on a 206
    expected = {"Accept-Ranges": "bytes", "Content-Length": str(total)}
    if ranged:
        upstream["content-range"] = expected["Content-Range"] = f"bytes {start}-{start + span}/{total}"
        if span >= 0:
            expected["Content-Length"] = str(span + 1)
    if ct:
        expected["Content-Type"] = ct
    if disposition:
        expected["Content-Disposition"] = disposition
    assert api._passthrough_206_headers(httpx.Response(206, headers=upstream), ct, disposition) == expected


@given(_NUMERIC, _NUMERIC)
@example("٣", "5")
@example("²", "²")
@example("0 ", "0")
@example("9" * 19, "9" * 20)  # the 19-digit cap: int64 offsets, never Python's 4300-digit limit
def test_every_numeric_header_reads_ascii_digits_only(a, b):
    assert _parse_content_length(a) is None or _ascii_digits(a.strip())
    assert (api._ascii_int(a) is not None) == (_ascii_digits(a) and len(a) <= 19)
    assert (api._ascii_int(b) is not None) == (_ascii_digits(b) and len(b) <= 19)
    channels = api._pillows_value(api._TAG_CHANNELS, a)
    assert channels == a or (_ascii_digits(a) and channels == int(a))
    for header in (f"bytes={a}-{b}", f"bytes={a}-", f"bytes=-{a}"):
        forwarded, start, _suffix = api._client_range(header)
        # The header is matched stripped, so a trailing blank after the digits is allowed.
        assert forwarded is None or (_ascii_digits(a.strip()) and start == (int(a) if "=-" not in header else 0))
    resp = httpx.Response(206, headers=[(b"content-range", f"bytes {a}-{b}/99".encode())])  # as upstream bytes
    length = api._passthrough_206_headers(resp, None, None).get("Content-Length")
    assert length is None or (_ascii_digits(a) and _ascii_digits(b))


# ---------------------------------------------------------------------------
# A malformed URL, port or host is a client error on every endpoint, never a 5xx
# ---------------------------------------------------------------------------

_HOSTS = st.sampled_from([
    "pillows.su", "www.pillows.su", "pixeldrain.com", "krakenfiles.com", "music.froste.lol", "imgur.gg",
    "drive.google.com", "docs.google.com", "i.imgur.com", "evil.example", "10.0.0.1",
])
_BAD_PORT = st.sampled_from(["99999", "65536", "abc", "-1", "1.5", "0x50", " 80", "８０８０"])
_BAD_HOST = st.one_of(
    _HOSTS.map(lambda h: f"[{h}"),
    _HOSTS.map(lambda h: f"{h}]"),
    st.sampled_from(["[", "]", "[::1", "[::1]x", "[:::]", "[fe80::1%25eth0", "", "@", ":", "::"]),
)
_BAD_AUTHORITY = _BAD_HOST | st.builds("{}:{}".format, _HOSTS, _BAD_PORT)
_PATH = st.sampled_from(["", "/", "/f/abc", "/u/abcdefgh", "/spreadsheets/d/abcdefghij/edit", "/x.png"])


@given(st.sampled_from(["http", "https", "HTTPS", ""]), _BAD_AUTHORITY, _PATH, st.sampled_from(["/sheet"]))
@example("https", "docs.google.com:99999", "/spreadsheets/d/abcdefghij/edit", "/sheet")
def test_sheet_rejects_a_malformed_url_with_400(scheme, authority, path, _endpoint):
    url = f"{scheme}://{authority}{path}" if scheme else f"{authority}{path}"
    with mock.patch.object(fetcher, "_refresh_tracker_hosts", mock.AsyncMock()):
        r = _client.post("/sheet", json={"url": url, "use_cache": False})
    assert r.status_code == 400, url


@given(st.sampled_from(["/stream", "/metadata"]), st.sampled_from(["http", "https", "HTTPS"]), _BAD_AUTHORITY, _PATH)
@example("/stream", "https", "pillows.su:99999", "/f/abc")
def test_stream_and_metadata_answer_4xx_to_a_malformed_url(endpoint, scheme, authority, path):
    r = _client.get(endpoint, params={"url": f"{scheme}://{authority}{path}"})
    assert 400 <= r.status_code < 500, (endpoint, r.status_code)


@given(st.sampled_from(["http", "https", "HTTPS"]), _BAD_HOST, _PATH)
def test_image_proxy_answers_4xx_to_a_malformed_host(scheme, authority, path):
    r = _client.get("/image-proxy", params={"url": f"{scheme}://{authority}{path}"})
    assert 400 <= r.status_code < 500


class _Unreachable:
    def build_request(self, method, url, headers=None):
        return SimpleNamespace(url=url)

    async def send(self, request, stream=False):
        raise httpx.ConnectError("refused", request=None)


@given(st.sampled_from(["i.imgur.com", "lh3.googleusercontent.com", "docs.google.com"]), _BAD_PORT, _PATH)
@example("i.imgur.com", "99999", "/x.png")
def test_image_proxy_answers_4xx_to_a_bad_port(host, port, path):
    with mock.patch.object(api, "_get_proxy_client", lambda: _Unreachable()):
        r = _client.get("/image-proxy", params={"url": f"https://{host}:{port}{path}"})
    assert 400 <= r.status_code < 500


@given(st.sampled_from(["i.imgur.com", "lh3.googleusercontent.com", "docs.google.com", "pillows.su"]), _BAD_PORT | st.just("0"))
def test_no_host_allowlist_admits_a_url_with_a_bad_port(host, port):
    from leaksheet.config import _IMAGE_ALLOWED_DOMAINS, _IMAGE_ALLOWED_PARENT_DOMAINS, _image_host_allowed, _is_allowed_domain

    url = f"https://{host}:{port}/x.png"
    assert not _image_host_allowed(url)
    assert not _is_allowed_domain(url, _IMAGE_ALLOWED_DOMAINS | {host}, _IMAGE_ALLOWED_PARENT_DOMAINS)


# ---------------------------------------------------------------------------
# Stream hosts: every spelling of an allowlisted host resolves to its canonical URL, whole id
# ---------------------------------------------------------------------------

_SCHEME = st.sampled_from(["http", "https", "HTTPS", "Http"])
_WWW = st.sampled_from(["", "www.", "WWW."])
_ID_ALPHA = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
_ID = st.text(_ID_ALPHA, min_size=1, max_size=40)
_HEX = st.text("0123456789abcdefABCDEF", min_size=1, max_size=40)
# Tails that start with a non-id character: the id ends there.
_TAIL = st.sampled_from(["", "/", "/extra", "?x=1", "#t=5", "&sa=D&source=editors&ust=1&usg=AOvVaw0", ".mp3", ")", ";x", " ", "\n", "&keep=me"])


def _case(s: str):
    return st.sampled_from([s, s.upper(), s.title()])


_LINKS = st.one_of(
    st.builds(
        lambda sc, www, host, f, i, t: (f"{sc}://{www}{host}/{f}/{i}{t}", f"https://api.pillows.su/api/get/{i}"),
        _SCHEME, _WWW, st.sampled_from(["pillows.su", "pillowcase.su", "plwcse.top"]).flatmap(_case), _case("f"), _ID, _TAIL,
    ),
    st.builds(
        lambda sc, www, host, f, i, t: (f"{sc}://{www}{host}/{f}/{i}{t}", f"https://imgur.gg/api/file/{i}"),
        _SCHEME, _WWW, st.sampled_from(["imgur.gg", "temp.imgur.gg"]).flatmap(_case), _case("f"), _ID, _TAIL,
    ),
    st.builds(
        lambda sc, host, s, i, t: (f"{sc}://{host}/{s}/{i}{t}", f"https://music.froste.lol/song/{i}/file"),
        _SCHEME, _case("music.froste.lol"), _case("song"), _HEX, _TAIL,
    ),
    st.builds(
        lambda sc, www, host, v, i, t: (f"{sc}://{www}{host}/{v}/{i}/file.html{t}", f"https://krakenfiles.com/view/{i}/file.html"),
        _SCHEME, _WWW, _case("krakenfiles.com"), _case("view"), _ID, _TAIL,
    ),
    st.builds(
        lambda sc, www, host, u, i, t: (f"{sc}://{www}{host}/{u}/{i}{t}", f"https://pixeldrain.com/api/file/{i}"),
        _SCHEME, _WWW, _case("pixeldrain.com"), _case("u"), st.text("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", min_size=1, max_size=12), _TAIL,
    ),
)


@given(_LINKS)
@example(("https://music.froste.lol/song/0123abcd&sa=D&ust=1", "https://music.froste.lol/song/0123abcd/file"))
@example(("https://www.krakenfiles.com/view/AbC123xyz/file.html", "https://krakenfiles.com/view/AbC123xyz/file.html"))
def test_every_host_spelling_resolves_to_the_canonical_url(case):
    link, canonical = case
    assert resolve_stream_url(link) == canonical


_DRIVE_ID = st.text(_ID_ALPHA, min_size=10, max_size=44)


@given(
    _DRIVE_ID,
    st.sampled_from(["drive.google.com", "DRIVE.google.com", "www.drive.google.com"]),
    st.sampled_from(["/file/d/{}/view", "/file/d/{}/view?usp=sharing", "/open?id={}", "/uc?id={}", "/uc?export=download&id={}", "/uc?id={}&export=download", "/open?usp=x&id={}"]),
    _SCHEME,
)
def test_every_drive_form_carries_the_whole_id(file_id, host, form, scheme):
    link = f"{scheme}://{host}{form.format(file_id)}"
    assert resolve_stream_url(link) == f"https://drive.google.com/uc?export=download&id={file_id}"


@given(_HEX, st.sampled_from("ghijklmnopqrstuvwxyz"), _TAIL)
def test_a_non_hex_id_never_resolves_to_its_hex_prefix(prefix, bad, tail):
    assert resolve_stream_url(f"https://music.froste.lol/song/{prefix}{bad}{tail}") is None


_ANY_LINK = st.one_of(
    st.text(max_size=60),
    st.builds("https://{}/{}".format, st.sampled_from(["pillows.su", "krakenfiles.com", "drive.google.com", "evil.example", "pixeldrain.com.evil.example"]), st.text(max_size=30)),
    _LINKS.map(lambda c: c[0]),
)


@given(_ANY_LINK)
def test_a_resolved_link_always_lands_on_an_allowlisted_https_host(link):
    resolved = resolve_stream_url(link)
    if resolved is not None:
        url = httpx.URL(resolved)
        assert url.scheme == "https"
        assert url.host in ALLOWED_STREAM_HOSTS


_SHARD = st.text("abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=8)


@given(_SHARD, st.sampled_from(["m4a", "mp3", "flac", "wav"]), st.sampled_from(["", ".evil.example", "@evil.example", "\\@evil.example", ":8443", "-x.example"]))
@example("hs3", "mp3", "")
def test_kraken_cdn_gate_admits_only_krakenfiles_shards(shard, ext, spoof):
    url = f"https://{shard}.krakenfiles.com{spoof}/uploads/2024/ab/music.{ext}"
    if _KRAKEN_CDN_AUDIO_PATTERN.match(url):
        assert httpx.URL(url).host.endswith(".krakenfiles.com")
    if not spoof:
        assert _KRAKEN_CDN_AUDIO_PATTERN.match(url)


# ---------------------------------------------------------------------------
# Era covers: over any sequence of warms of one picture, the stored width is the widest seen
# ---------------------------------------------------------------------------

_COVER_WIDTHS = (128, 300, 400, 900, 1280, 1600, 2400)
_TRACKERS = itertools.count()
_PICTURES: dict[int, bytes] = {}
_PAD = b"0" * (16 * 1024 * 1024)  # past the 15 MB resize cap: never storable


def _picture(width: int) -> bytes:
    if width not in _PICTURES:
        img = Image.new("RGB", (400, 400), (30, 30, 30))
        draw = ImageDraw.Draw(img)
        for i in range(5):
            x, y = (97 + i * 71) % 300, (53 + i * 131) % 300
            draw.ellipse((x, y, x + 100, y + 100), fill=((60 + i * 40) % 255, 200, 90))
        buf = io.BytesIO()
        img.resize((width, width)).save(buf, format="PNG")
        _PICTURES[width] = buf.getvalue()
    return _PICTURES[width]


class _Upstream:
    """Serves the cover for the one live token; every other token is Google's 403."""

    def __init__(self):
        self.live: dict[str, bytes] = {}

    def build_request(self, method, url, headers=None):
        return SimpleNamespace(url=url)

    async def send(self, request, stream=False):
        body = self.live.get(request.url)
        ok = body is not None

        class Resp:
            url = request.url
            status_code = 200 if ok else 403
            headers = {"content-type": "image/png" if ok else "text/html"}

            async def aiter_bytes(self):
                yield body or b""

            async def aclose(self):
                pass

        return Resp()


_WARM = st.one_of(
    st.tuples(st.just("alive"), st.sampled_from(_COVER_WIDTHS)),
    st.tuples(st.just("expired"), st.just(0)),
    st.tuples(st.just("oversize"), st.just(400)),
)


@given(st.lists(_WARM, min_size=1, max_size=5))
@example([("alive", 1600), ("alive", 128)])
@example([("alive", 400), ("expired", 0), ("alive", 128)])
@example([("alive", 400), ("oversize", 400)])
def test_the_stored_cover_is_never_narrower_than_the_widest_seen(steps):
    tracker = f"https://tracker-{next(_TRACKERS)}.example/"
    upstream = _Upstream()
    songs = [Song(base_name="Intro", versions=[SongVersion(name="Intro")])]
    key = api._image_cache_key(api._era_art_base(tracker, "Glass Era"), None)
    widest = 0
    with mock.patch.object(api, "_get_proxy_client", lambda: upstream):
        for n, (kind, width) in enumerate(steps):
            url = f"https://docs.google.com/sheets-images-rt/tok{n}=w340-h339"
            upstream.live = {}
            if kind == "alive":
                upstream.live[url] = _picture(width)
                widest = max(widest, min(width, 1600))
            elif kind == "oversize":
                upstream.live[url] = _picture(width) + _PAD
            artist = Artist(name="Moon Tape", slug="moon-tape", eras=[Era(name="Glass Era", art_url=url, sections=[Section(songs=songs)])])
            asyncio.run(api._warm_era_art(artist, tracker))
            stored = api._read_image_cache(key)
            if widest == 0:
                assert stored is None
            else:
                assert stored is not None
                assert Image.open(io.BytesIO(stored[0])).width == widest
