"""Schemathesis fuzzing of every documented operation, in-process and offline.

Every outbound httpx client answers 404 from a MockTransport, so the app's upstream
failure paths run; the contract is: no 5xx but a documented 503, schema-conformant bodies.
"""

import httpx
import pytest
import schemathesis
from hypothesis import HealthCheck, settings
from schemathesis.specs.openapi.checks import (
    content_type_conformance,
    response_schema_conformance,
    status_code_conformance,
)

import leaksheet.api as api
import leaksheet.fetcher as fetcher
import leaksheet.streaming as streaming
from leaksheet.api import app

schema = schemathesis.openapi.from_dict(api.app.openapi())
schema.app = app


def no_unexpected_5xx(ctx, response, case):
    # 503 means upstream unavailable and is declared per route; schema checks cover that.
    assert response.status_code < 500 or response.status_code == 503, response.text[:200]


CHECKS = (no_unexpected_5xx, status_code_conformance, content_type_conformance, response_schema_conformance)


# Random URLs die at the host allowlists; half are swapped for allowed hosts so the upstream paths run.
_ALLOWED_URLS = (
    "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-abcde/htmlview",
    "https://api.pillows.su/api/get/abc123",
    "https://pixeldrain.com/u/abc123",
    "https://krakenfiles.com/view/abc123/file.html",
    "https://drive.google.com/file/d/abc123/view",
    "https://lh3.googleusercontent.com/abc123=w100",
)


def _aim(value):
    if isinstance(value, dict) and isinstance(value.get("url"), str) and len(value["url"]) % 2:
        return {**value, "url": _ALLOWED_URLS[len(value["url"]) % len(_ALLOWED_URLS)]}
    return value


@schema.hook
def map_query(context, query):
    return _aim(query)


@schema.hook
def map_body(context, body):
    return _aim(body)


def _not_found(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(404, text="not found")


@pytest.fixture(autouse=True)
def _stub_outbound(monkeypatch):
    monkeypatch.setenv("LEAKSHEET_ADMIN_TOKEN", "fuzz-token")  # /cache/clear answers 401, not 503
    client = httpx.AsyncClient(transport=httpx.MockTransport(_not_found))
    monkeypatch.setattr(fetcher, "_get_sheets_client", lambda: client)
    monkeypatch.setattr(streaming, "_get_shared_client", lambda: client)
    monkeypatch.setattr(api, "_get_shared_client", lambda: client)
    monkeypatch.setattr(api, "_get_proxy_client", lambda: client)


@schema.parametrize()
@settings(suppress_health_check=list(HealthCheck), max_examples=settings().max_examples // 6)  # dev 16, nightly 333: keeps the gate cheap
def test_operation_contract(case):
    response = case.call()
    case.validate_response(response, checks=CHECKS)
