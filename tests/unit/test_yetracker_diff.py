import httpx

from types import SimpleNamespace

from leaksheet import fetcher
from tests.tools import yetracker_diff


def test_local_parse_leaves_the_corpus_cache_untouched(monkeypatch):
    corpus = fetcher.CACHE_DIR
    seen = []

    async def fake_fetch_and_parse(url, **kwargs):
        seen.append(fetcher.CACHE_DIR)
        fetcher.update_art_pointer("leaksheet:art/v2/t/e", src="https://example.test/a.jpg")
        return SimpleNamespace(model_dump_json=lambda: "{}")

    monkeypatch.setattr(fetcher, "async_fetch_and_parse", fake_fetch_and_parse)

    assert yetracker_diff.ours(None) == {}
    assert seen
    assert seen[0] != corpus
    assert list(corpus.glob("imgsrc_*")) == []
    assert fetcher.CACHE_DIR == corpus


def _sheet(*eras):
    return {"eras": [{
        "name": name,
        "sections": [{"name": "", "songs": [{"versions": [{"name": t, "version_tag": None, "notes": ""} for t in titles]}]}],
    } for name, titles in eras]}


def _oracle(*eras):
    return {"eras": [{
        "name": name, "tracks": [{"name": {"title": t, "raw": t}, "notes": ""} for t in titles],
    } for name, titles in eras]}


def test_a_missing_era_counts_all_its_rows_as_unmatched():
    ours = _sheet(("One", ["Copper Rain", "Slow Harbor"]))
    theirs = _oracle(("One", ["Copper Rain", "Slow Harbor"]), ("Two", ["Tin Roof", "River Stone"]))
    assert yetracker_diff.diff_main(ours, theirs) == 50.0


def test_the_check_fails_below_the_wanted_share(monkeypatch):
    monkeypatch.setattr(yetracker_diff, "fetch_all", lambda api: (
        _sheet(("One", ["Copper Rain"])), {"main": _oracle(("One", ["Copper Rain", "Slow Harbor"]))}, "today",
    ))
    assert yetracker_diff.main(["--fail-under", "60"]) == 1
    assert yetracker_diff.main(["--fail-under", "40"]) == 0
    assert yetracker_diff.main([]) == 0


def test_a_site_that_is_down_is_not_a_failed_parse(monkeypatch):
    def down(api):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(yetracker_diff, "fetch_all", down)
    assert yetracker_diff.main(["--fail-under", "95"]) == yetracker_diff.NOT_CHECKED
