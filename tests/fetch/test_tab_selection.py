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


# ---------------------------------------------------------------------------
# The ranking stage with its fetches and parses replaced by recorders.
# ---------------------------------------------------------------------------

CLIENT = object()
PAGE_PATHS = {"1": "sub/1.html"}


def _artist_with(songs: int, eras: int):
    from leaksheet.models import Artist, Era, Section, Song, SongVersion

    made = [Song(base_name=f"s{i}", versions=[SongVersion(name=f"s{i}")]) for i in range(songs)]
    return Artist(
        name="SynthWave", slug="synthwave",
        eras=[Era(name=f"e{i}", sections=[Section(songs=made if i == 0 else [])]) for i in range(eras)],
    )


def _run(events=None, **kw):
    from leaksheet.fetcher import PhaseTimer, _FetchRun

    settings = {"timeout": 7.5, "cache_ttl": 123.0, "use_cache": False, "write_cache": True}
    return _FetchRun(
        "https://tracker.example/", "https://tracker.example/", "Given Name", CLIENT,
        t=PhaseTimer(on_progress=events.append if events is not None else None), **settings | kw,
    )


class TestTabRankingFold:
    """Which parsed tab leads, and when the search may stop."""

    @pytest.fixture
    def rank(self, monkeypatch):
        """consider() for a fetched (gid, html) page that parses to the artist keyed by its html."""
        import asyncio

        import leaksheet.fetcher as fetcher

        parsed: dict = {}
        monkeypatch.setattr(fetcher, "parse_sheet", lambda html, name, url: parsed[html])

        def make(unreleased=None, names=None):
            return fetcher._TabRanking(_run(self.events), "Synth Title", names or {}, unreleased)

        async def consider(ranking, gid, html, artist):
            parsed[html] = artist
            task = asyncio.get_running_loop().create_future()
            task.set_result((gid, html))
            return await ranking.consider(task)

        self.events: list[dict] = []
        return make, consider

    def test_a_fresh_ranking_holds_nothing(self, rank):
        ranking = rank[0]()
        assert (ranking.best_artist, ranking.best_gid, ranking.hub_gid) == (None, None, None)
        assert (ranking.best_score, ranking.best_html) == ((0, 0, 0), "")

    async def test_a_tab_with_eras_but_no_songs_leads_an_empty_ranking(self, rank):
        make, consider = rank
        ranking, hub = make(), _artist_with(songs=0, eras=1)
        assert await consider(ranking, "1", "<h>", hub) is False
        assert (ranking.best_artist, ranking.best_gid, ranking.best_html) == (hub, "1", "<h>")
        assert ranking.best_score == (0, 0, 1)

    async def test_a_tab_with_nothing_never_leads(self, rank):
        make, consider = rank
        ranking = make()
        await consider(ranking, "1", "<e>", _artist_with(songs=0, eras=0))
        assert ranking.best_artist is None

    async def test_songs_outrank_eras_and_the_score_is_flag_songs_eras(self, rank):
        make, consider = rank
        ranking = make()
        await consider(ranking, "1", "<many eras>", _artist_with(songs=0, eras=9))
        song_tab = _artist_with(songs=3, eras=2)
        await consider(ranking, "2", "<songs>", song_tab)
        assert ranking.best_score == (1, 3, 2)
        assert (ranking.best_artist, ranking.best_gid, ranking.best_html) == (song_tab, "2", "<songs>")

    async def test_an_equal_score_keeps_the_tab_that_came_first(self, rank):
        make, consider = rank
        ranking = make()
        first = _artist_with(songs=2, eras=2)
        await consider(ranking, "1", "<first>", first)
        await consider(ranking, "2", "<second>", _artist_with(songs=2, eras=2))
        assert (ranking.best_artist, ranking.best_gid, ranking.best_html) == (first, "1", "<first>")

    async def test_a_song_less_hub_tab_named_unreleased_is_remembered_as_the_hub(self, rank):
        make, consider = rank
        ranking = make(unreleased="1")
        await consider(ranking, "2", "<other>", _artist_with(songs=0, eras=2))
        assert ranking.hub_gid is None
        await consider(ranking, "1", "<hub>", _artist_with(songs=0, eras=2))
        assert ranking.hub_gid == "1"

    async def test_the_unreleased_tab_with_songs_stops_the_search_at_once(self, rank):
        make, consider = rank
        assert await consider(make(unreleased="1"), "1", "<u>", _artist_with(songs=1, eras=1)) is True

    async def test_a_leading_tab_stops_the_search_from_the_minimum_era_count(self, rank):
        from leaksheet.fetcher import _MIN_ERAS_FOR_VALID_GID

        make, consider = rank
        assert await consider(make(), "1", "<short>", _artist_with(2, _MIN_ERAS_FOR_VALID_GID - 1)) is False
        assert await consider(make(), "1", "<enough>", _artist_with(2, _MIN_ERAS_FOR_VALID_GID)) is True

    async def test_a_tab_that_is_not_leading_never_stops_the_search(self, rank):
        from leaksheet.fetcher import _MIN_ERAS_FOR_VALID_GID

        make, consider = rank
        ranking = make()
        assert await consider(ranking, "1", "<big>", _artist_with(50, _MIN_ERAS_FOR_VALID_GID)) is True
        assert await consider(ranking, "2", "<small>", _artist_with(2, _MIN_ERAS_FOR_VALID_GID)) is False

    async def test_a_song_less_tab_never_stops_the_search(self, rank):
        make, consider = rank
        assert await consider(make(), "1", "<hub>", _artist_with(songs=0, eras=30)) is False

    async def test_the_parse_is_timed_and_announced_by_tab_name(self, rank):
        from leaksheet.fetcher import _megabytes

        make, consider = rank
        ranking = make(names={"1": "Unreleased"})
        await consider(ranking, "1", "<named>", _artist_with(1, 1))
        await consider(ranking, "7", "<anon>", _artist_with(1, 1))
        assert [e["message"] for e in self.events] == [
            f"Parsing Unreleased ({_megabytes('<named>')})", f"Parsing a tab ({_megabytes('<anon>')})",
        ]
        assert set(ranking.run.t.phases) == {"parse"}


class TestRankTabs:
    """Which tabs are fetched, in what waves, and that a stop leaves nothing running."""

    @pytest.fixture
    def stage(self, monkeypatch):
        import asyncio

        import leaksheet.fetcher as fetcher

        record = {"fetches": [], "started": [], "cancelled": []}
        parsed: dict = {}

        async def fake_fetch(url, gid, title, **kw):
            record["fetches"].append((url, gid, title, kw))
            record["started"].append(gid)
            try:
                await asyncio.sleep(0 if gid not in record.get("slow", ()) else 30)
            except asyncio.CancelledError:
                record["cancelled"].append(gid)
                raise
            return gid, f"<{gid}>"

        monkeypatch.setattr(fetcher, "_fetch_gid_page", fake_fetch)
        monkeypatch.setattr(fetcher, "parse_sheet", lambda html, name, url: parsed[html[1:-1]])

        async def go(gids, *, unreleased=None, tabs=None, slow=()):
            record["slow"] = set(slow)
            parsed.update(tabs or {})
            run = _run()
            ranking = fetcher._TabRanking(run, "Synth Title", {}, unreleased)
            await fetcher._rank_tabs(run, ranking, gids, "Synth Title", PAGE_PATHS)
            record["ranking"], record["run"] = ranking, run
            return record

        return go

    async def test_every_fetch_carries_the_runs_settings(self, stage):
        record = await stage(["1"], tabs={"1": _artist_with(1, 1)})
        assert record["fetches"] == [(
            "https://tracker.example/", "1", "Synth Title",
            {"client": CLIENT, "timeout": 7.5, "cache_ttl": 123.0, "use_cache": False,
             "t": record["run"].t, "page_paths": PAGE_PATHS},
        )]

    async def test_no_tabs_is_not_an_error(self, stage):
        assert (await stage([]))["fetches"] == []

    async def test_a_winning_unreleased_tab_first_keeps_the_rest_unfetched(self, stage):
        record = await stage(["1", "2", "3"], unreleased="1", tabs={"1": _artist_with(1, 1)})
        assert record["started"] == ["1"]

    async def test_an_empty_unreleased_tab_first_lets_the_rest_fan_out_together(self, stage):
        record = await stage(
            ["1", "2", "3"], unreleased="1",
            tabs={"1": _artist_with(0, 0), "2": _artist_with(2, 1), "3": _artist_with(3, 1)},
        )
        assert record["started"] == ["1", "2", "3"]
        assert record["ranking"].best_gid == "3"

    @pytest.mark.parametrize("unreleased", [None, "2"])
    async def test_without_an_unreleased_tab_in_front_every_tab_is_fetched_at_once(self, stage, unreleased):
        record = await stage(
            ["1", "2", "3"], unreleased=unreleased,
            tabs={"1": _artist_with(1, 9), "2": _artist_with(1, 1), "3": _artist_with(1, 1)},
        )
        assert record["started"] == ["1", "2", "3"]

    async def test_a_stop_cancels_and_reaps_the_tabs_still_in_flight(self, stage):
        record = await stage(
            ["1", "2"], tabs={"1": _artist_with(5, 9), "2": _artist_with(1, 1)}, slow=["2"],
        )
        assert record["ranking"].best_gid == "1"
        # Gone by the time the stage returns: nothing left to finish behind the response.
        assert record["cancelled"] == ["2"]


class TestFinishBest:
    """What happens after a tab wins: hub merge inputs, secondary tabs, cache writes."""

    NAMED = {"1": "Songs", "2": "Hub", "3": "Art", "4": "Misc", "5": "Early Songs", "6": "Recent"}
    CONTENT = [("4", "misc", "Misc")]

    @pytest.fixture
    def finish(self, monkeypatch):
        import leaksheet.fetcher as fetcher

        calls: dict = {"html_writes": [], "parsed_writes": []}

        async def aggregate(artist, candidates, url_norm, title, **kw):
            calls["aggregate"] = (artist, candidates, url_norm, title, kw)
            return 0

        async def set_cache(url, html, title):
            calls["html_writes"].append((url, html, title))

        async def set_parsed(url, artist, t=None):
            calls["parsed_writes"].append((url, artist))

        monkeypatch.setattr(fetcher, "_aggregate_hub_workbook", aggregate)
        monkeypatch.setattr(fetcher, "_async_set_cache", set_cache)
        monkeypatch.setattr(fetcher, "_async_set_cached_parsed", set_parsed)

        async def go(*, hub_gid=None, html="<won>", **run_kw):
            events: list[dict] = []
            run = _run(events, **run_kw)

            async def load_secondary(*args):
                calls["secondary"] = args

            run.load_secondary = load_secondary
            ranking = fetcher._TabRanking(run, "Synth Title", self.NAMED, None)
            ranking.best_artist, ranking.best_gid, ranking.best_html = _artist_with(4, 2), "1", html
            ranking.best_score, ranking.hub_gid = (1, 4, 2), hub_gid
            api_tabs = object()
            calls["result"] = await fetcher._finish_best(
                run, ranking, "Synth Title", self.NAMED, "3", self.CONTENT, PAGE_PATHS, api_tabs
            )
            calls.update(events=events, run=run, ranking=ranking, api_tabs=api_tabs)
            return calls

        return go

    async def test_a_hub_merges_only_the_tabs_nothing_else_handled(self, finish):
        calls = await finish(hub_gid="2")
        artist, candidates, url_norm, title, kw = calls["aggregate"]
        assert artist is calls["ranking"].best_artist
        assert candidates == [("5", "Early Songs")]  # not the winner, hub, Art, Misc or Recent
        assert (url_norm, title) == ("https://tracker.example/", "Synth Title")
        assert kw == {
            "client": CLIENT, "timeout": 7.5, "cache_ttl": 123.0, "use_cache": False,
            "t": calls["run"].t, "page_paths": PAGE_PATHS,
        }

    async def test_a_healthy_tracker_pays_for_no_hub_fetches(self, finish):
        assert "aggregate" not in await finish()

    async def test_secondary_tabs_load_into_the_winner_with_the_title_and_page_paths(self, finish):
        calls = await finish()
        assert calls["secondary"] == (
            calls["result"], "3", self.CONTENT, "Synth Title", PAGE_PATHS, calls["api_tabs"]
        )

    async def test_the_result_is_announced_then_the_stages_timed(self, finish):
        calls = await finish()
        assert [(e["stage"], e["message"]) for e in calls["events"]] == [
            ("parsing", "Found 4 songs in 2 eras"), ("saving", "Saving"),
        ]
        assert set(calls["run"].t.phases) == {"stage_enrich", "cache_write"}

    async def test_a_cache_writing_run_stores_the_winning_page_and_the_parse(self, finish):
        calls = await finish()
        assert calls["html_writes"] == [("https://tracker.example/", "<won>", "Synth Title")]
        assert calls["parsed_writes"] == [("https://tracker.example/", calls["result"])]

    async def test_a_read_only_run_writes_nothing_and_says_nothing_of_saving(self, finish):
        calls = await finish(write_cache=False)
        assert (calls["html_writes"], calls["parsed_writes"]) == ([], [])
        assert [e["stage"] for e in calls["events"]] == ["parsing"]

    async def test_a_winner_without_a_page_stores_only_the_parse(self, finish):
        calls = await finish(html="")
        assert calls["html_writes"] == []
        assert len(calls["parsed_writes"]) == 1
