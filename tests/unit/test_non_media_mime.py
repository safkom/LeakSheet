from __future__ import annotations

import pytest

from leaksheet.media_types import is_non_media_mime


@pytest.mark.parametrize("mime", [
    "application/zip", "application/x-zip-compressed", "application/x-7z-compressed", "application/vnd.rar",
    "application/x-rar-compressed", "application/x-rar", "application/gzip", "application/x-gzip",
    "application/x-tar", "application/pdf", "application/rtf", "image/png", "text/plain", "APPLICATION/ZIP; charset=binary",
])
def test_archives_documents_and_pictures_are_not_media(mime):
    assert is_non_media_mime(mime)


@pytest.mark.parametrize("mime", [
    None, "", "audio/mpeg", "video/mp4", "application/ogg", "application/octet-stream", "text/html", "application/json",
])
def test_a_type_that_proves_nothing_stays_open(mime):
    assert not is_non_media_mime(mime)
