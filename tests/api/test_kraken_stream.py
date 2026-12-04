"""/stream for krakenfiles.com: view page → CDN audio URL → bytes, offline."""
from __future__ import annotations

import httpx
import pytest

import leaksheet.api as api
import leaksheet.streaming as streaming
from leaksheet import host_health

VIEW = "https://krakenfiles.com/view/AbCdEf0123/file.html"
CDN = "https://hs0.krakenfiles.com/uploads/01-01-2030/AbCdEf0123/music.m4a"

# Layout of a live view page: og tags, waveform art, and the jPlayer media setup.
PAGE = f"""<!DOCTYPE html><html><head>
<meta property="og:image" content="https://hs0.krakenfiles.com/uploads/01-01-2030/AbCdEf0123/">
</head><body>
<img src="https://hs0.krakenfiles.com/uploads/01-01-2030/AbCdEf0123/waveform.png" >
<script>
$("#sfPlayer").jPlayer("setMedia", {{
    m4a: '{CDN}'
}});
</script></body></html>"""


@pytest.fixture
def kraken(monkeypatch):
    seen: list[httpx.Request] = []
    behaviour = {"page": httpx.Response(200, text=PAGE)}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "krakenfiles.com":
            answer = behaviour["page"]
            if isinstance(answer, Exception):
                raise answer
            return answer
        return httpx.Response(
            206,
            content=b"\x00\x00",
            headers={"content-type": "audio/mp4", "content-range": "bytes 0-1/2"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(streaming, "_get_shared_client", lambda: client)
    monkeypatch.setattr(api, "_get_shared_client", lambda: client)
    return seen, behaviour


def test_stream_follows_the_page_to_the_cdn_with_a_referer(api_client, kraken):
    seen, _ = kraken
    r = api_client.get("/stream", params={"url": VIEW}, headers={"range": "bytes=0-1"})

    assert r.status_code == 206, r.text
    assert [str(q.url) for q in seen] == [VIEW, CDN]
    assert seen[1].headers["referer"] == "https://krakenfiles.com/"


def test_an_unreachable_page_marks_kraken_down_at_once(api_client, kraken):
    _, behaviour = kraken
    behaviour["page"] = httpx.ConnectError("refused")

    assert api_client.get("/stream", params={"url": VIEW}).status_code == 503
    assert host_health.down("kraken") is not None


# --- mutation-killing: the view-page request, status split and cache key ------------------


async def test_the_view_page_is_requested_with_the_stream_agent_and_krakens_referer(kraken):
    seen, _ = kraken
    assert await streaming.resolve_kraken_cdn_url("https://krakenfiles.com/view/HdrCase01/file.html") == CDN
    (req,) = seen
    assert req.headers["user-agent"] == streaming._STREAM_USER_AGENT
    assert req.headers["referer"] == "https://krakenfiles.com/"


@pytest.mark.parametrize(("status", "kind"), [
    (400, streaming.UpstreamStatusError), (401, streaming.UpstreamStatusError),
    (499, streaming.UpstreamStatusError), (500, ValueError), (302, ValueError),
])
async def test_the_view_page_status_split_between_gone_and_broken(kraken, status, kind):
    _, behaviour = kraken
    behaviour["page"] = httpx.Response(status, text="x")
    url = f"https://krakenfiles.com/view/Status{status}/file.html"
    with pytest.raises(ValueError) as err:
        await streaming.resolve_kraken_cdn_url(url)
    assert type(err.value) is kind
    if kind is ValueError:
        assert str(err.value) == f"krakenfiles.com returned {status} for {url}"


async def test_a_page_without_an_audio_url_names_the_page(kraken):
    _, behaviour = kraken
    behaviour["page"] = httpx.Response(200, text="<html>nothing</html>")
    url = "https://krakenfiles.com/view/NoAudio01/file.html"
    with pytest.raises(streaming.NonMediaError) as err:
        await streaming.resolve_kraken_cdn_url(url)
    assert str(err.value) == f"No audio URL found in krakenfiles.com page: {url}"


async def test_each_view_page_is_cached_under_its_own_url(kraken):
    seen, behaviour = kraken
    other = CDN.replace("AbCdEf0123", "ZzZzZz9999")
    behaviour["page"] = httpx.Response(200, text=PAGE)
    a = await streaming.resolve_kraken_cdn_url("https://krakenfiles.com/view/KeyA00001/file.html")
    behaviour["page"] = httpx.Response(200, text=PAGE.replace(CDN, other))
    b = await streaming.resolve_kraken_cdn_url("https://krakenfiles.com/view/KeyB00001/file.html")
    again = await streaming.resolve_kraken_cdn_url("https://krakenfiles.com/view/KeyB00001/file.html")
    assert (a, b, again) == (CDN, other, other)
    assert len(seen) == 2
