"""The Sheets API pause is per worker, so only the key or the quota may set it, never one document."""

from __future__ import annotations

import httpx
import pytest

from leaksheet import sheets_api

_OFFICE_FILE = {"error": {"code": 400, "status": "FAILED_PRECONDITION",
                          "message": "This operation is not supported for this document. The document must not be an Office file."}}


@pytest.mark.xfail(strict=True, reason="_exact_titles pauses the API for every sheet on one document's 400")
async def test_one_office_file_never_pauses_the_api_for_other_sheets(monkeypatch):
    monkeypatch.setenv("LEAKSHEET_GOOGLE_API_KEY", "test-key")
    monkeypatch.setattr(sheets_api, "_backoff_until", 0.0)
    asked = []

    def handler(request):
        sheet = request.url.path.rsplit("/", 1)[-1]
        asked.append(sheet)
        if sheet == "OFFICE":
            return httpx.Response(400, json=_OFFICE_FILE)
        return httpx.Response(200, json={"sheets": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await sheets_api.fetch_tabs(client, "OFFICE", {"1": "Main"}, timeout=5, max_bytes=1 << 20) is None
        await sheets_api.fetch_tabs(client, "OTHER", {"1": "Main"}, timeout=5, max_bytes=1 << 20)
    assert "OTHER" in asked
