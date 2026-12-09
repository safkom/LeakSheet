"""The Sheets API pause is per worker, so only the key or the quota may set it, never one document."""

from __future__ import annotations

import httpx
import pytest

from leaksheet import sheets_api

_OFFICE_FILE = {"error": {"code": 400, "status": "FAILED_PRECONDITION",
                          "message": "This operation is not supported for this document. The document must not be an Office file."}}


_PARSE_RANGE = (400, {"error": {"code": 400, "status": "INVALID_ARGUMENT", "message": "Unable to parse range: 'Main'"}})
# (grid-data answer, title-lookup answer) for one document; none of them says anything about the key.
_DOCUMENT_ERRORS = {
    "office file": ((400, _OFFICE_FILE), (400, _OFFICE_FILE)),
    "private workbook": ((403, {"error": {"code": 403, "status": "PERMISSION_DENIED"}}), None),
    "deleted workbook": ((404, {"error": {"code": 404, "status": "NOT_FOUND"}}), None),
    "title lookup fails": (_PARSE_RANGE, (500, {"error": {"code": 500, "status": "INTERNAL"}})),
    "title still unknown": (_PARSE_RANGE, (200, {"sheets": []})),
    # Google echoes the range, so a tab title can spell a key error's reason.
    "title spells a key error": ((400, {"error": {"code": 400, "status": "INVALID_ARGUMENT",
                                 "message": "Unable to parse range: 'Misc API_KEY_INVALID SERVICE_DISABLED'"}}),
                                 (200, {"sheets": []})),
}


@pytest.mark.parametrize("case", sorted(_DOCUMENT_ERRORS))
async def test_one_document_never_pauses_the_api_for_other_sheets(monkeypatch, case):
    grid, titles = _DOCUMENT_ERRORS[case]
    monkeypatch.setenv("LEAKSHEET_GOOGLE_API_KEY", "test-key")
    monkeypatch.setattr(sheets_api, "_backoff_until", 0.0)
    asked = []

    def handler(request):
        sheet = request.url.path.rsplit("/", 1)[-1]
        asked.append(sheet)
        if sheet == "OTHER":
            return httpx.Response(200, json={"sheets": []})
        status, body = grid if "includeGridData" in request.url.params else titles
        return httpx.Response(status, json=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await sheets_api.fetch_tabs(client, "DOC", {"1": "Main"}, timeout=5, max_bytes=1 << 20) is None
        await sheets_api.fetch_tabs(client, "OTHER", {"1": "Main"}, timeout=5, max_bytes=1 << 20)
    assert "OTHER" in asked
