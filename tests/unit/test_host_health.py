"""Per-provider stream health: transitions, the shared file, and the recovery prober.

A dead provider made every play attempt wait out a connect timeout. Health is shared
through one file because the API runs several workers.
"""
from __future__ import annotations

import fcntl

import httpx
import pytest

from leaksheet import fetcher, host_health, streaming
from leaksheet.streaming import UpstreamStatusError

PILLOWS = "https://pillows.su/f/abc"
PILLOWS_2 = "https://pillows.su/f/def"


@pytest.fixture
def clock(monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(host_health.time, "time", lambda: now[0])
    return now


def test_provider_of_each_supported_link():
    assert host_health.provider_for("https://pillows.su/f/abc") == "pillows"
    assert host_health.provider_for("https://plwcse.top/f/abc") == "pillows"
    assert host_health.provider_for("https://www.krakenfiles.com/view/AbC/file.html") == "kraken"
    assert host_health.provider_for("https://music.froste.lol/song/abc123") == "froste"
    assert host_health.provider_for("https://imgur.gg/f/abc") == "imgur"
    assert host_health.provider_for("https://pixeldrain.com/u/abc") == "pixeldrain"
    assert host_health.provider_for("https://drive.google.com/file/d/abc/view") == "gdrive"
    assert host_health.provider_for("https://example.com/a.mp3") is None


def test_a_connect_failure_marks_the_provider_down_at_once(clock):
    host_health.record_failure("pillows", PILLOWS, hard=True, error="ConnectError")
    down = host_health.down("pillows")
    assert down is not None
    assert down["host"] == "pillows.su"


def test_soft_failures_need_three_across_two_links(clock):
    for _ in range(3):
        host_health.record_failure("pillows", PILLOWS, hard=False, error="HTTP 500")
    assert host_health.down("pillows") is None  # one bad file, not a dead host
    host_health.record_failure("pillows", PILLOWS_2, hard=False, error="HTTP 500")
    assert host_health.down("pillows") is not None


def test_old_soft_failures_expire(clock):
    host_health.record_failure("pillows", PILLOWS, hard=False, error="HTTP 500")
    host_health.record_failure("pillows", PILLOWS_2, hard=False, error="HTTP 500")
    clock[0] += 121
    host_health.record_failure("pillows", PILLOWS, hard=False, error="HTTP 500")
    assert host_health.down("pillows") is None


def test_a_success_marks_it_up(clock):
    host_health.record_failure("pillows", PILLOWS, hard=True, error="ConnectError")
    host_health.record_success("pillows")
    assert host_health.down("pillows") is None


def test_state_is_shared_through_the_file(clock, monkeypatch):
    host_health.record_failure("froste", "https://music.froste.lol/song/ab", hard=True, error="ConnectTimeout")
    monkeypatch.setattr(host_health, "_cache", None)  # what another worker sees: only the file
    assert host_health.down("froste") is not None
    assert (fetcher.CACHE_DIR / "host_health.json").exists()


def test_snapshot_lists_every_provider(clock):
    host_health.record_failure("froste", "https://music.froste.lol/song/ab", hard=True, error="ConnectTimeout")
    hosts = {h["provider"]: h for h in host_health.snapshot()}
    assert set(hosts) == set(host_health.PROVIDERS)
    assert hosts["froste"]["status"] == "down"
    assert hosts["froste"]["host"] == "music.froste.lol"
    assert hosts["pillows"]["status"] == "up"


class TestProber:
    async def test_probe_success_marks_up(self, clock, monkeypatch):
        host_health.record_failure("pillows", PILLOWS, hard=True, error="ConnectError")
        seen = []

        async def fake_stream_audio(url, *, range_header=None):
            seen.append((url, range_header))
            return httpx.Response(206)

        monkeypatch.setattr(host_health, "stream_audio", fake_stream_audio)
        await host_health.probe_once()
        assert host_health.down("pillows") is None
        assert seen == [("https://api.pillows.su/api/get/abc", "bytes=0-0")]

    async def test_a_404_means_the_host_answers(self, clock, monkeypatch):
        host_health.record_failure("pillows", PILLOWS, hard=True, error="ConnectError")

        async def gone(url, *, range_header=None):
            raise UpstreamStatusError(404)

        monkeypatch.setattr(host_health, "stream_audio", gone)
        await host_health.probe_once()
        assert host_health.down("pillows") is None

    async def test_a_gdrive_interstitial_means_the_host_answers(self, clock, monkeypatch):
        gd = "https://drive.google.com/file/d/abc123XYZ/view"
        host_health.record_failure("gdrive", gd, hard=True, error="ConnectError")

        async def interstitial(url, *, range_header=None):
            raise streaming.GdriveInterstitialError("html")

        monkeypatch.setattr(host_health, "stream_audio", interstitial)
        await host_health.probe_once()
        assert host_health.down("gdrive") is None

    async def test_one_crashing_probe_does_not_abort_the_round(self, clock, monkeypatch):
        host_health.record_failure("pillows", PILLOWS, hard=True, error="ConnectError")
        host_health.record_failure("imgur", "https://imgur.gg/f/abc", hard=True, error="ConnectError")

        async def answer(url, *, range_header=None):
            if "pillows" in url:
                raise RuntimeError("bug")
            return httpx.Response(206)

        monkeypatch.setattr(host_health, "stream_audio", answer)
        await host_health.probe_once()
        assert host_health.down("imgur") is None

    async def test_still_unreachable_stays_down(self, clock, monkeypatch):
        host_health.record_failure("pillows", PILLOWS, hard=True, error="ConnectError")

        async def dead(url, *, range_header=None):
            raise httpx.ConnectError("refused")

        monkeypatch.setattr(host_health, "stream_audio", dead)
        await host_health.probe_once()
        assert host_health.down("pillows") is not None

    async def test_one_broken_file_cannot_keep_a_healthy_host_down(self, clock, monkeypatch):
        # Down on soft failures across two links; the first link's file stays broken.
        for link in (PILLOWS, PILLOWS_2, PILLOWS):
            host_health.record_failure("pillows", link, hard=False, error="HTTP 500")
        assert host_health.down("pillows") is not None

        async def first_file_broken(url, *, range_header=None):
            if url.endswith("/abc"):
                raise UpstreamStatusError(500)
            return httpx.Response(206)

        monkeypatch.setattr(host_health, "stream_audio", first_file_broken)
        await host_health.probe_once()
        assert host_health.down("pillows") is None

    async def test_only_the_lock_holder_probes(self, clock, monkeypatch):
        host_health.record_failure("pillows", PILLOWS, hard=True, error="ConnectError")
        called = []

        async def fake_stream_audio(url, *, range_header=None):
            called.append(url)
            return httpx.Response(206)

        monkeypatch.setattr(host_health, "stream_audio", fake_stream_audio)
        fetcher.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        with open(fetcher.CACHE_DIR / "host_health.probe.lock", "a") as other_worker:  # noqa: ASYNC230 (another worker)
            fcntl.flock(other_worker, fcntl.LOCK_EX)
            await host_health.probe_once()
        assert called == []

    async def test_a_non_media_body_means_the_host_answers(self, clock, monkeypatch):
        # A probe link can be a permanent PDF or HTML page: the host still served it.
        host_health.record_failure("pillows", PILLOWS, hard=True, error="ConnectError")
        client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF-1.2")
        ))
        monkeypatch.setattr(streaming, "_get_shared_client", lambda: client)
        await host_health.probe_once()
        await client.aclose()
        assert host_health.down("pillows") is None


@pytest.mark.asyncio
async def test_our_own_pool_saturation_says_nothing_about_the_host(clock):
    from leaksheet import api

    for link in ("https://pillows.su/f/a", "https://pillows.su/f/b", "https://pillows.su/f/c"):
        await api._record_stream_outcome("pillows", link, httpx.PoolTimeout("pool"))
    assert host_health.down("pillows") is None


@pytest.mark.asyncio
async def test_the_prober_uses_its_own_connection_pool(clock, monkeypatch):
    host_health.record_failure("pillows", PILLOWS, hard=True, error="ConnectError")
    seen = []

    async def answer(url, *, range_header=None):
        seen.append(streaming._get_shared_client())
        return httpx.Response(206)

    monkeypatch.setattr(host_health, "stream_audio", answer)
    shared = streaming._get_shared_client()
    await host_health.probe_once()
    assert seen
    assert seen[0] is not shared


async def test_a_resolver_failure_is_a_soft_host_failure_not_a_success(clock):
    from leaksheet import api

    host_health.record_success("imgur")
    for link in ("https://imgur.gg/f/a", "https://imgur.gg/f/b", "https://imgur.gg/f/c"):
        await api._record_stream_outcome("imgur", link, ValueError("imgur.gg API response missing cdnUrl"))
    assert host_health.down("imgur")


def test_half_open_admits_one_request_then_refuses_until_it_reports(clock):
    host_health.record_failure("pillows", PILLOWS, hard=True, error="ConnectError")
    assert host_health.refusing("pillows")  # inside the window
    clock[0] += host_health.HALF_OPEN_AFTER_S + 1
    assert host_health.refusing("pillows") is None  # the probe request
    assert host_health.refusing("pillows")  # the herd behind it
    assert host_health.refusing("pillows")


def test_a_failed_half_open_probe_waits_a_full_window(clock):
    host_health.record_failure("pillows", PILLOWS, hard=True, error="ConnectError")
    clock[0] += host_health.HALF_OPEN_AFTER_S + 1
    assert host_health.refusing("pillows") is None
    host_health.record_failure("pillows", PILLOWS, hard=True, error="ConnectError")
    clock[0] += host_health.HALF_OPEN_AFTER_S - 1
    assert host_health.refusing("pillows")


def test_a_lost_probe_is_replaced_after_its_lease(clock):
    host_health.record_failure("pillows", PILLOWS, hard=True, error="ConnectError")
    clock[0] += host_health.HALF_OPEN_AFTER_S + 1
    assert host_health.refusing("pillows") is None
    clock[0] += host_health._PROBE_LEASE_S + 1
    assert host_health.refusing("pillows") is None


@pytest.mark.parametrize("content", ["[]", '"x"', "7", "null"])
def test_a_health_file_that_is_not_an_object_reads_as_empty(clock, content):
    """Any /stream and /hosts call read it: a foreign write must not turn them all into 500s."""
    host_health._path().parent.mkdir(parents=True, exist_ok=True)
    host_health._path().write_text(content)
    assert host_health.down("pillows") is None
    host_health.record_failure("pillows", PILLOWS, hard=True, error="ConnectError")
    assert host_health.down("pillows")


@pytest.mark.parametrize("exc", [None, httpx.ConnectError("refused"), UpstreamStatusError(404)])
async def test_an_unwritable_health_file_never_fails_the_stream(clock, monkeypatch, exc):
    from leaksheet import api

    def broken(*args, **kwargs):
        raise PermissionError("read-only cache")

    for name in ("record_success", "record_failure", "refusing"):
        monkeypatch.setattr(host_health, name, broken)
    await api._record_stream_outcome("pillows", PILLOWS, exc)
    assert await api._health(host_health.refusing, "pillows") is None


async def test_imgur_pool_saturation_is_not_reported_as_a_resolver_failure(monkeypatch):
    """Wrapped into ValueError it counted against imgur: three of them marked the host down."""
    async def saturated(*args, **kwargs):
        raise httpx.PoolTimeout("pool")

    monkeypatch.setattr(streaming, "get_capped", saturated)
    with pytest.raises(httpx.PoolTimeout):
        await streaming._imgur_cdn_url_from("https://imgur.gg/api/file/abc", [])


# --- mutation-killing: exact state-file shape and boundaries -------------------------------


def _file_state():
    import json

    return json.loads(host_health._path().read_text())


def test_a_hard_failure_writes_the_full_down_entry(clock):
    host_health.record_failure("pillows", PILLOWS, hard=True, error="ConnectError")
    now = clock[0]
    assert _file_state()["pillows"] == {
        "status": "down", "since": now, "checked": now, "probe": [PILLOWS],
        "error": "ConnectError", "retry_at": now + host_health.HALF_OPEN_AFTER_S,
    }


def test_a_soft_failure_leaves_an_up_entry_with_times(clock):
    host_health.record_failure("pillows", PILLOWS, hard=False, error="HTTP 500")
    entry = _file_state()["pillows"]
    assert (entry["status"], entry["since"], entry["checked"]) == ("up", clock[0], clock[0])
    row = {h["provider"]: h for h in host_health.snapshot()}["pillows"]
    assert (row["status"], row["since"], row["checked"]) == ("up", clock[0], clock[0])


def test_a_failure_exactly_at_the_window_edge_still_counts(clock):
    host_health.record_failure("pillows", PILLOWS, hard=False, error="HTTP 500")
    host_health.record_failure("pillows", PILLOWS_2, hard=False, error="HTTP 500")
    clock[0] += host_health._SOFT_WINDOW_S
    host_health.record_failure("pillows", PILLOWS, hard=False, error="HTTP 500")
    assert host_health.down("pillows") is not None


def test_down_probe_links_are_newest_first_and_distinct(clock):
    host_health.record_failure("pillows", PILLOWS, hard=False, error="HTTP 500")
    clock[0] += 1
    host_health.record_failure("pillows", PILLOWS_2, hard=False, error="HTTP 500")
    clock[0] += 1
    host_health.record_failure("pillows", "https://pillows.su/f/ghi", hard=True, error="ConnectError")
    assert _file_state()["pillows"]["probe"] == ["https://pillows.su/f/ghi", PILLOWS_2, PILLOWS]


def test_a_soft_failure_on_a_down_host_only_pushes_the_retry_out(clock):
    host_health.record_failure("pillows", PILLOWS, hard=True, error="ConnectError")
    since = clock[0]
    clock[0] += host_health.HALF_OPEN_AFTER_S + 1
    host_health.record_failure("pillows", PILLOWS_2, hard=False, error="HTTP 500")
    entry = _file_state()["pillows"]
    assert entry["status"] == "down"
    assert entry["since"] == since
    assert entry["probe"] == [PILLOWS]
    assert entry["retry_at"] == clock[0] + host_health.HALF_OPEN_AFTER_S
    assert entry["checked"] == clock[0]


def test_record_success_writes_a_fresh_up_entry_and_clears_soft_failures(clock):
    host_health.record_failure("pillows", PILLOWS, hard=False, error="HTTP 500")
    clock[0] += 5
    host_health.record_success("pillows")
    assert _file_state()["pillows"] == {"status": "up", "since": clock[0], "checked": clock[0]}


def test_record_success_on_a_clean_up_host_writes_nothing(clock, monkeypatch):
    host_health.record_success("pillows")
    host_health.record_failure("pillows", PILLOWS, hard=False, error="HTTP 500")
    host_health.record_success("pillows")
    mtime = host_health._path().stat().st_mtime_ns
    monkeypatch.setattr(host_health, "_locked_state", lambda: pytest.fail("hot path wrote"))
    host_health.record_success("pillows")
    assert host_health._path().stat().st_mtime_ns == mtime


def test_read_serves_the_cached_state_until_the_file_changes(clock):
    host_health.record_failure("pillows", PILLOWS, hard=True, error="ConnectError")
    host_health._cache = None  # as another worker's first read
    first = host_health._read()
    assert host_health._read() is first


def test_refusing_inside_the_window_does_not_take_the_lock(clock, monkeypatch):
    host_health.record_failure("pillows", PILLOWS, hard=True, error="ConnectError")
    monkeypatch.setattr(host_health, "_locked_state", lambda: pytest.fail("took the lock"))
    assert host_health.refusing("pillows")["host"] == "pillows.su"


def test_refusing_a_down_entry_without_retry_at_admits_one_probe(clock):
    host_health._path().parent.mkdir(parents=True, exist_ok=True)
    host_health._path().write_text('{"pillows": {"status": "down", "probe": []}}')
    assert host_health.refusing("pillows") is None
    assert host_health.refusing("pillows")  # the lease now holds the door
    assert _file_state()["pillows"]["retry_at"] == clock[0] + host_health._PROBE_LEASE_S


def test_refusing_when_the_provider_recovered_between_check_and_lock(clock, monkeypatch):
    stale = {"status": "down", "retry_at": 0, "host": "pillows.su"}
    monkeypatch.setattr(host_health, "down", lambda provider: stale)
    assert host_health.refusing("pillows") is None  # no entry at all
    host_health.record_failure("pillows", PILLOWS, hard=True, error="x")
    host_health.record_success("pillows")
    assert host_health.refusing("pillows") is None  # entry is up


def test_refusing_when_another_worker_already_took_the_probe(clock, monkeypatch):
    host_health.record_failure("pillows", PILLOWS, hard=True, error="x")
    stale = {"status": "down", "retry_at": 0, "host": "pillows.su"}
    monkeypatch.setattr(host_health, "down", lambda provider: stale)
    assert host_health.refusing("pillows")["host"] == "pillows.su"


class TestProberDetails:
    async def test_a_probe_answer_is_closed(self, clock, monkeypatch):
        closed = []

        class Resp:
            async def aclose(self):
                closed.append(1)

        async def answer(url, *, range_header=None):
            return Resp()

        monkeypatch.setattr(host_health, "stream_audio", answer)
        assert await host_health._answers(PILLOWS) is True
        assert closed == [1]

    async def test_an_answer_without_aclose_is_fine(self, clock, monkeypatch):
        async def answer(url, *, range_header=None):
            return object()

        monkeypatch.setattr(host_health, "stream_audio", answer)
        assert await host_health._answers(PILLOWS) is True

    async def test_the_probe_status_boundary_is_500(self, clock, monkeypatch):
        async def status(url, *, range_header=None):
            raise UpstreamStatusError(code[0])

        code = [499]
        monkeypatch.setattr(host_health, "stream_audio", status)
        assert await host_health._answers(PILLOWS) is True
        code[0] = 500
        assert await host_health._answers(PILLOWS) is False

    async def test_a_hanging_probe_times_out_as_not_answering(self, clock, monkeypatch):
        import asyncio

        async def hang(url, *, range_header=None):
            await asyncio.sleep(30)

        monkeypatch.setattr(host_health, "_PROBE_TIMEOUT_S", 0.05)
        monkeypatch.setattr(host_health, "stream_audio", hang)
        assert await host_health._answers(PILLOWS) is False

    async def test_a_failed_probe_round_stamps_checked(self, clock, monkeypatch):
        host_health.record_failure("pillows", PILLOWS, hard=True, error="x")
        clock[0] += 42

        async def dead(url, *, range_header=None):
            raise httpx.ConnectError("refused")

        monkeypatch.setattr(host_health, "stream_audio", dead)
        await host_health.probe_once()
        assert _file_state()["pillows"]["checked"] == clock[0]

    def test_touching_an_unknown_provider_is_a_no_op(self, clock):
        host_health._touch_checked("kraken")
        assert "kraken" not in _file_state() or _file_state()["kraken"] == {}

    async def test_probe_once_creates_a_missing_cache_dir_tree(self, tmp_path, monkeypatch):
        monkeypatch.setattr(fetcher, "CACHE_DIR", tmp_path / "a" / "b")
        await host_health.probe_once()
        assert (tmp_path / "a" / "b" / "host_health.probe.lock").exists()

    async def test_the_probe_client_is_small_and_keeps_nothing_alive(self, clock, monkeypatch):
        host_health.record_failure("pillows", PILLOWS, hard=True, error="x")
        seen = {}
        real = streaming.new_stream_client

        def spy(**kwargs):
            seen.update(kwargs)
            return real(**kwargs)

        async def answer(url, *, range_header=None):
            return httpx.Response(206)

        monkeypatch.setattr(streaming, "new_stream_client", spy)
        monkeypatch.setattr(host_health, "stream_audio", answer)
        await host_health.probe_once()
        assert seen == {"max_connections": 4, "max_keepalive": 0}

    async def test_probe_forever_sleeps_the_interval_then_probes(self, monkeypatch):
        import asyncio

        sleeps, probes = [], []

        async def sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) == 2:
                raise asyncio.CancelledError

        async def probe():
            probes.append(1)

        monkeypatch.setattr(host_health.asyncio, "sleep", sleep)
        monkeypatch.setattr(host_health, "probe_once", probe)
        with pytest.raises(asyncio.CancelledError):
            await host_health.probe_forever()
        assert sleeps == [host_health.PROBE_INTERVAL_S] * 2
        assert probes == [1]
