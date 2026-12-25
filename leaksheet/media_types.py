from __future__ import annotations

import re
from urllib.parse import urlparse

_MIME_MP4 = "audio/mp4"
_MIME_OGG = "audio/ogg"
_MIME_FLAC = "audio/flac"
_MIME_WAV = "audio/wav"
_MIME_MPEG = "audio/mpeg"
MIME_OCTET = "application/octet-stream"


_MIME_CORRECTIONS: dict[str, str] = {
    "audio/m4a": _MIME_MP4,
    "audio/m4b": _MIME_MP4,
    "audio/x-m4a": _MIME_MP4,
}

_NON_MEDIA_SIGNATURES = (b"%PDF", b"PK\x03\x04", b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"Rar!", b"7z\xbc\xaf")


_NON_MEDIA_MIMES = frozenset({
    "application/zip", "application/x-zip-compressed", "application/x-7z-compressed",
    "application/vnd.rar", "application/x-rar-compressed", "application/x-rar",
    "application/gzip", "application/x-gzip", "application/x-tar", "application/pdf", "application/rtf", "text/plain",
})


def is_non_media_mime(mime: str | None) -> bool:
    base = (mime or "").split(";")[0].strip().lower()
    return base in _NON_MEDIA_MIMES or base.startswith("image/")


def is_non_media(head: bytes) -> bool:
    if head.startswith(_NON_MEDIA_SIGNATURES):
        return True
    return head.lstrip()[:9].lower().startswith((b"<!doctype", b"<html"))


def sniff_audio_format(header: bytes) -> str | None:
    if not header:
        return None

    if header[:4] == b"OggS":
        return _MIME_OGG
    if 0 < len(header) < 4 and b"OggS".startswith(header):
        return _MIME_OGG
    if 2 <= len(header) < 4:
        if b"fLaC".startswith(header):
            return _MIME_FLAC
        if b"ID3".startswith(header):
            return _MIME_MPEG

    if header[:4] == b"fLaC":
        return _MIME_FLAC

    if header[:4] == b"RIFF" and (len(header) < 12 or header[8:12] == b"WAVE"):
        return _MIME_WAV

    if header[:3] == b"ID3":
        return _MIME_MPEG

    if len(header) >= 2 and header[0] == 0xFF and (header[1] & 0xE0) == 0xE0:
        return _MIME_MPEG

    if len(header) >= 8 and header[4:8] == b"ftyp":
        return _MIME_MP4

    if len(header) >= 8 and header[4:8] in _MP4_BOXES:
        return _MIME_MP4

    return None


_MP4_BOXES = {b"moov", b"mdat", b"free", b"skip", b"wide", b"pnot"}

SNIFF_BYTES = 16

_EXT_TO_MIME: dict[str, str] = {
    ".m4a": _MIME_MP4,
    ".m4b": _MIME_MP4,
    ".mp3": _MIME_MPEG,
    ".ogg": _MIME_OGG,
    ".oga": _MIME_OGG,
    ".flac": _MIME_FLAC,
    ".aac": "audio/aac",
    ".wav": _MIME_WAV,
}

_CD_FILENAME_RE = re.compile(
    r'filename\*?=(?:UTF-8\'\')?["\']?([^;\n"\']+)', re.IGNORECASE
)


def _ext_from_content_disposition(cd: str) -> str:
    m = _CD_FILENAME_RE.search(cd)
    if m:
        from posixpath import splitext
        _, ext = splitext(m.group(1).strip())
        return ext.lower()
    return ""


def fix_audio_mime(
    ct: str | None,
    url: str | None = None,
    content_disposition: str | None = None,
) -> str:
    if not ct:
        base = ""
    else:
        base = ct.split(";")[0].strip().lower()

    if base in _MIME_CORRECTIONS:
        return _MIME_CORRECTIONS[base]

    if base in (MIME_OCTET, "binary/octet-stream", ""):
        if content_disposition:
            ext = _ext_from_content_disposition(content_disposition)
            if ext in _EXT_TO_MIME:
                return _EXT_TO_MIME[ext]

        if url:
            from posixpath import splitext
            path = urlparse(url).path
            ext = splitext(path)[1].lower()
            if ext in _EXT_TO_MIME:
                return _EXT_TO_MIME[ext]

        return _MIME_MPEG

    return base
