import io
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from leaksheet import covers
from leaksheet.api import app
from leaksheet.covers import (
    image_cache_key,
    _read_image_cache,
    _resize_image_bytes,
    _rewrite_google_size,
    _snap_image_width,
    _write_image_cache,
)


def make_png(width: int, height: int, mode: str = "RGB") -> bytes:
    img = Image.new(mode, (width, height), (200, 100, 50) if mode == "RGB" else None)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class TestRewriteGoogleSize:
    def test_lh3_with_size_suffix(self):
        url = "https://lh3.googleusercontent.com/abc123=w200-h200"
        assert _rewrite_google_size(url, 320) == "https://lh3.googleusercontent.com/abc123=s320"

    def test_lh6_without_suffix(self):
        url = "https://lh6.googleusercontent.com/abc123"
        assert _rewrite_google_size(url, 128) == "https://lh6.googleusercontent.com/abc123=s128"

    def test_s0_suffix_replaced(self):
        url = "https://lh4.googleusercontent.com/abc=s0"
        assert _rewrite_google_size(url, 640) == "https://lh4.googleusercontent.com/abc=s640"

    def test_lh7_rt_not_resizable(self):
        assert _rewrite_google_size("https://lh7-rt.googleusercontent.com/x?key=1", 320) is None

    def test_sheets_images_not_resizable(self):
        assert _rewrite_google_size("https://docs.google.com/sheets-images/abc", 320) is None

    def test_non_google_not_resizable(self):
        assert _rewrite_google_size("https://example.com/img.png", 320) is None

    def test_rewrite_preserves_host_and_path(self):
        url = "https://lh3.googleusercontent.com/some/path=w99"
        out = _rewrite_google_size(url, 128)
        assert out.startswith("https://lh3.googleusercontent.com/some/path")

    def test_no_upscale_option_suffix_stripped(self):
        url = "https://lh3.googleusercontent.com/d/ABC=w1000-h1000-no"
        assert _rewrite_google_size(url, 320) == "https://lh3.googleusercontent.com/d/ABC=s320"

    def test_crop_option_suffix_stripped(self):
        url = "https://lh3.googleusercontent.com/d/ABC=w1000-h1000-c"
        assert _rewrite_google_size(url, 320) == "https://lh3.googleusercontent.com/d/ABC=s320"


class TestSnapWidth:
    @pytest.mark.parametrize("requested,expected", [
        (32, 128), (128, 128), (129, 320), (320, 320),
        (321, 640), (640, 640), (641, 1280), (1280, 1280),
        (1290, 1600), (1600, 1600), (1601, 1600),
    ])
    def test_buckets(self, requested, expected):
        assert _snap_image_width(requested) == expected


class TestResizeImageBytes:
    def test_downscales_wide_image(self):
        data = make_png(800, 600)
        out, ct = _resize_image_bytes(data, 320, "image/png")
        assert ct == "image/jpeg"
        img = Image.open(io.BytesIO(out))
        assert img.width == 320
        assert img.height == 240

    def test_small_image_passthrough(self):
        data = make_png(100, 100)
        out, ct = _resize_image_bytes(data, 320, "image/png")
        assert out == data
        assert ct == "image/png"

    def test_alpha_stays_png(self):
        data = make_png(800, 600, mode="RGBA")
        out, ct = _resize_image_bytes(data, 320, "image/png")
        assert ct == "image/png"
        assert Image.open(io.BytesIO(out)).width == 320

    def test_undecodable_passthrough(self):
        data = b"definitely not an image"
        out, ct = _resize_image_bytes(data, 320, "image/png")
        assert out == data

    def test_oversized_input_passthrough(self):
        data = b"x" * (covers._IMAGE_RESIZE_INPUT_CAP + 1)
        out, _ = _resize_image_bytes(data, 320, "image/png")
        assert out is data

    def test_decompression_bomb_passthrough(self, monkeypatch):
        monkeypatch.setattr(covers, "_IMAGE_MAX_DECODE_PIXELS", 100)

        class FakeImg:
            width, height = 10_000, 10_000

            def load(self):
                raise AssertionError("load() must not be called past the pixel cap")

        monkeypatch.setattr(Image, "open", lambda _buf: FakeImg())
        data = b"tiny but decodes huge"
        out, ct = _resize_image_bytes(data, 320, "image/png")
        assert out == data
        assert ct == "image/png"


class TestImageCacheKey:
    def test_stable(self):
        first = image_cache_key("https://x/y", 320)
        second = image_cache_key("https://x/y", 320)
        assert first == second

    def test_width_sensitive(self):
        assert image_cache_key("https://x/y", 320) != image_cache_key("https://x/y", 640)
        assert image_cache_key("https://x/y", None) != image_cache_key("https://x/y", 320)


class TestImageCacheWrite:
    def test_write_then_read_roundtrips(self, tmp_path, monkeypatch):
        monkeypatch.setattr(covers, "CACHE_DIR", tmp_path)
        _write_image_cache("k1", b"hello world", "image/jpeg")
        data, ct, _etag = _read_image_cache("k1")
        assert data == b"hello world"
        assert ct == "image/jpeg"

    def test_rewrite_never_exposes_truncated_bytes(self, tmp_path, monkeypatch):
        monkeypatch.setattr(covers, "CACHE_DIR", tmp_path)
        _write_image_cache("k1", b"x" * 1000, "image/jpeg")
        bin_path, _ = covers._image_cache_paths("k1")
        assert bin_path.stat().st_size == 1000

        _write_image_cache("k1", b"y" * 10, "image/jpeg")
        assert bin_path.stat().st_size == 10
        data, _, _ = _read_image_cache("k1")
        assert data == b"y" * 10

        assert list(tmp_path.glob("*.tmp*")) == []

    def test_write_failure_leaves_no_temp_file(self, tmp_path, monkeypatch):
        monkeypatch.setattr(covers, "CACHE_DIR", tmp_path)

        def boom(_src, _dst):
            raise OSError("disk full")

        monkeypatch.setattr(covers.os, "replace", boom)
        _write_image_cache("k1", b"data", "image/jpeg")
        assert list(tmp_path.glob("*")) == []


class FakeResponse:
    def __init__(self, content: bytes, content_type: str = "image/png",
                 status_code: int = 200, url: str = "https://ggpht.com/some/image"):
        self.content = content
        self.status_code = status_code
        self.headers = {"content-type": content_type}
        self.closed = False
        self.url = url

    async def aiter_bytes(self):
        mid = len(self.content) // 2
        yield self.content[:mid]
        yield self.content[mid:]

    async def aclose(self):
        self.closed = True


class FakeClient:
    def __init__(self, content: bytes, content_type: str = "image/png"):
        self._content = content
        self._content_type = content_type
        self.requested: list[str] = []
        self.responses: list[FakeResponse] = []
        self.final_url: str | None = None

    async def get(self, url, headers=None):
        self.requested.append(url)
        return FakeResponse(self._content, self._content_type, url=str(url))

    def build_request(self, method, url, headers=None):
        return SimpleNamespace(method=method, url=url, headers=headers)

    async def send(self, request, stream=False):
        self.requested.append(request.url)
        resp = FakeResponse(
            self._content, self._content_type,
            url=self.final_url or str(request.url),
        )
        self.responses.append(resp)
        return resp


@pytest.fixture
def proxy_env(monkeypatch, tmp_path):
    fake = FakeClient(make_png(800, 600))
    monkeypatch.setattr(covers, "_get_proxy_client", lambda: fake)
    monkeypatch.setattr(covers, "CACHE_DIR", tmp_path)
    return TestClient(app), fake


NON_GOOGLE_URL = "https://ggpht.com/some/image"
GOOGLE_URL = "https://lh3.googleusercontent.com/abc=w120"


class TestImageProxyEndpoint:
    def test_plain_passthrough(self, proxy_env):
        client, fake = proxy_env
        r = client.get("/image-proxy", params={"url": NON_GOOGLE_URL})
        assert r.status_code == 200
        assert r.headers["X-Cache-Status"] == "origin"
        assert "ETag" not in r.headers
        assert r.headers.get("content-encoding") != "gzip"
        assert fake.requested == [NON_GOOGLE_URL]

    def test_w_resizes_and_caches(self, proxy_env):
        client, fake = proxy_env
        r = client.get("/image-proxy", params={"url": NON_GOOGLE_URL, "w": 320})
        assert r.status_code == 200
        assert r.headers["X-Cache-Status"] == "miss"
        assert Image.open(io.BytesIO(r.content)).width == 320

        r2 = client.get("/image-proxy", params={"url": NON_GOOGLE_URL, "w": 320})
        assert r2.headers["X-Cache-Status"] == "hit"
        assert len(fake.requested) == 1
        assert r2.content == r.content

    def test_google_side_resize_skips_pillow(self, proxy_env):
        client, fake = proxy_env
        r = client.get("/image-proxy", params={"url": GOOGLE_URL, "w": 320})
        assert r.status_code == 200
        assert r.headers["X-Cache-Status"] == "origin"
        assert fake.requested == ["https://lh3.googleusercontent.com/abc=s320"]

    def test_if_none_match_304(self, proxy_env):
        client, fake = proxy_env
        r = client.get("/image-proxy", params={"url": NON_GOOGLE_URL, "w": 320})
        etag = r.headers["ETag"]
        r2 = client.get(
            "/image-proxy", params={"url": NON_GOOGLE_URL, "w": 320},
            headers={"If-None-Match": etag},
        )
        assert r2.status_code == 304
        assert len(fake.requested) == 1

    def test_if_none_match_refetches_after_the_entry_is_rewritten(self, proxy_env):
        client, fake = proxy_env
        r = client.get("/image-proxy", params={"url": NON_GOOGLE_URL, "w": 320})
        old_etag = r.headers["ETag"]

        key = image_cache_key(NON_GOOGLE_URL, 320)
        _write_image_cache(key, b"different bytes entirely", "image/jpeg")

        r2 = client.get(
            "/image-proxy", params={"url": NON_GOOGLE_URL, "w": 320},
            headers={"If-None-Match": old_etag},
        )
        assert r2.status_code == 200, "a rewritten entry must not answer 304"
        assert r2.headers["ETag"] != old_etag

    def test_if_none_match_refetches_after_cache_cleared(self, proxy_env):
        client, fake = proxy_env
        r = client.get("/image-proxy", params={"url": NON_GOOGLE_URL, "w": 320})
        etag = r.headers["ETag"]

        for p in covers.CACHE_DIR.glob("img_*"):
            p.unlink()

        r2 = client.get(
            "/image-proxy", params={"url": NON_GOOGLE_URL, "w": 320},
            headers={"If-None-Match": etag},
        )
        assert r2.status_code == 200
        assert r2.headers["X-Cache-Status"] == "miss"
        assert len(fake.requested) == 2

    def test_disallowed_domain_rejected_with_w(self, proxy_env):
        client, _ = proxy_env
        r = client.get("/image-proxy", params={"url": "https://evil.example/img", "w": 320})
        assert r.status_code == 403

    def test_w_out_of_range_rejected(self, proxy_env):
        client, _ = proxy_env
        assert client.get("/image-proxy", params={"url": NON_GOOGLE_URL, "w": 10}).status_code == 422
        assert client.get("/image-proxy", params={"url": NON_GOOGLE_URL, "w": 9000}).status_code == 422

    def test_oversized_body_is_abandoned(self, monkeypatch, tmp_path):
        monkeypatch.setattr(covers, "_IMAGE_DOWNLOAD_CAP", 1024)
        fake = FakeClient(b"\x89PNG" + b"x" * 8192)
        monkeypatch.setattr(covers, "_get_proxy_client", lambda: fake)
        monkeypatch.setattr(covers, "CACHE_DIR", tmp_path)

        r = TestClient(app).get("/image-proxy", params={"url": NON_GOOGLE_URL})
        assert r.status_code == 503
        assert fake.responses
        assert fake.responses[-1].closed

    def test_redirect_off_the_allowlist_is_refused(self, monkeypatch, tmp_path):
        fake = FakeClient(make_png(8, 8))
        fake.final_url = "https://evil.example/payload.png"
        monkeypatch.setattr(covers, "_get_proxy_client", lambda: fake)
        monkeypatch.setattr(covers, "CACHE_DIR", tmp_path)

        r = TestClient(app).get("/image-proxy", params={"url": NON_GOOGLE_URL})
        assert r.status_code == 503
        assert fake.responses
        assert fake.responses[-1].closed

    def test_redirect_within_the_allowlist_is_followed(self, monkeypatch, tmp_path):
        fake = FakeClient(make_png(8, 8))
        fake.final_url = "https://lh3.googleusercontent.com/elsewhere"
        monkeypatch.setattr(covers, "_get_proxy_client", lambda: fake)
        monkeypatch.setattr(covers, "CACHE_DIR", tmp_path)

        r = TestClient(app).get("/image-proxy", params={"url": NON_GOOGLE_URL})
        assert r.status_code == 200

    def test_referer_decision_uses_the_hostname_not_a_substring(self):
        from leaksheet.config import is_allowed_domain
        from leaksheet.covers import _GOOGLE_IMAGE_DOMAINS

        def is_google(u):
            return is_allowed_domain(u, set(), _GOOGLE_IMAGE_DOMAINS)

        assert is_google("https://lh3.googleusercontent.com/abc")
        assert is_google("https://google.com/x")
        assert not is_google("https://attacker.tld/?x=google.com")
        assert not is_google("https://google.com.attacker.tld/x")


class TestCoverAlreadySmallEnough:
    def test_small_original_is_cached_under_the_width_with_an_etag(self, monkeypatch, tmp_path):
        fake = FakeClient(make_png(100, 100))
        monkeypatch.setattr(covers, "_get_proxy_client", lambda: fake)
        monkeypatch.setattr(covers, "CACHE_DIR", tmp_path)
        client = TestClient(app)

        r = client.get("/image-proxy", params={"url": NON_GOOGLE_URL, "w": 320})
        assert r.headers["X-Cache-Status"] == "miss"
        assert r.content == make_png(100, 100)
        etag = r.headers["ETag"]

        r2 = client.get("/image-proxy", params={"url": NON_GOOGLE_URL, "w": 320})
        assert r2.headers["X-Cache-Status"] == "hit"
        r3 = client.get("/image-proxy", params={"url": NON_GOOGLE_URL, "w": 320}, headers={"If-None-Match": etag})
        assert r3.status_code == 304
        assert len(fake.requested) == 1

    def test_undecodable_original_is_still_never_cached(self, monkeypatch, tmp_path):
        fake = FakeClient(b"not an image", content_type="image/png")
        monkeypatch.setattr(covers, "_get_proxy_client", lambda: fake)
        monkeypatch.setattr(covers, "CACHE_DIR", tmp_path)
        r = TestClient(app).get("/image-proxy", params={"url": NON_GOOGLE_URL, "w": 320})
        assert r.headers["X-Cache-Status"] == "origin"
        assert "ETag" not in r.headers


@pytest.mark.parametrize("url", [
    "https://i.ibb.co/AbC123/image.png",
    "https://i.imgur.com/AbC123.jpg",
    "https://i.postimg.cc/AbC123/shot.png",
])
def test_evidence_screenshot_hosts_are_allowed(url):
    from leaksheet.config import image_host_allowed
    assert image_host_allowed(url)


@pytest.mark.parametrize("host,allowed", [
    ("upload.wikimedia.org", True),
    ("thumb.wikimedia.org", True),
    ("commons.wikimedia.org", False),
    ("evil-wikimedia.org", False),
    ("upload.wikimedia.org.evil.example", False),
])
def test_only_the_file_hosts_of_wikimedia_are_allowed(host, allowed):
    from leaksheet.config import image_host_allowed
    assert image_host_allowed(f"https://{host}/wikipedia/commons/a.jpg") is allowed


def test_wikimedia_is_asked_under_the_name_of_the_app():
    from leaksheet.config import USER_AGENT
    from leaksheet.covers import _image_request_headers
    assert _image_request_headers("https://thumb.wikimedia.org/a.jpg") == {"User-Agent": USER_AGENT}
    assert _image_request_headers("https://upload.wikimedia.org/a.jpg") == {"User-Agent": USER_AGENT}
    assert _image_request_headers("https://lh3.googleusercontent.com/a") == {"Referer": "https://docs.google.com/"}
    assert _image_request_headers("https://i.imgur.com/a.jpg") == {}
