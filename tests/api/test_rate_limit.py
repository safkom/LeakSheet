from __future__ import annotations

import time

from leaksheet import rate_limit


class TestRateLimit:
    def test_disabled_by_default(self, api_client, monkeypatch):
        monkeypatch.delenv("LEAKSHEET_RATE_LIMIT_PER_MIN", raising=False)
        rate_limit._rate_hits.clear()
        rate_limit._rate_hits["testclient"] = [time.monotonic()] * 50
        r = api_client.get(
            "/stream?url=https://example.com/x", headers={"Origin": "http://example.com"}
        )
        assert r.status_code == 400
        rate_limit._rate_hits.clear()

    def test_a_throttled_request_says_when_to_retry(self, api_client, monkeypatch):
        monkeypatch.setenv("LEAKSHEET_RATE_LIMIT_PER_MIN", "1")
        rate_limit._rate_hits.clear()
        rate_limit._rate_hits["testclient"] = [time.monotonic()]
        try:
            r = api_client.get("/metadata?url=https://pillows.su/f/x")
            assert r.status_code == 429
            assert r.headers.get("retry-after") == "60"
        finally:
            rate_limit._rate_hits.clear()


class TestClientIPResolution:
    @staticmethod
    def _scope(peer: str, xff: str | None = None):
        headers = [(b"host", b"example.com")]
        if xff is not None:
            headers.append((b"x-forwarded-for", xff.encode()))
        return {"type": "http", "client": (peer, 1234), "headers": headers}

    def test_peer_used_when_no_hops_configured(self, monkeypatch):
        monkeypatch.delenv("LEAKSHEET_TRUSTED_PROXY_HOPS", raising=False)
        scope = self._scope("10.0.0.1", "1.2.3.4, 5.6.7.8")
        assert rate_limit._client_ip(scope) == "10.0.0.1"

    def test_missing_header_falls_back_to_peer(self, monkeypatch):
        monkeypatch.setenv("LEAKSHEET_TRUSTED_PROXY_HOPS", "1")
        assert rate_limit._client_ip(self._scope("10.0.0.1")) == "10.0.0.1"


class TestAdminRateLimit:
    def test_limited_even_with_the_env_var_unset(self, api_client, monkeypatch):
        monkeypatch.delenv("LEAKSHEET_RATE_LIMIT_PER_MIN", raising=False)
        rate_limit._rate_hits.clear()
        rate_limit._rate_hits["testclient|admin"] = (
            [time.monotonic()] * rate_limit._ADMIN_RATE_LIMIT_PER_MIN
        )
        try:
            r = api_client.post("/cache/clear")
            assert r.status_code == 429
        finally:
            rate_limit._rate_hits.clear()

    def test_the_right_token_is_not_locked_out_by_wrong_guesses(self, api_client, monkeypatch):
        monkeypatch.setenv("LEAKSHEET_ADMIN_TOKEN", "s3cret-admin-token")
        rate_limit._rate_hits.clear()
        rate_limit._rate_hits["testclient|admin"] = (
            [time.monotonic()] * rate_limit._ADMIN_RATE_LIMIT_PER_MIN
        )
        try:
            assert api_client.post("/cache/clear", headers={"X-Admin-Token": "guess"}).status_code == 429
            r = api_client.post("/cache/clear", headers={"X-Admin-Token": "s3cret-admin-token"})
            assert r.status_code == 200
        finally:
            rate_limit._rate_hits.clear()

    def test_uses_its_own_bucket(self, api_client, monkeypatch):
        monkeypatch.delenv("LEAKSHEET_RATE_LIMIT_PER_MIN", raising=False)
        rate_limit._rate_hits.clear()
        rate_limit._rate_hits["testclient"] = [time.monotonic()] * 500
        try:
            r = api_client.post("/cache/clear")
            assert r.status_code != 429
        finally:
            rate_limit._rate_hits.clear()
