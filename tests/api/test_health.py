import re

import leaksheet.api as api
from leaksheet.config import VERSION


def test_health_is_uncached_and_names_the_version(api_client):
    r = api_client.get("/health")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    assert r.json() == {"status": "ok", "version": VERSION, "commit": "dev"}
    assert re.fullmatch(r"\d+\.\d+\.\d+", VERSION)


def test_health_names_the_commit_the_image_was_built_from(api_client, monkeypatch):
    monkeypatch.setattr(api, "COMMIT", "0a1b2c3")
    assert api_client.get("/health").json()["commit"] == "0a1b2c3"
