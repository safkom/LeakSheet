from __future__ import annotations

import errno
import logging
import os

import pytest

import leaksheet.fetcher as fetcher
from leaksheet.fetcher import async_fetch_and_parse
from tests.conftest import read_synthetic

URL = "https://docs.google.com/spreadsheets/d/FULLDISK/htmlview"
TABS = {"100": read_synthetic("main_tab"), "200": read_synthetic("misc_tab")}
NAMES = {"100": "Unreleased", "200": "Misc"}


def _full(monkeypatch):
    def refuse(path, data):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(fetcher, "_atomic_write_bytes", refuse)


def _read_only(monkeypatch):
    if os.geteuid() == 0:
        pytest.skip("root writes to a read-only folder")
    folder = fetcher.CACHE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o500)


@pytest.mark.parametrize("disk", [_full, _read_only], ids=["full", "read only"])
@pytest.mark.parametrize("fragment", ["", "#gid=100", "#gid=200", "#gid=999"])
async def test_a_tracker_still_loads_when_the_cache_cannot_be_written(
    workbook_client, patch_sheets_client, monkeypatch, caplog, disk, fragment
):
    patch_sheets_client(workbook_client(TABS, tab_names=NAMES))
    expected = await async_fetch_and_parse(URL + fragment, use_cache=False, write_cache=False)
    disk(monkeypatch)
    try:
        with caplog.at_level(logging.WARNING, logger="leaksheet.fetcher"):
            artist = await async_fetch_and_parse(URL + fragment)
    finally:
        fetcher.CACHE_DIR.chmod(0o700)
    assert artist.total_versions == expected.total_versions > 0
    assert any("FULLDISK" in r.getMessage() for r in caplog.records), "the warning names the tracker"
