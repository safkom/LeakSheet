"""Regression test for a real bug found against yetracker.net: a URL whose
GID fragment points at the Misc tab itself (e.g. copied from the browser
while viewing that tab) was silently parsed as if it were the main
eras/songs tab, because parse_sheet's Era/Name/Available/Quality columns are
similar enough to the Misc tab's grammar to extract a plausible-looking but
wrong "eras" list from it — which then skipped discovery of the real main
tab and skipped parsing the Misc tab as misc entries entirely.

The fix classifies the requested GID against the workbook's tab listing
before trusting parse_sheet on it. These tests cover the two pure functions
that decision is built from (async_fetch_and_parse uses _get_content_tabs),
using the exact tab-listing shape (and the exact "Misc" tab name) that
yetracker.net's real page embeds.
"""

import pytest

from leaksheet.fetcher import _discover_named_tabs, _file_content_tabs, _get_content_tabs
from leaksheet.models import Artist, MiscEntry

# Real items.push() JS shape from yetracker.net's /htmlview page (trimmed to
# the fields these functions read).
YETRACKER_TAB_LISTING_JS = """
<script>
items.push({name: "Unreleased", pageUrl: "/htmlview/sheet?headers=true&gid=34972268", gid: "34972268", isSelected: true});
items.push({name: "Released", pageUrl: "/htmlview/sheet?headers=true&gid=762588265", gid: "762588265"});
items.push({name: "Art", pageUrl: "/htmlview/sheet?headers=true&gid=1219860820", gid: "1219860820"});
items.push({name: "Misc", pageUrl: "/htmlview/sheet?headers=true&gid=70063278", gid: "70063278"});
items.push({name: "Groupbuys", pageUrl: "/htmlview/sheet?headers=true&gid=1022200924", gid: "1022200924"});
</script>
"""


class TestDiscoverNamedTabs:
    def test_extracts_every_tab_name_and_gid(self):
        tabs = _discover_named_tabs(YETRACKER_TAB_LISTING_JS)
        assert tabs["34972268"] == "Unreleased"
        assert tabs["1219860820"] == "Art"
        assert tabs["70063278"] == "Misc"
        assert tabs["1022200924"] == "Groupbuys"

    def test_empty_html_yields_no_tabs(self):
        assert _discover_named_tabs("<html><body>no tabs here</body></html>") == {}


class TestContentTabClassification:
    def test_identifies_the_misc_tab_gid(self):
        tabs = _discover_named_tabs(YETRACKER_TAB_LISTING_JS)
        by_kind = {kind: gid for gid, kind, _name in _get_content_tabs(tabs)}
        assert by_kind["misc"] == "70063278"

    def test_main_and_art_tabs_are_not_content(self):
        tabs = _discover_named_tabs(YETRACKER_TAB_LISTING_JS)
        content_gids = {gid for gid, _kind, _name in _get_content_tabs(tabs)}
        assert "34972268" not in content_gids  # Unreleased (main tab)
        assert "1219860820" not in content_gids  # Art
        assert "1022200924" not in content_gids  # Groupbuys (deliberately unparsed)

    def test_music_videos_tab_is_classified_separately(self):
        tabs = {"1": "Unreleased", "2": "Music Videos"}
        assert _get_content_tabs(tabs) == [("2", "music_videos", "Music Videos")]

    def test_misc_sorts_before_music_videos(self):
        tabs = {"1": "Music Videos", "2": "Misc"}
        assert _get_content_tabs(tabs) == [
            ("2", "misc", "Misc"),
            ("1", "music_videos", "Music Videos"),
        ]

    def test_no_content_tabs(self):
        tabs = {"1": "Unreleased", "2": "Art", "3": "Groupbuys"}
        assert _get_content_tabs(tabs) == []

    def test_this_is_the_exact_decision_the_gid_shortcut_relies_on(self):
        """Mirrors `gid_is_misc_tab = gid in {g for g, _k, _n in
        _get_content_tabs(named_tabs)}` from async_fetch_and_parse for the
        real yetracker.net Misc tab GID — this must be True so the
        gid-shortcut skips parse_sheet and falls through to full tab
        discovery instead."""
        tabs = _discover_named_tabs(YETRACKER_TAB_LISTING_JS)
        requested_gid = "70063278"  # what a URL like ".../#gid=70063278" carries
        gid_is_misc_tab = requested_gid in {
            g for g, _kind, _n in _get_content_tabs(tabs)
        }
        assert gid_is_misc_tab is True


class TestFileContentTabs:
    """Entries land on the artist by tab kind; badge tabs only annotate."""

    @staticmethod
    def _filed(content_tabs, results):
        artist = Artist(name="SynthWave", slug="synthwave", eras=[])
        badge = _file_content_tabs(artist, content_tabs, results)
        return artist, badge

    def test_misc_and_music_video_entries_are_flat_and_in_tabs(self):
        misc, video = MiscEntry(name="m", source_tab="misc"), MiscEntry(name="v", source_tab="music_videos")
        artist, badge = self._filed(
            [("1", "misc", "Misc"), ("2", "music_videos", "Music Videos")],
            {"1": [misc], "2": [video]},
        )
        assert artist.misc_entries == [misc, video]
        assert [(t.kind, t.name) for t in artist.tabs] == [("misc", "Misc"), ("music_videos", "Music Videos")]
        assert badge == []

    def test_other_kinds_get_a_tab_but_stay_out_of_the_flat_list(self):
        entry = MiscEntry(name="s", source_tab="stems")
        artist, badge = self._filed([("1", "stems", "Stems")], {"1": [entry]})
        assert artist.misc_entries == []
        assert [(t.kind, t.entries) for t in artist.tabs] == [("stems", [entry])]
        assert badge == []

    def test_badge_kinds_are_returned_not_filed(self):
        entry = MiscEntry(name="b", source_tab="best_of")
        artist, badge = self._filed([("1", "best_of", "Best Of")], {"1": [entry]})
        assert (artist.misc_entries, artist.tabs) == ([], [])
        assert badge == [("best_of", [entry])]

    def test_a_tab_with_no_entries_is_dropped(self):
        artist, badge = self._filed([("1", "misc", "Misc"), ("2", "stems", "Stems")], {"1": []})
        assert (artist.misc_entries, artist.tabs, badge) == ([], [], [])


class TestRequestedGidShortcut:
    """`_parse_requested_gid` with its fetches replaced: what it asks for, reports and hands on."""

    CLIENT = object()
    HTML = "<table>tab</table>"
    TABS = {"1": "Unreleased", "2": "Early Songs", "3": "Art", "4": "Misc"}

    @staticmethod
    def _artist(songs: int = 1, eras: int = 1) -> Artist:
        from leaksheet.models import Era, Section, Song, SongVersion

        made = [Song(base_name=f"s{i}", versions=[SongVersion(name=f"s{i}")]) for i in range(songs)]
        return Artist(
            name="SynthWave", slug="synthwave",
            eras=[Era(name=f"e{i}", sections=[Section(songs=made if i == 0 else [])]) for i in range(eras)],
        )

    @pytest.fixture
    def harness(self, monkeypatch):
        """Run `_parse_requested_gid`; `calls` records every collaborator's arguments."""
        import leaksheet.fetcher as fetcher
        from leaksheet.fetcher import PhaseTimer

        calls: dict = {}

        async def fake_fetch(url, **kw):
            calls["fetch"] = (url, kw)
            return self.HTML, "Synth Title"

        def fake_parse(html, name, url_norm):
            calls["parse"] = (html, name, url_norm)
            return calls["artist"]

        async def fake_cache(url, artist, t=None):
            calls["cache"] = url

        monkeypatch.setattr(fetcher, "async_fetch_sheet_html", fake_fetch)
        monkeypatch.setattr(fetcher, "parse_sheet", fake_parse)
        monkeypatch.setattr(fetcher, "_async_set_cached_parsed", fake_cache)

        async def run_it(gid, *, tabs=None, artist=None, paths=None):
            events: list[dict] = []
            calls["artist"] = artist or self._artist()
            named = self.TABS if tabs is None else tabs

            async def listing(_run):
                return named, paths or {"1": "u/1.html"}

            async def load_secondary(*args):
                calls["secondary"] = args

            monkeypatch.setattr(fetcher, "_base_tab_listing", listing)
            timer = PhaseTimer(on_progress=events.append)
            run = fetcher._FetchRun(
                "https://tracker.example/#gid=1", "https://tracker.example/", "Given Name", self.CLIENT,
                timeout=7.5, cache_ttl=123.0, use_cache=False, write_cache=True, t=timer,
            )
            run.load_secondary = load_secondary
            calls["result"] = await fetcher._parse_requested_gid(run, gid)
            calls["events"], calls["timer"] = events, timer
            return calls

        return run_it

    async def test_the_tab_is_fetched_with_the_runs_settings_and_parsed_under_its_name(self, harness):
        calls = await harness("1")
        assert calls["fetch"] == (
            "https://tracker.example/#gid=1",
            {"gid": "1", "timeout": 7.5, "cache_ttl": 123.0, "use_cache": False},
        )
        assert calls["parse"] == (self.HTML, "Given Name", "https://tracker.example/")
        assert calls["result"] is calls["artist"]
        assert calls["cache"] == "https://tracker.example/"

    async def test_each_stage_is_timed_and_the_parse_is_announced_by_tab_name(self, harness):
        from leaksheet.fetcher import _megabytes

        calls = await harness("1")
        assert set(calls["timer"].phases) == {"gid_fetch", "parse", "stage_select", "stage_enrich"}
        assert calls["events"] == [{
            "type": "progress", "stage": "parsing", "message": f"Parsing Unreleased ({_megabytes(self.HTML)})",
        }]

    async def test_an_unnamed_tab_is_announced_generically(self, harness):
        calls = await harness("9", tabs={"1": "Unreleased"})
        assert calls["events"][0]["message"].startswith("Parsing the tab (")

    async def test_art_and_content_tabs_load_into_the_same_artist(self, harness):
        calls = await harness("1")
        artist, art_gid, content_tabs, title, paths = calls["secondary"]
        assert artist is calls["artist"]
        assert (art_gid, content_tabs, title, paths) == ("3", [("4", "misc", "Misc")], "Synth Title", {"1": "u/1.html"})

    async def test_a_better_unreleased_tab_sends_discovery_on(self, harness):
        assert (await harness("1", tabs={"1": "Songs", "2": "Unreleased"}))["result"] is None

    @pytest.mark.parametrize("tabs", [
        {"1": "Unreleased", "2": "Early Songs"},  # the requested tab is the unreleased one
        {"1": "Songs", "2": "Early Songs"},  # no unreleased tab at all
        {},  # base page unreadable: parse_sheet is trusted
    ])
    async def test_the_requested_tab_stands_when_no_other_tab_is_unreleased(self, harness, tabs):
        calls = await harness("1", tabs=tabs)
        assert calls["result"] is calls["artist"]

    @pytest.mark.parametrize("songs, eras", [(0, 3), (0, 0)])
    async def test_a_tab_without_songs_is_never_the_tracker(self, harness, songs, eras):
        # Eras alone mean a hub tab; discovery must still run.
        assert (await harness("1", artist=self._artist(songs=songs, eras=eras)))["result"] is None

    async def test_a_tab_with_songs_but_no_eras_is_never_the_tracker(self, harness):
        artist = self._artist()
        artist.eras = []
        assert (await harness("1", artist=artist))["result"] is None
