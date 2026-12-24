from __future__ import annotations

from leaksheet import covers

_TOKEN = "s3cret-admin-token"


class TestCacheClearAuth:
    def test_disabled_when_token_unset(self, api_client, monkeypatch):
        monkeypatch.delenv("LEAKSHEET_ADMIN_TOKEN", raising=False)
        r = api_client.post("/cache/clear")
        assert r.status_code == 503

    def test_missing_token_rejected_when_configured(self, api_client, monkeypatch):
        monkeypatch.setenv("LEAKSHEET_ADMIN_TOKEN", _TOKEN)
        r = api_client.post("/cache/clear")
        assert r.status_code == 401

    def test_wrong_token_rejected(self, api_client, monkeypatch):
        monkeypatch.setenv("LEAKSHEET_ADMIN_TOKEN", _TOKEN)
        r = api_client.post("/cache/clear", headers={"X-Admin-Token": "nope"})
        assert r.status_code == 401

    def test_non_ascii_configured_token_yields_401_not_500(self, api_client, monkeypatch):
        monkeypatch.setenv("LEAKSHEET_ADMIN_TOKEN", "sécrét")
        r = api_client.post("/cache/clear", headers={"X-Admin-Token": "wrong"})
        assert r.status_code == 401


class TestCacheClearAuthorized:
    def test_clears_cache_files_and_reports_count(self, api_client, monkeypatch):
        monkeypatch.setenv("LEAKSHEET_ADMIN_TOKEN", _TOKEN)
        (covers.CACHE_DIR / "abc.html").write_text("x")
        (covers.CACHE_DIR / "abc.meta.json").write_text("{}")
        (covers.CACHE_DIR / "img_z.bin").write_bytes(b"y")

        r = api_client.post("/cache/clear", headers={"X-Admin-Token": _TOKEN})
        assert r.status_code == 200
        assert r.json() == {"cleared": 3, "skipped": 0}
        assert list(covers.CACHE_DIR.iterdir()) == []

    def test_clear_empty_cache_is_zero(self, api_client, monkeypatch):
        monkeypatch.setenv("LEAKSHEET_ADMIN_TOKEN", _TOKEN)
        r = api_client.post("/cache/clear", headers={"X-Admin-Token": _TOKEN})
        assert r.status_code == 200
        assert r.json()["cleared"] == 0
