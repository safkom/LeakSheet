"""Pure-function unit tests for URL handling and tab discovery in leaksheet.fetcher.

No network: these exercise the deterministic helpers that decide which sheet tab
becomes the main tracker. The end-to-end wiring is covered in test_tab_selection.
"""

from __future__ import annotations


import pytest

from leaksheet.fetcher import (
    InvalidURLError,
    _build_sheet_html_url,
    _clean_tab_name,
    _decode_js_string,
    _discover_gids,
    _discover_named_tabs,
    _extract_gid_from_url,
    _get_art_tab_gid,
    _get_content_tabs,
    _get_unreleased_tab_gid,
    _normalize_url,
    _prioritize_gids,
    _sheet_page_path,
)
from tests.conftest import build_htmlview_base


class TestNormalizeUrl:
    def test_google_variants_collapse_to_htmlview(self):
        for variant in (
            "https://docs.google.com/spreadsheets/d/ABC123/edit#gid=0",
            "https://docs.google.com/spreadsheets/d/ABC123/htmlview",
            "docs.google.com/spreadsheets/d/ABC123/view?usp=sharing",
            "https://docs.google.com/spreadsheets/u/0/d/ABC123/edit",
        ):
            assert _normalize_url(variant) == "https://docs.google.com/spreadsheets/d/ABC123/htmlview"

    def test_published_sheet_keeps_its_own_id_space(self):
        # /d/e/2PACX-… ids are not sheet ids: htmlview 404s for them, only pubhtml serves.
        want = "https://docs.google.com/spreadsheets/d/e/2PACX-1vAbC_d-9/pubhtml"
        for variant in (
            "https://docs.google.com/spreadsheets/d/e/2PACX-1vAbC_d-9/pubhtml",
            "https://docs.google.com/spreadsheets/d/e/2PACX-1vAbC_d-9/pubhtml?gid=0&single=true",
            "https://docs.google.com/spreadsheets/d/e/2PACX-1vAbC_d-9/pub?output=html",
            "docs.google.com/spreadsheets/d/e/2PACX-1vAbC_d-9/pubhtml#gid=5",
        ):
            assert _normalize_url(variant) == want

    def test_a_published_and_a_plain_sheet_are_different_trackers(self):
        assert _normalize_url("https://docs.google.com/spreadsheets/d/e/AAA/pubhtml") != _normalize_url(
            "https://docs.google.com/spreadsheets/d/AAA/htmlview"
        )

    def test_custom_domain_gets_scheme_and_trailing_slash(self):
        assert _normalize_url("yetracker.net") == "https://yetracker.net/"
        assert _normalize_url("https://yetracker.net") == "https://yetracker.net/"

    def test_custom_domain_path_preserved(self):
        assert _normalize_url("https://yetracker.net/other") == "https://yetracker.net/other"


    def test_a_malformed_url_is_rejected_with_the_url_in_the_message(self):
        with pytest.raises(InvalidURLError, match=r"^Invalid URL: https://\[::1/x$"):
            _normalize_url("https://[::1/x")

    def test_a_url_without_a_host_keeps_an_empty_host(self):
        # Pins malformed input: no placeholder host is invented for it.
        assert _normalize_url("https:///x") == "https:///x"
        assert _normalize_url("https://:8080/x") == "https://:8080/x"

    def test_host_case_userinfo_default_port_and_fragment_do_not_mint_new_keys(self):
        assert _normalize_url("http://user@Ex.Example:80/a#frag") == "http://ex.example/a"


class TestSheetIdAndGid:
    def test_sheet_page_path(self):
        assert _sheet_page_path("https://docs.google.com/spreadsheets/d/ABC123/htmlview") == "/spreadsheets/d/ABC123/htmlview"
        assert _sheet_page_path("https://docs.google.com/spreadsheets/u/2/d/XYZ789/edit") == "/spreadsheets/d/XYZ789/htmlview"
        assert _sheet_page_path("https://docs.google.com/spreadsheets/d/e/2PACX-1v/pubhtml") == "/spreadsheets/d/e/2PACX-1v/pubhtml"
        assert _sheet_page_path("https://yetracker.net/") is None

    def test_extract_gid_from_url(self):
        assert _extract_gid_from_url("https://x/htmlview#gid=123") == "123"
        assert _extract_gid_from_url("https://x/htmlview?gid=456") == "456"
        assert _extract_gid_from_url("https://x/htmlview") is None


class TestBuildSheetHtmlUrl:
    def test_google(self):
        out = _build_sheet_html_url("https://docs.google.com/spreadsheets/d/ABC/htmlview", "77")
        assert out == "https://docs.google.com/spreadsheets/d/ABC/htmlview/sheet?headers=true&gid=77"

    def test_published_sheet_tabs_live_under_pubhtml(self):
        out = _build_sheet_html_url("https://docs.google.com/spreadsheets/d/e/2PACX-1v/pubhtml", "77")
        assert out == "https://docs.google.com/spreadsheets/d/e/2PACX-1v/pubhtml/sheet?headers=true&gid=77"

    def test_custom_domain(self):
        out = _build_sheet_html_url("https://yetracker.net/", "5")
        assert out == "https://yetracker.net/htmlview/sheet?headers=true&gid=5"


class TestTabDiscovery:
    BASE = build_htmlview_base({
        "100": "Unreleased", "200": "Misc", "300": "🖼️ Art", "400": "Recent",
    })

    def test_discover_gids_in_order_deduped(self):
        assert _discover_gids(self.BASE) == ["100", "200", "300", "400"]

    def test_discover_named_tabs(self):
        tabs = _discover_named_tabs(self.BASE)
        assert tabs["100"] == "Unreleased"
        assert tabs["400"] == "Recent"

    def test_classifiers(self):
        tabs = _discover_named_tabs(self.BASE)
        assert _get_unreleased_tab_gid(tabs) == "100"
        assert _get_art_tab_gid(tabs) == "300"        # emoji stripped before match
        assert _get_content_tabs(tabs) == [("200", "misc", "Misc")]

    def test_prioritize_puts_unreleased_first_and_drops_secondary(self):
        gids = _discover_gids(self.BASE)
        reordered, art_gid, unreleased_gid, misc_tabs, _named = _prioritize_gids(self.BASE, gids)
        assert unreleased_gid == "100"
        assert art_gid == "300"
        # Post-PR #10: content tabs carry (gid, kind, display_name).
        assert misc_tabs == [("200", "misc", "Misc")]
        assert reordered[0] == "100"           # unreleased tried first
        assert "300" not in reordered          # art excluded from candidates
        assert "200" not in reordered          # misc excluded from candidates

    def test_prioritize_without_unreleased_keeps_candidate_order(self):
        base = build_htmlview_base({"100": "Songs", "400": "Early Songs"})
        gids = _discover_gids(base)
        reordered, art_gid, unreleased_gid, misc_tabs, _named = _prioritize_gids(base, gids)
        assert unreleased_gid is None
        assert reordered == ["100", "400"]


# ---------------------------------------------------------------------------
# Tab discovery: JS unescaping, emoji cleaning, kind classification
# (ported from PR #10's test_tabs.py)
# ---------------------------------------------------------------------------

# JS taken from real htmlview pages: names may contain escaped slashes and
# hex escapes (\x26 == "&").
TAB_JS = """
items.push({name: "Unreleased", pageUrl: "x", gid: "100"});
items.push({name: "\\ud83c\\udfc6 Grails \\/ \\ud83e\\udd47Wanted", pageUrl: "x", gid: "200"});
items.push({name: "BPM \\x26 Keys", pageUrl: "x", gid: "300"});
items.push({name: "\\ud83d\\udcfb Released", pageUrl: "x", gid: "400"});
"""


class TestDiscoveryUnescaping:
    def test_escaped_slash_decoded(self):
        assert _discover_named_tabs(TAB_JS)["200"] == "🏆 Grails / 🥇Wanted"

    def test_hex_escape_decoded(self):
        assert _discover_named_tabs(TAB_JS)["300"] == "BPM & Keys"

    def test_unicode_escape_decoded(self):
        assert _discover_named_tabs(TAB_JS)["400"] == "📻 Released"

    def test_lone_surrogate_does_not_raise(self):
        # A truncated emoji escape must not abort tab discovery.
        js = 'items.push({name: "\\ud83c Broken", pageUrl: "x", gid: "9"});'
        tabs = _discover_named_tabs(js)
        assert "9" in tabs  # name survives in some readable form

    def test_lone_surrogates_are_dropped_and_their_neighbours_kept(self):
        # Both ends of the surrogate range go; the code points just outside stay.
        lone = _decode_js_string("\\uD7FFa\\uD800b\\uDFFFc\\uE000")
        assert lone == "\ud7ffabc\ue000"


class TestTabNameCleaning:
    def test_enclosed_alphanumeric_emoji_stripped(self):
        # 🆕 is U+1F195 (Enclosed Alphanumeric Supplement)
        assert _clean_tab_name("🆕 Recent") == "recent"

    def test_misc_technical_emoji_stripped(self):
        # ⏭ is U+23ED (Miscellaneous Technical)
        assert _clean_tab_name("⏭️ Tracklists") == "tracklists"

    def test_existing_emoji_still_stripped(self):
        assert _clean_tab_name("⭐ Best Of") == "best of"
        assert _clean_tab_name("🗑️Worst Of") == "worst of"

    def test_wip_qualifiers_stripped(self):
        # 2026-07-20 sweep: '(wip)'/'[wip]'-suffixed content tabs appeared
        # 60+ times across trackers and fell out of classification entirely.
        assert _clean_tab_name("Released (WIP)") == "released"
        assert _clean_tab_name("Stems [WIP]") == "stems"
        assert _clean_tab_name("Art (wip)") == "art"

    def test_slash_spacing_normalized(self):
        assert _clean_tab_name("Grails/ Wanted") == _clean_tab_name("Grails / Wanted")


class TestSweepDrivenTabClassification:
    """Tab variants observed ≥7× in the 2026-07-20 TrackerHub sweep."""

    def test_wip_content_tabs_classify(self):
        tabs = _get_content_tabs({"1": "Released (WIP)", "2": "Stems [WIP]", "3": "Misc (WIP)"})
        assert {kind for _, kind, _ in tabs} == {"released", "stems", "misc"}

    def test_grails_and_wanted_ampersand_variant(self):
        tabs = _get_content_tabs({"1": "Grails & Wanted"})
        assert [kind for _, kind, _ in tabs] == ["grails"]

    def test_grails_slash_spacing_variant(self):
        tabs = _get_content_tabs({"1": "🏆 Grails/ Wanted"})
        assert [kind for _, kind, _ in tabs] == ["grails"]

    def test_wip_art_tab_recognized(self):
        assert _get_art_tab_gid({"9": "Art (WIP)"}) == "9"


class TestContentTabClassification:
    @staticmethod
    def _tabs(**named):
        return _get_content_tabs({gid: name for gid, name in named.items()})

    def test_released_tab_classified(self):
        assert self._tabs(g1="📻 Released") == [("g1", "released", "📻 Released")]

    def test_best_worst_stems_classified(self):
        tabs = self._tabs(g1="⭐ Best Of", g2="🗑️ Worst Of", g3="🌱 Stems")
        assert {kind for _, kind, _ in tabs} == {"best_of", "worst_of", "stems"}

    def test_badge_tabs_get_dedicated_kinds(self):
        # Highlight tabs classify with their own kinds so the loader routes
        # them to badge annotation instead of pages.
        tabs = self._tabs(g1="🏆 Grails / 🥇Wanted", g2="✨ Special", g3="Wanted")
        assert {kind for _, kind, _ in tabs} == {"grails", "special", "wanted"}

    def test_fakes_and_other_content_tabs_classified(self):
        tabs = self._tabs(g1="Fakes", g2="🎤 Performances", g3="Remixes")
        assert {kind for _, kind, _ in tabs} == {"fakes", "other"}

    def test_non_song_tabs_excluded(self):
        tabs = self._tabs(
            g1="Groupbuys", g2="⏭️ Tracklists", g3="🆕 Recent",
            g4="Key", g5="Socials", g6="Tours", g7="💿 Album Copies",
        )
        assert tabs == []

    def test_misc_and_music_videos_included(self):
        tabs = self._tabs(g1="Misc.", g2="Music Videos")
        assert ("g1", "misc", "Misc.") in tabs
        assert ("g2", "music_videos", "Music Videos") in tabs

    def test_misc_sorted_first(self):
        assert self._tabs(g1="📻 Released", g2="Misc.")[0][1] == "misc"

    def test_main_and_art_tabs_not_content(self):
        assert self._tabs(g1="Unreleased", g2="Art") == []


class TestPageSwitcherDiscovery:
    """Hosts whose switcher carries a PATH instead of a `gid:` key.

    deftonestracker.net, franktracker.net and tylertracker.net answer the
    ?gid= query form with a ~52KB shell page containing no <table>, so all
    three failed with NoTablesError — Tyler alone is 49 eras / 1234 versions.
    The switcher names the URL the host actually serves.
    """

    HTMLVIEW = (
        '<script>function init(){var items=[];'
        'items.push({name: "Unreleased", pageUrl: "\\/htmlview\\/sheet\\/554276433.html"});'
        'items.push({name: "Released", pageUrl: "\\/htmlview\\/sheet\\/2075464323.html"});'
        'items.push({name: "\\ud83d\\uddbc\\ufe0f Art", pageUrl: "\\/htmlview\\/sheet\\/879105978.html"});'
        "}</script>"
    )
    PREVIEW = (
        '<script>var items=[];'
        'items.push({name: "\\ud83c\\udfb5 Unreleased", pageUrl: "\\/preview\\/sheet\\/937104017.html"});'
        "</script>"
    )

    def test_page_urls_extracted_with_names(self):
        from leaksheet.fetcher import _discover_page_urls
        out = _discover_page_urls(self.HTMLVIEW)
        assert out["554276433"] == ("Unreleased", "/htmlview/sheet/554276433.html")
        assert out["2075464323"][0] == "Released"
        # JS escapes decoded, so keyword matching sees a real tab name.
        assert out["879105978"][0].endswith("Art")

    def test_preview_path_shape(self):
        from leaksheet.fetcher import _discover_page_urls
        out = _discover_page_urls(self.PREVIEW)
        assert out["937104017"][1] == "/preview/sheet/937104017.html"

    def test_url_builder_prefers_the_advertised_path(self):
        from leaksheet.fetcher import _page_path_map
        paths = _page_path_map(self.HTMLVIEW)
        out = _build_sheet_html_url("https://deftonestracker.net/", "554276433", paths)
        assert out == "https://deftonestracker.net/htmlview/sheet/554276433.html"

    def test_url_builder_falls_back_to_the_query_form(self):
        from leaksheet.fetcher import _page_path_map
        paths = _page_path_map(self.HTMLVIEW)
        # A gid the switcher doesn't mention keeps the old behaviour.
        out = _build_sheet_html_url("https://deftonestracker.net/", "999", paths)
        assert out == "https://deftonestracker.net/htmlview/sheet?headers=true&gid=999"
        assert _build_sheet_html_url("https://yetracker.net/", "5", {}) == (
            "https://yetracker.net/htmlview/sheet?headers=true&gid=5"
        )

    def test_absolute_page_urls_are_used_as_is(self):
        out = _build_sheet_html_url(
            "https://x.net/", "1", {"1": "https://cdn.x.net/sheet/1.html"}
        )
        assert out == "https://cdn.x.net/sheet/1.html"

    def test_switcher_names_feed_tab_classification(self):
        """Without this these hosts had NO named tabs at all, so art/content
        detection never fired for them."""
        from leaksheet.fetcher import _discover_named_tabs, _get_art_tab_gid
        tabs = _discover_named_tabs(self.HTMLVIEW)
        assert tabs["554276433"] == "Unreleased"
        assert _get_art_tab_gid(tabs) == "879105978"

    def test_gid_keyed_entries_still_win(self):
        """A page with both shapes must not have the path form override the
        canonical gid-keyed names."""
        from leaksheet.fetcher import _discover_named_tabs
        both = (
            'items.push({name: "Real Name", pageUrl: "\\/htmlview\\/sheet\\/42.html", gid: "42"});'
        )
        assert _discover_named_tabs(both)["42"] == "Real Name"
