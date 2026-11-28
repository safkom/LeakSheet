"""A superset hub tab after a subset tab merges only the songs main lacks."""

import pytest

import leaksheet.fetcher as fetcher
from leaksheet.models import Artist, Era, Section, Song, SongVersion
from leaksheet.fetcher import PhaseTimer, _aggregate_hub_workbook


def _artist(names: list[str]) -> Artist:
    songs = [Song(base_name=n, song_key=n.lower(), versions=[SongVersion(name=n)]) for n in names]
    return Artist(name="X", slug="x", eras=[Era(name="E", sections=[Section(songs=songs)])])


@pytest.mark.asyncio
async def test_superset_tab_after_subset_merges_only_new_songs(monkeypatch):
    async def fake_fetch(url, gid, title, **_kw):
        return ("x", gid)

    parsed = {"a": _artist(["One"]), "b": _artist(["One", "Two"])}
    monkeypatch.setattr(fetcher, "_fetch_gid_page", fake_fetch)
    monkeypatch.setattr(fetcher, "parse_sheet", lambda html, *_a: parsed[html])

    artist = _artist(["Zero"])
    total = await _aggregate_hub_workbook(
        artist, [("a", "Tab A"), ("b", "Tab B")], "u", "T",
        client=None, timeout=5, cache_ttl=0, use_cache=False, t=PhaseTimer(),
    )
    names = [s.base_name for e in artist.eras for sec in e.sections for s in sec.songs]
    assert sorted(names) == ["One", "Two", "Zero"]
    assert total == 2


@pytest.mark.asyncio
async def test_placeholder_titles_in_other_eras_are_not_dropped(monkeypatch):
    async def fake_fetch(url, gid, title, **_kw):
        return ("x", gid)

    def untitled(era: str) -> Artist:
        song = Song(base_name="Untitled", song_key="", versions=[SongVersion(name="Untitled")])
        return Artist(name="X", slug="x", eras=[Era(name=era, sections=[Section(songs=[song])])])

    parsed = {"a": untitled("Other")}
    monkeypatch.setattr(fetcher, "_fetch_gid_page", fake_fetch)
    monkeypatch.setattr(fetcher, "parse_sheet", lambda html, *_a: parsed[html])

    artist = untitled("Main")
    await _aggregate_hub_workbook(
        artist, [("a", "Tab A")], "u", "T",
        client=None, timeout=5, cache_ttl=0, use_cache=False, t=PhaseTimer(),
    )
    assert sum(len(sec.songs) for e in artist.eras for sec in e.sections) == 2


def _sections(artist: Artist) -> list[tuple[str, str]]:
    return [(e.name, s.name) for e in artist.eras for s in e.sections]


def _names(artist: Artist) -> list[str]:
    return [s.base_name for e in artist.eras for sec in e.sections for s in sec.songs]


async def _aggregate(monkeypatch, artist, parsed, candidates, **kw):
    """Run the merge with every tab fetched as its own gid; returns (total, fetch calls)."""
    calls = []

    async def fake_fetch(url, gid, title, **fetch_kw):
        calls.append((url, gid, title, fetch_kw))
        return ("x", gid)

    monkeypatch.setattr(fetcher, "_fetch_gid_page", fake_fetch)
    monkeypatch.setattr(fetcher, "parse_sheet", lambda html, *_a: parsed[html])
    total = await _aggregate_hub_workbook(
        artist, candidates, "u", "Title",
        client=None, timeout=5, cache_ttl=0, use_cache=False, **kw,
    )
    return total, calls


@pytest.mark.asyncio
async def test_no_candidates_merge_nothing_and_say_nothing(monkeypatch):
    events: list[dict] = []
    total, calls = await _aggregate(
        monkeypatch, _artist(["Zero"]), {}, [], t=PhaseTimer(on_progress=events.append)
    )
    assert (total, calls, events) == (0, [], [])


@pytest.mark.asyncio
async def test_the_merge_announces_its_tab_count_and_fetches_with_the_workbook_title(monkeypatch):
    events: list[dict] = []
    parsed = {"a": _artist(["One"]), "b": _artist(["Two"])}
    _total, calls = await _aggregate(
        monkeypatch, _artist(["Zero"]), parsed, [("a", "Tab A"), ("b", "Tab B")],
        t=PhaseTimer(on_progress=events.append),
    )
    assert [(e["stage"], e["message"]) for e in events] == [("tabs", "Merging 2 catalogue tabs")]
    assert {(url, gid, title) for url, gid, title, _kw in calls} == {("u", "a", "Title"), ("u", "b", "Title")}


@pytest.mark.asyncio
async def test_a_tab_with_nothing_new_leaves_the_tree_untouched(monkeypatch):
    artist = _artist(["Zero", "One"])
    before = _sections(artist)
    total, _calls = await _aggregate(
        monkeypatch, artist, {"a": _artist(["Zero", "One"])}, [("a", "Tab A")], t=PhaseTimer()
    )
    assert total == 0
    assert _sections(artist) == before


@pytest.mark.asyncio
async def test_songs_merged_from_one_tab_stay_known_to_the_tabs_after_it(monkeypatch):
    artist = _artist(["Zero"])
    parsed = {"a": _artist(["One"]), "b": _artist(["Zero"])}
    total, _calls = await _aggregate(
        monkeypatch, artist, parsed, [("a", "Tab A"), ("b", "Tab B")], t=PhaseTimer()
    )
    assert sorted(_names(artist)) == ["One", "Zero"]
    assert total == 1


def _metadata(**kw):
    from leaksheet.models import ParseMetadata

    return ParseMetadata(**kw)


class TestMergeParseMetadata:
    def _with(self, metadata) -> Artist:
        artist = _artist(["One"])
        artist.parse_metadata = metadata
        return artist

    def test_an_artist_without_metadata_takes_an_independent_copy(self):
        extra = self._with(_metadata(total_rows=4, unmatched_rows=["a"]))
        artist = self._with(None)
        fetcher._merge_parse_metadata(artist, extra)
        assert artist.parse_metadata == extra.parse_metadata
        assert artist.parse_metadata is not extra.parse_metadata
        assert artist.parse_metadata.unmatched_rows is not extra.parse_metadata.unmatched_rows

    def test_a_tab_without_metadata_changes_nothing(self):
        artist = self._with(_metadata(total_rows=4))
        fetcher._merge_parse_metadata(artist, self._with(None))
        assert artist.parse_metadata.total_rows == 4

    def test_counters_add_and_dropped_columns_are_unioned_in_order(self):
        artist = self._with(_metadata(total_rows=4, song_rows=2, dropped_columns=["x"]))
        extra = self._with(_metadata(total_rows=3, song_rows=1, dropped_columns=["x", "y"]))
        fetcher._merge_parse_metadata(artist, extra)
        assert (artist.parse_metadata.total_rows, artist.parse_metadata.song_rows) == (7, 3)
        assert artist.parse_metadata.dropped_columns == ["x", "y"]

    @pytest.mark.parametrize("held, taken", [(0, 50), (49, 1), (50, 0)])
    def test_the_unmatched_sample_never_passes_its_cap(self, held, taken):
        artist = self._with(_metadata(unmatched_rows=[f"h{i}" for i in range(held)]))
        extra = self._with(_metadata(unmatched_rows=[f"e{i}" for i in range(60)]))
        fetcher._merge_parse_metadata(artist, extra)
        merged = artist.parse_metadata.unmatched_rows
        assert len(merged) == held + taken
        assert merged[held:] == [f"e{i}" for i in range(taken)]


@pytest.mark.asyncio
async def test_a_tab_whose_keyed_songs_all_exist_is_skipped_placeholders_included(monkeypatch):
    def with_placeholder() -> Artist:
        artist = _artist(["Zero"])
        artist.eras[0].sections[0].songs.append(
            Song(base_name="Untitled", song_key="", versions=[SongVersion(name="Untitled")])
        )
        return artist

    artist = with_placeholder()
    total, _calls = await _aggregate(monkeypatch, artist, {"a": with_placeholder()}, [("a", "Tab A")], t=PhaseTimer())
    assert total == 0
    assert _names(artist) == ["Zero", "Untitled"]
