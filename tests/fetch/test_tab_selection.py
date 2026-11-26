"""End-to-end tab selection through the REAL async fetch pipeline, offline.

Drives ``async_fetch_and_parse`` against a synthetic multi-tab workbook served
by ``httpx.MockTransport`` (injected via ``_get_sheets_client``). This is the
coverage the suite was missing: everything between "here is a URL" and
``parse_sheet`` — base-page fetch, GID discovery, tab prioritization, the
misc-tab-GID guard, misc-entry merge, and Art-tab image application — none of
which the parse-only harnesses touched.

All tests pass ``use_cache=False, write_cache=False`` so no run reads or writes
the (already tmp-isolated) file cache.
"""

from __future__ import annotations

import httpx
import pytest

from leaksheet.fetcher import async_fetch_and_parse
from tests.conftest import make_workbook_handler, read_synthetic

URL = "https://docs.google.com/spreadsheets/d/SYNTH123/htmlview"

# gid → tab HTML for the full synthetic workbook.
WORKBOOK = {
    "100": read_synthetic("main_tab"),
    "200": read_synthetic("misc_tab"),
    "300": read_synthetic("art_tab"),
    "400": read_synthetic("recent_tab"),
}
TAB_NAMES = {"100": "Unreleased", "200": "Misc", "300": "Art", "400": "Recent"}


async def _fetch(client, patch_sheets_client, **kwargs):
    patch_sheets_client(client)
    return await async_fetch_and_parse(URL, use_cache=False, write_cache=False, **kwargs)


class TestPublishedSheet:
    async def test_every_request_stays_under_the_published_pubhtml_path(self, patch_sheets_client):
        # htmlview 404s for a /d/e/ id, so one request off pubhtml fails the whole load.
        inner = make_workbook_handler(WORKBOOK, tab_names=TAB_NAMES)
        paths: list[str] = []

        def spy(request: httpx.Request) -> httpx.Response:
            paths.append(request.url.path)
            return inner.handler(request)

        patch_sheets_client(httpx.AsyncClient(transport=httpx.MockTransport(spy), follow_redirects=True))
        artist = await async_fetch_and_parse(
            "https://docs.google.com/spreadsheets/d/e/2PACX-1vSYNTH/pubhtml",
            use_cache=False, write_cache=False,
        )
        assert artist.total_songs == 4
        assert paths
        assert all(p.startswith("/spreadsheets/d/e/2PACX-1vSYNTH/pubhtml") for p in paths), paths


class TestPrimaryTabSelection:
    async def test_selects_unreleased_and_merges_secondary_tabs(
        self, workbook_client, patch_sheets_client
    ):
        client = workbook_client(WORKBOOK, tab_names=TAB_NAMES)
        artist = await _fetch(client, patch_sheets_client)

        # Main "Unreleased" tab won — not the small "Recent" landing tab.
        assert [e.name for e in artist.eras] == ["Debut Era", "Sophomore Era"]
        assert artist.total_songs == 4

        # The main tab has no covers, so nothing proves the Art tab's images are them.
        assert [e.art_url for e in artist.eras] == [None, None]

        # Misc tab merged into misc_entries, kept out of the era tree.
        assert [m.name for m in artist.misc_entries] == ["Music Video One", "Interview Clip"]
        assert {m.source_tab for m in artist.misc_entries} == {"misc"}

    async def test_unreleased_wins_even_when_not_first_discovered(
        self, workbook_client, patch_sheets_client
    ):
        # Put Recent ahead of Unreleased in discovery order; prioritization must
        # still move the Unreleased tab to the front.
        names = {"400": "Recent", "100": "Unreleased", "200": "Misc"}
        client = workbook_client(
            {"400": WORKBOOK["400"], "100": WORKBOOK["100"], "200": WORKBOOK["200"]},
            tab_names=names,
        )
        artist = await _fetch(client, patch_sheets_client)
        assert [e.name for e in artist.eras] == ["Debut Era", "Sophomore Era"]

    async def test_no_unreleased_tab_picks_most_eras(
        self, workbook_client, patch_sheets_client
    ):
        # Neither tab is named like the unreleased/main tab → the one with the
        # most eras (the real tracker) must win over the 1-era Recent tab.
        names = {"100": "Songs", "400": "Recent"}
        client = workbook_client(
            {"100": WORKBOOK["100"], "400": WORKBOOK["400"]}, tab_names=names
        )
        artist = await _fetch(client, patch_sheets_client)
        assert artist.total_songs == 4
        assert "Recently Added" not in [e.name for e in artist.eras]


class TestMiscTabGidRegression:
    """A URL pointing straight at the Misc tab's GID must NOT be parsed as the
    main sheet — parse_sheet can extract a plausible-but-wrong era list from the
    misc grammar. The fetcher must recognize the GID as a misc tab and fall
    through to full discovery. (This is the bug tests/fetch/test_gid_misc_tab.py
    documents at the unit level; here it's verified end-to-end.)"""

    async def test_requested_misc_gid_falls_through_to_main(
        self, workbook_client, patch_sheets_client
    ):
        client = workbook_client(WORKBOOK, tab_names=TAB_NAMES)
        artist = await _fetch(client, patch_sheets_client, gid="200")  # 200 == Misc
        # Real main tab parsed, not garbage from the misc tab.
        assert [e.name for e in artist.eras] == ["Debut Era", "Sophomore Era"]
        assert artist.total_songs == 4
        # And the misc tab is still consumed as misc entries, not lost.
        assert len(artist.misc_entries) == 2

    async def test_requested_main_gid_short_circuits(
        self, workbook_client, patch_sheets_client
    ):
        # A direct link to the main tab's GID returns it immediately (and still
        # discovers/merges the secondary tabs).
        client = workbook_client(WORKBOOK, tab_names=TAB_NAMES)
        artist = await _fetch(client, patch_sheets_client, gid="100")
        assert [e.name for e in artist.eras] == ["Debut Era", "Sophomore Era"]


class TestExcludedTabsNeverWin:
    """A tab the fetcher deliberately does not parse ("Recent", "Tracklist", …) must
    not become the tracker: the result is cached under the gid-less URL every user
    reads, so a subset would replace the whole catalogue for 1-24 h."""

    async def test_requested_recent_gid_falls_through_to_main(
        self, workbook_client, patch_sheets_client
    ):
        names = {"100": "Songs", "400": "Recent"}
        client = workbook_client({"100": WORKBOOK["100"], "400": WORKBOOK["400"]}, tab_names=names)
        artist = await _fetch(client, patch_sheets_client, gid="400")
        assert [e.name for e in artist.eras] == ["Debut Era", "Sophomore Era"]

    async def test_discovery_never_picks_an_excluded_tab(
        self, workbook_client, patch_sheets_client
    ):
        # The excluded tab is the bigger one and comes first: it still loses.
        names = {"400": "Recent", "100": "Songs"}
        client = workbook_client({"400": WORKBOOK["100"], "100": WORKBOOK["400"]}, tab_names=names)
        artist = await _fetch(client, patch_sheets_client)
        assert [e.name for e in artist.eras] == ["Recently Added"]


class TestHubWorkbook:
    """A workbook whose main tab is a hub of category descriptions, with the
    catalogue split across unclassified sibling tabs (Avicii, 2026-07-27).

    Two things had to hold: the song-less hub must not win selection, and the
    sibling tabs must be merged in. Before both, Avicii returned 0 songs.
    """

    HUB_WORKBOOK = {
        "100": read_synthetic("hub_tab"),        # "Main" — eras, no songs
        "500": read_synthetic("catalogue_tab"),  # unclassified, has songs
        "400": read_synthetic("recent_tab"),     # deliberately excluded
    }
    HUB_NAMES = {"100": "Main", "500": "Rare & Lost", "400": "Recent"}

    async def test_song_less_hub_never_wins_selection(
        self, workbook_client, patch_sheets_client
    ):
        client = workbook_client(self.HUB_WORKBOOK, tab_names=self.HUB_NAMES)
        artist = await _fetch(client, patch_sheets_client)
        # "Catalogue Index" is the hub's own era — it must not be the answer.
        assert artist.total_songs > 0
        assert [e.name for e in artist.eras][0] != "Catalogue Index"

    async def test_sibling_catalogue_tabs_are_merged(
        self, workbook_client, patch_sheets_client
    ):
        workbook = dict(self.HUB_WORKBOOK)
        workbook["600"] = read_synthetic("main_tab")
        names = dict(self.HUB_NAMES, **{"600": "Leaks"})
        client = workbook_client(workbook, tab_names=names)
        artist = await _fetch(client, patch_sheets_client)

        eras = {e.name: e for e in artist.eras}
        # main_tab's 4 songs + catalogue_tab's 3.
        assert artist.total_songs == 7
        # Existing era gains a section named after the sibling tab.
        debut_sections = {s.name: len(s.songs) for s in eras["Debut Era"].sections}
        assert debut_sections.get("Rare & Lost") == 1
        # New era is appended whole, with no synthetic section header.
        assert "Rarities" in eras
        assert [s.name for s in eras["Rarities"].sections] == [""]

    async def test_excluded_tabs_are_not_aggregated(
        self, workbook_client, patch_sheets_client
    ):
        workbook = dict(self.HUB_WORKBOOK)
        workbook["600"] = read_synthetic("main_tab")
        names = dict(self.HUB_NAMES, **{"600": "Leaks"})
        client = workbook_client(workbook, tab_names=names)
        artist = await _fetch(client, patch_sheets_client)
        # gid 400 is "Recent" — a duplicate view, never extra catalogue.
        assert "Recently Added" not in [e.name for e in artist.eras]

    async def test_healthy_workbook_skips_aggregation(
        self, workbook_client, patch_sheets_client
    ):
        # No hub → the unclassified "Rare & Lost" tab is left alone, so a
        # normal tracker never pays for the extra fetches.
        workbook = {"100": read_synthetic("main_tab"), "500": read_synthetic("catalogue_tab")}
        client = workbook_client(workbook, tab_names={"100": "Unreleased", "500": "Rare & Lost"})
        artist = await _fetch(client, patch_sheets_client)
        assert artist.total_songs == 4
        assert "Rarities" not in [e.name for e in artist.eras]

    async def test_failing_sibling_tab_does_not_break_request(
        self, workbook_client, patch_sheets_client
    ):
        workbook = dict(self.HUB_WORKBOOK)
        workbook["600"] = read_synthetic("main_tab")
        names = dict(self.HUB_NAMES, **{"600": "Leaks"})
        client = workbook_client(workbook, tab_names=names, fail_gids={"500"})
        artist = await _fetch(client, patch_sheets_client)
        assert artist.total_songs == 4  # main tab only, request still succeeds


class TestSourceUrlAndResilience:
    @pytest.mark.parametrize("variant", [
        "https://docs.google.com/spreadsheets/d/SYNTH123/edit?usp=sharing",
        "https://docs.google.com/spreadsheets/d/SYNTH123/edit#gid=100",
        "docs.google.com/spreadsheets/d/SYNTH123/htmlview",
    ])
    async def test_source_url_is_the_normalized_url(
        self, workbook_client, patch_sheets_client, variant
    ):
        # The parse is shared by every URL variant of the tracker, so it must not carry
        # whichever variant happened to trigger it into everyone's Recents.
        patch_sheets_client(workbook_client(WORKBOOK, tab_names=TAB_NAMES))
        artist = await async_fetch_and_parse(variant, use_cache=False, write_cache=False)
        assert artist.source_url == URL

    async def test_failing_secondary_tab_does_not_break_request(
        self, workbook_client, patch_sheets_client
    ):
        # Art tab (gid 300) 503s — the request must still succeed with the main
        # eras and misc entries; art just isn't upgraded.
        client = workbook_client(WORKBOOK, tab_names=TAB_NAMES, fail_gids={"300"})
        artist = await _fetch(client, patch_sheets_client)
        assert artist.total_songs == 4
        assert len(artist.misc_entries) == 2


class TestHubWorkbookAccounting:
    """The merged artist's parse_metadata must describe the WHOLE artist.

    parse_metadata is what makes silent data loss measurable (the identity
    total == song + skipped + footer + other). Left describing only the
    winning tab, it would under-report every hub workbook — and the
    skipped-ratio health check reads it.
    """

    async def test_row_accounting_covers_merged_tabs(
        self, workbook_client, patch_sheets_client
    ):
        workbook = {
            "100": read_synthetic("hub_tab"),
            "500": read_synthetic("catalogue_tab"),
            "600": read_synthetic("main_tab"),
        }
        names = {"100": "Main", "500": "Rare & Lost", "600": "Leaks"}
        artist = await _fetch(
            workbook_client(workbook, tab_names=names), patch_sheets_client
        )
        md = artist.parse_metadata
        assert md is not None
        # Identity holds across the merge.
        assert md.total_rows == (
            md.song_rows + md.skipped_rows + md.footer_rows + md.other_rows
        )
        # And it counts the sibling's rows, not just the winner's.
        assert md.song_rows == artist.total_versions

    def test_hub_tab_is_not_re_fetched_as_a_candidate(self):
        from leaksheet import fetcher

        names = {"100": "Main", "500": "Rare & Lost", "600": "Leaks"}
        cands = fetcher._hub_workbook_candidates(names, {"600", "100", None})
        assert [g for g, _ in cands] == ["500"]


class TestHubDuplicateGuard:
    async def test_mystery_titled_tab_is_not_read_as_a_duplicate(
        self, workbook_client, patch_sheets_client, tmp_path
    ):
        """A sibling tab of unidentifiable titles must still merge.

        "???" and "??" both normalise to the empty key, so comparing raw key
        sets made a whole tab of mystery tracks look like one big duplicate of
        any main tab that had a single "???" row.
        """
        mystery = (
            "<html><body><table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Available</td>"
            "<td>Quality</td><td>Link(s)</td></tr>"
            "<tr><td>2 Full</td><td>Vault</td><td></td><td></td><td></td><td></td></tr>"
            "<tr><td>Vault</td><td>???</td><td></td><td>Full</td><td>High Quality</td>"
            "<td><a href='https://pillows.su/f/m1'>a</a></td></tr>"
            "<tr><td>Vault</td><td>??</td><td></td><td>Full</td><td>High Quality</td>"
            "<td><a href='https://pillows.su/f/m2'>b</a></td></tr>"
            "</table></body></html>"
        )
        main_with_placeholder = read_synthetic("main_tab").replace(
            "<td>Debut Era</td><td>⭐ Sunrise</td>", "<td>Debut Era</td><td>???</td>", 1
        )
        workbook = {
            "100": read_synthetic("hub_tab"),
            "600": main_with_placeholder,
            "700": mystery,
        }
        names = {"100": "Main", "600": "Leaks", "700": "Vault Tapes"}
        artist = await _fetch(
            workbook_client(workbook, tab_names=names), patch_sheets_client
        )
        assert "Vault" in [e.name for e in artist.eras]


class TestHubSectionIdentity:
    def test_same_named_tabs_reuse_one_section(self):
        """Two siblings merging into one era must not create two sections
        with the same name — the iOS row id is era+group+name, so a duplicate
        silently drops rows from the list."""
        from leaksheet.fetcher import _merge_aggregated_eras
        from leaksheet.models import Artist, Era, Section, Song, SongVersion

        def artist_with(era_name, *songs):
            return Artist(name="T", slug="t", eras=[Era(name=era_name, sections=[
                Section(songs=[
                    Song(base_name=n, versions=[SongVersion(name=n)]) for n in songs
                ])
            ])])

        target = artist_with("Debut Era", "One")
        _merge_aggregated_eras(target, "Extras", artist_with("Debut Era", "Two"))
        _merge_aggregated_eras(target, "Extras", artist_with("Debut Era", "Three"))

        named = [s for s in target.eras[0].sections if s.name == "Extras"]
        assert len(named) == 1
        assert [s.base_name for s in named[0].songs] == ["Two", "Three"]


class TestPrivateSheetPropagates:
    """A 403 from the sheet is an answer, not a failure to retry.

    The gid branch caught (FetchError, httpx.HTTPError, ValueError) and fell
    through to full discovery. AccessDeniedError is a FetchError, so "this
    tracker is private" was swallowed and re-surfaced as whatever discovery
    failed with — making the API's dedicated 403, the one that says the sheet
    is private instead of echoing a provider's wording, unreachable from here.
    """

    async def test_access_denied_is_not_swallowed_by_the_gid_branch(
        self, workbook_client, patch_sheets_client, monkeypatch
    ):
        from leaksheet import fetcher
        from leaksheet.fetcher import AccessDeniedError

        async def denied(url, **kwargs):
            raise AccessDeniedError(f"Access denied (403): {url}")

        patch_sheets_client(workbook_client(WORKBOOK, tab_names=TAB_NAMES))
        monkeypatch.setattr(fetcher, "async_fetch_sheet_html", denied)

        with pytest.raises(AccessDeniedError):
            await async_fetch_and_parse(
                f"{URL}#gid=100", use_cache=False, write_cache=False
            )


def _with_cover(token: str) -> str:
    """The main tab with a cover on its first era, signed with *token* as Google does."""
    cell = "<td>(2018) (SynthWave forms the group)</td><td></td>"
    assert cell in WORKBOOK["100"]
    return WORKBOOK["100"].replace(
        cell,
        "<td>(2018) (SynthWave forms the group)</td>"
        f'<td><img src="https://docs.google.com/sheets-images-rt/{token}=w340-h339"></td>',
        1,
    )


class TestStableCoverKeys:
    """Google re-signs cover URLs on every fetch; a payload carrying them changed its
    ETag on every revalidation. See docs/decisions.md::api.py::_era_art_base."""

    async def test_reparses_with_new_tokens_serialize_identically(
        self, workbook_client, patch_sheets_client
    ):
        from leaksheet.fetcher import serialize_artist

        bodies = []
        for token in ("token-one", "token-two"):
            patch_sheets_client(
                workbook_client({**WORKBOOK, "100": _with_cover(token)}, tab_names=TAB_NAMES)
            )
            artist = await async_fetch_and_parse(URL, use_cache=False, write_cache=False)
            assert artist.eras[0].art_url.startswith("leaksheet:art/v2/")
            assert artist._art_sources["Debut Era"].endswith(f"{token}=w340-h339")
            bodies.append(serialize_artist(artist)[0])
        assert bodies[0] == bodies[1]


class TestWallClockStages:
    """Server-Timing sums concurrent fetches, so it could not say where a slow cold
    load spent its time; the sequential stages are timed on their own."""

    @pytest.mark.parametrize("gid", [None, "100"])
    async def test_stages_are_timed(self, workbook_client, patch_sheets_client, gid):
        from leaksheet.fetcher import PhaseTimer

        timer = PhaseTimer()
        patch_sheets_client(workbook_client(WORKBOOK, tab_names=TAB_NAMES))
        await async_fetch_and_parse(URL, gid=gid, use_cache=False, write_cache=False, timer=timer)
        assert {"base_fetch", "stage_select", "stage_enrich"} <= set(timer.phases)


class TestProgressEvents:
    """The real pipeline reports what it is doing, in order, with real names."""

    async def test_a_discovery_parse_reports_each_stage(
        self, workbook_client, patch_sheets_client
    ):
        from leaksheet.fetcher import PhaseTimer

        events: list[dict] = []
        patch_sheets_client(workbook_client(WORKBOOK, tab_names=TAB_NAMES))
        await async_fetch_and_parse(
            URL, use_cache=False, write_cache=True,
            timer=PhaseTimer(on_progress=events.append),
        )

        stages = [e["stage"] for e in events]
        # Each stage appears, and they never go backwards.
        order = ["fetching", "parsing", "tabs", "saving"]
        assert [s for s in order if s in stages] == order
        assert [order.index(s) for s in stages] == sorted(order.index(s) for s in stages)

        messages = [e["message"] for e in events]
        assert any("Unreleased" in m for m in messages), messages
        assert any(m.startswith("Found 4 songs") for m in messages), messages

        tab_events = [e for e in events if e["stage"] == "tabs" and "total" in e]
        assert tab_events[-1]["done"] == tab_events[-1]["total"]


class TestBaseHtmlCacheIsNotTheBasePage:
    """The HTML cache entry under the workbook URL holds the WINNING TAB's page,
    not the base page — a Google base page carries no ``<table``. Reading it
    back as the base page found no tab switcher, so a re-parse while that entry
    was still fresh dropped the Art and Misc tabs and cached the damaged result
    (same song count, so the collapse guard let it through).
    """

    async def test_reparse_with_fresh_html_entry_keeps_secondary_tabs(
        self, workbook_client, patch_sheets_client
    ):
        import leaksheet.fetcher as fetcher

        patch_sheets_client(workbook_client(WORKBOOK, tab_names=TAB_NAMES))
        first = await async_fetch_and_parse(URL, use_cache=True, write_cache=True)
        assert len(first.misc_entries) == 2

        # The parse entry is gone (or stale); the HTML entry is still fresh.
        key = fetcher._cache_key(fetcher._normalize_url(URL))
        (fetcher.CACHE_DIR / f"{key}.parsed.json").unlink()

        second = await async_fetch_and_parse(URL, use_cache=True, write_cache=True)
        assert [m.name for m in second.misc_entries] == [m.name for m in first.misc_entries]
        assert second.eras[0].art_url == first.eras[0].art_url


class TestUnreleasedFirstSkipsOtherCatalogueTabs:
    """A tab named Unreleased that yields songs wins without the other
    catalogue candidates being downloaded. Starting them all in parallel took
    Ye from 11 requests to 20 for byte-identical output."""

    async def test_recent_tab_is_never_fetched(self, workbook_client, patch_sheets_client):
        client = workbook_client(WORKBOOK, tab_names=TAB_NAMES)
        requested: list[str] = []

        async def record(request):
            requested.append(str(request.url))

        client.event_hooks = {"request": [record], "response": []}
        artist = await _fetch(client, patch_sheets_client)

        assert artist.total_songs == 4
        assert any("100" in u for u in requested)
        assert not any("gid=400" in u or "/400" in u for u in requested), requested


class TestCoverKeysNeverFailAParse:
    async def test_a_pointer_write_error_keeps_the_token_url(
        self, workbook_client, patch_sheets_client, monkeypatch
    ):
        import leaksheet.fetcher as fetcher

        def disk_full(*args, **kwargs):
            raise OSError("No space left on device")

        monkeypatch.setattr(fetcher, "update_art_pointer", disk_full)
        patch_sheets_client(workbook_client({**WORKBOOK, "100": _with_cover("tok")}, tab_names=TAB_NAMES))
        artist = await async_fetch_and_parse(URL, use_cache=False, write_cache=False)
        assert artist.eras[0].art_url.endswith("tok=w340-h339")


class TestPartialLoadsAreVisible:
    """A tab that fails to load parses cleanly into a smaller tracker, so the only trace is
    a count: one WARNING per parse and a field on the sheet_timing line."""

    @staticmethod
    def _partial(caplog):
        return [r for r in caplog.records if "failed_tabs=" in r.getMessage()]

    async def test_a_failed_secondary_tab_is_counted_and_warned_once(
        self, workbook_client, patch_sheets_client, caplog
    ):
        from leaksheet.fetcher import PhaseTimer

        timer = PhaseTimer()
        patch_sheets_client(workbook_client(WORKBOOK, tab_names=TAB_NAMES, fail_gids={"300"}))
        with caplog.at_level("WARNING", logger="leaksheet.fetcher"):
            await async_fetch_and_parse(URL, use_cache=False, write_cache=False, timer=timer)

        # Main tab, Misc and the failing Art tab.
        assert "failed_tabs=1/3" in timer.log_line()
        records = self._partial(caplog)
        assert len(records) == 1
        assert records[0].levelname == "WARNING"
        assert "failed_tabs=1/3" in records[0].getMessage()

    async def test_a_failed_hub_sibling_tab_is_counted(
        self, workbook_client, patch_sheets_client, caplog
    ):
        from leaksheet.fetcher import PhaseTimer

        workbook = dict(TestHubWorkbook.HUB_WORKBOOK, **{"600": read_synthetic("main_tab")})
        names = dict(TestHubWorkbook.HUB_NAMES, **{"600": "Leaks"})
        timer = PhaseTimer()
        patch_sheets_client(workbook_client(workbook, tab_names=names, fail_gids={"500"}))
        with caplog.at_level("WARNING", logger="leaksheet.fetcher"):
            await async_fetch_and_parse(URL, use_cache=False, write_cache=False, timer=timer)

        # The sibling is fetched in discovery and again by the hub merge: one tab, one failure.
        assert "failed_tabs=1/3" in timer.log_line()
        assert len(self._partial(caplog)) == 1

    async def test_the_hub_merge_counts_its_own_fetches(self, workbook_client):
        from leaksheet.fetcher import PhaseTimer, _aggregate_hub_workbook
        from leaksheet.models import Artist

        timer = PhaseTimer()
        client = workbook_client({"500": read_synthetic("catalogue_tab")}, fail_gids={"600"})
        await _aggregate_hub_workbook(
            Artist(name="X", slug="x", eras=[]), [("500", "Rare"), ("600", "Lost")], URL, "T",
            client=client, timeout=5, cache_ttl=0, use_cache=False, t=timer,
        )
        assert timer.tab_counts() == (1, 2)

    async def test_a_clean_parse_reports_zero_and_does_not_warn(
        self, workbook_client, patch_sheets_client, caplog
    ):
        from leaksheet.fetcher import PhaseTimer

        timer = PhaseTimer()
        patch_sheets_client(workbook_client(WORKBOOK, tab_names=TAB_NAMES))
        with caplog.at_level("WARNING", logger="leaksheet.fetcher"):
            await async_fetch_and_parse(URL, use_cache=False, write_cache=False, timer=timer)

        assert "failed_tabs=0/3" in timer.log_line()
        assert not self._partial(caplog)

    async def test_a_partial_parse_is_still_written(
        self, workbook_client, patch_sheets_client, tmp_path
    ):
        # A tab that is permanently missing would otherwise keep its tracker out of the cache.
        import leaksheet.fetcher as fetcher

        patch_sheets_client(workbook_client(WORKBOOK, tab_names=TAB_NAMES, fail_gids={"300"}))
        await async_fetch_and_parse(URL, use_cache=False, write_cache=True)
        assert (fetcher.CACHE_DIR / f"{fetcher._cache_key(URL)}.parsed.json").exists()


class TestPartialLoadsKeepAnOlderEntry:
    """The pipeline hands its failed-tab count to the collapse guard on every write path,
    so a partial revalidation of a days-old (still served) entry cannot replace it."""

    @staticmethod
    def _seed_bigger_entry(days: float) -> None:
        import json
        import time

        import leaksheet.fetcher as fetcher
        from tests.unit.test_cache_meta import TestCollapseGuard

        fetcher._set_cached_parsed(URL, TestCollapseGuard._artist_with(100))
        meta_file = fetcher.CACHE_DIR / f"{fetcher._cache_key(URL)}.meta.json"
        meta = json.loads(meta_file.read_text())
        meta["parsed_timestamp"] = time.time() - days * 86400
        meta_file.write_text(json.dumps(meta))

    @staticmethod
    def _cached_versions() -> int:
        import json

        import leaksheet.fetcher as fetcher

        path = fetcher.CACHE_DIR / f"{fetcher._cache_key(URL)}.parsed.json"
        return json.loads(path.read_text())["total_versions"]

    @pytest.mark.parametrize("gid", [None, "100"], ids=["discovery", "gid"])
    @pytest.mark.parametrize(("fail_gids", "kept"), [({"300"}, 100), (set(), 5)])
    async def test_a_partial_parse_does_not_replace_a_served_entry(
        self, workbook_client, patch_sheets_client, gid, fail_gids, kept
    ):
        self._seed_bigger_entry(days=3)
        patch_sheets_client(workbook_client(WORKBOOK, tab_names=TAB_NAMES, fail_gids=fail_gids))
        await async_fetch_and_parse(URL, gid=gid, use_cache=False, write_cache=True)
        assert self._cached_versions() == kept


class TestFallbackParse:
    """The last-resort path: no tab holds songs, so the base sheet is parsed as-is."""

    VARIANT = "https://docs.google.com/spreadsheets/d/SYNTH123/edit?usp=sharing"

    def _song_less_workbook(self, workbook_client, patch_sheets_client):
        patch_sheets_client(
            workbook_client({"100": read_synthetic("hub_tab")}, tab_names={"100": "Main"})
        )

    async def test_it_parses_with_the_normalized_url(
        self, workbook_client, patch_sheets_client, monkeypatch
    ):
        import leaksheet.fetcher as fetcher

        seen: list[str] = []
        real = fetcher.parse_sheet

        def spy(html, name, url, *args, **kwargs):
            seen.append(url)
            return real(html, name, url, *args, **kwargs)

        monkeypatch.setattr(fetcher, "parse_sheet", spy)
        self._song_less_workbook(workbook_client, patch_sheets_client)
        artist = await async_fetch_and_parse(self.VARIANT, use_cache=False, write_cache=False)

        assert artist.total_songs == 0, "the fixture must reach the fallback"
        assert seen[-1] == URL
        assert set(seen) == {URL}

    async def test_an_empty_result_is_returned_but_not_cached(
        self, workbook_client, patch_sheets_client
    ):
        import leaksheet.fetcher as fetcher

        self._song_less_workbook(workbook_client, patch_sheets_client)
        artist = await async_fetch_and_parse(self.VARIANT, use_cache=False, write_cache=True)

        assert artist.total_songs == 0
        assert not (fetcher.CACHE_DIR / f"{fetcher._cache_key(URL)}.parsed.json").exists()


class TestSonglessBasePage:
    """A base page that carries a table is parsed directly. Eras without songs (a hub or
    index) are no tracker: the parse must go on to discovery, as the gid path does."""

    async def test_a_hub_table_on_the_base_page_falls_through_to_discovery(
        self, workbook_client, patch_sheets_client
    ):
        from tests.conftest import build_htmlview_base

        names = {"100": "Unreleased"}
        base = build_htmlview_base(names).replace("</body>", read_synthetic("hub_tab") + "</body>")
        patch_sheets_client(
            workbook_client({"100": WORKBOOK["100"]}, base_html=base, tab_names=names)
        )
        artist = await async_fetch_and_parse(URL, use_cache=False, write_cache=False)
        assert artist.total_songs == 4


class TestRevalidationRefetchesHubSiblings:
    """With the cache bypassed (a background revalidation, force refresh) a hub sibling
    is fetched by the discovery probe and again by the merge. The merge's page is the one
    whose songs are kept, so its result is the one that counts."""

    async def test_a_probe_success_then_a_failed_merge_fetch_is_a_failed_tab(
        self, patch_sheets_client, caplog
    ):
        import httpx

        from leaksheet.fetcher import PhaseTimer
        from tests.conftest import make_workbook_handler

        workbook = dict(TestHubWorkbook.HUB_WORKBOOK, **{"600": read_synthetic("main_tab")})
        names = dict(TestHubWorkbook.HUB_NAMES, **{"600": "Leaks"})
        inner = make_workbook_handler(workbook, tab_names=names)
        requests_for_500 = 0

        async def second_fetch_fails(request: httpx.Request) -> httpx.Response:
            nonlocal requests_for_500
            if request.url.params.get("gid") == "500":
                requests_for_500 += 1
                if requests_for_500 > 1:
                    return httpx.Response(503, text="upstream error")
            return await inner.handle_async_request(request)

        patch_sheets_client(httpx.AsyncClient(
            transport=httpx.MockTransport(second_fetch_fails), follow_redirects=True
        ))
        timer = PhaseTimer()
        with caplog.at_level("WARNING", logger="leaksheet.fetcher"):
            artist = await async_fetch_and_parse(
                URL, cache_ttl=0, use_cache=True, write_cache=False, timer=timer
            )

        assert requests_for_500 == 2, "the fixture must reach the merge fetch"
        assert artist.total_songs == 4, "the sibling's songs are missing"
        assert "failed_tabs=1/3" in timer.log_line()
        assert any("failed_tabs=1/3" in r.getMessage() for r in caplog.records)


class TestFallbackReportsFailedTabs:
    """The fallback runs when no tab yielded songs, which is exactly when a failed tab is
    the likely cause: it must say so, or the empty result has no trace."""

    async def test_a_hub_whose_siblings_failed_warns_before_the_fallback(
        self, workbook_client, patch_sheets_client, caplog
    ):
        workbook = {k: v for k, v in TestHubWorkbook.HUB_WORKBOOK.items() if k != "400"}
        names = {"100": "Main", "500": "Rare & Lost"}
        patch_sheets_client(workbook_client(workbook, tab_names=names, fail_gids={"500"}))

        with caplog.at_level("WARNING", logger="leaksheet.fetcher"):
            artist = await async_fetch_and_parse(URL, use_cache=False, write_cache=False)

        assert artist.total_songs == 0, "the fixture must reach the fallback"
        records = [r for r in caplog.records if "failed_tabs=" in r.getMessage()]
        assert len(records) == 1
        assert "failed_tabs=1/2" in records[0].getMessage()

    async def test_it_warns_even_when_the_fallback_itself_fails(
        self, workbook_client, patch_sheets_client, caplog
    ):
        from leaksheet.fetcher import FetchError

        workbook = {"100": read_synthetic("main_tab")}
        patch_sheets_client(
            workbook_client(workbook, tab_names={"100": "Unreleased"}, fail_gids={"100"})
        )
        with caplog.at_level("WARNING", logger="leaksheet.fetcher"), pytest.raises(FetchError):
            await async_fetch_and_parse(URL, use_cache=False, write_cache=False)

        assert any("failed_tabs=1/1" in r.getMessage() for r in caplog.records)
