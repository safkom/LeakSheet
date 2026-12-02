"""Pure-function unit tests for the parser and model helpers.

Extracted from the old monolithic tests/test_parser.py — everything here uses
inline data or public helpers only (no gitignored Trackers/ dumps), so it runs
in the default offline gate. The tracker-integration assertions that need real
dumps live in tests/quality/ behind the ``accuracy`` marker.
"""

from __future__ import annotations


from urllib.parse import quote

import pytest

from leaksheet import parser
from leaksheet.models import (
    Badge,
    Era,
    Section,
    Song,
    SongVersion,
    TimelineEvent,
    extract_badge,
    extract_version_tag,
)
from leaksheet.parser import _Cell, _era_match_key, detect_columns, extract_table, parse_file


class TestExtractBadge:
    def test_star_badge(self):
        badge, name = extract_badge("⭐ Black Skinhead (Remix) [V3]")
        assert badge == Badge.BEST
        assert name == "Black Skinhead (Remix) [V3]"

    def test_sparkle_badge(self):
        badge, name = extract_badge("✨ After You [V7]")
        assert badge == Badge.SPECIAL
        assert name == "After You [V7]"

    def test_no_badge(self):
        badge, name = extract_badge("About Time")
        assert badge is None
        assert name == "About Time"

    def test_trophy_badge(self):
        badge, name = extract_badge("🏆 Some Grail")
        assert badge == Badge.GRAIL
        assert name == "Some Grail"

    def test_trash_badge(self):
        badge, name = extract_badge("🗑️ Bad Song")
        assert badge == Badge.WORST
        assert name == "Bad Song"


class TestExtractVersionTag:
    def test_simple_v1(self):
        assert extract_version_tag("Afta U [V1]") == ("V1", "Afta U")

    def test_v_range(self):
        assert extract_version_tag("Something [V2-V25]") == ("V2-V25", "Something")

    def test_alt_tag(self):
        assert extract_version_tag("Song [Alt.]") == ("Alt.", "Song")

    def test_no_tag(self):
        assert extract_version_tag("About Time") == (None, "About Time")

    def test_tag_with_parens_after(self):
        assert extract_version_tag("After You [V2](prod. Dom $olo)") == ("V2", "After You (prod. Dom $olo)")

    def test_master_tag(self):
        assert extract_version_tag("Location [MASTER](prod. Harry Fraud)") == ("MASTER", "Location (prod. Harry Fraud)")

    def test_cd_version_tag(self):
        assert extract_version_tag("POP OUT [CD VERSION](prod. F1LTHY)") == ("CD VERSION", "POP OUT (prod. F1LTHY)")

    def test_unknown_version_tag(self):
        assert extract_version_tag("Red Lean [V?](feat. Lil Uzi Vert)") == ("V?", "Red Lean (feat. Lil Uzi Vert)")

    def test_version_range_unknown_upper(self):
        assert extract_version_tag("DRONES. [V1-V?](prod. Sounwave)") == ("V1-V?", "DRONES. (prod. Sounwave)")

    @pytest.mark.parametrize("raw,expected", [
        # Left in the title, the tag kept the row out of its song's version group.
        ("Glass City [V2-V??]", ("V2-V??", "Glass City")),
        ("Glass City [V5-??]", ("V5-??", "Glass City")),
    ])
    def test_version_range_unknown_upper_repeated_marks(self, raw, expected):
        assert extract_version_tag(raw) == expected

    # The families below were absent until 2026-08 and account for ~2,400 rows
    # across the cached trackers. Leaving them out did two things: the tag
    # stayed in the displayed title, AND _add_version_to_era groups on the
    # tag-stripped name, so "90210 [Demo 8]" and "90210 [Demo 9]" became two
    # separate songs instead of two versions of one.
    @pytest.mark.parametrize("raw,tag,base", [
        ("90210 [Demo 8]", "Demo 8", "90210"),
        ("Dis Side [Demo]", "Demo", "Dis Side"),
        ("Whose House [OG File]", "OG File", "Whose House"),
        ("Track [Master File]", "Master File", "Track"),
        ("Track [Instrumental]", "Instrumental", "Track"),
        ("Track [Remix]", "Remix", "Track"),
        ("Track [Final]", "Final", "Track"),
        ("Track [Final Mix]", "Final Mix", "Track"),
        ("Track [Final Mix 2]", "Final Mix 2", "Track"),
        ("Track [Rough Mix]", "Rough Mix", "Track"),
        ("Track [Mix A]", "Mix A", "Track"),
        ("Track [Live]", "Live", "Track"),
    ])
    def test_late_added_tag_families(self, raw, tag, base):
        assert extract_version_tag(raw) == (tag, base)

    @pytest.mark.parametrize("raw", [
        "Track [Mixtape]",   # "Mix [A-Z]" must not eat a longer word
        "Track [Deluxe]",
        "Track [Snippet]",
        "Track [2019]",
    ])
    def test_unrecognised_brackets_stay_in_the_title(self, raw):
        assert extract_version_tag(raw) == (None, raw)

    def test_album_tag(self):
        assert extract_version_tag("Man On The Moon [Album](feat. Kanye West)") == ("Album", "Man On The Moon (feat. Kanye West)")

    def test_clean_tag(self):
        assert extract_version_tag("RATHER LIE [Clean](ref. Keith Lawson)") == ("Clean", "RATHER LIE (ref. Keith Lawson)")

    def test_song_number_tag(self):
        assert extract_version_tag("For Real[Song 2]") == ("Song 2", "For Real")

    def test_collaboration_brackets_not_matched(self):
        """[Kanye West Collaborations] is a section label, not a version tag."""
        assert extract_version_tag("Unknown [Kanye West Collaborations]") == (
            None, "Unknown [Kanye West Collaborations]"
        )


class TestEraMatchKey:
    def test_strips_parenthetical(self):
        assert _era_match_key("Before Baby Keem(as Hykeem Carter)") == "before baby keem"

    def test_no_parens(self):
        assert _era_match_key("THC: The High Chronical$") == "thc the high chronical$"

    def test_parens_with_space(self):
        assert "whole lotta red" in _era_match_key("Whole Lotta Red (Deluxe)")

    def test_case_insensitive(self):
        assert _era_match_key("Ca$ino(Child With Wolves)") == "ca$ino"

    def test_strips_version_tag(self):
        assert _era_match_key("Tu Pimp A Caterpillar [V1](early version)") == "tu pimp a caterpillar"
        assert _era_match_key("To Pimp A Butterfly [V2](studio)") == "to pimp a butterfly"

    def test_purely_parenthetical(self):
        assert _era_match_key("(Mollyworld, Balaclava Era)") == "mollyworld balaclava era"

    def test_empty_name(self):
        assert _era_match_key("") == ""


class TestFetcherHelpers:
    """Fetcher helper functions (no network required)."""

    def test_infer_artist_name(self):
        from leaksheet.fetcher import _infer_artist_name
        assert _infer_artist_name("Ye Tracker - Google Drive") == "Ye"
        assert _infer_artist_name("Baby Keem Music Tracker - Google Drive") == "Baby Keem"
        assert _infer_artist_name("Playboi Carti Tracker [Currently in Use] - Google Drive") == "Playboi Carti"
        assert _infer_artist_name("Kendrick Lamar Music Tracker - Google Drive") == "Kendrick Lamar"

    def test_sheet_page_path(self):
        from leaksheet.fetcher import _sheet_page_path
        url = "https://docs.google.com/spreadsheets/d/1-FxUYaxBqav0G6txAAixy7bhTGs86sItN_0_F8ekeKQ/edit"
        assert _sheet_page_path(url) == "/spreadsheets/d/1-FxUYaxBqav0G6txAAixy7bhTGs86sItN_0_F8ekeKQ/htmlview"

    def test_normalize_url(self):
        from leaksheet.fetcher import _normalize_url
        assert _normalize_url("yetracker.net/").startswith("https://")
        assert _normalize_url("https://yetracker.net/") == "https://yetracker.net/"


class TestEraStatsParsing:
    """Structured parsing of era stats metadata (pure — no fixtures)."""

    def test_parse_era_stats_basic(self):
        from leaksheet.models import parse_era_stats
        raw = "1 OG File(s)\n45 Full\n1 Tagged\n3 Partial\n4 Snippet(s)\n0 Stem Bounce(s)\n70 Unavailable"
        stats = parse_era_stats(raw)
        assert (stats.og_files, stats.full, stats.tagged, stats.partial) == (1, 45, 1, 3)
        assert (stats.snippets, stats.stem_bounces, stats.unavailable) == (4, 0, 70)
        assert stats.total == 124

    def test_parse_era_stats_concatenated(self):
        from leaksheet.models import parse_era_stats
        raw = "1 OG File(s)45 Full1 Tagged3 Partial4 Snippet(s)0 Stem Bounce(s)70 Unavailable"
        stats = parse_era_stats(raw)
        assert stats.og_files == 1
        assert stats.full == 45
        assert stats.total == 124

    def test_parse_era_stats_carti_format(self):
        from leaksheet.models import parse_era_stats
        raw = "1 Total Full\n0 OG File\n0 Partial / Cut\n0 Snippet\n3 Unavailable"
        stats = parse_era_stats(raw)
        # "Total Full" lands in its own field, not aliased onto `full` — the
        # two wordings don't mean the same thing (see below).
        assert stats.total_full == 1
        assert stats.full == 0
        assert stats.unavailable == 3
        assert stats.total == 4

    def test_total_full_already_counts_the_og_files(self):
        """The Carti wording is an aggregate; the plain wording is a peer.

        Adding og_files on top of "Total Full" inflated every affected era —
        Die Lit reported 338 against 207 real versions. Verified across all 29
        "Total Full" eras in the fixtures: summed |stats.total - actual| falls
        from 568 to 28 when og_files is excluded.
        """
        from leaksheet.models import parse_era_stats
        carti = parse_era_stats(
            "141 Total Full\n131 OG File\n6 Partial / Cut\n22 Snippet\n38 Unavailable"
        )
        assert carti.total == 141 + 6 + 22 + 38  # og_files NOT added

        # Plain "Full" is a separate category and still sums with OG File.
        plain = parse_era_stats("3 OG File(s)\n10 Full\n2 Tagged\n1 Snippet(s)")
        assert plain.full == 10
        assert plain.total_full == 0
        assert plain.total == 3 + 10 + 2 + 1


class TestTrackerStatsParsing:
    """Global tracker-stats parsing (pure — no fixtures)."""

    def test_parse_tracker_stats_basic(self):
        from leaksheet.models import parse_tracker_stats
        links = "6243 Total Links\n28 Missing Links\n49 Sources Needed\n1023 Not Avaliable"
        quality = "1150 Lossless\n2714 CD Quality\n868 High Quality\n116 Low Quality\n649 Recordings\n2626 Not Available"
        avail = "4146 Total Full\n2973 OG Files\n232 Stem Bounces\n880 Full\n61 Tagged\n332 Partial\n889 Snippets\n2756 Unavailable"
        highlights = "⭐ 139 Best Of\n✨ 291 Special\n\U0001f3c6 29 Grails\n\U0001f396 45 Wanted\n\U0001f5d1️ 69 Worst Of"
        stats = parse_tracker_stats(links, quality, avail, highlights)
        assert stats.total_links == 6243
        assert stats.missing_links == 28
        assert stats.lossless == 1150
        assert stats.cd_quality == 2714
        assert stats.total_full == 4146
        assert stats.og_files == 2973
        assert (stats.best_of, stats.special, stats.grails, stats.wanted, stats.worst_of) == (139, 291, 29, 45, 69)

    def test_parse_tracker_stats_emoji_prefix(self):
        from leaksheet.models import parse_tracker_stats
        links = "\U0001f517 616 Total Links\n❌ 0 Missing Links\n\U0001f4da 0 Sources Needed\n\U0001f6ab 217 Not Available"
        quality = "\U0001f4bf 53 Lossless\n\U0001f4c0 195 CD Quality\n\U0001f3b5 163 High Quality\n\U0001f4c9 21 Low Quality\n\U0001f399️ 64 Recordings\n\U0001f6ab 365 Not Available"
        avail = "\U0001f4c1 282 Total Full\n\U0001f9fe 154 OG Files\n\U0001f3bc 119 Full\n\U0001f3f7️ 9 Tagged\n\U0001f539 39 Partial\n✂️ 124 Snippets"
        highlights = "⭐ 61 Best Of\n✨ 97 Special\n\U0001f3c6 51 Grails\n\U0001f5d1️ 9 Worst Of"
        stats = parse_tracker_stats(links, quality, avail, highlights)
        assert stats.total_links == 616
        assert stats.lossless == 53
        assert stats.cd_quality == 195
        assert stats.total_full == 282
        assert stats.best_of == 61
        assert stats.grails == 51


class TestStatPairExtraction:
    def test_label_with_trailing_comment(self):
        from leaksheet.models import _extract_stat_pairs
        assert _extract_stat_pairs("5 Snippet(s) - new finds") == {"snippet": 5}

    def test_label_with_trailing_punctuation(self):
        from leaksheet.models import _extract_stat_pairs
        assert _extract_stat_pairs("45 Full!") == {"full": 45}

    def test_concatenated_format_unchanged(self):
        from leaksheet.models import _extract_stat_pairs
        assert _extract_stat_pairs("1 OG File(s)45 Full1 Tagged") == {"og file": 1, "full": 45, "tagged": 1}

    def test_newline_format_unchanged(self):
        from leaksheet.models import _extract_stat_pairs
        assert _extract_stat_pairs("1 Total Full\n0 OG File\n3 Unavailable") == {
            "total full": 1, "og file": 0, "unavailable": 3,
        }

    def test_unbalanced_paren_normalizes(self):
        from leaksheet.models import _extract_stat_pairs
        assert _extract_stat_pairs("1 OG File(s")["og file"] == 1


class TestSongCreditParsing:
    def test_full_credits(self):
        from leaksheet.models import parse_song_credits
        raw = "10 in a Benz \n(with Go Getters) (feat. Rhymefest) (prod. Kanye West & Andy C.)\n(On 10 in a Benz)"
        c = parse_song_credits(raw)
        assert c.title == "10 in a Benz"
        assert c.featuring == "Rhymefest"
        assert c.producers == "Kanye West & Andy C."
        assert c.collaboration == "Go Getters"
        assert c.refs is None
        assert c.alt_titles == ["On 10 in a Benz"]

    def test_feat_and_prod_only(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("3 Minutes of Watts\n(feat. J-Rock) (prod. Don-P)")
        assert c.title == "3 Minutes of Watts"
        assert c.featuring == "J-Rock"
        assert c.producers == "Don-P"
        assert c.collaboration is None
        assert c.alt_titles == []

    def test_prod_on_separate_line(self):
        from leaksheet.models import parse_song_credits
        title, feat, prod, *_ = parse_song_credits("Living Reckless [V1]\n(prod. Ski Beatz)")
        assert title == "Living Reckless [V1]"
        assert prod == "Ski Beatz"
        assert feat is None

    def test_prod_glued_to_version_tag(self):
        from leaksheet.models import parse_song_credits
        title, feat, prod, *_ = parse_song_credits("After You [V2](prod. Dom $olo)")
        assert title == "After You [V2]"
        assert prod == "Dom $olo"

    def test_version_tag_is_not_mistaken_for_a_credit(self):
        from leaksheet.models import parse_song_credits
        title, feat, prod, *_ = parse_song_credits("Living Reckless [V1]")
        assert title == "Living Reckless [V1]"
        assert prod is None
        assert feat is None

    @pytest.mark.parametrize("tail", [
        "prod. Ann Producer, Bob Beat & Cy",
        "prod. Ann Producer, Bob Beat & Cy)",
        "feat. Dee Singer",
    ])
    def test_credit_tail_after_closed_group_is_not_an_alt_title(self, tail):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits(f"Sample Song [V9]\n(???. Eli Example) {tail}")
        assert c.alt_titles == ["???. Eli Example"]
        assert c.producers or c.featuring
        assert ")" not in (c.producers or c.featuring)

    def test_credit_tail_splits_into_fields(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("Sample Song\n(Alias) ft. Dee Singer, prod. Ann Producer)")
        assert c.alt_titles == ["Alias"]
        assert c.featuring == "Dee Singer"
        assert c.producers == "Ann Producer"
        c = parse_song_credits("Sample Song\n(Alias) feat. Dee Singer (Remix)")
        assert c.alt_titles == ["Alias"]
        assert c.featuring == "Dee Singer (Remix)"

    @pytest.mark.parametrize("line", ["(???)", "(????)", "(??? Freestyle)"])
    def test_unknown_placeholder_groups_stay_alt_titles(self, line):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits(f"Sample Song\n{line}")
        assert c.alt_titles == [line[1:-1]]
        assert c.refs is None

    def test_two_unknown_ref_groups_stay_alt_titles(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("Sample Song\n(???. Eli Example) (???. Fay Sample)")
        assert c.refs is None
        assert c.alt_titles == ["???. Eli Example) (???. Fay Sample"]

    @pytest.mark.parametrize("tail", ["Production Of Love", "Produced Tonight", "Prodigy Of Love"])
    def test_word_starting_with_a_credit_keyword_is_not_a_credit(self, tail):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits(f"Sample Song\n(Alias) {tail}")
        assert c.producers is None
        assert c.featuring is None
        assert c.alt_titles == [f"(Alias) {tail}"]

    def test_real_alias_with_comma_before_credit_tail_is_kept(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("Sample Song\n(Alias One, Alias Two) prod. Ann Producer")
        assert c.alt_titles == ["Alias One", "Alias Two"]
        assert c.producers == "Ann Producer"


class TestSongBadgePrecedence:
    """A song with several differently-badged versions must report the most
    significant badge, not whichever version happens to come first."""

    def _song(self, *badges):
        from leaksheet.models import Badge, Song, SongVersion
        return Song(
            base_name="Hurricane",
            versions=[
                SongVersion(name="Hurricane", badge=Badge(b) if b else None)
                for b in badges
            ],
        )

    def test_positive_badge_outranks_worst(self):
        from leaksheet.models import Badge
        # Ye "Hurricane" (DONDA [V3]): worst comes first, special later.
        assert self._song("worst", None, "special").badge == Badge.SPECIAL

    def test_grail_outranks_best(self):
        from leaksheet.models import Badge
        assert self._song("best", "grail").badge == Badge.GRAIL

    def test_single_badge_unchanged(self):
        from leaksheet.models import Badge
        assert self._song(None, "best", None).badge == Badge.BEST

    def test_no_badges(self):
        assert self._song(None, None).badge is None

    def test_ref_credits(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("RATHER LIE [Clean](ref. Keith Lawson)")
        assert c.title == "RATHER LIE [Clean]"
        assert c.refs == "Keith Lawson"

    def test_alt_title_only(self):
        from leaksheet.models import parse_song_credits
        title, *_, alts = parse_song_credits("On My Own\n(My Own)")
        assert title == "On My Own"
        assert alts == ["My Own"]

    def test_multiple_alt_titles(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("I'm Him\n(prod. Hykeem Carter)\n(I'm The Man, Thank God)")
        # 2026-07-17 (PR #10): comma-separated parenthetical aliases split into
        # individual alt titles — see TestCommaAltTitles for the stay-whole guards.
        assert c.title == "I'm Him"
        assert c.producers == "Hykeem Carter"
        assert c.alt_titles == ["I'm The Man", "Thank God"]

    def test_no_credits(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("Ain't No Money")
        assert c.title == "Ain't No Money"
        assert (c.featuring, c.producers, c.collaboration, c.refs, c.alt_titles) == (None, None, None, None, [])

    def test_remix_stays_in_title(self):
        from leaksheet.models import parse_song_credits
        title, feat, *_ = parse_song_credits("Black Skinhead (Remix) [V3]")
        assert title == "Black Skinhead (Remix) [V3]"
        assert feat is None

    def test_complex_featuring(self):
        from leaksheet.models import parse_song_credits
        raw = "All I Need \n(with Go Getters) (feat. Kanye West, Mikkey Halsted, Taji & Miss Criss) (prod. AllDay & Kanye West) \n(All I Have)"
        c = parse_song_credits(raw)
        assert c.title == "All I Need"
        assert "Kanye West" in c.featuring
        assert "Mikkey Halsted" in c.featuring
        assert c.collaboration == "Go Getters"
        assert "AllDay" in c.producers
        assert c.alt_titles == ["All I Have"]

    def test_artist_prefix_stays_in_title(self):
        from leaksheet.models import parse_song_credits
        title, feat, prod, *_ = parse_song_credits("Jay Rock - To The Top\n(feat. K-Dot) (prod. DJ Mano)")
        assert title == "Jay Rock - To The Top"
        assert feat == "K-Dot"
        assert prod == "DJ Mano"

    def test_carti_format(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("36 Villainz\n(prod. Cold Hart & DJ Anuedy)\n(36IllVillianz)")
        assert c.title == "36 Villainz"
        assert c.producers == "Cold Hart & DJ Anuedy"
        assert c.alt_titles == ["36IllVillianz"]


class TestBracketStyleCredits:
    """Bracket-delimited credits — the Travis Scott tracker's house style.

    Before this was supported, every '[prod. X]' line fell through to
    alt_titles and the app rendered it as 'aka [prod. Allen Ritter]'
    (1097 of 1311 Travis versions).
    """

    def test_bracket_prod(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("90210 [Demo 8]\n[prod. Allen Ritter]")
        assert c.title == "90210 [Demo 8]"
        assert c.producers == "Allen Ritter"
        assert c.alt_titles == []

    def test_bracket_feat_ref_with(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("Song\n[feat. Young Thug] [ref. Kacy Hill] [with Go Getters]")
        assert c.featuring == "Young Thug"
        assert c.refs == "Kacy Hill"
        assert c.collaboration == "Go Getters"
        assert c.alt_titles == []

    def test_bracket_director(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("silent film [Music Video]\n[dir. Ovrkast.]")
        assert c.director == "Ovrkast."
        assert c.alt_titles == []

    def test_paren_director(self):
        from leaksheet.models import parse_song_credits
        assert parse_song_credits("Clip\n(dir. Dave Meyers)").director == "Dave Meyers"

    def test_mixed_delimiters_in_one_name(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("Maria I'm Drunk [Demo 2]\n(feat. Young Thug)\n[prod. Metro Boomin]")
        assert c.featuring == "Young Thug"
        assert c.producers == "Metro Boomin"
        assert c.alt_titles == []

    def test_version_tag_is_not_a_credit(self):
        from leaksheet.models import parse_song_credits
        # Bracket support must not touch [V1] / [Demo 8] / [Clean] tags.
        c = parse_song_credits("Dis Side [Demo]\n[prod. Ging]")
        assert c.title == "Dis Side [Demo]"
        assert c.producers == "Ging"

    def test_mismatched_delimiters_still_parse(self):
        from leaksheet.models import parse_song_credits
        # Hand-typed sheets mix the styles by accident — three such rows
        # exist on the live Travis tracker ("[prod. Travis Scott)").
        assert parse_song_credits("Song\n[prod. Nobody)").producers == "Nobody"
        assert parse_song_credits("Song\n(prod. Nobody]").producers == "Nobody"

    def test_semicolon_separates_credits_in_one_group(self):
        from leaksheet.models import parse_song_credits
        # The Travis tracker packs several credits into one group. ';' was not
        # a delimiter anywhere, so `ref` swallowed the whole body up to the
        # closer and `feat` — not being bracket-prefixed — matched nothing.
        # Real cell, Owl Pharaoh era.
        c = parse_song_credits(
            "Kanye West - No No No No\n"
            "(ref. Travis Scott; feat. 2 Chainz & The-Dream)\n"
            "[prod. Sak Pase & Travis Scott]"
        )
        assert c.title == "Kanye West - No No No No"
        assert c.refs == "Travis Scott"
        assert c.featuring == "2 Chainz & The-Dream"
        assert c.producers == "Sak Pase & Travis Scott"
        assert c.alt_titles == []

    def test_comma_separates_credits_only_when_a_keyword_follows(self):
        from leaksheet.models import parse_song_credits
        # A comma inside a name list belongs to the value…
        assert parse_song_credits("X\n(feat. Rhymefest, Kanye West)").featuring == (
            "Rhymefest, Kanye West"
        )
        # …but one before another keyword separates two credits.
        c = parse_song_credits("X\n(prod. A & B, ref. C)")
        assert c.producers == "A & B"
        assert c.refs == "C"

    def test_keyword_must_open_the_group(self):
        from leaksheet.models import parse_song_credits
        # Otherwise "(Some Title, prod. X)" would lose its title half, and
        # "(Remix)" would need special-casing.
        c = parse_song_credits("Song\n(Some Alias, prod. X)")
        assert c.producers is None
        # The group survives as an alt title; the comma splitting there is
        # _split_alt_aliases' pre-existing behaviour for alias lists.
        assert c.alt_titles == ["Some Alias", "prod. X"]

    def test_prod_spelling_variants(self):
        from leaksheet.models import parse_song_credits
        assert parse_song_credits("X (Prod By Metro)").producers == "Metro"
        assert parse_song_credits("X (produced by Metro)").producers == "Metro"
        assert parse_song_credits("X (prod. Metro)").producers == "Metro"

    def test_w_slash_is_a_collaboration(self):
        from leaksheet.models import parse_song_credits
        assert parse_song_credits("X (w/ Kanye)").collaboration == "Kanye"

    def test_removing_an_inline_group_does_not_leave_a_double_space(self):
        from leaksheet.models import parse_song_credits
        assert parse_song_credits("Title (feat. A) Remix").title == "Title Remix"

    def test_wrapped_credit_list_is_parsed(self):
        from leaksheet.models import parse_song_credits
        # A credit list that wraps across a <br> IS parsed, because the line
        # ends with a list separator. This reverses an earlier decision that
        # refused newlines outright on the grounds that only one Travis row
        # needed it. This rule alone accounts for ~46 rows in the corpus; the
        # bulk of leaked credits were unbracketed lines, handled separately
        # by _harvest_bare_credit.
        c = parse_song_credits("Song\n[prod. TM88,\nMacnificent]")
        assert c.producers == "TM88, Macnificent"
        assert c.alt_titles == []

    def test_bare_unbracketed_credit_lines_are_harvested(self):
        from leaksheet.models import parse_song_credits
        # 1,312 credits across the corpus sat in alt_titles because the sheet
        # never bracketed them. The keyword must OPEN the line, so a real
        # title is untouched.
        assert parse_song_credits("Song\nProd.by Bighead").producers == "Bighead"
        assert parse_song_credits("Song\nref. MNEK").refs == "MNEK"
        # Missing opening bracket (a real typo on the Ye tracker).
        assert parse_song_credits("Song\nprod. Jermaine Dupri)").producers == "Jermaine Dupri"

    def test_bare_credit_rule_does_not_eat_real_titles(self):
        from leaksheet.models import parse_song_credits
        for title in ("Prodigy", "Prodigy Returns", "With Or Without You", "A Real Alt Title"):
            c = parse_song_credits(f"Song\n{title}")
            assert c.alt_titles == [title], title
            assert c.producers is None
            assert c.refs is None

    def test_unclosed_credit_still_does_not_swallow_alt_titles(self):
        from leaksheet.models import parse_song_credits
        # No dangling separator, so the group ends at the newline exactly as
        # before and the alt title below it survives intact.
        c = parse_song_credits("Song\n(prod. X\nReal Alt Title (Remix)")
        assert "Real Alt Title" in " ".join(c.alt_titles)

    def test_genuine_alt_title_still_survives(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("???\n[prod. Ging]\n(Flavors)")
        assert c.producers == "Ging"
        assert c.alt_titles == ["Flavors"]


class TestUnclosedCreditBrackets:
    """A bracket the maintainer opened and never closed is still a credit.

    _CREDIT_GROUP_RE needs the closer, so "(prod.SlimeOnTheTRack" fell through
    whole and landed in alt_titles, where it reads as an alternative song title
    and the producer is lost. 1,086 name cells across the captured corpus carry
    an unclosed credit opener; 608 alt_titles were really credits, 505 of them
    on one tracker.
    """

    def _c(self, raw):
        from leaksheet.models import parse_song_credits
        return parse_song_credits(raw)

    def test_glued_unclosed_producer(self):
        c = self._c("Fact\n(prod.SlimeOnTheTRack")
        assert (c.title, c.producers, c.alt_titles) == ("Fact", "SlimeOnTheTRack", [])

    def test_square_bracket_variant(self):
        c = self._c("Bandz\n[Prod.RuffinUglyAzz")
        assert (c.producers, c.alt_titles) == ("RuffinUglyAzz", [])

    def test_truncated_list_drops_its_dangling_separator(self):
        c = self._c("Hurricane\n(prod. BoogzDaBeast, Nascent, MIKE DEAN,")
        assert c.producers == "BoogzDaBeast, Nascent, MIKE DEAN"

    def test_collaboration_is_allowed_once_a_bracket_opened_it(self):
        """"with" is ambiguous bare — plenty of songs are titled "With Or
        Without You" — but not after a bracket."""
        c = self._c("Song\n(with Go Getters")
        assert (c.collaboration, c.alt_titles) == ("Go Getters", [])

    def test_a_bare_with_line_is_still_an_alt_title(self):
        c = self._c("Precious\nWith Child")
        assert (c.collaboration, c.alt_titles) == (None, ["With Child"])

    def test_an_unclosed_bracket_that_is_not_a_credit_stays_a_title(self):
        c = self._c("Song\n(Some Alt Title")
        assert c.alt_titles == ["(Some Alt Title"]

    def test_a_closed_group_is_unaffected(self):
        c = self._c("Song\n(Alt Title)")
        assert c.alt_titles == ["Alt Title"]

    def test_dangling_by_is_not_a_producer(self):
        """"(prod.by" with no name left the filler word standing as the
        producer — 443 values across the corpus read "by"."""
        c = self._c("Talkin Shit\n(prod.by")
        assert c.producers is None

    def test_a_valueless_credit_line_is_still_consumed(self):
        """It names no producer, but it is not an alternative title either.

        Sending it back to alt_titles also dropped the SONG: a row with no
        credit and no other data reads as a section label, so 30 real tracks on
        one tracker were being filed as labels instead of songs.
        """
        c = self._c("Talkin Shit\n(prod.by")
        assert c.alt_titles == []

    def test_by_still_separates_a_real_producer(self):
        assert self._c("X\n(prod.by RicoFinesse").producers == "RicoFinesse"
        assert self._c("X (prod. by !llmind)").producers == "!llmind"
        assert self._c("X (produced by Mike Dean)").producers == "Mike Dean"

    def test_the_trackers_own_unknown_notation_is_kept(self):
        """"???" is how these sheets write "producer unknown". It is content."""
        assert self._c("X\n(prod. ???").producers == "???"


class TestWrappedCreditLists:
    """A credit list that wraps immediately after its keyword.

    The group regex allowed a continuation line only after a comma or an
    ampersand. Sheets wrap right after the keyword just as often —
    "(prod. \\nLondon On Da Track)" — so the group never matched, the names
    ended up in alt_titles with a stray ")" attached, and the credit was lost.
    37 name cells corpus-wide.
    """

    def _c(self, raw):
        from leaksheet.models import parse_song_credits
        return parse_song_credits(raw)

    def test_wrap_after_the_keyword(self):
        c = self._c("T.I. - Whole Lotta Cash\n(feat. London Jae & Young Thug) (prod. \nLondon On Da Track)")
        assert c.producers == "London On Da Track"
        assert c.featuring == "London Jae & Young Thug"
        assert c.alt_titles == []

    def test_wrap_directly_after_the_dot(self):
        c = self._c("Song (feat.\nDrake &\nFuture)")
        assert (c.title, c.featuring, c.alt_titles) == ("Song", "Drake & Future", [])

    def test_wrap_inside_the_list_still_works(self):
        c = self._c("Song (prod. A, \nB & C)")
        assert c.producers == "A, B & C"

    def test_a_wrapped_group_that_is_not_a_credit_is_left_alone(self):
        """Widening what the group can MATCH is only safe because take_group
        hands back a non-credit group verbatim."""
        c = self._c("Song\n(Some Title.\nMore Title)")
        assert c.producers is None
        assert c.alt_titles == ["(Some Title.", "More Title)"]


class TestGluedFeatureKeyword:
    """"feat."/"ft." with no space before the name.

    The featuring keyword required whitespace after the dot while the producers
    keyword already accepted the glued form, so "(feat.Dc2trill, Draft Day &
    Lil Yachty)" parsed as part of the title. Giving featuring the same
    dot-or-space rule also reaches "(Ft.)" — an empty credit the sheets leave
    behind — which was riding along in 74 song titles.
    """

    def _c(self, raw):
        from leaksheet.models import parse_song_credits
        return parse_song_credits(raw)

    def test_glued_feat(self):
        c = self._c("Name It After Me\n(feat.Dc2trill, Draft Day & Lil Yachty)")
        assert c.featuring == "Dc2trill, Draft Day & Lil Yachty"
        assert c.title == "Name It After Me"

    def test_glued_ft(self):
        assert self._c("Nechie - Savage\n(ft.Young Thug) (prod. MP808)").featuring == "Young Thug"

    def test_inline_glued_feat(self):
        c = self._c("Girlfriend (feat.black kray)")
        assert (c.title, c.featuring) == ("Girlfriend", "black kray")

    def test_empty_credit_leaves_the_title(self):
        assert self._c("Team Toon - Live Dat Life (Ft.)").title == "Team Toon - Live Dat Life"

    @pytest.mark.parametrize("raw", ["Feature Song", "Ftw Anthem", "Fte Records"])
    def test_a_word_merely_starting_with_the_keyword_is_not_a_credit(self, raw):
        c = self._c(raw)
        assert c.title == raw
        assert c.featuring is None

    def test_spelled_out_featuring_still_works(self):
        assert self._c("Song (featuring Drake)").featuring == "Drake"

    def test_the_spaced_forms_are_unchanged(self):
        assert self._c("Song (feat. Drake)").featuring == "Drake"
        assert self._c("Song (ft. A)").featuring == "A"


class TestAdditionalAndCoProduction:
    """"(add. prod. X)" and "(co-prod. Y)" open with neither keyword.

    take_group requires the group's first part to open with a credit keyword,
    so these were handed back whole and the credit stayed inside the title —
    145 name cells corpus-wide, A$AP Rocky's entire Purple Swag family among
    them.
    """

    def _c(self, raw):
        from leaksheet.models import parse_song_credits
        return parse_song_credits(raw)

    def test_additional_production_joins_the_producers(self):
        c = self._c("Purple Swag [V4]\n(feat. ???) (prod. A$AP Ty Beats) (add. prod. A$AP Rocky)")
        assert c.producers == "A$AP Ty Beats, A$AP Rocky"
        assert c.title == "Purple Swag [V4]"

    @pytest.mark.parametrize("group,expected", [
        ("(co-prod. X)", "X"),
        ("(co prod. X)", "X"),
        ("(coprod. X)", "X"),
        ("(add prod. Z)", "Z"),
        ("(additional production by Y)", "Y"),
        ("(Co-Produced by Timbaland)", "Timbaland"),
    ])
    def test_forms(self, group, expected):
        assert self._c(f"Song {group}").producers == expected

    @pytest.mark.parametrize("raw", [
        "Cold Shoulder (prod. Zaytoven)",
        "Addicted (prod. X)",
    ])
    def test_a_title_starting_with_co_or_add_is_untouched(self, raw):
        # The prefix must be followed by "prod", so these keep their own
        # producer credit and their own title.
        assert self._c(raw).title == raw.split(" (")[0]

    def test_a_non_production_add_group_is_left_alone(self):
        c = self._c("Song (Add. Vocals by X)")
        assert c.producers is None
        assert c.title == "Song (Add. Vocals by X)"


class TestAliasLabelStripping:
    """Some trackers label the alias line rather than just writing it.

    Travis uses "(AKA: iLLamerica)" on 220 of its 259 alias lines. The field
    IS the alias, so the label is redundant — and a client that prefixes its
    own "aka" rendered it twice ("aka AKA: iLLamerica").
    """

    def test_aka_label_dropped(self):
        from leaksheet.models import parse_song_credits
        assert parse_song_credits("iLLemerica\n(AKA: iLLamerica)").alt_titles == ["iLLamerica"]

    def test_dotted_and_dashed_forms(self):
        from leaksheet.models import parse_song_credits
        assert parse_song_credits("X\n(a.k.a. Foo)").alt_titles == ["Foo"]
        assert parse_song_credits("X\n(AKA - Foo)").alt_titles == ["Foo"]

    def test_unparenthesised_line(self):
        from leaksheet.models import parse_song_credits
        assert parse_song_credits("X\nAKA: Bare Line").alt_titles == ["Bare Line"]

    def test_label_is_dropped_before_the_comma_split(self):
        from leaksheet.models import parse_song_credits
        # Otherwise the first alias keeps the label and the rest don't.
        assert parse_song_credits(
            "X\n(AKA: First Name, Second Name)"
        ).alt_titles == ["First Name", "Second Name"]

    def test_word_starting_with_aka_is_not_a_label(self):
        from leaksheet.models import parse_song_credits
        assert parse_song_credits("X\n(Akashic Records)").alt_titles == ["Akashic Records"]

    def test_bare_label_is_kept_rather_than_emptied(self):
        from leaksheet.models import parse_song_credits
        assert parse_song_credits("X\n(AKA)").alt_titles == ["AKA"]

    def test_ordinary_alias_untouched(self):
        from leaksheet.models import parse_song_credits
        assert parse_song_credits("On My Own\n(My Own)").alt_titles == ["My Own"]


class TestTimelineParsing:
    def test_ye_format(self):
        from leaksheet.models import parse_timeline
        events = parse_timeline("(06/08/1977) (Ye is born in Atlanta)\n(08/18/2002) (Kanye announces he signed to Roc-A-Fella)")
        assert len(events) == 2
        assert events[0].date == "06/08/1977"
        assert events[0].event == "Ye is born in Atlanta"
        assert "Roc-A-Fella" in events[1].event

    @pytest.mark.parametrize(
        ("line", "event"),
        [("(2016) (Drops A) and (B)", "(Drops A) and (B)"), ("(2016) (Drops A (the demo) twice)", "Drops A (the demo) twice")],
    )
    def test_only_one_wrapping_paren_group_is_stripped(self, line, event):
        from leaksheet.models import parse_timeline
        assert parse_timeline(line)[0].event == event

    def test_keem_format(self):
        from leaksheet.models import parse_timeline
        events = parse_timeline('(2016) Baby Keem releases "Come Thru" to soundcloud.\n(August 16, 2018) Hearts & Darts on streaming.')
        assert len(events) == 2
        assert events[0].date == "2016"
        assert "Come Thru" in events[0].event

    def test_carti_format(self):
        from leaksheet.models import parse_timeline
        events = parse_timeline("(Sept 13th, 1996) Jordan Terrell Carter is born\n(2009) JCee starts making music")
        assert len(events) == 2
        assert events[0].date == "Sept 13th, 1996"

    def test_empty_text(self):
        from leaksheet.models import parse_timeline
        assert parse_timeline("") == []

    def test_single_event(self):
        from leaksheet.models import parse_timeline
        events = parse_timeline("(2024) Album drops")
        assert len(events) == 1
        assert events[0].date == "2024"
        assert events[0].event == "Album drops"


class TestSampleExtraction:
    def test_pattern2_requires_apostrophe_s(self):
        from leaksheet.models import extract_samples
        result = extract_samples('Samples the songs "The Infamous Prelude" by Mobb Deep and "Melodies of Love" by Joe Sample.')
        assert 'The Infamous Prelude — Mobb Deep' in result

    def test_artist_not_truncated_by_vs(self):
        from leaksheet.models import extract_samples
        result = extract_samples('Samples "The World is a Ghetto" by George Benson and the Common vs. Kanye freestyle battle.')
        assert result == ['The World is a Ghetto — George Benson']

    def test_multiple_and_separated(self):
        from leaksheet.models import extract_samples
        result = extract_samples('Samples the songs "The Infamous Prelude" by Mobb Deep and "Melodies of Love" by Joe Sample.')
        assert result == ['The Infamous Prelude — Mobb Deep', 'Melodies of Love — Joe Sample']

    def test_multiple_comma_separated(self):
        from leaksheet.models import extract_samples
        result = extract_samples('Samples "Got Money" by Lil Wayne, "Ain\'t Nobody" by Chaka Khan.')
        assert result == ['Got Money — Lil Wayne', "Ain't Nobody — Chaka Khan"]

    def test_smart_quotes_normalized(self):
        from leaksheet.models import extract_samples
        assert extract_samples('Samples “Got Money” by Lil Wayne.') == ['Got Money — Lil Wayne']

    def test_no_stray_quote_characters(self):
        from leaksheet.models import extract_samples
        for s in extract_samples('Samples "Got Money" by Lil Wayne. Also samples “Flashing Lights”.'):
            assert '"' not in s
            assert '“' not in s
            assert '”' not in s

    def test_compound_artist_preserved(self):
        from leaksheet.models import extract_samples
        assert extract_samples('Samples "Ain\'t Nobody" by Rufus & Chaka Khan.') == ["Ain't Nobody — Rufus & Chaka Khan"]

    def test_pattern2_apostrophe_title(self):
        from leaksheet.models import extract_samples
        assert extract_samples("Samples Rufus & Chaka Khan's 'Ain't Nobody'") == ["Ain't Nobody — Rufus & Chaka Khan"]

    def test_artist_prose_not_captured(self):
        from leaksheet.models import extract_samples
        result = extract_samples('Samples "Ain\'t Nobody" by Rufus & Chaka Khan. Leaked in Oct 2016 by garetare from the tape.')
        assert result == ["Ain't Nobody — Rufus & Chaka Khan"]

    def test_artist_abbreviation_survives(self):
        from leaksheet.models import extract_samples
        assert extract_samples('Samples "Xxplosive" by Dr. Dre') == ["Xxplosive — Dr. Dre"]


class TestOgFilenameExtraction:
    def test_multiple(self):
        from leaksheet.models import extract_og_filenames
        notes = "OG Filename: Version A\nSome note\nOG Filename (Metadata): Version B"
        assert extract_og_filenames(notes) == ["Version A", "Version B"]

    def test_single_filename(self):
        from leaksheet.models import extract_og_filenames
        notes = "OG Filename: Broke My Heart 1\nRest of note"
        assert extract_og_filenames(notes) == ["Broke My Heart 1"]

    def test_lines_stripped_from_notes(self):
        from leaksheet.models import strip_og_filename_lines
        notes = "OG Filename: Version A\nTrack 12 off the demo tape.\nOG Filename: Version B"
        cleaned = strip_og_filename_lines(notes)
        assert "OG Filename" not in cleaned
        assert cleaned == "Track 12 off the demo tape."

    def test_strip_preserves_notes_without_og(self):
        from leaksheet.models import strip_og_filename_lines
        notes = "Track 12 off the demo tape.\nWould later be reused."
        assert strip_og_filename_lines(notes) == notes

    def test_plural_label_with_continuation(self):
        from leaksheet.models import extract_og_filenames, strip_og_filename_lines
        notes = "OG Filenames: Ohh Yeah Tellem RUFF &\nOhh Yeah Tellem RUFF 73.3\nInstrumental found in 2020."
        assert extract_og_filenames(notes) == ["Ohh Yeah Tellem RUFF", "Ohh Yeah Tellem RUFF 73.3"]
        assert strip_og_filename_lines(notes) == "Instrumental found in 2020."

    def test_ampersand_before_second_label(self):
        from leaksheet.models import extract_og_filenames
        notes = "OG Filename: Paid M17 K 120MT &\nOG Filename: PAID M17 K Master USE Flatten 120MT"
        assert extract_og_filenames(notes) == ["Paid M17 K 120MT", "PAID M17 K Master USE Flatten 120MT"]

    def test_parenthetical_variants(self):
        from leaksheet.models import extract_og_filenames
        assert extract_og_filenames("OG Filename (?): Blazin' (KW Verse)") == ["Blazin' (KW Verse)"]
        assert extract_og_filenames("OG Filename (Metadata): Broke My Heart 1") == ["Broke My Heart 1"]

    def test_quoted_midsentence(self):
        from leaksheet.models import extract_og_filenames, strip_og_filename_lines
        notes = 'The file included it\'s OG Filename: "KING OF HEARTS MD MIX 2.mp3". This suggests earlier mixes.'
        assert extract_og_filenames(notes) == ["KING OF HEARTS MD MIX 2.mp3"]
        assert strip_og_filename_lines(notes) == notes


class TestLinkCleaning:
    def test_unwraps_google_redirect(self):
        from leaksheet.parser import _clean_link
        assert _clean_link("https://www.google.com/url?q=https%3A%2F%2Fpillows.su%2Ff%2Fabc&sa=D") == "https://pillows.su/f/abc"

    def test_wrapper_without_q_returns_original(self):
        from leaksheet.parser import _clean_link
        url = "https://www.google.com/url?x=y&z=1"
        assert _clean_link(url) == url

    def test_wrapper_with_empty_q_returns_original(self):
        from leaksheet.parser import _clean_link
        url = "https://www.google.com/url?q=&sa=D"
        assert _clean_link(url) == url

    def test_plain_url_untouched(self):
        from leaksheet.parser import _clean_link
        assert _clean_link("https://pillows.su/f/abc") == "https://pillows.su/f/abc"

    def test_malformed_url_does_not_raise(self):
        from leaksheet.parser import _clean_link
        assert _clean_link("https://www.google.com/url?q=https://x.test#[invalid")


class TestLinkSplitting:
    """One wire link per URL when a cell holds several."""

    A = "https://pillows.su/f/a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1"
    B = "https://pillows.su/f/b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2"

    @pytest.mark.parametrize("sep", ["\n", " ", "\r\n", "\t", " \n\n ", "%20", "%0A"])
    def test_separated_urls_split(self, sep):
        from leaksheet.parser import _split_links
        assert _split_links(f"{self.A}{sep}{self.B}") == [self.A, self.B]

    def test_glued_urls_split_at_the_second_scheme(self):
        from leaksheet.parser import _split_links
        assert _split_links(self.A + self.B) == [self.A, self.B]
        assert _split_links(self.A + "http://example.test/x") == [self.A, "http://example.test/x"]

    def test_three_urls_keep_order(self):
        from leaksheet.parser import _split_links
        c = "https://pixeldrain.com/u/ccc333"
        assert _split_links(f"{self.A}\n{self.B}{c}") == [self.A, self.B, c]

    def test_separators_around_the_ends_are_dropped(self):
        from leaksheet.parser import _split_links
        assert _split_links(f"  {self.A} \n {self.B}\n") == [self.A, self.B]

    def test_a_single_url_is_untouched(self):
        from leaksheet.parser import _split_links
        assert _split_links(self.A) == [self.A]

    def test_space_inside_a_url_without_a_second_url_stays(self):
        from leaksheet.parser import _split_links
        url = "https://genius.com/search?q=Some Artist Some Song"
        assert _split_links(url) == [url]

    @pytest.mark.parametrize("url", [
        "https://web.archive.org/web/20250101000000/https://site.test/page#frag",
        "https://web.archive.org/web/2025if_/http://site.test/page",
        "https://archive.ph/20250101000000/https://site.test/page",
        "https://href.li/?http://site.test/a.mp3",
        "https://redirect.test/go?url=https://site.test/a",
        "https://mega.nz/folder/AbCd1234#https://site.test/a",
        "https://web.archive.org/web/2025/https://www.google.com/url?q%3Dhttps://site.test/a",
    ])
    def test_a_wrapper_around_one_url_is_one_link(self, url):
        from leaksheet.parser import _split_links
        assert _split_links(url) == [url]

    def test_google_wrapper_is_unwrapped(self):
        from leaksheet.parser import _split_links
        wrapped = "https://www.google.com/url?q=https%3A%2F%2Fpillows.su%2Ff%2Fa1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1&sa=D"
        assert _split_links(wrapped) == [self.A]

    def test_google_wrapper_holding_two_urls_splits(self):
        from leaksheet.parser import _split_links
        wrapped = "https://www.google.com/url?q=" + quote(f"{self.A} {self.B}") + "&sa=D"
        assert _split_links(wrapped) == [self.A, self.B]

    def test_two_google_wrappers_in_one_href_split(self):
        from leaksheet.parser import _split_links
        w = "https://www.google.com/url?q=%s&sa=D"
        both = w % quote(self.A) + "\n" + w % quote(self.B)
        assert _split_links(both) == [self.A, self.B]

    TAIL = "&sa=D&source=editors&ust=1&usg=x"

    @pytest.mark.parametrize("sep", ["%0A", "%20", "", "+"])
    def test_htmlview_wrapper_with_raw_scheme_inside_q_unwraps_every_link(self, sep):
        from leaksheet.parser import _split_links
        wrapped = f"https://www.google.com/url?q={self.A}{sep}{self.B}{self.TAIL}"
        assert _split_links(wrapped) == [self.A, self.B]

    def test_raw_whitespace_between_htmlview_wrappers_splits(self):
        from leaksheet.parser import _split_links
        w = "https://www.google.com/url?q=%s" + self.TAIL
        assert _split_links(w % self.A + "\n" + w % self.B) == [self.A, self.B]
        assert _split_links(w % self.A + w % self.B) == [self.A, self.B]

    def test_htmlview_and_grid_hrefs_give_the_same_links(self):
        from leaksheet.parser import _grid_link, _split_links
        uri = f"{self.A}\n{self.B}"
        htmlview = f"https://www.google.com/url?q={self.A}%0A{self.B}{self.TAIL}"
        assert _split_links(_grid_link(uri)) == _split_links(htmlview) == [self.A, self.B]

    @pytest.mark.parametrize("sep", [", ", ",", "; ", " | ", " ,"])
    def test_list_punctuation_is_not_left_on_the_earlier_link(self, sep):
        from leaksheet.parser import _split_links
        assert _split_links(f"{self.A}{sep}{self.B}") == [self.A, self.B]

    def test_text_between_urls_stays_with_the_earlier_link(self):
        from leaksheet.parser import _split_links
        assert _split_links(f"{self.A} (mirror) {self.B}") == [f"{self.A} (mirror)", self.B]

    def test_a_repeated_url_is_listed_once(self):
        from leaksheet.parser import _split_links
        assert _split_links(self.A + self.A) == [self.A]
        assert _split_links(f"{self.A}\n{self.A}") == [self.A]

    def test_a_restarted_paste_keeps_the_complete_url(self):
        from leaksheet.parser import _split_links
        assert _split_links("https://pillows.su/f/" + self.B) == [self.B]
        assert _split_links("https://pillows.su/f/" + self.A + self.B) == [self.A, self.B]

    def test_a_shorter_url_before_a_longer_one_across_whitespace_stays(self):
        from leaksheet.parser import _split_links
        profile, track = "https://site.test/artist", "https://site.test/artist/track"
        assert _split_links(f"{profile}\n{track}") == [profile, track]

    def test_empty_and_blank_input(self):
        from leaksheet.parser import _split_links
        assert _split_links("") == []
        assert _split_links(" \n ") == []

    def test_main_tab_anchor_holding_two_urls_yields_two_links(self):
        from leaksheet.parser import parse_sheet
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Link(s)</td></tr>"
            "<tr><td>Era One</td><td>Song One</td><td>n</td>"
            f"<td><a href='{self.A}\n{self.B}'>l</a></td></tr>"
            "</table>"
        )
        version = parse_sheet(html, "Test").eras[0].songs[0].versions[0]
        assert version.links == [self.A, self.B]

    def test_notes_cell_anchor_is_split_too(self):
        from leaksheet.parser import parse_sheet
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Link(s)</td></tr>"
            "<tr><td>Era One</td><td>Song One</td>"
            f"<td>see <a href='{self.A}{self.B}'>here</a></td><td></td></tr>"
            "</table>"
        )
        version = parse_sheet(html, "Test").eras[0].songs[0].versions[0]
        assert version.links == [self.A, self.B]

    def test_misc_tab_anchor_and_text_fallback_split(self):
        from leaksheet.parser import parse_misc_tab
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Type</td><td>Link(s)</td></tr>"
            f"<tr><td>Era One</td><td>Entry A</td><td>Video</td><td><a href='{self.A} {self.B}'>l</a></td></tr>"
            f"<tr><td>Era One</td><td>Entry B</td><td>Video</td><td>{self.A}<br>{self.B}</td></tr>"
            "</table>"
        )
        entries = parse_misc_tab(html, "misc")
        assert [e.links for e in entries] == [[self.A, self.B], [self.A, self.B]]


class TestSlashEraRegistration:
    @staticmethod
    def _register(era_name, primary, fallback):
        from leaksheet.models import Era, Section
        from leaksheet.parser import _register_era_keys
        era = Era(name=era_name, sections=[Section()])
        _register_era_keys(era, era_name, primary, fallback)
        return era

    def test_slash_part_goes_to_fallback_not_primary(self):
        primary, fallback = {}, {}
        slash = self._register("38 Baby / Ay Ay", primary, fallback)
        assert primary.get("38 baby / ay ay") is slash
        assert "38 baby" in fallback
        assert primary.get("38 baby") is None
        assert "ay ay" in fallback
        assert primary.get("ay ay") is None

    def test_genuine_era_wins_over_slash_part_registered_first(self):
        primary, fallback = {}, {}
        slash = self._register("38 Baby / Ay Ay", primary, fallback)
        genuine = self._register("Ay Ay", primary, fallback)
        assert primary.get("ay ay") is genuine
        assert fallback.get("ay ay") is slash

    def test_slash_part_resolves_when_no_genuine_era_exists(self):
        primary, fallback = {}, {}
        slash = self._register("38 Baby / Ay Ay", primary, fallback)
        assert primary.get("ay ay") is None
        assert fallback.get("ay ay") is slash
        assert fallback.get("38 baby") is slash

    def test_legacy_call_without_fallback_dict_keeps_old_behaviour(self):
        from leaksheet.models import Era, Section
        from leaksheet.parser import _register_era_keys
        primary = {}
        era = Era(name="A / B", sections=[Section()])
        _register_era_keys(era, era.name, primary)
        assert primary.get("a") is era
        assert primary.get("b") is era


class TestCommaAltNameRegistration:
    """Comma-separated aliases inside one parenthetical alt line must register
    as individual fallback keys (ported from PR #10).

    Era headers like "Narcissist\\n(Mollyworld, Balaclava Era)" keep the whole
    parenthetical as ONE alt name, so only the composite key is registered. A
    song row referencing a single alias ("Mollyworld") then misses every lookup
    tier and gets positionally mis-assigned. Parts must resolve via the fallback
    dict — never the primary map, so a genuine standalone era keeps priority.
    """

    @staticmethod
    def _register(era_name, alt_names, primary, fallback):
        from leaksheet.models import Era, Section
        from leaksheet.parser import _register_era_keys
        era = Era(name=era_name, alt_names=alt_names, sections=[Section()])
        _register_era_keys(era, era_name, primary, fallback)
        return era

    def test_comma_alt_parts_go_to_fallback_not_primary(self):
        primary, fallback = {}, {}
        era = self._register("Narcissist", ["Mollyworld, Balaclava Era"], primary, fallback)
        assert primary.get("mollyworld balaclava era") is era
        assert fallback.get("mollyworld") is era
        assert fallback.get("balaclava era") is era
        assert primary.get("mollyworld") is None
        assert primary.get("balaclava era") is None

    def test_genuine_era_wins_over_comma_part(self):
        primary, fallback = {}, {}
        era_a = self._register("Narcissist", ["Mollyworld, Whole Lotta Red"], primary, fallback)
        era_b = self._register("Whole Lotta Red", [], primary, fallback)
        assert primary.get("whole lotta red") is era_b
        assert fallback.get("whole lotta red") is era_a

    def test_volume_continuation_not_split(self):
        primary, fallback = {}, {}
        self._register("Faith", ["Meet The Woo, Vol. 2"], primary, fallback)
        assert "vol 2" not in fallback
        assert "meet the woo" not in fallback

    def test_numeric_comma_not_split(self):
        primary, fallback = {}, {}
        self._register("Era", ["10,000 Days"], primary, fallback)
        assert "000 days" not in fallback

    def test_numeric_alias_in_mixed_list_splits(self):
        """Real Carti case: WE DON'T DIAL 911 declares "14*29, 1429, Trippie
        Redd EP" — numeric aliases are genuine and must register, as long as
        the list has at least one lettered alias."""
        primary, fallback = {}, {}
        era = self._register(
            "WE DON'T DIAL 911", ["14*29, 1429, Trippie Redd EP"], primary, fallback
        )
        assert fallback.get("1429") is era
        assert fallback.get("trippie redd ep") is era
        assert fallback.get("14*29") is era

    def test_single_alias_row_routes_to_declaring_era(self):
        """End-to-end: a row referencing one alias of a comma list lands in
        the era that declared the alias, not the positional current era."""
        from leaksheet.parser import parse_sheet
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Links</td></tr>"
            "<tr><td>2 Full</td><td>Narcissist<br>(Mollyworld, Balaclava Era)</td><td></td><td></td></tr>"
            "<tr><td>1 Full</td><td>Other Era</td><td></td><td></td></tr>"
            "<tr><td>Mollyworld</td><td>Test Song</td><td>note</td>"
            "<td><a href='https://pillows.su/f/x'>l</a></td></tr>"
            "</table>"
        )
        artist = parse_sheet(html, "Test")
        narcissist = next(e for e in artist.eras if e.name == "Narcissist")
        other = next(e for e in artist.eras if e.name == "Other Era")
        assert [s.base_name for s in narcissist.songs] == ["Test Song"]
        assert other.songs == []


class TestCommaAltTitles:
    """Song-level alt-title lines with comma-separated aliases must split
    (ported from PR #10)."""

    def test_comma_separated_alt_titles_split(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("???\n(Time2Time, Bon Iver Demo)")
        assert c.alt_titles == ["Time2Time", "Bon Iver Demo"]

    def test_volume_continuation_kept_whole(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("Some Song\n(Meet The Woo, Vol. 2)")
        assert c.alt_titles == ["Meet The Woo, Vol. 2"]

    def test_numeric_comma_kept_whole(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("Some Song\n(10,000 Days)")
        assert c.alt_titles == ["10,000 Days"]

    def test_roman_numeral_continuation_kept_whole(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("Song\n(Hell Of A Life, Pt. II)")
        assert c.alt_titles == ["Hell Of A Life, Pt. II"]

    def test_worded_ordinal_continuation_kept_whole(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("Song\n(The Story, Part Two)")
        assert c.alt_titles == ["The Story, Part Two"]

    def test_feat_credit_commas_unaffected(self):
        from leaksheet.models import parse_song_credits
        c = parse_song_credits("Some Song\n(feat. Rhymefest, Kanye West)")
        assert c.featuring == "Rhymefest, Kanye West"
        assert c.alt_titles == []


class TestSongKey:
    """Songs carry a stable normalized song_key for cross-era linkage
    (ported from PR #10)."""

    def test_song_match_key_normalizes(self):
        from leaksheet.parser import _song_match_key
        assert _song_match_key("Café Flow!") == "cafe flow"
        assert _song_match_key("THIS ONE HERE") == _song_match_key("This One Here")
        assert _song_match_key("Meet The Woo, Vol. 2") == "meet the woo vol 2"

    def test_songs_share_key_across_eras(self):
        from leaksheet.parser import parse_sheet
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Links</td></tr>"
            "<tr><td>2 Full</td><td>Donda 2</td><td></td><td></td></tr>"
            "<tr><td>Donda 2</td><td>This One Here</td><td>note</td><td></td></tr>"
            "<tr><td>1 Full</td><td>Bully</td><td></td><td></td></tr>"
            "<tr><td>Bully</td><td>THIS ONE HERE</td><td>note</td><td></td></tr>"
            "</table>"
        )
        artist = parse_sheet(html, "Test")
        keys = [s.song_key for e in artist.eras for s in e.songs]
        assert len(keys) == 2
        assert keys[0] == keys[1] == "this one here"

    def test_placeholder_with_alt_uses_alt_as_key(self):
        from leaksheet.parser import parse_sheet
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Links</td></tr>"
            "<tr><td>1 Full</td><td>Donda 2</td><td></td><td></td></tr>"
            "<tr><td>Donda 2</td><td>???<br>(Time2Time)</td><td>note</td><td></td></tr>"
            "</table>"
        )
        artist = parse_sheet(html, "Test")
        assert artist.eras[0].songs[0].song_key == "time2time"

    def test_placeholder_without_alt_has_no_key(self):
        from leaksheet.parser import parse_sheet
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Links</td></tr>"
            "<tr><td>1 Full</td><td>Donda 2</td><td></td><td></td></tr>"
            "<tr><td>Donda 2</td><td>???</td><td>note</td><td></td></tr>"
            "</table>"
        )
        artist = parse_sheet(html, "Test")
        assert artist.eras[0].songs[0].song_key == ""

    def test_song_key_serialized_in_dict(self):
        from leaksheet.models import Song, SongVersion
        song = Song(base_name="Test", song_key="test", versions=[SongVersion(name="Test")])
        assert song.dict()["song_key"] == "test"


class TestPositionalFuzzyPrior:
    """A row-era abbreviation that fuzzy-matches its OWN header must never be
    stolen by a higher-scoring sibling era (2026-07-20 review, 50 Cent).

    Real case: the "Get Rich Or Die Tryin' Soundtrack" header's song rows use
    era="Get Rich Or Die Tryin' OST". Global fuzzy scored the main "Get Rich
    Or Die Tryin'" era 1.0 (4/4 words) vs the Soundtrack era's 0.8 (4/5), so
    all OST songs were misattributed and the Soundtrack era starved (stats
    claim songs, 0 parsed).
    """

    HTML = (
        "<table>"
        "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Links</td></tr>"
        "<tr><td>2 Full</td><td>Get Rich Or Die Tryin'</td><td></td><td></td></tr>"
        "<tr><td>Get Rich Or Die Tryin'</td><td>In Da Club</td><td>note</td><td></td></tr>"
        "<tr><td>1 Full</td><td>Get Rich Or Die Tryin' Soundtrack</td><td></td><td></td></tr>"
        "<tr><td>Get Rich Or Die Tryin' OST</td><td>Pearly Gates</td><td>note</td><td></td></tr>"
        "<tr><td>Get Rich Or Die Tryin' OST</td><td>Gangsta Shit</td><td>note</td><td></td></tr>"
        "</table>"
    )

    def test_abbreviation_stays_with_current_header(self):
        from leaksheet.parser import parse_sheet
        artist = parse_sheet(self.HTML, "Test")
        by_name = {e.name: [s.base_name for s in e.songs] for e in artist.eras}
        assert by_name["Get Rich Or Die Tryin'"] == ["In Da Club"]
        assert by_name["Get Rich Or Die Tryin' Soundtrack"] == ["Pearly Gates", "Gangsta Shit"]

    def test_first_row_fuzzy_then_exact_via_fallback(self):
        # Only the FIRST abbreviated row needs fuzzy — the positional match
        # registers the abbreviation in the fallback dict, so subsequent rows
        # resolve exactly.
        from leaksheet.parser import parse_sheet
        artist = parse_sheet(self.HTML, "Test")
        assert artist.parse_metadata.fuzzy_matched_rows == 1

    def test_global_fuzzy_still_works_without_positional_context(self):
        """A row far from its era (different current era, no positional link)
        still resolves via the global fuzzy search."""
        from leaksheet.parser import parse_sheet
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Links</td></tr>"
            "<tr><td>1 Full</td><td>Collaboration with Digital Nas</td><td></td><td></td></tr>"
            "<tr><td>1 Full</td><td>Some Other Era</td><td></td><td></td></tr>"
            "<tr><td>Digital Nas Collab</td><td>Lost Song</td><td>note</td><td></td></tr>"
            "</table>"
        )
        artist = parse_sheet(html, "Test")
        collab = next(e for e in artist.eras if e.name == "Collaboration with Digital Nas")
        assert [s.base_name for s in collab.songs] == ["Lost Song"]


class TestSiblingEraKeyCollision:
    """Version-tagged / slash-named sibling eras share a stripped key; bare
    rows under each header must stay with THEIR header, not the first sibling
    that registered the key (2026-07-20 review: Glocky, NBA Youngboy — every
    later sibling era starved while the first collected all their songs)."""

    def test_version_tagged_siblings_keep_their_rows(self):
        # Glocky class: "Fre3$tyle [V2]" and "[V3]" eras both strip to
        # "fre3$tyle"; rows under [V3] carry the bare name.
        from leaksheet.parser import parse_sheet
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Links</td></tr>"
            "<tr><td>1 Full</td><td>Fre3$tyle [V2]</td><td></td><td></td></tr>"
            "<tr><td>Fre3$tyle</td><td>Song A</td><td>note</td><td></td></tr>"
            "<tr><td>1 Full</td><td>Fre3$tyle [V3]</td><td></td><td></td></tr>"
            "<tr><td>Fre3$tyle</td><td>Song B</td><td>note</td><td></td></tr>"
            "</table>"
        )
        artist = parse_sheet(html, "Test")
        by_name = {e.name: [s.base_name for s in e.songs] for e in artist.eras}
        assert by_name["Fre3$tyle [V2]"] == ["Song A"]
        assert by_name["Fre3$tyle [V3]"] == ["Song B"]

    def test_slash_named_siblings_keep_their_rows(self):
        # NBA Youngboy class: several headers alias "38 Baby 2" via slash
        # parts; bare rows under each must not all route to the first.
        from leaksheet.parser import parse_sheet
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Links</td></tr>"
            "<tr><td>1 Full</td><td>38 Baby 2 [V1] / Ain't Too Long</td><td></td><td></td></tr>"
            "<tr><td>38 Baby 2</td><td>No Talkin</td><td>note</td><td></td></tr>"
            "<tr><td>1 Full</td><td>38 Baby 2 [V3] / Post</td><td></td><td></td></tr>"
            "<tr><td>38 Baby 2</td><td>Pain Reliever</td><td>note</td><td></td></tr>"
            "</table>"
        )
        artist = parse_sheet(html, "Test")
        by_name = {e.name: [s.base_name for s in e.songs] for e in artist.eras}
        assert by_name["38 Baby 2 [V1] / Ain't Too Long"] == ["No Talkin"]
        assert by_name["38 Baby 2 [V3] / Post"] == ["Pain Reliever"]

    def test_rows_far_from_their_era_still_resolve_globally(self):
        # A bare row NOT under any related header keeps the registration-order
        # behavior (first sibling owns the key).
        from leaksheet.parser import parse_sheet
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Links</td></tr>"
            "<tr><td>1 Full</td><td>Fre3$tyle [V2]</td><td></td><td></td></tr>"
            "<tr><td>Fre3$tyle</td><td>Song A</td><td>note</td><td></td></tr>"
            "<tr><td>1 Full</td><td>Unrelated Era</td><td></td><td></td></tr>"
            "<tr><td>Fre3$tyle</td><td>Song C</td><td>note</td><td></td></tr>"
            "</table>"
        )
        artist = parse_sheet(html, "Test")
        by_name = {e.name: [s.base_name for s in e.songs] for e in artist.eras}
        assert by_name["Fre3$tyle [V2]"] == ["Song A", "Song C"]


class TestVersionTaggedRowsFindTheirSibling:
    """A row whose era value carries a version tag belongs to the sibling era with
    that tag, not to the current header that merely shares the stripped key."""

    HEADERS = {
        "stats": "<tr><td>1 Full</td><td>Moon Tape {tag}</td><td></td><td></td></tr>",
        "multiline_name": "<tr><td></td><td>Moon Tape {tag}<br>(Moon Tape {tag}, 2016)</td><td></td><td></td></tr>",
        "slash_name": "<tr><td>1 Full</td><td>Moon Tape {tag} / Side {tag}</td><td></td><td></td></tr>",
    }

    @pytest.mark.parametrize("shape", HEADERS)
    def test_interleaved_tagged_rows(self, shape):
        from leaksheet.parser import parse_sheet
        header = self.HEADERS[shape]
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Links</td></tr>"
            + header.format(tag="[V1]")
            + "<tr><td>Moon Tape [V1]</td><td>Song A</td><td>note</td><td></td></tr>"
            + header.format(tag="[V2]")
            + "<tr><td>Moon Tape [V1]</td><td>Song B</td><td>note</td><td></td></tr>"
            "<tr><td>Moon Tape [V2]</td><td>Song C</td><td>note</td><td></td></tr>"
            "<tr><td>Moon Tape</td><td>Song D</td><td>note</td><td></td></tr>"
            "<tr><td>1 Full</td><td>Unrelated Era</td><td></td><td></td></tr>"
            "<tr><td>Moon Tape [V2]</td><td>Song E</td><td>note</td><td></td></tr>"
            "</table>"
        )
        artist = parse_sheet(html, "Test")
        v1, v2 = (e for e in artist.eras if e.name.startswith("Moon Tape"))
        assert [s.base_name for s in v1.songs] == ["Song A", "Song B"]
        # A bare row keeps the positional prior; a far tagged row still finds its era.
        assert [s.base_name for s in v2.songs] == ["Song C", "Song D", "Song E"]

    def test_rows_after_a_hop_stay_with_their_header(self):
        # The hop is per row: a bare row and a blank-era row right after it keep the
        # positional prior, so the V2 header is not emptied and merged away.
        from leaksheet.parser import parse_sheet
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Quality</td><td>Link(s)</td></tr>"
            "<tr><td></td><td>Moon Tape [V1]<br>(2016)</td><td></td><td></td><td></td></tr>"
            "<tr><td>Moon Tape [V1]</td><td>Song A</td><td>note</td><td>CD Quality</td><td></td></tr>"
            "<tr><td></td><td>Moon Tape [V2]<br>(2017)</td><td></td><td></td><td></td></tr>"
            "<tr><td>Moon Tape [V1]</td><td>Song B</td><td>note</td><td>CD Quality</td><td></td></tr>"
            "<tr><td>Moon Tape</td><td>Song C</td><td>note</td><td>CD Quality</td><td></td></tr>"
            "<tr><td></td><td>Song D</td><td>note</td><td>CD Quality</td><td>https://example.com/d</td></tr>"
            "</table>"
        )
        artist = parse_sheet(html, "Test")
        by_name = {e.name: [s.base_name for s in e.songs] for e in artist.eras}
        assert by_name == {"Moon Tape [V1]": ["Song A", "Song B"], "Moon Tape [V2]": ["Song C", "Song D"]}

    def test_nearest_same_tag_era_wins(self):
        # Repeated headers: a tagged row goes to the latest era with its tag, and an
        # extra tag ("[V1] [Alt]") is a different era from the plain "[V1]".
        from leaksheet.parser import parse_sheet
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Links</td></tr>"
            "<tr><td>1 Full</td><td>Moon Tape [V1] [Alt]</td><td></td><td></td></tr>"
            "<tr><td>Moon Tape [V1] [Alt]</td><td>Song A</td><td>note</td><td></td></tr>"
            "<tr><td>1 Full</td><td>Moon Tape [V1]</td><td></td><td></td></tr>"
            "<tr><td>Moon Tape [V1]</td><td>Song B</td><td>note</td><td></td></tr>"
            "<tr><td>1 Full</td><td>Moon Tape [V2]</td><td></td><td></td></tr>"
            "<tr><td>Moon Tape [V2]</td><td>Song C</td><td>note</td><td></td></tr>"
            "<tr><td>1 Full</td><td>Moon Tape [V1]</td><td></td><td></td></tr>"
            "<tr><td>Moon Tape [V1]</td><td>Song D</td><td>note</td><td></td></tr>"
            "<tr><td>1 Full</td><td>Moon Tape [V2]</td><td></td><td></td></tr>"
            "<tr><td>Moon Tape [V1]</td><td>Song E</td><td>note</td><td></td></tr>"
            "<tr><td>Moon Tape [V2]</td><td>Song F</td><td>note</td><td></td></tr>"
            "<tr><td>Moon Tape [V1] [Alt]</td><td>Song G</td><td>note</td><td></td></tr>"
            "</table>"
        )
        artist = parse_sheet(html, "Test")
        assert [[s.base_name for s in e.songs] for e in artist.eras] == [
            ["Song A", "Song G"], ["Song B"], ["Song C"], ["Song D", "Song E"], ["Song F"],
        ]

    def test_emptied_sibling_header_does_not_rename_its_merge_target(self):
        # Every row under the V10 header is tagged V1, so the empty V10 stub merges
        # into V1; V1 keeps its own name rather than the longer stub name.
        from leaksheet.parser import parse_sheet
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Links</td></tr>"
            "<tr><td>1 Full</td><td>Moon Tape [V1]</td><td></td><td></td></tr>"
            "<tr><td>Moon Tape [V1]</td><td>Song A</td><td>note</td><td></td></tr>"
            "<tr><td>1 Full</td><td>Moon Tape [V10]</td><td></td><td></td></tr>"
            "<tr><td>Moon Tape [V1]</td><td>Song B</td><td>note</td><td></td></tr>"
            "</table>"
        )
        artist = parse_sheet(html, "Test")
        assert [(e.name, [s.base_name for s in e.songs]) for e in artist.eras] == [
            ("Moon Tape [V1]", ["Song A", "Song B"]),
        ]


class TestTaggedNameRowHeadsAnEra:
    """A single-line Name-column row carrying a version tag ("Moon Tape [V3]") is an era
    heading when the rows below name that tag, and a section otherwise."""

    HEAD = "<table><tr><td>Era</td><td>Name</td><td>Notes</td><td>Quality</td><td>Link(s)</td></tr>"

    @staticmethod
    def _song(era, name):
        return f"<tr><td>{era}</td><td>{name}</td><td>note</td><td>CD Quality</td><td>https://example.com/s</td></tr>"

    @staticmethod
    def _label(name):
        return f"<tr><td></td><td>{name}</td><td></td><td></td></tr>"

    def _eras(self, *rows):
        from leaksheet.parser import parse_sheet
        artist = parse_sheet(self.HEAD + "".join(rows) + "</table>", "Test")
        return [(e.name, [s.base_name for s in e.songs]) for e in artist.eras]

    def test_tagged_heading_after_an_unrelated_era_starts_an_era(self):
        eras = self._eras(
            "<tr><td>1 Full</td><td>Star Tape</td><td></td><td></td></tr>",
            self._song("Star Tape", "Song A"),
            self._label("Moon Tape [V3]"),
            self._song("Moon Tape [V3]", "Song B"),
            self._song("Moon Tape", "Song C"),
        )
        # The bare row after the heading keeps the positional prior.
        assert eras == [("Star Tape", ["Song A"]), ("Moon Tape [V3]", ["Song B", "Song C"])]

    def test_tagged_heading_after_a_sibling_version_starts_an_era(self):
        eras = self._eras(
            "<tr><td>1 Full</td><td>Moon Tape [V1]</td><td></td><td></td></tr>",
            self._song("Moon Tape [V1]", "Song A"),
            self._label("Moon Tape [V2]"),
            self._song("Moon Tape [V2]", "Song B"),
        )
        assert eras == [("Moon Tape [V1]", ["Song A"]), ("Moon Tape [V2]", ["Song B"])]

    def test_a_run_of_tagged_headings_each_start_an_era(self):
        # Sub-labels between a heading and its rows do not hide the reference.
        eras = self._eras(
            "<tr><td>1 Full</td><td>Star Tape</td><td></td><td></td></tr>",
            self._song("Star Tape", "Song A"),
            self._label("Moon Tape [V1]"),
            "<tr><td></td><td></td><td></td><td></td></tr>",
            self._label("Never Recorded"),
            self._song("Moon Tape [V1]", "Song B"),
            self._label("Moon Tape [V2]"),
            self._song("Moon Tape [V2]", "Song C"),
        )
        assert eras == [
            ("Star Tape", ["Song A"]), ("Moon Tape [V1]", ["Song B"]), ("Moon Tape [V2]", ["Song C"]),
        ]

    def test_version_group_of_an_untagged_album_stays_a_section(self):
        # "Moon Tape [V1]" under the stats header "Moon Tape" is that album's version group.
        eras = self._eras(
            "<tr><td>1 Full</td><td>Moon Tape</td><td></td><td></td></tr>",
            self._label("Moon Tape [V1]"),
            self._song("Moon Tape [V1]", "Song A"),
            self._label("Moon Tape [V2]"),
            self._song("Moon Tape [V2]", "Song B"),
        )
        assert eras == [("Moon Tape", ["Song A", "Song B"])]

    def test_heading_restating_the_current_header_stays_a_section(self):
        eras = self._eras(
            "<tr><td>1 Full</td><td>Moon Tape [V2]</td><td></td><td></td></tr>",
            self._label("Moon Tape [V2]"),
            self._song("Moon Tape [V2]", "Song A"),
        )
        assert eras == [("Moon Tape [V2]", ["Song A"])]

    def test_heading_nothing_below_refers_to_stays_a_section(self):
        # Blank-era rows under the label carry no evidence that it is an era.
        eras = self._eras(
            "<tr><td>1 Full</td><td>Star Tape</td><td></td><td></td></tr>",
            self._song("Star Tape", "Song A"),
            self._label("Moon Tape [V3]"),
            self._song("", "Song B"),
            self._song("Star Tape", "Song C"),
        )
        assert eras == [("Star Tape", ["Song A", "Song B", "Song C"])]

    def test_heading_followed_by_another_tag_stays_a_section(self):
        eras = self._eras(
            "<tr><td>1 Full</td><td>Star Tape</td><td></td><td></td></tr>",
            self._song("Star Tape", "Song A"),
            self._label("Moon Tape [V3]"),
            self._song("Moon Tape [V4]", "Song B"),
        )
        assert eras == [("Star Tape", ["Song A", "Song B"])]

    def test_repeated_heading_reuses_the_era_it_started(self):
        # The second "Moon Tape [V1]" heading is a section; its row goes to the existing era.
        eras = self._eras(
            "<tr><td>1 Full</td><td>Star Tape</td><td></td><td></td></tr>",
            self._label("Moon Tape [V1]"),
            self._song("Moon Tape [V1]", "Song A"),
            "<tr><td>1 Full</td><td>Sun Tape</td><td></td><td></td></tr>",
            self._label("Moon Tape [V1]"),
            self._song("Moon Tape [V1]", "Song B"),
        )
        assert eras == [("Star Tape", []), ("Moon Tape [V1]", ["Song A", "Song B"]), ("Sun Tape", [])]

    def test_a_heading_repeating_the_first_declared_era_stays_a_section(self):
        # The first heading check must already know the very first era's keys.
        eras = self._eras(
            "<tr><td>1 Full</td><td>Moon Tape [V1]</td><td></td><td></td></tr>",
            "<tr><td>1 Full</td><td>Sun Tape</td><td></td><td></td></tr>",
            self._label("Moon Tape [V1]"),
            self._song("Moon Tape [V1]", "Song A"),
        )
        assert eras == [("Moon Tape [V1]", ["Song A"]), ("Sun Tape", [])]

    def test_heading_does_not_claim_the_bare_name_of_a_later_era(self):
        # The heading's stripped key is a fallback alias only, so a later stats era
        # "Moon Tape" still owns its bare rows from another era.
        eras = self._eras(
            "<tr><td>1 Full</td><td>Star Tape</td><td></td><td></td></tr>",
            self._label("Moon Tape [V1]"),
            self._song("Moon Tape [V1]", "Song A"),
            "<tr><td>1 Full</td><td>Moon Tape</td><td></td><td></td></tr>",
            self._song("Moon Tape", "Song B"),
            "<tr><td>1 Full</td><td>Sun Tape</td><td></td><td></td></tr>",
            self._song("Moon Tape", "Song C"),
        )
        assert eras == [
            ("Star Tape", []), ("Moon Tape [V1]", ["Song A"]), ("Moon Tape", ["Song B", "Song C"]), ("Sun Tape", []),
        ]

    def test_stats_header_inside_the_window_stops_the_search(self):
        eras = self._eras(
            "<tr><td>1 Full</td><td>Star Tape</td><td></td><td></td></tr>",
            self._label("Moon Tape [V3]"),
            "<tr><td>1 Full</td><td>Sun Tape</td><td></td><td></td></tr>",
            self._song("Moon Tape [V3]", "Song A"),
        )
        assert [name for name, _ in eras] == ["Star Tape", "Sun Tape"]

    def test_separator_row_is_skipped_by_the_search(self):
        eras = self._eras(
            "<tr><td>1 Full</td><td>Star Tape</td><td></td><td></td></tr>",
            self._label("Moon Tape [V3]"),
            "<tr><td></td><td>Instrumentals</td><td></td><td></td></tr>",
            self._song("Moon Tape [V3]", "Song A"),
        )
        assert eras == [("Star Tape", []), ("Moon Tape [V3]", ["Song A"])]

    @pytest.mark.parametrize(("labels_between", "is_era"), [(7, True), (8, False)])
    def test_search_reaches_eight_rows_below_the_heading(self, labels_between, is_era):
        eras = self._eras(
            "<tr><td>1 Full</td><td>Star Tape</td><td></td><td></td></tr>",
            self._label("Moon Tape [V3]"),
            *(self._label(f"Group {i}") for i in range(labels_between)),
            self._song("Moon Tape [V3]", "Song A"),
        )
        assert ("Moon Tape [V3]" in [name for name, _ in eras]) is is_era

    def test_untagged_name_row_stays_a_section(self):
        eras = self._eras(
            "<tr><td>1 Full</td><td>Star Tape</td><td></td><td></td></tr>",
            self._song("Star Tape", "Song A"),
            self._label("Moon Tape"),
            self._song("Moon Tape", "Song B"),
        )
        assert [name for name, _ in eras] == ["Star Tape"]


class TestStatsLessHeaderAliasesStayFallback:
    """Slash parts of a stats-less era header never claim a primary key, so a
    genuine era of that name declared later still owns its own rows."""

    HEADERS = {
        "stats_less": "<tr><td>Alpha / Beta</td><td></td><td>early demos</td><td></td></tr>",
        "multiline_name": "<tr><td></td><td>Alpha / Beta<br>(2007 - 2009)</td><td></td><td></td></tr>",
        "name_column": "<tr><td></td><td>Alpha / Beta</td><td></td><td></td></tr>",
    }

    @pytest.mark.parametrize("shape", HEADERS)
    def test_genuine_era_beats_slash_part(self, shape):
        from leaksheet.parser import parse_sheet
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Links</td></tr>"
            + self.HEADERS[shape]
            + "<tr><td>1 Full</td><td>Beta</td><td></td><td></td></tr>"
            "<tr><td>1 Full</td><td>Gamma</td><td></td><td></td></tr>"
            "<tr><td>Beta</td><td>Song B</td><td>note</td><td></td></tr>"
            "</table>"
        )
        artist = parse_sheet(html, "Test")
        by_name = {e.name: [s.base_name for s in e.songs] for e in artist.eras}
        assert by_name["Beta"] == ["Song B"]
        assert by_name["Alpha / Beta"] == []


class TestStatsHeaderBeatsSeparator:
    """A row carrying era stats in col 0 is an era header even when its name
    matches a section-separator keyword (2026-07-20 review).

    Before the fix, a sparse (2-cell) header like stats + 'Collaboration with
    Digital Nas' was classified as a section separator — the check ran before
    the era-header check — so the era was never created and its song rows had
    nowhere correct to go."""

    def test_sparse_collab_header_creates_era(self):
        from leaksheet.parser import parse_sheet
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Links</td></tr>"
            "<tr><td>1 Full</td><td>Collaboration with Digital Nas</td><td></td><td></td></tr>"
            "<tr><td>Collaboration with Digital Nas</td><td>Team Song</td><td>note</td><td></td></tr>"
            "</table>"
        )
        artist = parse_sheet(html, "Test")
        collab = next((e for e in artist.eras if e.name == "Collaboration with Digital Nas"), None)
        assert collab is not None, f"eras: {[e.name for e in artist.eras]}"
        assert [s.base_name for s in collab.songs] == ["Team Song"]


class TestNoSilentRowLossOnAutoCreate:
    """Auto-creating an era from a song row must keep the row's song
    (2026-07-20 review).

    The current-era branch created the new era but dropped the parsed
    version on the floor when the row had only a name + notes (no links or
    quality/date metadata) — silent data loss, not even counted as skipped.
    The no-current-era branch already kept the song; the two must agree."""

    def test_notes_only_song_survives_era_autocreate(self):
        from leaksheet.parser import parse_sheet
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Links</td></tr>"
            "<tr><td>1 Full</td><td>Era One</td><td></td><td></td></tr>"
            "<tr><td>Era One</td><td>First Song</td><td>note</td><td></td></tr>"
            "<tr><td>Brand New Chapter</td><td>Some Song</td><td>rumoured to exist</td><td></td></tr>"
            "</table>"
        )
        artist = parse_sheet(html, "Test")
        by_name = {e.name: [s.base_name for s in e.songs] for e in artist.eras}
        assert by_name.get("Brand New Chapter") == ["Some Song"], by_name
        assert artist.parse_metadata.song_rows == 2


class TestFuzzyEraMatch:
    def _eras(self, *names):
        from leaksheet.models import Era
        from leaksheet.parser import _era_match_key
        return {_era_match_key(n): Era(name=n) for n in names}

    def test_collab_variant_matches(self):
        from leaksheet.parser import _fuzzy_era_match
        eras = self._eras("Collaboration with Digital Nas")
        match = _fuzzy_era_match("digital nas collab", eras)
        assert match is not None
        assert match.name == "Collaboration with Digital Nas"

    def test_single_shared_word_does_not_match(self):
        from leaksheet.parser import _fuzzy_era_match
        assert _fuzzy_era_match("rodeo days tour", self._eras("Rodeo")) is None

    def test_no_significant_words_no_match(self):
        from leaksheet.parser import _fuzzy_era_match
        assert _fuzzy_era_match("ye", self._eras("Ye")) is None


class TestSectionLabelDetection:
    def _row(self, texts):
        from leaksheet.parser import _Cell
        return [_Cell(text=t) for t in texts]

    def test_sparse_song_with_notes_is_not_section_label(self):
        from leaksheet.models import SongVersion
        from leaksheet.parser import _is_section_label_version
        v = SongVersion(name="Throwaway Song", notes="Rumoured to exist from the 2019 sessions.")
        row = self._row(["Some Era", "Throwaway Song", "Rumoured to exist from the 2019 sessions."])
        assert not _is_section_label_version(v, row, era_col=0)

    def test_bare_label_is_section_label(self):
        from leaksheet.models import SongVersion
        from leaksheet.parser import _is_section_label_version
        v = SongVersion(name="Pre-VMA")
        assert _is_section_label_version(v, self._row(["Some Era", "Pre-VMA", ""]), era_col=0)

    def test_dynamic_label_rejects_linked_rows(self):
        from leaksheet.parser import _Cell, _is_dynamic_section_label
        row = [_Cell(text=""), _Cell(text="WLR Higher Bitrate Files", links=["https://x.test/f"]), _Cell(text="")]
        assert _is_dynamic_section_label(row, {"name": 1}) is None


class TestExtractTable:
    def test_html_entities_decoded(self):
        rows = extract_table(
            "<table><tr><td>Era</td><td>Name</td></tr>"
            "<tr><td>Caf&eacute; Era</td><td>Song &amp; Co</td></tr></table>"
        )
        assert rows[1][0].text == "Café Era"
        assert rows[1][1].text == "Song & Co"

    def test_colspan_pads_cells(self):
        rows = extract_table("<table><tr><td colspan='3'>wide</td><td>end</td></tr></table>")
        assert len(rows[0]) == 4
        assert rows[0][0].text == "wide"
        assert rows[0][3].text == "end"

    def test_br_becomes_newline_and_link_lines_tracked(self):
        rows = extract_table(
            "<table><tr><td>line1<br>"
            '<a href="https://x.test/a">link on line 2</a></td></tr></table>'
        )
        cell = rows[0][0]
        assert cell.text == "line1\nlink on line 2"
        assert cell.links == ["https://x.test/a"]
        assert cell.link_lines == [1]

    def test_colspan_preserves_column_indices(self):
        html = """
        <table>
          <tr><td>Era</td><td>Name</td><td>Notes</td><td>Quality</td></tr>
          <tr><td colspan="2">Merged Era+Name</td><td>note text</td><td>CD Quality</td></tr>
        </table>
        """
        rows = extract_table(html)
        assert len(rows[1]) == 4
        assert rows[1][0].text.strip() == "Merged Era+Name"
        assert rows[1][1].text.strip() == ""
        assert rows[1][2].text.strip() == "note text"
        assert rows[1][3].text.strip() == "CD Quality"

    def test_xml_declaration_falls_back_to_stdlib_parser(self):
        """lxml raises ValueError for str input carrying an encoding
        declaration; extract_table must fall back to the stdlib parser
        instead of propagating (seen on mirrored exports)."""
        html = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<html><body><table><tr><td>Era</td><td>Name</td></tr></table></body></html>"
        )
        rows = extract_table(html)
        assert rows[0][0].text == "Era"
        assert rows[0][1].text == "Name"


class TestBothExtractors:
    """The lxml fast path and the stdlib fallback must give the same rows."""

    @staticmethod
    def _both(html):
        from leaksheet.parser import _extract_table_lxml, _TableExtractor
        slow = _TableExtractor()
        slow.feed(html)
        return _extract_table_lxml(html), slow.rows

    @staticmethod
    def _shape(rows):
        return [[(c.text, c.links, c.link_lines, c.images) for c in row] for row in rows]

    CELL = (
        "<table><tr><td colspan=3>w<img src='i.png' alt='AL'><br>"
        "<a href='https://s.example/u'>x</a></td><td>z</td></tr></table>"
    )

    def test_a_cell_with_text_image_break_link_and_colspan(self):
        for rows in self._both(self.CELL):
            assert self._shape(rows) == [[
                ("wAL\nx", ["https://s.example/u"], [1], ["i.png"]),
                ("", [], [], []), ("", [], [], []), ("z", [], [], []),
            ]]

    def test_literal_newlines_count_toward_the_line_a_link_closes_on(self):
        html = "<table><tr><td>a\nb<a href='https://s.example/u'>x</a></td></tr></table>"
        for rows in self._both(html):
            assert self._shape(rows) == [[("a\nbx", ["https://s.example/u"], [1], [])]]

    def test_inline_tags_do_not_end_the_cell_or_the_row(self):
        html = "<table><tr><td>a<b>c</b>d</td><td>e</td></tr><tr><td>f</td></tr></table>"
        for rows in self._both(html):
            assert [[c.text for c in r] for r in rows] == [["acd", "e"], ["f"]]

    def test_a_td_outside_a_row_is_ignored(self):
        html = "<table><td>stray</td><tr><td>a</td></tr><td>b</td></table>"
        for rows in self._both(html):
            assert [[c.text for c in r] for r in rows] == [["a"]]

    def test_the_stdlib_fallback_ends_a_cell_at_td_inside_an_unclosed_anchor(self):
        # Pins the stdlib fallback's own behaviour on malformed HTML; lxml differs (see the xfail below).
        html = "<table><tr><td><a href='https://s.example/u'>x</td><td>y</td></tr></table>"
        slow = self._both(html)[1]
        assert [[c.text for c in r] for r in slow] == [["x", "y"]]
        assert slow[0][0].links == []

    def test_a_doubled_closing_td_adds_no_cell(self):
        html = "<table><tr><td>a</td></td></tr></table>"
        for rows in self._both(html):
            assert [[c.text for c in r] for r in rows] == [["a"]]


class TestStdlibExtractorStrayMarkup:
    """Markup outside table/row/cell state changes nothing in the stdlib fallback.

    These pin the fallback's own behaviour on malformed HTML; lxml differs on some of them.
    """

    @staticmethod
    def _rows(html):
        from leaksheet.parser import _TableExtractor
        parser = _TableExtractor()
        parser.feed(html)
        return [[(c.text, c.links) for c in row] for row in parser.rows]

    def test_the_stdlib_fallback_ignores_a_row_without_a_table(self):
        assert self._rows("<tr><td>a</td></tr>") == []

    def test_a_cell_before_any_row_is_ignored(self):
        assert self._rows("<table><td>a</td></tr></table>") == []

    def test_an_anchor_before_any_cell_is_ignored(self):
        html = "<a href='https://s.example/u'><table><tr><td>cell</a></td></tr></table>"
        assert self._rows(html) == [[("cell", [])]]

    def test_the_stdlib_fallback_ignores_rows_after_the_table_closes(self):
        assert self._rows("<table><tr><td>a</td></tr></table><tr><td>b</td></tr>") == [[("a", [])]]

    def test_a_row_closed_inside_a_table_does_not_close_the_table(self):
        html = "<table><tr><td>a</td></tr><span></span><tr><td>b</td></tr></table>"
        assert self._rows(html) == [[("a", [])], [("b", [])]]


class TestExtractorDivergence:
    @pytest.mark.xfail(strict=True, reason="known parity bug: lxml keeps rows the stdlib fallback drops, and links the fallback loses")
    @pytest.mark.parametrize("html", [
        "<tr><td>a</td></tr>",
        "<table><tr><td>a</td></tr></table><tr><td>b</td></tr>",
        "<table><tr><td><a href='https://s.example/u'>x</td><td>y</td></tr></table>",
    ])
    def test_both_extractors_agree_on_malformed_markup(self, html):
        lxml_rows, stdlib_rows = TestBothExtractors._both(html)
        assert TestBothExtractors._shape(lxml_rows) == TestBothExtractors._shape(stdlib_rows)


class TestExtractTableRouting:
    def test_lxml_does_the_work_and_the_stdlib_parser_only_backs_it_up(self, monkeypatch):
        from leaksheet import parser

        class Boom:
            def __init__(self):
                raise AssertionError("stdlib extractor used")

        monkeypatch.setattr(parser, "_TableExtractor", Boom)
        assert extract_table("<table><tr><td>a</td></tr></table>")[0][0].text == "a"

    def test_the_stdlib_parser_takes_over_when_lxml_rejects_the_input(self, monkeypatch):
        from leaksheet import parser

        def reject(_html):
            raise ValueError("rejected")

        monkeypatch.setattr(parser, "_extract_table_lxml", reject)
        assert extract_table("<table><tr><td>a</td></tr></table>")[0][0].text == "a"


class TestColumnHeaderNormalization:
    """2026-07-20 sweep findings: colon-suffixed headers ('Track Titles:',
    'Producers:', 'Category:') and a few unambiguous alias gaps ('Song',
    'Record Date', 'Release/Leaked Date') dropped whole columns across
    dozens of trackers."""

    def _detect(self, *headers):
        from leaksheet.parser import _Cell, detect_columns
        return detect_columns([_Cell(text=h) for h in headers])

    def test_trailing_colon_stripped(self):
        col_map = self._detect("Era:", "Track Titles:", "Notes:", "Links:")
        assert col_map.get("era") == 0
        assert col_map.get("name") == 1
        assert col_map.get("notes") == 2
        assert col_map.get("links") == 3

    def test_song_alias(self):
        assert self._detect("Era", "Song", "Notes").get("name") == 1

    def test_record_date_alias(self):
        assert self._detect("Era", "Name", "Record Date").get("date_of_recording") == 2

    def test_release_leaked_date_alias(self):
        assert self._detect("Era", "Name", "Release/Leaked Date:").get("leak_date") == 2


class TestSweepDrivenColumnWiring:
    """User-confirmed mappings (2026-07-20): bare 'Date' → leak_date;
    'Producer(s)' → producers (when the name-cell credit didn't set it);
    'Artist'/'Credited Artist' → the new credited_artists field;
    'File Name'/'Instrumental Name' → og_filenames."""

    HTML = (
        "<table>"
        "<tr><td>Era</td><td>Track Titles:</td><td>Artists:</td><td>Producers:</td>"
        "<td>Date</td><td>File Name</td><td>Links</td></tr>"
        "<tr><td>1 Full</td><td>Demo Era</td><td></td><td></td><td></td><td></td><td></td></tr>"
        "<tr><td>Demo Era</td><td>Glass House</td><td>SynthGuest</td><td>Mathan Beats</td>"
        "<td>March 2, 2012</td><td>glass_house_final</td><td></td></tr>"
        "</table>"
    )

    def _version(self):
        from leaksheet.parser import parse_sheet
        artist = parse_sheet(self.HTML, "Test")
        return artist.eras[0].songs[0].primary

    def test_date_column_maps_to_leak_date(self):
        assert self._version().leak_date == "March 2, 2012"

    def test_producer_column_populates_producers(self):
        assert self._version().producers == "Mathan Beats"

    def test_name_cell_credit_beats_producer_column(self):
        from leaksheet.parser import parse_sheet
        html = self.HTML.replace("Glass House", "Glass House\n(prod. Inline Credit)")
        v = parse_sheet(html, "Test").eras[0].songs[0].primary
        assert v.producers == "Inline Credit"

    def test_artist_column_populates_credited_artists(self):
        assert self._version().credited_artists == "SynthGuest"

    def test_file_name_column_populates_og_filenames(self):
        v = self._version()
        assert v.og_filenames == ["glass_house_final"]
        assert v.og_filename == "glass_house_final"

    def test_file_name_column_merges_with_notes_og_no_dupes(self):
        # A sheet may carry BOTH a File Name column and an 'OG Filename:'
        # notes line; both must land in og_filenames without duplicates.
        from leaksheet.parser import parse_sheet
        html = (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>File Name</td><td>Links</td></tr>"
            "<tr><td>1 Full</td><td>Demo Era</td><td></td><td></td><td></td></tr>"
            "<tr><td>Demo Era</td><td>Glass House</td>"
            "<td>OG Filename: glass_house_alt</td><td>glass_house_final</td><td></td></tr>"
            "</table>"
        )
        v = parse_sheet(html, "Test").eras[0].songs[0].primary
        assert v.og_filenames == ["glass_house_final", "glass_house_alt"]


class TestSweepDrivenAliases2026_08:
    """Headers the 2026-08-26 corpus sweep found reaching no field."""

    @pytest.mark.parametrize("header,field,value", [
        ("Alt. Link", "alt_links", "https://mirror.example/x"),
        ("Download / Link", "links", "https://pillows.su/f/abc"),
        ("Snippet/Song Link", "links", "https://pillows.su/f/def"),
        ("Currently Avalible", "available_length", "Full"),
        ("Previewed", "preview_date", "Jul 4, 2023"),
        ("Instrumental File", "og_filename_col", "beat_v3"),
        ("Info / Notes", "notes", "a note"),
        ("Date Made", "file_date", "2019"),
    ])
    def test_header_now_resolves(self, header, field, value):
        from leaksheet.parser import _Cell, detect_columns
        col_map = detect_columns([_Cell(text="Era"), _Cell(text="Name"), _Cell(text=header)])
        assert col_map.get(field) == 2, f"{header!r} should map to {field}"

    def test_a_track_number_column_is_still_not_the_title(self):
        """Binding "#" to `name` is how one tracker came to have 281 songs
        called "1", "2", "3" — it must stay unmapped."""
        from leaksheet.parser import _Cell, detect_columns
        col_map = detect_columns([_Cell(text="#"), _Cell(text="Project & Track Title"), _Cell(text="Notes")])
        assert col_map["name"] == 1


class TestBadgeTabVersionTargeting:
    """A highlight tab names a specific take; the badge must land on it.

    apply_badge_tabs stamped versions[0], but the tab writes "⭐ Gotta Pose
    [V1]" and _sort_era_versions has already reordered the list by then. 14
    placements across 6 corpus workbooks were landing on the wrong take.
    """

    MAIN = (
        "<table>"
        "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Quality</td><td>Link(s)</td></tr>"
        "<tr><td>2 Full</td><td>Debut Era</td><td></td><td></td><td></td></tr>"
        "<tr><td>Debut Era</td><td>Gotta Pose [Demo 1]</td><td></td><td>Low Quality</td>"
        "<td><a href='https://pillows.su/f/a'>l</a></td></tr>"
        "<tr><td>Debut Era</td><td>Gotta Pose [V1]</td><td></td><td>Lossless</td>"
        "<td><a href='https://pillows.su/f/b'>l</a></td></tr>"
        "</table>"
    )
    BADGE_TAB = (
        "<table>"
        "<tr><td>Era</td><td>Name</td><td>Link(s)</td></tr>"
        "<tr><td>Debut Era</td><td>\u2b50 Gotta Pose [V1]</td>"
        "<td><a href='https://pillows.su/f/b'>l</a></td></tr>"
        "</table>"
    )

    def _apply(self):
        from leaksheet.parser import apply_badge_tabs, parse_misc_tab, parse_sheet
        artist = parse_sheet(self.MAIN, "Test")
        entries = parse_misc_tab(self.BADGE_TAB, "best_of", [e.name for e in artist.eras])
        applied = apply_badge_tabs(artist, [("best_of", entries)])
        return artist, applied

    def test_the_badge_lands_on_the_named_version(self):
        artist, applied = self._apply()
        assert applied == 1
        song = artist.eras[0].songs[0]
        # _sort_era_versions puts the V-take first, so this is not versions[0]
        # by accident — assert against the tag, not the index.
        badged = [v for v in song.versions if v.badge is not None]
        assert len(badged) == 1
        assert badged[0].version_tag == "V1"

    def test_an_untagged_row_still_falls_back_to_the_first_version(self):
        from leaksheet.parser import apply_badge_tabs, parse_misc_tab, parse_sheet
        artist = parse_sheet(self.MAIN, "Test")
        tab = self.BADGE_TAB.replace("Gotta Pose [V1]", "Gotta Pose")
        entries = parse_misc_tab(tab, "best_of", [e.name for e in artist.eras])
        assert apply_badge_tabs(artist, [("best_of", entries)]) == 1
        assert artist.eras[0].songs[0].versions[0].badge is not None

    def test_a_tag_the_song_does_not_have_falls_back(self):
        from leaksheet.parser import apply_badge_tabs, parse_misc_tab, parse_sheet
        artist = parse_sheet(self.MAIN, "Test")
        tab = self.BADGE_TAB.replace("Gotta Pose [V1]", "Gotta Pose [V9]")
        entries = parse_misc_tab(tab, "best_of", [e.name for e in artist.eras])
        assert apply_badge_tabs(artist, [("best_of", entries)]) == 1
        assert artist.eras[0].songs[0].versions[0].badge is not None


    def test_a_tagged_row_picks_the_take_it_names_not_the_first(self):
        from leaksheet.parser import apply_badge_tabs, parse_misc_tab, parse_sheet
        artist = parse_sheet(self.MAIN, "Test")
        tab = self.BADGE_TAB.replace("Gotta Pose [V1]", "Gotta Pose [Demo 1]")
        entries = parse_misc_tab(tab, "best_of", [e.name for e in artist.eras])
        assert apply_badge_tabs(artist, [("best_of", entries)]) == 1
        badged = [v.version_tag for v in artist.eras[0].songs[0].versions if v.badge is not None]
        assert badged == ["Demo 1"]

    def test_a_tag_matches_whatever_its_case_or_padding(self):
        from leaksheet.models import Song, SongVersion
        from leaksheet.parser import _badge_target
        song = Song(base_name="s", versions=[
            SongVersion(name="s", version_tag="V1"), SongVersion(name="s", version_tag="V2"), SongVersion(name="s"),
        ])
        assert _badge_target(song, " v2 ") is song.versions[1]
        assert _badge_target(song, "V2") is song.versions[1]
        assert _badge_target(song, None) is song.versions[0]

    def test_only_tabs_with_a_badge_kind_stamp_songs(self):
        from leaksheet.models import MiscEntry
        from leaksheet.parser import apply_badge_tabs, parse_sheet
        extra = "<tr><td>Debut Era</td><td>Other Song</td><td></td><td>Lossless</td><td></td></tr></table>"
        artist = parse_sheet(self.MAIN.replace("</table>", extra), "Test")
        stems = MiscEntry(name="Gotta Pose", era_name="Debut Era", source_tab="stems")
        best = MiscEntry(name="Other Song", era_name="Debut Era", source_tab="best_of")
        assert apply_badge_tabs(artist, [("stems", [stems]), ("best_of", [best])]) == 1
        assert [s.base_name for s in artist.eras[0].songs if s.versions[0].badge is not None] == ["Other Song"]

    def test_a_song_after_a_placeholder_track_is_still_a_target(self):
        from leaksheet.parser import apply_badge_tabs, parse_misc_tab, parse_sheet
        placeholder = "<tr><td>Debut Era</td><td>???</td><td></td><td>Low Quality</td><td></td></tr>"
        artist = parse_sheet(self.MAIN.replace("<tr><td>Debut Era</td><td>Gotta Pose [Demo 1]", placeholder + "<tr><td>Debut Era</td><td>Gotta Pose [Demo 1]", 1), "Test")
        entries = parse_misc_tab(self.BADGE_TAB, "best_of", [e.name for e in artist.eras])
        assert apply_badge_tabs(artist, [("best_of", entries)]) == 1



class TestMiscEntryIdentity:
    """A tab's entries must be distinguishable from each other.

    Content repeats constantly on these tabs — the Ye Stems tab lists ten
    entries called "Beat 1" in one era with no date — so an identity derived
    from content alone collides, and SwiftUI's ForEach silently keeps only the
    first: 458 of 1,721 stem rows never reached the screen while the stats bar
    above them counted all of them. 527 rows across the Ye tracker's tabs.
    """

    TAB = (
        "<table>"
        "<tr><td>Era</td><td>Name</td><td>Link(s)</td></tr>"
        "<tr><td>2 Released</td><td>Debut Era</td><td></td></tr>"
        "<tr><td>Debut Era</td><td>Beat 1</td><td><a href='https://pillows.su/f/a'>l</a></td></tr>"
        "<tr><td>Debut Era</td><td>Beat 1</td><td><a href='https://pillows.su/f/b'>l</a></td></tr>"
        "<tr><td>Debut Era</td><td>Beat 1</td><td><a href='https://pillows.su/f/c'>l</a></td></tr>"
        "</table>"
    )

    def test_identical_rows_get_distinct_identities(self):
        from leaksheet.parser import parse_misc_tab
        entries = parse_misc_tab(self.TAB, "stems", ["Debut Era"])
        assert len(entries) == 3
        keys = {(e.source_tab, e.row_index, e.era_name, e.name) for e in entries}
        assert len(keys) == 3

    def test_the_index_is_the_row_position_in_the_tab(self):
        from leaksheet.parser import parse_misc_tab
        entries = parse_misc_tab(self.TAB, "stems", ["Debut Era"])
        assert [e.row_index for e in entries] == [0, 1, 2]

    def test_links_still_belong_to_their_own_row(self):
        from leaksheet.parser import parse_misc_tab
        entries = parse_misc_tab(self.TAB, "stems", ["Debut Era"])
        assert [e.links[0][-1] for e in entries] == ["a", "b", "c"]


class TestDroppedColumns:
    def test_unknown_header_surfaced(self):
        from leaksheet.parser import _Cell, detect_dropped_columns
        header = [_Cell(text="Era"), _Cell(text="Name"), _Cell(text="Bit Rate"), _Cell(text="Quality")]
        col_map = detect_columns(header)
        unknown, duplicate = detect_dropped_columns(header, col_map)
        assert "Bit Rate" in unknown
        assert "Era" not in unknown
        assert "Quality" not in unknown
        assert duplicate == []

    def test_fully_mapped_header_drops_nothing(self):
        from leaksheet.parser import _Cell, detect_dropped_columns
        header = [_Cell(text="Era"), _Cell(text="Name"), _Cell(text="Notes"), _Cell(text="Quality")]
        assert detect_dropped_columns(header, detect_columns(header)) == ([], [])

    def test_a_second_column_for_a_claimed_field_is_a_duplicate_not_a_gap(self):
        """A sheet with two Name columns loses the second one's values, but no
        alias work can change that — so it must not sit in the gap list."""
        from leaksheet.parser import _Cell, detect_dropped_columns
        header = [_Cell(text="Era"), _Cell(text="Name"), _Cell(text="Song"), _Cell(text="Bit Rate")]
        unknown, duplicate = detect_dropped_columns(header, detect_columns(header))
        assert unknown == ["Bit Rate"]
        assert duplicate == ["Song"]

    def test_both_lists_reach_parse_metadata(self):
        from leaksheet.parser import parse_sheet
        html = (
            "<table><tr><td>Era</td><td>Name</td><td>Song</td><td>Bit Rate</td></tr>"
            "<tr><td>Era One</td><td>Track</td><td>x</td><td>320</td></tr></table>"
        )
        md = parse_sheet(html, "Test").parse_metadata
        assert md.dropped_columns == ["Bit Rate"]
        assert md.duplicate_columns == ["Song"]


class TestParserRobustness:
    def _parse(self, html):
        from leaksheet.parser import parse_sheet
        return parse_sheet(html, "Test Artist")

    def test_empty_document(self):
        assert self._parse("").eras == []

    def test_document_without_table(self):
        assert self._parse("<html><body><p>nothing here</p></body></html>").eras == []

    def test_empty_table(self):
        assert self._parse("<table></table>").eras == []

    def test_unclosed_tags(self):
        assert self._parse("<table><tr><td>Era<td>Name<tr><td>Yeezus<td>New Song").name == "Test Artist"

    def test_nested_table_does_not_crash(self):
        html = (
            "<table><tr><td>Era</td><td>Name</td></tr>"
            "<tr><td><table><tr><td>inner</td></tr></table></td><td>Song A</td></tr></table>"
        )
        assert self._parse(html).name == "Test Artist"

    def test_missing_columns(self):
        html = "<table><tr><td>Era</td><td>Name</td></tr><tr><td>Yeezus</td><td>Some Song</td></tr></table>"
        assert self._parse(html).name == "Test Artist"

    def test_unicode_era_and_song_names(self):
        html = (
            "<table><tr><td>Era</td><td>Name</td><td>Notes</td><td>Links</td></tr>"
            "<tr><td>ROSALÍA Été</td><td>Süß Song 🎵</td><td>geëky note</td><td></td></tr></table>"
        )
        assert self._parse(html).name == "Test Artist"


class TestParseFileEncoding:
    def test_non_utf8_file_falls_back(self, tmp_path):
        html = "<html><body><table><tr><td>Era</td><td>Don’t Stop</td></tr></table></body></html>"
        p = tmp_path / "tracker.html"
        p.write_bytes(html.encode("cp1252"))
        assert parse_file(p, "Test Artist").name == "Test Artist"

    @pytest.fixture
    def capture_html(self, monkeypatch):
        from leaksheet import parser
        monkeypatch.setattr(parser, "parse_sheet", lambda html, _name: html)

    @pytest.mark.parametrize("locale_encoding", ["cp1252", "ascii"])
    def test_a_utf8_file_decodes_as_utf8_whatever_the_locale(self, tmp_path, monkeypatch, capture_html, locale_encoding):
        from pathlib import Path
        read_text = Path.read_text
        monkeypatch.setattr(Path, "read_text", lambda self, encoding=None, errors=None: read_text(
            self, encoding=encoding or locale_encoding, errors=errors))
        p = tmp_path / "tracker.html"
        p.write_text("<td>Caf\u00e9 \u2019</td>", encoding="utf-8")
        assert parse_file(p, "Test Artist") == "<td>Caf\u00e9 \u2019</td>"

    def test_the_cp1252_fallback_ignores_the_locale(self, tmp_path, monkeypatch, capture_html):
        from pathlib import Path
        read_text = Path.read_text
        monkeypatch.setattr(Path, "read_text", lambda self, encoding=None, errors=None: read_text(
            self, encoding=encoding or "utf-8", errors=errors))
        p = tmp_path / "tracker.html"
        p.write_bytes(b"<td>Don\x92t</td>")
        assert parse_file(p, "Test Artist") == "<td>Don\u2019t</td>"

    def test_the_cp1252_fallback_does_not_fail_on_undefined_bytes(self, tmp_path, capture_html):
        p = tmp_path / "tracker.html"
        p.write_bytes(b"<td>\x81\x8d\x8f\x90\x9d</td>")
        assert parse_file(p, "Test Artist") == "<td>\ufffd\ufffd\ufffd\ufffd\ufffd</td>"


class TestPlaceholderGrouping:
    def _era(self):
        from leaksheet.models import Era, Section
        return Era(name="Test Era", sections=[Section()]), {}

    def _add(self, era, index, **kw):
        from leaksheet.models import SongVersion
        from leaksheet.parser import _add_version_to_era
        _add_version_to_era(era, SongVersion(**kw), index)

    def _songs(self, era):
        return [s for sec in era.sections for s in sec.songs]

    def test_placeholder_names_not_grouped(self):
        era, index = self._era()
        for i in range(3):
            self._add(era, index, name="???", notes=f"unknown song {i}")
        songs = self._songs(era)
        assert len(songs) == 3
        assert all(len(s.versions) == 1 for s in songs)

    def test_placeholder_with_tag_not_grouped(self):
        era, index = self._era()
        self._add(era, index, name="??? [V2]", version_tag="V2", notes="beat A")
        self._add(era, index, name="??? [V2]", version_tag="V2", notes="beat B")
        assert len(self._songs(era)) == 2

    def test_normal_names_still_group(self):
        era, index = self._era()
        self._add(era, index, name="Song [V1]", version_tag="V1")
        self._add(era, index, name="Song [V2]", version_tag="V2")
        songs = self._songs(era)
        assert len(songs) == 1
        assert len(songs[0].versions) == 2

    def test_placeholder_with_shared_alt_title_groups(self):
        era, index = self._era()
        self._add(era, index, name="???", alt_titles=["TIME2TIME"], notes="v1")
        self._add(era, index, name="???", alt_titles=["Time2Time"], notes="v2")
        songs = self._songs(era)
        assert len(songs) == 1
        assert len(songs[0].versions) == 2

    def test_placeholder_with_different_alt_titles_not_grouped(self):
        era, index = self._era()
        self._add(era, index, name="???", alt_titles=["Time2Time"])
        self._add(era, index, name="???", alt_titles=["You Know It"])
        assert len(self._songs(era)) == 2

    def test_placeholder_alt_title_does_not_group_with_titleless(self):
        era, index = self._era()
        self._add(era, index, name="???", alt_titles=["Time2Time"])
        self._add(era, index, name="???")
        assert len(self._songs(era)) == 2

    def test_placeholder_any_shared_alt_title_groups(self):
        era, index = self._era()
        self._add(era, index, name="??? [V1]", version_tag="V1", alt_titles=["???. Bon Iver", "Time2Time"])
        self._add(era, index, name="???", alt_titles=["???. Bon Iver"])
        self._add(era, index, name="??? [V2]", version_tag="V2", alt_titles=["Time2Time"])
        songs = self._songs(era)
        assert len(songs) == 1
        assert len(songs[0].versions) == 3


    def test_grouped_placeholder_versions_are_all_kept_in_order(self):
        era, index = self._era()
        self._add(era, index, name="???", alt_titles=["Time2Time"], notes="v1")
        self._add(era, index, name="???", alt_titles=["time2time"], notes="v2")
        assert [v.notes for v in self._songs(era)[0].versions] == ["v1", "v2"]

    def test_the_same_alt_title_in_two_eras_is_two_songs(self):
        from leaksheet.models import Era, Section
        index = {}
        first, second = Era(name="One", sections=[Section()]), Era(name="Two", sections=[Section()])
        self._add(first, index, name="???", alt_titles=["Time2Time"])
        self._add(second, index, name="???", alt_titles=["Time2Time"])
        assert [len(self._songs(e)) for e in (first, second)] == [1, 1]

    def test_a_placeholder_word_is_a_placeholder_in_any_case(self):
        era, index = self._era()
        self._add(era, index, name="Untitled", notes="one")
        self._add(era, index, name="UNTITLED", notes="two")
        assert len(self._songs(era)) == 2

    def test_the_song_key_is_the_lowercased_first_alt_title(self):
        era, index = self._era()
        self._add(era, index, name="???", alt_titles=["Straße"])
        assert self._songs(era)[0].song_key == "straße"


class TestContentTabStructuralRows:
    """Era headers and section labels must not surface as entries.

    Content tabs write era headers three ways; only the first was recognised,
    so the other two became fake songs whose "date" was the era description
    and whose "notes" were the era timeline — visible in the app as a song
    called "The College Dropout" with the album blurb under Leak Date.
    """

    @staticmethod
    def _entries():
        from leaksheet.parser import parse_misc_tab
        from tests.conftest import read_synthetic
        return parse_misc_tab(read_synthetic("content_tab_structure"), "released")

    def test_only_real_entries_survive(self):
        assert [e.name for e in self._entries()] == [
            "Real Song One",
            "Second Era (Chopped Not Slopped)",
            "Third Song",
            "Type Only",
        ]

    def test_headers_set_the_era_for_rows_beneath_them(self):
        by_name = {e.name: e for e in self._entries()}
        assert by_name["Real Song One"].era_name == "First Era"
        assert by_name["Third Song"].era_name == "Third Era"

    def test_unknown_stats_vocabulary_header_is_not_an_entry(self):
        # "1 Mixtape Tracks" is not in the stats keyword list, and this row
        # spills its prose into the Leak Date column. Recognised by shape.
        names = [e.name for e in self._entries()]
        assert "Second Era" not in names
        assert all(e.date != "The earliest period of the group." for e in self._entries())

    def test_bare_section_labels_dropped(self):
        names = [e.name for e in self._entries()]
        assert "Projects" not in names
        assert "Features" not in names

    def test_song_titled_like_its_own_era_is_kept(self):
        # _era_match_key drops the parenthetical, collapsing this title onto
        # its era name. It has a length and a date, so it is a song.
        e = next(x for x in self._entries() if x.name.startswith("Second Era ("))
        assert e.era_name == "Second Era"
        assert e.length == "5:06"

    def test_row_whose_only_field_is_type_is_kept(self):
        e = next(x for x in self._entries() if x.name == "Type Only")
        assert e.entry_type == "Freestyle"


class TestMiscTabUnits:
    def test_empty_html(self):
        from leaksheet.parser import parse_misc_tab
        assert parse_misc_tab("<html><body>no table</body></html>", "misc") == []

    @pytest.mark.parametrize(
        ("header", "is_links"),
        [("Link(s)", True), ("Link(s):", True), ("Links", True), ("Link", True),
         ("Link Status", False), ("Linked Era", False), ("LinkedIn", False)],
    )
    def test_only_a_link_header_names_the_links_column(self, header, is_links):
        from leaksheet.parser import _MISC_COLUMN_ALIASES, _misc_header_key
        assert (_MISC_COLUMN_ALIASES.get(_misc_header_key(header)) == "links") == is_links

    def test_colon_suffixed_headers(self):
        # Same colon-suffix grammar the 2026-07-20 sweep found on main tabs
        # exists on secondary tabs; _misc_header_key must strip it too.
        from leaksheet.parser import parse_misc_tab
        html = (
            "<table>"
            "<tr><td>Era:</td><td>Name:</td><td>Type:</td><td>Link(s):</td></tr>"
            "<tr><td>Era One</td><td>Entry A</td><td>Video</td>"
            "<td><a href='https://example.com/a'>l</a></td></tr>"
            "</table>"
        )
        entries = parse_misc_tab(html, "misc")
        assert len(entries) == 1
        assert entries[0].era_name == "Era One"
        assert entries[0].entry_type == "Video"
        assert entries[0].links == ["https://example.com/a"]

    def test_synthetic_era_header_grouping(self):
        from leaksheet.parser import parse_misc_tab
        html = """
        <table>
          <tr><td>Era</td><td>Name</td><td>Notes</td><td>Type</td><td>Link(s)</td></tr>
          <tr><td>2 Released 1 Unreleased</td><td>Era One</td><td></td><td></td><td></td></tr>
          <tr><td></td><td>Entry A</td><td>note</td><td>Video</td><td>https://example.com/a</td></tr>
          <tr><td>Era Two</td><td>Entry B</td><td></td><td>Freestyle</td><td></td></tr>
        </table>
        """
        entries = parse_misc_tab(html, "misc")
        assert [(e.era_name, e.name) for e in entries] == [("Era One", "Entry A"), ("Era Two", "Entry B")]
        assert entries[0].links == ["https://example.com/a"]

    def test_artist_serializes_misc_entries(self):
        from leaksheet.models import Artist, MiscEntry
        data = Artist(name="X", slug="x", misc_entries=[MiscEntry(name="A", source_tab="misc")]).dict()
        assert data["misc_entries"][0]["name"] == "A"
        assert data["misc_entries"][0]["source_tab"] == "misc"

    def test_artist_default_empty(self):
        from leaksheet.models import Artist
        assert Artist(name="X", slug="x").dict()["misc_entries"] == []


class TestContentTabEraNamesFromMainTab:
    """A tab's own era column abbreviates: Travis's Released tab files songs
    under "Birds" while the header row reads "Birds In The Trap Sing
    McKnight". The column alone can't spot that header, so the main tab's era
    names are passed in."""

    HTML = (
        "<table>"
        "<tr><td>Era</td><td>Title</td><td>Notes</td><td>Length</td><td>Release Date</td></tr>"
        "<tr><td>Rodeo</td><td>A Rodeo Song</td><td>n</td><td>3:00</td><td>2015</td></tr>"
        "<tr><td></td><td>Birds In The Trap Sing McKnight</td>"
        "<td>Sophomore studio album.</td><td></td><td></td></tr>"
        "<tr><td>Birds</td><td>the ends</td><td>n</td><td>3:21</td><td>2016</td></tr>"
        "</table>"
    )

    def test_abbreviated_era_header_needs_the_main_tab_names(self):
        from leaksheet.parser import parse_misc_tab
        # Without them the header is indistinguishable from a song.
        assert "Birds In The Trap Sing McKnight" in [
            e.name for e in parse_misc_tab(self.HTML, "released")
        ]
        # With them it is recognised and drops out.
        entries = parse_misc_tab(
            self.HTML, "released", ["Rodeo", "Birds In The Trap Sing McKnight"]
        )
        assert [e.name for e in entries] == ["A Rodeo Song", "the ends"]

    def test_song_named_after_another_era_does_not_hijack_the_era(self):
        from leaksheet.parser import parse_misc_tab
        # A song titled like a DIFFERENT era, with no track data, must not be
        # read as a header — that would re-file every row beneath it.
        html = (
            "<table>"
            "<tr><td>Era</td><td>Title</td><td>Notes</td><td>Length</td></tr>"
            "<tr><td>Rodeo</td><td>Astroworld</td><td>A song, not the era.</td><td></td></tr>"
            "<tr><td>Rodeo</td><td>Another Song</td><td>n</td><td>3:00</td></tr>"
            "</table>"
        )
        entries = parse_misc_tab(html, "released", ["Rodeo", "Astroworld"])
        assert [(e.era_name, e.name) for e in entries] == [
            ("Rodeo", "Astroworld"), ("Rodeo", "Another Song")
        ]


class TestBrokenStatsFormula:
    """A `#REF!` in the era-stats column must not hide era headers.

    Regression for the Future tracker (2026-08): its stats column was a
    broken formula, so `_is_era_header` matched nothing, every era header
    was missed, and all 1019 songs collapsed into a single era literally
    named "#REF!".
    """

    @staticmethod
    def _sheet(stats_a: str, stats_b: str) -> str:
        return (
            "<table>"
            "<tr><td>Era</td><td>Name</td><td>Notes</td><td>Links</td></tr>"
            f"<tr><td>{stats_a}</td><td>Dirty Sprite</td><td></td><td></td></tr>"
            "<tr><td>Dirty Sprite</td><td>Hey Ho</td><td>n</td>"
            "<td><a href='https://pillows.su/f/x'>l</a></td></tr>"
            f"<tr><td>{stats_b}</td><td>Pluto</td><td></td><td></td></tr>"
            "<tr><td>Pluto</td><td>Turn On The Lights</td><td>n</td>"
            "<td><a href='https://pillows.su/f/y'>l</a></td></tr>"
            "</table>"
        )

    def test_valid_stats_cell_splits_eras(self):
        from leaksheet.parser import parse_sheet
        artist = parse_sheet(self._sheet("2 Full", "1 Full"), "Future")
        assert [e.name for e in artist.eras] == ["Dirty Sprite", "Pluto"]

    def test_error_stats_cell_splits_eras_identically(self):
        """Only the stats cell differs from the test above."""
        from leaksheet.parser import parse_sheet
        artist = parse_sheet(self._sheet("#REF!", "#REF!"), "Future")
        assert [e.name for e in artist.eras] == ["Dirty Sprite", "Pluto"]

    def test_error_value_is_never_an_era_name(self):
        from leaksheet.parser import _looks_like_era_name
        for err in ("#REF!", "#N/A", "#VALUE!", "#DIV/0!", "#NAME?"):
            assert _looks_like_era_name(err) is False, err

    def test_real_era_names_still_pass(self):
        from leaksheet.parser import _looks_like_era_name
        for name in ("Dirty Sprite", "DS2", "56 Nights"):
            assert _looks_like_era_name(name) is True, name


class TestArtTabCoverSelection:
    """The cover test reads Project Type, not the whole row.

    Regression (2026-08): `\\bcover\\b` was searched across the concatenated
    row, and tracker Notes mention "cover" constantly, so the branch fired on
    nearly every row and each era kept whichever image came first — 18 of 47
    Ye eras ended up showing a different album's artwork.
    """

    HEADER = (
        "<tr><td>Era</td><td>Name</td><td>Project Type</td><td>Notes</td></tr>"
    )

    def test_notes_mentioning_cover_do_not_win(self):
        from leaksheet.parser import parse_art_tab
        html = (
            "<table>" + self.HEADER +
            # First row: a single's art. Notes say "cover", Project Type does not.
            "<tr><td>Donda</td><td>Only One</td><td>Single Art</td>"
            "<td>Cover was shot in Paris</td>"
            "<td><img src='https://img/wrong.png'></td></tr>"
            # Second row: the actual album cover.
            "<tr><td>Donda</td><td>Donda</td><td>Front Cover</td><td>n</td>"
            "<td><img src='https://img/right.png'></td></tr>"
            "</table>"
        )
        assert parse_art_tab(html)["donda"] == "https://img/right.png"

    def test_blank_era_cell_carries_forward(self):
        from leaksheet.parser import parse_art_tab
        # Continuation rows leave Era blank; the image must stay with Donda
        # rather than being filed under the artwork's own name.
        html = (
            "<table>" + self.HEADER +
            "<tr><td>Donda</td><td>Promo</td><td>Promo Shot</td><td>n</td>"
            "<td><img src='https://img/promo.png'></td></tr>"
            "<tr><td></td><td>Alt Sleeve</td><td>Front Cover</td><td>n</td>"
            "<td><img src='https://img/cover.png'></td></tr>"
            "</table>"
        )
        art = parse_art_tab(html)
        assert art == {"donda": "https://img/cover.png"}
        assert "alt sleeve" not in art

    def test_falls_back_to_first_image_without_a_cover_row(self):
        from leaksheet.parser import parse_art_tab
        html = (
            "<table>" + self.HEADER +
            "<tr><td>Yandhi</td><td>Promo</td><td>Promo Shot</td><td>n</td>"
            "<td><img src='https://img/a.png'></td></tr>"
            "</table>"
        )
        assert parse_art_tab(html)["yandhi"] == "https://img/a.png"

    def test_headerless_art_tab_still_parses(self):
        from leaksheet.parser import parse_art_tab
        # No header row → row-wide fallback, preserving old behaviour.
        html = (
            "<table>"
            "<tr><td>Graduation</td><td>Front Cover</td>"
            "<td><img src='https://img/g.png'></td></tr>"
            "</table>"
        )
        assert parse_art_tab(html)["graduation"] == "https://img/g.png"


    def _art(self, *rows, source_url=None):
        from leaksheet.parser import parse_art_tab
        return parse_art_tab("<table>" + self.HEADER + "".join(rows) + "</table>", source_url)

    @staticmethod
    def _row(era, kind, image=None):
        img = f"<img src='{image}'>" if image else ""
        return f"<tr><td>{era}</td><td>Name</td><td>{kind}</td><td>n</td><td>{img}</td></tr>"

    def test_a_blank_era_before_any_era_has_no_era_to_carry(self):
        assert self._art(self._row("", "Front Cover", "https://img/a.png")) == {}

    def test_an_era_on_a_row_without_an_image_is_not_carried_forward(self):
        assert self._art(self._row("Moon Tape", "Front Cover"), self._row("", "Front Cover", "https://img/a.png")) == {}

    def test_the_first_cover_row_wins(self):
        art = self._art(
            self._row("Moon Tape", "Promo Shot", "https://img/promo.png"),
            self._row("Moon Tape", "Front Cover", "https://img/first.png"),
            self._row("Moon Tape", "Back Cover", "https://img/second.png"),
        )
        assert art == {"moon tape": "https://img/first.png"}

    def test_a_headerless_row_is_a_cover_when_one_of_its_cells_says_cover(self):
        from leaksheet.parser import parse_art_tab
        html = (
            "<table>"
            "<tr><td>Moon Tape</td><td>Promo</td><td><img src='https://img/promo.png'></td></tr>"
            "<tr><td>Moon Tape</td><td>cover</td><td><img src='https://img/cover.png'></td></tr>"
            "</table>"
        )
        assert parse_art_tab(html) == {"moon tape": "https://img/cover.png"}

    def test_relative_covers_resolve_against_the_tab_and_absolute_ones_pass_through(self):
        art = self._art(
            self._row("Moon Tape", "Front Cover", "/p/a.png"),
            self._row("Sun Tape", "Front Cover", "HTTPS://img.example/b.png"),
            source_url="https://tab.example/x",
        )
        assert art == {"moon tape": "https://tab.example/p/a.png", "sun tape": "HTTPS://img.example/b.png"}

    def test_an_unversioned_row_keeps_its_own_cover_over_a_versions(self):
        from leaksheet.parser import _ArtCollector, _Cell
        collector = _ArtCollector(0, None)
        for era, image in (("Moon Tape [V1]", "v1.png"), ("Moon Tape", "plain.png")):
            collector.add([_Cell(text=era), _Cell(images=[image])])
        art = collector.result(None)
        assert dict(art) == {"moon tape [v1]": "v1.png", "moon tape": "plain.png"}
        assert art.synthetic == set()

    def test_art_map_takes_dict_arguments(self):
        from leaksheet.parser import ArtMap
        assert ArtMap({"k": "v"}, a="b") == {"k": "v", "a": "b"}


class TestVersionSorting:
    """Version ordering — there was no sort at all before 2026-08.

    Versions arrived in spreadsheet row order, so [Demo 10] landed next to
    [Demo 1] and a song's V-takes were interleaved with its demos.
    """

    def test_numeric_tags_sort_numerically_not_lexically(self):
        from leaksheet.models import version_sort_key
        tags = ["V10", "V2", "V1"]
        ordered = [t for t, _ in sorted(
            ((t, i) for i, t in enumerate(tags)),
            key=lambda p: version_sort_key(*p),
        )]
        assert ordered == ["V1", "V2", "V10"]

    def test_demos_sort_numerically_and_after_v_takes(self):
        from leaksheet.models import version_sort_key
        tags = ["Demo 10", "V2", "Demo", "V1", "Demo 2"]
        ordered = [t for t, _ in sorted(
            ((t, i) for i, t in enumerate(tags)),
            key=lambda p: version_sort_key(*p),
        )]
        assert ordered == ["V1", "V2", "Demo", "Demo 2", "Demo 10"]

    def test_untagged_and_unknown_tags_keep_sheet_order_at_the_end(self):
        from leaksheet.models import version_sort_key
        tags = ["OG File", None, "Alt", "V1"]
        ordered = [t for t, _ in sorted(
            ((t, i) for i, t in enumerate(tags)),
            key=lambda p: version_sort_key(*p),
        )]
        # V1 leads; the rest keep their original relative order — inventing an
        # order for unrecognised tags would be worse than leaving them alone.
        assert ordered == ["V1", "OG File", None, "Alt"]

    def test_sort_is_stable_for_equal_keys(self):
        from leaksheet.models import version_sort_key
        keys = [version_sort_key("Demo 3", i) for i in range(3)]
        assert keys == sorted(keys)
        assert [k[2] for k in keys] == [0, 1, 2]

    def test_era_versions_are_sorted_after_parsing(self):
        """End-to-end: the sort actually runs on a parsed era."""
        from leaksheet.models import Era, Section, Song, SongVersion
        from leaksheet.parser import _sort_era_versions

        def v(tag):
            return SongVersion(name=f"Track [{tag}]", version_tag=tag)

        song = Song(base_name="Track", versions=[v("Demo 10"), v("V2"), v("Demo 2"), v("V1")])
        era = Era(name="E", sections=[Section(name="", songs=[song])])
        _sort_era_versions(era)
        assert [x.version_tag for x in song.versions] == ["V1", "V2", "Demo 2", "Demo 10"]


@pytest.mark.parametrize("url", [
    "https://www.google.com/url?q=https://pillows.su/f/abc&sa=D&ust=1",
    "https://www.google.com/url?sa=D&q=https%3A%2F%2Fx.com%2Fa%3Fb%3D1&ust=2",
    "https://www.google.com/url?q=https://a+b%20c",
    "https://www.google.com/url?q=&q=https://second.com",
    "https://www.google.com/url?q=",
    "https://www.google.com/url?sa=D",
    "https://www.google.com/url#frag?q=https://nope.com",
    "https://www.google.com/url?q=https://x.com#frag",
    "https://www.google.com/url?aq=1&q=https://y.com",
])
def test_clean_link_matches_parse_qs(url):
    from urllib.parse import parse_qs, urlparse

    from leaksheet.parser import _clean_link

    target = parse_qs(urlparse(url).query).get("q")
    assert _clean_link(url) == (target[0] if target and target[0] else url)


class TestEngineerAndLocationColumns:
    """'Engineer' and 'Recording Location' columns land in their own fields."""

    HTML = (
        "<table>"
        "<tr><td>Era</td><td>Name</td><td>Engineer</td><td>Recording Location</td><td>Links</td></tr>"
        "<tr><td>1 Full</td><td>Demo Era</td><td></td><td></td><td></td></tr>"
        "<tr><td>Demo Era</td><td>Glass House</td><td>Mix Person</td><td>Studio North</td><td></td></tr>"
        "</table>"
    )

    def test_columns_parse(self):
        from leaksheet.parser import parse_sheet
        v = parse_sheet(self.HTML, "Test").eras[0].songs[0].primary
        assert v.engineer == "Mix Person"
        assert v.recording_location == "Studio North"

    def test_studio_and_recorded_at_aliases(self):
        from leaksheet.parser import _Cell, detect_columns
        assert detect_columns([_Cell(text=h) for h in ("Era", "Name", "Studio")]).get("recording_location") == 2
        assert detect_columns([_Cell(text=h) for h in ("Era", "Name", "Engineers")]).get("engineer") == 2


def test_tagged_stub_merge_keys_each_era_once(monkeypatch):
    """One match key per era, not one per (empty era, era) pair: a hostile tab has thousands."""
    from leaksheet import parser
    from leaksheet.models import Era, Section, Song, SongVersion

    def full(name):
        song = Song(base_name="s", versions=[SongVersion(name="s")])
        return Era(name=name, sections=[Section(songs=[song])])

    eras = [era for i in range(200) for era in (Era(name=f"Name{i} [V2]"), full(f"Name{i}"))]
    calls = 0
    real = parser._era_match_key

    def counting(name, **kwargs):
        nonlocal calls
        calls += 1
        return real(name, **kwargs)

    monkeypatch.setattr(parser, "_era_match_key", counting)
    merged = parser._merge_tagged_stubs(eras)
    assert len(merged) == 200 and all(e.sections for e in merged)
    assert calls <= 2 * len(eras)


def _era_table(rows):
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><tr><td>Era</td><td>Name</td><td>Notes</td></tr>{body}</table>"


def test_a_repeated_numeric_era_value_is_an_era():
    """Albums are named "21" and "25"; only a one-off number is a changelog or count cell."""
    from leaksheet.parser import parse_sheet

    artist = parse_sheet(_era_table([
        ("21", "Song A", "n"), ("21", "Song B", "n"), ("25", "Song C", "n"), ("25", "Song D", "n"),
    ]), "X")
    assert [(e.name, len(e.sections[0].songs)) for e in artist.eras] == [("21", 2), ("25", 2)]


def test_a_one_off_number_is_still_not_an_era():
    from leaksheet.parser import parse_sheet

    artist = parse_sheet(_era_table([("7", "Join the server", ""), ("Real Era", "Song A", "n")]), "X")
    assert [e.name for e in artist.eras] == ["Real Era"]


class TestCellHelpers:
    def test_get_cell_is_zero_based_and_total(self):
        from leaksheet.parser import _Cell, _get_cell
        row = [_Cell(text="a"), _Cell(text="b")]
        assert _get_cell(row, 0) is row[0]
        assert _get_cell(row, 1) is row[1]
        assert _get_cell(row, 2).text == ""
        assert _get_cell(row, -1).text == ""

    def test_first_row_image_skips_the_preferred_cell_only_after_trying_it(self):
        from leaksheet.parser import _Cell, _first_row_image
        row = [_Cell(), _Cell(images=["b.png"]), _Cell(images=["c.png"])]
        assert _first_row_image(row, prefer_idx=0) == "b.png"
        assert _first_row_image(row, prefer_idx=2) == "c.png"
        assert _first_row_image([_Cell(images=["a.png"]), _Cell(images=["b.png"])], prefer_idx=0) == "a.png"

    def test_line_links_maps_each_line_to_its_cleaned_link(self):
        from leaksheet.parser import _Cell, _line_links
        cell = _Cell(links=["https://www.google.com/url?q=https%3A%2F%2Fa.example%2F1&sa=D", "https://a.example/2"],
                     link_lines=[0, 2])
        assert _line_links(cell) == {0: "https://a.example/1", 2: "https://a.example/2"}
        # A line recorded without its link is skipped.
        assert _line_links(_Cell(links=["https://a.example/1"], link_lines=[0, 1])) == {0: "https://a.example/1"}

    def test_song_links_merge_links_alt_links_listen_links_and_notes_in_that_order(self):
        from leaksheet.parser import _Cell, _song_links
        row = [_Cell(links=["https://a.example/1"]), _Cell(links=["https://a.example/2"])]
        notes = _Cell(links=["https://a.example/4"])
        col_map = {"links": 0, "alt_links": 1}
        assert _song_links(row, col_map, notes, ["https://a.example/3"]) == [
            "https://a.example/1", "https://a.example/2", "https://a.example/3", "https://a.example/4"]


class TestHeaderCells:
    @pytest.mark.parametrize(("text", "column"), [
        ("Notes (a) (b)", "notes"),  # only the text before the first parenthesis names the column
        ("file \ndate", "file_date"),  # whitespace collapses before matching
        ("[notice]\nNotes", "notes"),  # a column name alone on a line among notice text
        ("[notice]\nNOTES", "notes"),
        ("[notice]\nLeak   Date", "leak_date"),
    ])
    def test_header_cell_column(self, text, column):
        from leaksheet.parser import _header_cell_column
        assert _header_cell_column(text) == column

    @pytest.mark.parametrize(("line", "is_label"), [
        ("Leak    Date", True), ("Notes (see below)", True), ("Notes (a) (b)", True), ("[notice] text", False),
    ])
    def test_is_column_label(self, line, is_label):
        from leaksheet.parser import _is_column_label
        assert _is_column_label(line) is is_label

    def test_data_columns_are_the_four_track_data_fields(self):
        from leaksheet.parser import _data_columns
        cols = {"era": 0, "name": 1, "quality": 3, "track_length": 4, "available_length": 5, "links": 6}
        assert _data_columns(cols) == {3, 4, 5, 6}
        assert _data_columns({"era": 0}) == set()

    @pytest.mark.parametrize(("text", "key"), [
        ("(links)", "(links)"),  # nothing precedes the parenthesis: keep it
        ("x(links)", "x"),
        ("Era (a) (b)", "era"),  # the text before the FIRST parenthesis
        ("Link(s):", "link"),
        ("  Leak \n  Date: ", "leak date"),
    ])
    def test_misc_header_key(self, text, key):
        from leaksheet.parser import _misc_header_key
        assert _misc_header_key(text) == key


class TestSongTabSignatures:
    @staticmethod
    def _is_song_tab(labels, col_map=None):
        from leaksheet.parser import _Cell, is_song_tab
        return is_song_tab([_Cell(text=t) for t in labels], col_map or {})

    @pytest.mark.parametrize("labels", [
        ["Cover Art", "Designer"],
        ['"Art Type"', '"Designer"'],
        ["Art Type:", "Designer:"],
        ["bpm", "Key"],
        ["Interviewer"],
        ["Time Signature", "BPM"],
    ])
    def test_a_positive_signature_is_not_a_song_tab(self, labels):
        assert self._is_song_tab(labels) is False

    @pytest.mark.parametrize("labels", [["Designer", "Era"], ["bpm", "Era"], ["Era", "Name"], []])
    def test_one_weak_sign_is_still_a_song_tab(self, labels):
        assert self._is_song_tab(labels) is True

    def test_the_glossary_header_is_exactly_its_two_columns(self):
        assert self._is_song_tab(["Quality", "Available Length"], {"quality": 0, "available_length": 1}) is False
        assert self._is_song_tab(["Quality"], {"quality": 0}) is False
        assert self._is_song_tab(["Quality", "Name"], {"quality": 0, "name": 1}) is True
        assert self._is_song_tab(["x"], {}) is True


class TestLinkTextHelpers:
    @pytest.mark.parametrize(("url", "host"), [
        ("https://Host.Example/a/b/c", "host.example"),
        ("https://host", "host"),
        ("a/b", ""),
        ("nohost", ""),
    ])
    def test_netloc(self, url, host):
        from leaksheet.parser import _netloc
        assert _netloc(url) == host

    def test_a_scheme_one_character_in_still_splits(self):
        from leaksheet.parser import _split_urls
        assert _split_urls("xhttp://b.example/2") == ["x", "http://b.example/2"]

    def test_a_same_host_restart_is_judged_against_its_own_piece(self):
        from leaksheet.parser import _split_urls
        text = "https://x.example/1 https://h.example/a/https://h.example/b"
        assert _split_urls(text) == ["https://x.example/1", "https://h.example/a/", "https://h.example/b"]

    @pytest.mark.parametrize("sep", [", ", "; ", " | "])
    def test_only_separator_characters_are_trimmed_from_a_piece(self, sep):
        from leaksheet.parser import _split_urls
        assert _split_urls(f"https://s.test/trackX{sep}https://s.test/b") == ["https://s.test/trackX", "https://s.test/b"]

    def test_an_abandoned_paste_is_judged_against_the_piece_after_it(self):
        from leaksheet.parser import _split_urls
        text = "https://x.test/a" + "https://pillows.su/f/" + "https://pillows.su/f/bbb222"
        assert _split_urls(text) == ["https://x.test/a", "https://pillows.su/f/bbb222"]


class TestNormalizeUnicode:
    def test_unnamed_characters_pass_through(self):
        from leaksheet.parser import _normalize_unicode
        assert _normalize_unicode("\x01é") == "\x01e"

    def test_a_leading_combining_mark_has_no_base_to_lose_it_to(self):
        from leaksheet.parser import _normalize_unicode
        assert _normalize_unicode("́abc") == "́abc"


def _misc_rows(*rows):
    from leaksheet.parser import _Cell
    return [[c if isinstance(c, _Cell) else _Cell(text=c) for c in row] for row in rows]


class TestMiscHelpers:
    def test_misc_header_needs_a_name_and_one_more_signal_within_the_scan_window(self):
        from leaksheet.parser import _MAX_HEADER_SCAN_ROWS, _misc_header
        assert _misc_header(_misc_rows(["x"], ["Name", "Era"])) == (1, {"name": 0, "era": 1})
        assert _misc_header(_misc_rows(["Name", "Link(s)"]))[1] == {"name": 0, "links": 1}
        assert _misc_header(_misc_rows(["Name", "Date"]))[1] == {"name": 0, "date": 1}
        assert _misc_header(_misc_rows(["Name", "Notes"])) == (-1, {})
        assert _misc_header(_misc_rows(["Era", "Date", "Link(s)"])) == (-1, {})
        late = [["x"]] * _MAX_HEADER_SCAN_ROWS + [["Name", "Era"]]
        assert _misc_header(_misc_rows(*late)) == (-1, {})

    def test_misc_header_keeps_the_first_column_of_a_repeated_field(self):
        from leaksheet.parser import _misc_header
        assert _misc_header(_misc_rows(["Name", "Rel. Era", "Rec. Era"]))[1] == {"name": 0, "era": 1}

    def test_cell_text_past_the_row_end_is_empty(self):
        from leaksheet.parser import _misc_cell_text
        row = _misc_rows([" a "])[0]
        assert _misc_cell_text(row, {"notes": 0}, "notes") == "a"
        assert _misc_cell_text(row, {"notes": 1}, "notes") == ""
        assert _misc_cell_text(row, {}, "notes") == ""

    def test_known_eras_come_from_the_era_column_of_the_rows_after_the_header(self):
        from leaksheet.parser import _era_match_key, _misc_known_eras
        rows = _misc_rows(["Era", "Name"], ["First Era\nsub", "a"], ["Second Era"], ["", "b"])
        known = _misc_known_eras(rows, 0, {"era": 0, "name": 1}, ["Main Era"])
        assert known == {_era_match_key(n) for n in ("First Era", "Second Era", "Main Era")}
        # The header row itself and a tab without an era column add nothing.
        assert _misc_known_eras(rows, 0, {"name": 1}, []) == set()
        # A row too short to reach the era column adds nothing.
        assert _misc_known_eras(_misc_rows(["x", "Era"], ["short"], ["y", "Era One"]), 0, {"era": 1}, []) == {
            _era_match_key("Era One")}
        assert _misc_known_eras(_misc_rows(["Era", "x"], ["Era One"]), 0, {"era": 0}, []) == {_era_match_key("Era One")}

    def test_links_come_from_the_links_column_only(self):
        from leaksheet.parser import _Cell, _misc_links
        row = [_Cell(links=["https://a.example/0"]), _Cell(links=["https://a.example/1"])]
        assert _misc_links(row, {"links": 0}) == ["https://a.example/0"]
        assert _misc_links(row, {"links": 1}) == ["https://a.example/1"]
        assert _misc_links(row, {}) == []
        assert _misc_links(row, {"links": 2}) == []

    @pytest.mark.parametrize(("text", "links"), [
        ("http://a.example/x", ["http://a.example/x"]),
        ("https://a.example/x", ["https://a.example/x"]),
    ])
    def test_a_links_cell_without_anchors_falls_back_to_url_text(self, text, links):
        from leaksheet.parser import _Cell, _misc_links
        assert _misc_links([_Cell(text=text)], {"links": 0}) == links

    @pytest.mark.parametrize(("field", "value", "kept"), [
        ("date", "Jan 1, 2020", True),
        ("date", "long description without digits", False),
        ("length", "10:23 (edited, long)", True),  # a digit makes it a length however long
        ("length", "?:???", True),  # a five-character placeholder
        ("length", "??:???", False),  # a longer description without a digit
        ("length", "", False),
        ("notes", "anything at all", True),
    ])
    def test_misc_optional(self, field, value, kept):
        from leaksheet.parser import _misc_optional
        assert _misc_optional(field, value) == (value if kept else None)


class TestMiscWalk:
    HEADER = ["Era", "Name", "Notes", "Type", "Date", "Length", "Available", "Quality", "Streaming", "Link(s)"]

    def _parse(self, *rows, kind="misc", artist_eras=(), era_art=None):
        from leaksheet.parser import parse_misc_tab
        return parse_misc_tab(_misc_rows(self.HEADER, *rows), kind, artist_eras, era_art)

    def test_an_entry_carries_every_column(self):
        from leaksheet.parser import _Cell
        link = _Cell(text="", links=["https://a.example/1"])
        entries = self._parse(
            ["Era One", "Entry A\nsecond line", "n", "Video", "Jan 1, 2020", "3:14", "Full", "CD", "Yes", link],
            ["", "Entry B", "n", "", "", "", "", "", " no ", ""],
            ["", "Entry C", "n", "", "", "", "", "", "maybe", ""],
            ["", "Entry D", "n", "", "", "", "", "", "", ""],
        )
        a, b, c, d = entries
        assert (a.era_name, a.section, a.name, a.notes, a.entry_type) == ("Era One", "", "Entry A", "n", "Video")
        assert (a.date, a.length, a.available, a.quality, a.streaming) == ("Jan 1, 2020", "3:14", "Full", "CD", True)
        assert (a.links, a.source_tab, a.row_index, b.row_index) == (["https://a.example/1"], "misc", 0, 1)
        assert (b.streaming, c.streaming, d.streaming) == (False, None, None)
        assert (b.quality, b.available) == (None, None)

    def test_rows_before_any_era_belong_to_no_era_and_no_section(self):
        entry = self._parse(["", "Entry", "n"] + [""] * 7)[0]
        assert (entry.era_name, entry.section) == ("", "")

    def test_a_multi_line_era_cell_names_its_first_line(self):
        assert self._parse(["Alpha\nmore", "Entry", "n"] + [""] * 7)[0].era_name == "Alpha"

    def test_a_title_repeating_its_own_era_cell_is_a_section_label_not_a_new_era(self):
        blank = [""] * 7
        entries = self._parse(["3 Alpha Beta", "3 Alpha Beta", ""] + blank, ["", "Entry", "n"] + blank)
        assert [(e.era_name, e.section) for e in entries] == [("3 Alpha Beta", "3 Alpha Beta")]

    def test_the_era_cell_is_compared_by_its_first_line(self):
        blank = [""] * 7
        entries = self._parse(["3 Alpha\nmore", "3 Alpha", ""] + blank, ["", "Entry", "n"] + blank)
        assert [(e.era_name, e.section) for e in entries] == [("3 Alpha", "3 Alpha")]

    def test_a_divider_keyword_with_a_note_is_still_a_label(self):
        blank = [""] * 7
        entries = self._parse(["Era One", "Surfaced", "aside"] + blank, ["", "Entry", "n"] + blank)
        assert [(e.name, e.section) for e in entries] == [("Entry", "Surfaced")]

    def test_a_bare_label_on_a_highlight_tab_opens_no_section(self):
        blank = [""] * 7
        entries = self._parse(["Era One", "Instrumentals", ""] + blank, ["", "Entry", "n"] + blank, kind="grails")
        assert [(e.name, e.section) for e in entries] == [("Entry", "")]

    def test_a_block_label_on_a_highlight_tab_that_names_an_era_is_still_a_label(self):
        blank = [""] * 7
        entries = self._parse(["", "Grails", ""] + blank, ["", "Entry", "n"] + blank, kind="grails", artist_eras=["Grails"])
        assert [(e.era_name, e.section) for e in entries] == [("", "Grails")]

    def test_an_era_header_records_its_first_image_and_a_later_image_does_not_replace_it(self):
        from leaksheet.parser import _Cell
        art: dict[str, str] = {}
        self._parse(
            ["2 Released", "Alpha", "", "", "", "", "", "", "", ""],
            ["2 Released", _Cell(text="Alpha", images=["https://i.example/a.png"]), "", "", "", "", "", "", "", ""],
            ["2 Released", "Beta", "", "", "", "", "", "", "", ""],
            era_art=art,
        )
        # An empty record is filled by a later header with an image; Beta never gets one.
        assert art == {"Alpha": "https://i.example/a.png", "Beta": ""}
        self._parse(
            ["2 Released", _Cell(text="Alpha", images=["https://i.example/a.png"]), "", "", "", "", "", "", "", ""],
            ["2 Released", _Cell(text="Alpha", images=["https://i.example/b.png"]), "", "", "", "", "", "", "", ""],
            era_art=art,
        )
        assert art["Alpha"] == "https://i.example/a.png"


class TestArtTabColumns:
    @staticmethod
    def _columns(*rows):
        from leaksheet.parser import _art_tab_columns
        return _art_tab_columns(_misc_rows(*rows))

    def test_a_header_with_both_columns(self):
        assert self._columns(["Era", "Name", "Project Type"]) == (0, 2, 1)

    def test_a_header_with_only_one_of_the_columns_is_still_a_header(self):
        assert self._columns(["Name", "Era"]) == (1, None, 1)
        assert self._columns(["Name", "Project Type"]) == (None, 1, 1)

    def test_the_header_may_sit_below_a_title_row_within_five_rows(self):
        assert self._columns(["t"], ["t"], ["t"], ["t"], ["Era", "Type"]) == (0, 1, 5)
        assert self._columns(["t"], ["t"], ["t"], ["t"], ["t"], ["Era", "Type"]) == (None, None, 1)

    def test_without_a_header_the_data_starts_after_a_text_only_first_row(self):
        from leaksheet.parser import _Cell
        assert self._columns(["Title"], ["x"]) == (None, None, 1)
        assert self._columns([_Cell(text="x", images=["i.png"])]) == (None, None, 0)
        assert self._columns() == (None, None, 0)


class TestTdWalk:
    @staticmethod
    def _cell(td: str):
        return extract_table(f"<table><tr><td>{td}</td></tr></table>")[0][0]

    def test_each_line_break_counts_toward_the_line_a_link_closes_on(self):
        cell = self._cell("a<br>b<br>c <a href='https://x.example/1'>l</a>")
        assert cell.text == "a\nb\nc l"
        assert cell.link_lines == [2]

    def test_an_image_contributes_its_source_and_its_alt_text(self):
        cell = self._cell("a<img src='https://i.example/p.png' alt='Alt Text'>b")
        assert cell.images == ["https://i.example/p.png"]
        assert cell.text == "aAlt Textb"

    def test_only_anchors_contribute_links(self):
        assert self._cell("<span href='https://x.example/'>t</span>").links == []


class TestColumnAliasMatching:
    def test_glued_text_after_a_long_alias_still_names_the_column(self):
        from leaksheet.parser import _match_column_alias
        assert _match_column_alias("notesx") == "notes"
        assert _match_column_alias("erax") == "era"
        # A space after the alias starts a different column, and the scan goes on to later aliases.
        assert _match_column_alias("notes x") is None
        assert _match_column_alias("info / notesx") == "notes"

    def test_a_two_character_alias_never_matches_glued_text(self, monkeypatch):
        from leaksheet import parser
        monkeypatch.setattr(parser, "COLUMN_ALIASES", {"ab": "notes", "abc": "name"})
        assert parser._match_column_alias("abx") is None
        assert parser._match_column_alias("abcx") == "name"


class TestNameColumnInference:
    @staticmethod
    def _detect(*headers):
        from leaksheet.parser import _Cell
        return detect_columns([_Cell(text=h) for h in headers])

    def test_an_alias_name_column_is_not_displaced_by_a_title_header(self):
        assert self._detect("Era", "Name", "Notes", "Working Title") == {"era": 0, "name": 1, "notes": 2}

    def test_a_title_header_is_the_name_column_when_no_alias_matches(self):
        # Claimed columns before it are skipped, and the other columns are kept.
        assert self._detect("Era", "Notes", "Working Title") == {"era": 0, "notes": 1, "name": 2}


def test_song_key_drops_the_version_tag():
    from leaksheet.parser import _song_match_key
    assert _song_match_key("Song [V2]") == "song"


class TestBestWordOverlap:
    @staticmethod
    def _best(key_words, **eras):
        from leaksheet.models import Era
        from leaksheet.parser import _best_word_overlap
        by_key = {key.replace("_", " "): Era(name=key) for key in eras}
        found = _best_word_overlap(set(key_words), by_key)
        return found.name if found else None

    def test_an_era_without_significant_words_is_skipped(self):
        assert self._best({"alpha", "bravo"}, ab=1, alpha_bravo=1) == "alpha_bravo"

    def test_the_best_ratio_wins_not_the_largest_overlap(self):
        found = self._best({"aaa", "bbb", "ccc", "ddd"}, aaa_bbb_eee_fff_ggg=1, aaa_bbb=1)
        assert found == "aaa_bbb"

    def test_the_first_of_equal_scores_wins(self):
        assert self._best({"aaa", "bbb"}, aaa_bbb=1, bbb_aaa=1) == "aaa_bbb"

    def test_half_of_the_smaller_word_set_is_enough_but_less_is_not(self):
        assert self._best({"aaa", "bbb", "ccc", "ddd"}, aaa_bbb_eee_fff=1) == "aaa_bbb_eee_fff"
        assert self._best({"aaa", "bbb", "ccc", "ddd", "eee"}, aaa_bbb_fff_ggg_hhh=1) is None


class TestUrlSplitting:
    def test_an_encoded_space_at_the_very_start_is_not_a_piece(self):
        from leaksheet.parser import _split_urls
        assert _split_urls("%20https://a.example/x") == ["https://a.example/x"]

    def test_the_same_host_check_reads_300_characters_of_the_second_url(self):
        from leaksheet.parser import _split_urls
        host = "a" * 292
        text = f"https://{host}/https://{host}{'b' * 50}/p"
        assert _split_urls(text) == [f"https://{host}/", f"https://{host}{'b' * 50}/p"]


@pytest.mark.parametrize("field", ["links", "quality", "track_length", "available_length", "leak_date", "file_date"])
def test_each_data_field_alone_makes_a_version_song_data(field):
    from leaksheet.models import SongVersion
    from leaksheet.parser import _has_song_data
    value = ["https://a.example/x"] if field == "links" else "x"
    assert _has_song_data(SongVersion(name="s", **{field: value}))
    assert not _has_song_data(SongVersion(name="s", notes="only notes"))


def test_parenthesised_needs_both_brackets():
    from leaksheet.parser import _is_parenthesised
    assert _is_parenthesised("(a)")
    assert not _is_parenthesised("(a")
    assert not _is_parenthesised("a)")


class TestTagIndexAndOwnKeyCache:
    def test_an_era_named_later_is_found_by_its_new_keys(self):
        from leaksheet.models import Era
        from leaksheet.parser import _era_own_keys, _era_tag_key, _TagIndex
        index = _TagIndex()
        era = Era(name="")
        eras = [era]
        assert index.find("moon tape [v1]", eras, _era_own_keys) is None
        era.name = "Moon Tape [V1]"
        assert index.find(_era_tag_key(era.name), eras, _era_own_keys) is era

    def test_an_era_renamed_after_its_empty_keys_were_cached_is_found(self):
        from leaksheet.models import Era
        from leaksheet.parser import _cached_own_keys, _era_tag_key, _TagIndex
        index = _TagIndex()
        era = Era(name="")
        own_keys = _cached_own_keys({})
        assert index.find("moon tape [v1]", [era], own_keys) is None
        era.name = "Moon Tape [V1]"
        assert index.find(_era_tag_key(era.name), [era], own_keys) is era

    def test_own_keys_are_computed_once_per_era(self, monkeypatch):
        from leaksheet import parser
        from leaksheet.models import Era
        calls = []
        monkeypatch.setattr(parser, "_era_own_keys", lambda era: calls.append(era) or {"k"})
        cache: dict[int, set[str]] = {}
        own_keys = parser._cached_own_keys(cache)
        era = Era(name="Moon Tape")
        assert own_keys(era) == own_keys(era) == {"k"}
        assert calls == [era]
        assert cache == {id(era): {"k"}}


class TestSampleUnmatched:
    @staticmethod
    def _sample(existing, row_idx, *texts):
        from leaksheet.parser import _sample_unmatched
        sample = list(existing)
        _sample_unmatched(sample, row_idx, _misc_rows(texts)[0])
        return sample

    def test_a_row_is_its_filled_cells_joined_and_cut_at_200_characters(self):
        assert self._sample([], 5, " a ", "", "b") == ["Row 5: a | b"]
        assert self._sample([], 5, "x" * 300) == ["Row 5: " + "x" * 200]

    def test_a_blank_row_adds_nothing(self):
        assert self._sample([], 5, "", " ") == []

    def test_the_sample_stops_at_the_cap(self):
        from leaksheet.parser import _MAX_UNMATCHED_ROWS
        full = ["r"] * _MAX_UNMATCHED_ROWS
        assert self._sample(full, 5, "a") == full
        assert len(self._sample(full[:-1], 5, "a")) == _MAX_UNMATCHED_ROWS


def _walk(*rows, col_map, header_row_idx=0):
    from leaksheet.parser import _SheetWalk
    walk = _SheetWalk(_misc_rows(*rows), header_row_idx, col_map, [])
    walk.walk()
    return walk


def _walk_eras(walk):
    return [(e.name, [(s.name, [song.base_name for song in s.songs]) for s in e.sections]) for e in walk.eras]


class TestSheetWalkColumns:
    def test_era_values_are_counted_from_the_first_line_of_the_era_column(self):
        walk = _walk(["h"], ["x", "a", "21\n(2009)"], ["y", "b", "21"], col_map={"name": 1, "era": 2})
        assert dict(walk.era_value_counts) == {"21": 2}

    def test_the_era_column_defaults_to_the_first_column(self):
        walk = _walk(["h"], ["21", "a"], ["21", "b"], col_map={"name": 1})
        assert dict(walk.era_value_counts) == {"21": 2}

    def test_rows_read_era_and_name_where_the_header_put_them(self):
        walk = _walk(["h"], ["Song A", "n", "Era One"], ["Song B", "n", "Era One"],
                     col_map={"name": 0, "notes": 1, "era": 2})
        assert _walk_eras(walk) == [("Era One", [("", ["Song A", "Song B"])])]

    def test_without_an_era_header_the_first_column_is_the_era(self):
        walk = _walk(["h"], ["Era X", "Song A", "n"], col_map={"name": 1, "notes": 2})
        assert _walk_eras(walk) == [("Era X", [("", ["Song A"])])]

    def test_a_section_label_is_read_from_the_name_column_wherever_it_is(self):
        walk = _walk(["h"], ["Era One", "", "Song A"], ["", "junk", "Label"], col_map={"era": 0, "name": 2})
        assert [s.name for s in walk.eras[0].sections] == ["", "Label"]

    def test_the_name_column_defaults_to_the_second_and_notes_to_the_third(self):
        walk = _walk(["h"], ["Era One", "Song A", "n"], ["", "Label", "n"], col_map={"era": 0})
        era = walk.eras[0]
        assert era.sections[0].songs[0].versions[0].notes == "n"
        assert [(s.name, s.notes) for s in era.sections] == [("", None), ("Label", None)]

    def test_a_section_label_row_keeps_its_notes_and_claims_up_to_three_filled_cells(self):
        walk = _walk(["h"], ["Era One", "Song A", ""], ["", "Label", "n", "x"],
                     col_map={"era": 0, "name": 1, "notes": 2})
        assert [(s.name, s.notes, len(s.songs)) for s in walk.eras[0].sections] == [("", None, 1), ("Label", "n", 0)]

    def test_an_era_from_the_name_column_starts_with_one_section(self):
        walk = _walk(["h"], ["", "Era Name"], col_map={"era": 0, "name": 1})
        assert _walk_eras(walk) == [("Era Name", [("", [])])]

    def test_a_label_row_in_the_era_column_becomes_a_section_of_that_era(self):
        walk = _walk(["h"], ["Era One", "Song A", ""], ["Era One", "Label Only", ""],
                     col_map={"era": 0, "name": 1, "notes": 2})
        assert _walk_eras(walk) == [("Era One", [("", ["Song A"]), ("Label Only", [])])]

    def test_a_long_row_with_no_data_columns_is_still_a_song(self):
        walk = _walk(["h"], ["Era One", "Song A", ""], ["", "Song B", "n", "x", "y"],
                     col_map={"era": 0, "name": 1, "notes": 2})
        assert _walk_eras(walk) == [("Era One", [("", ["Song A", "Song B"])])]
        assert (walk.song_rows, walk.skipped_rows) == (2, 0)

    def test_a_footer_check_answers_with_a_bool(self):
        walk = _walk(["h"], col_map={"era": 0, "name": 1})
        assert walk._footer(_misc_rows(["", "Song"])[0]) is False

    def test_an_era_value_naming_the_era_a_header_left_blank_names_it(self):
        walk = _walk(["h"], ["2 Full", "", "(2009)"], ["Real Era", "Song A", "n"],
                     col_map={"era": 0, "name": 1, "notes": 2})
        assert _walk_eras(walk) == [("Real Era", [("", ["Song A"])])]


class TestSheetWalkAccounting:
    ROWS = (
        ["title"], ["Era", "Name", "Notes"],
        ["", "", "stray one"], ["", "", "stray two"], ["Credits", "", ""], ["Era One", "Song A", ""],
    )
    COLS = {"era": 0, "name": 1, "notes": 2}

    def test_rows_no_rule_claims_are_skipped_and_sampled_with_their_index(self):
        walk = _walk(*self.ROWS, col_map=self.COLS, header_row_idx=1)
        assert walk.skipped_rows == 3
        assert walk.unmatched_total == 3
        assert walk.unmatched_rows == ["Row 2: stray one", "Row 3: stray two", "Row 4: Credits"]

    def test_metadata_counts_every_kind_of_row_once(self):
        meta = _walk(*self.ROWS, col_map=self.COLS, header_row_idx=1).metadata()
        assert (meta.total_rows, meta.song_rows, meta.skipped_rows, meta.other_rows) == (4, 1, 3, 0)
        assert meta.unmatched_rows == ["Row 2: stray one", "Row 3: stray two", "Row 4: Credits"]
        assert meta.unmatched_rows_total == 3


def test_a_star_rating_is_capped_at_five():
    from leaksheet.parser import _trailing_star_rating
    assert _trailing_star_rating("Full ⭐⭐⭐⭐⭐⭐") == ("Full", 5)


def test_looks_like_date_needs_a_digit_and_at_most_forty_characters():
    from leaksheet.parser import _looks_like_date
    assert not _looks_like_date(None)
    assert not _looks_like_date("")
    assert _looks_like_date("1" + "x" * 39)
    assert not _looks_like_date("1" + "x" * 40)


class TestTitleMisreadRepair:
    @staticmethod
    def _era(*songs):
        from leaksheet.models import Era, Section
        return Era(name="E", sections=[Section(songs=list(songs))])

    @staticmethod
    def _song(base, key, *versions):
        from leaksheet.models import Song
        return Song(base_name=base, song_key=key, versions=list(versions))

    def test_the_title_index_is_keyed_by_the_song_key_and_leaves_out_the_empty_title(self):
        from leaksheet.models import SongVersion
        from leaksheet.parser import _title_index
        song = self._song("???", "time2time", SongVersion(name="???", alt_titles=["Time2Time", "Other"]))
        titles, families = _title_index([song])
        assert titles == set()
        assert families == {"time2time": {"", "time2time", "other"}}

    def test_a_placeholder_family_undoes_an_alias_misread_as_a_collaboration(self):
        from leaksheet.models import SongVersion
        from leaksheet.parser import _reconcile_title_misreads
        aliased = SongVersion(name="???", alt_titles=["With Ann", "Second Alias"])
        misread = SongVersion(name="???", collaboration="Ann, Second Alias")
        _reconcile_title_misreads([self._era(self._song("???", "with ann", aliased, misread))])
        assert misread.collaboration is None
        assert misread.alt_titles == ["With Ann", "Second Alias"]

    def test_a_collaboration_part_with_no_name_of_its_own_is_not_undone(self):
        from leaksheet.models import SongVersion
        from leaksheet.parser import _reconcile_title_misreads
        aliased = SongVersion(name="???", alt_titles=["With Ann"])
        real = SongVersion(name="???", collaboration="Ann, ??")
        _reconcile_title_misreads([self._era(self._song("???", "with ann", aliased, real))])
        assert real.collaboration == "Ann, ??"

    def test_split_aliases_rejoin_into_the_longest_known_title(self):
        from leaksheet.parser import _rejoin_split_aliases, _song_match_key
        titles = {_song_match_key("Alpha, Beta Gamma Delta")}
        assert _rejoin_split_aliases(["Alpha", "Beta Gamma Delta", "Extra"], titles) == [
            "Alpha, Beta Gamma Delta", "Extra",
        ]


class TestParseSheetEnvelope:
    @staticmethod
    def _parse(rows, name="Synth"):
        import tests.parse.test_wire_contract as wire
        from leaksheet.parser import parse_sheet
        return parse_sheet(wire._table(rows), name)

    def test_an_empty_table_parses_to_an_artist_with_empty_metadata(self):
        from leaksheet.models import ParseMetadata
        from leaksheet.parser import parse_sheet
        artist = parse_sheet("<table></table>", "Synth")
        assert artist.eras == []
        assert artist.parse_metadata == ParseMetadata()

    def test_a_glossary_tab_is_refused_with_its_rows_counted_as_other(self):
        artist = self._parse([["What's Available?", "Quality"], ["Era One", "A full song"], ["Era One", "A short clip"]])
        meta = artist.parse_metadata
        assert artist.eras == []
        assert (meta.total_rows, meta.other_rows, meta.song_rows, meta.skipped_rows) == (2, 2, 0, 0)

    def test_rows_above_the_header_are_notices_unless_they_name_the_artist(self):
        artist = self._parse(
            [["Synthetic Artist"], ["Read the rules first"], ["Era", "Name"], ["Era One", "Song A"]], "Synthetic Artist",
        )
        assert [n.text for n in artist.notices] == ["Read the rules first"]
        assert artist.parse_metadata.total_rows == 1

    def test_a_header_on_the_second_row_keeps_the_row_above_as_a_notice(self):
        artist = self._parse([["Read the rules first"], ["Era", "Name"], ["Era One", "Song A"]])
        assert [n.text for n in artist.notices] == ["Read the rules first"]

    def test_global_stats_are_read_from_the_footer(self):
        artist = self._parse([
            ["Era", "Name"], ["Era One", "Song A"],
            ["10 Total Links\n2 Missing Links", "5 Lossless", "7 Total Full"],
        ])
        assert artist.tracker_stats is not None


# ---------------------------------------------------------------------------
# Era detection, section separators and labels
# ---------------------------------------------------------------------------

def _row_of(*cells):
    return _misc_rows(list(cells))[0]


class TestNonEraLabel:
    @pytest.mark.parametrize("name", [
        "one two three four five six seven eight nine ten eleven",
        "x" * 81,
        "Orchard Hour:",
        "Legend",
        "Skip to Orchard",
        "Velvet Playlist",
        "22.10.2025 - Orchard",
        "999",
        "Ada Lee @adalee",
        "1/23 - Orchard",
        "Hype!!",
        "3 Leaks",
    ])
    def test_each_rule_alone_marks_a_row_that_is_no_era(self, name):
        assert parser._is_non_era_label(name) is True

    @pytest.mark.parametrize("name", [
        "one two three four five six seven eight nine ten",
        "x" * 80,
        "1000",
        "Ada Lee Roe @adaroe",
        "Hype!",
        "Orchard Hour",
    ])
    def test_a_name_just_inside_each_limit_stays_an_era(self, name):
        assert parser._is_non_era_label(name) is False


class TestLooksLikeEraName:
    def test_three_lines_are_an_announcement_and_two_are_not(self):
        assert parser._looks_like_era_name("Orchard Hour\nsecond line")
        assert not parser._looks_like_era_name("Orchard Hour\nsecond line\nthird line")

    def test_only_the_first_line_is_judged(self):
        assert not parser._looks_like_era_name("Legend\nOrchard Hour")

    def test_a_blank_cell_names_no_era(self):
        assert not parser._looks_like_era_name("  ")

    @pytest.mark.parametrize("text,expected", [
        ("Legend (a) (b)", False),  # judged on the text ahead of the first parenthesis
        ("(Orchard Hour)", True),  # a leading parenthesis is part of the name
        ("7(x)", False),  # a parenthesis at index 1 still cuts the label
    ])
    def test_the_parenthetical_suffix_is_cut_before_judging(self, text, expected):
        assert parser._looks_like_era_name(text) is expected


class TestNamesAnEra:
    @pytest.mark.parametrize("text,expected", [
        ("Orchard Hour", True),
        ("12 Full\nOrchard Hour", False),  # the first line holds the counts
        ("38 Special Sessions", True),  # a digit-leading name
        ("38 Special Sessions\n3 Full, remastered", True),  # a later line never decides
        ("2020 2021", False),  # bare numbers
        ("", False),
        ("12 Full\n3 Snippets", False),  # nothing but counts
    ])
    def test_the_first_line_decides_whether_a_cell_holds_a_name(self, text, expected):
        assert bool(parser._names_an_era(_Cell(text=text))) is expected

    def test_an_image_alone_is_a_name(self):
        assert parser._names_an_era(_Cell(text="12 Full", images=["https://example.test/a.png"]))


class TestIsEraHeader:
    def test_a_broken_stats_formula_needs_a_name_in_a_later_cell(self):
        assert parser._is_era_header(_row_of("#REF!", "Orchard Hour"))
        assert not parser._is_era_header(_row_of("#REF!", ""))
        assert not parser._is_era_header(_row_of("#REF!", "12 Full"))

    def test_a_broken_stats_formula_takes_an_image_for_a_name(self):
        assert parser._is_era_header([_Cell(text="#REF!"), _Cell(text="", images=["https://example.test/a.png"])])

    def test_a_broken_stats_formula_in_the_only_cell_is_no_header(self):
        assert not parser._is_era_header(_row_of("#REF!"))

    def test_the_name_is_read_from_the_first_line_of_a_cell(self):
        # A cell opening on a blank line has no first-line name.
        assert not parser._is_era_header([_Cell(text="#REF!"), _Cell(text="\nOrchard Hour")])
        assert not parser._is_era_header(_row_of("#REF!", "12 Full\nOrchard Hour"))

    def test_stats_with_a_name_cell_are_an_era_header(self):
        assert parser._is_era_header(_row_of("3 Full", "Orchard Hour"))
        assert not parser._is_era_header(_row_of("3 Full", "2 Snippets"))
        assert not parser._is_era_header([])


class TestSectionSeparatorRow:
    @pytest.mark.parametrize("cells", [
        ["Surfaced"],
        ["", "SURFACED"],
        ["Surfaced", "Orchard"],
        ["Collaboration with Pine Ridge", ""],
        ["Demos/Skits"],
        ["demos / skits / fakes"],
    ])
    def test_a_keyword_in_a_sparse_row_separates_sections(self, cells):
        assert parser._is_section_separator(_row_of(*cells)) is True

    @pytest.mark.parametrize("cells", [
        ["Surfaced", "Orchard", "Hour"],
        ["Demos/Orchard"],
        ["Orchard Hour"],
        [""],
    ])
    def test_other_rows_do_not(self, cells):
        assert parser._is_section_separator(_row_of(*cells)) is False


class TestSectionLabelVersion:
    ROW = _row_of("Era One", "Label")

    def test_a_bare_label_row_is_a_section_label(self):
        assert parser._is_section_label_version(SongVersion(name="Label"), self.ROW, 0)

    @pytest.mark.parametrize("field,value", [
        ("links", ["https://example.test/a"]),
        ("quality", "CD Quality"),
        ("track_length", "3:14"),
        ("file_date", "2020"),
        ("leak_date", "2021"),
        ("available_length", "Full"),
        ("featuring", "Ada"),
        ("producers", "Ben"),
        ("collaboration", "Cy"),
    ])
    def test_any_one_song_field_makes_it_a_song(self, field, value):
        assert not parser._is_section_label_version(SongVersion(name="Label", **{field: value}), self.ROW, 0)

    def test_notes_past_twenty_characters_make_it_a_song(self):
        assert parser._is_section_label_version(SongVersion(name="Label", notes="x" * 20), self.ROW, 0)
        assert not parser._is_section_label_version(SongVersion(name="Label", notes="x" * 21), self.ROW, 0)


class TestDynamicSectionLabel:
    @staticmethod
    def _label(*cells, col_map=None):
        return parser._is_dynamic_section_label(_row_of(*cells), col_map or {})

    def test_one_or_two_filled_cells_hold_a_label_and_three_do_not(self):
        assert self._label("", "Orchard Mixes") == "Orchard Mixes"
        assert self._label("a", "b", "Orchard Mixes") is None
        assert self._label("", "") is None

    def test_the_longest_cell_is_the_label(self):
        assert self._label("Orchard Mixes", "x") == "Orchard Mixes"
        assert self._label("x", "Orchard Mixes") == "Orchard Mixes"

    @pytest.mark.parametrize("text", [
        "Full LQs\nnote: check the other tab",
        "Full LQs\nNote: check the other tab",
        "Full LQs\n(note: check the other tab)",
    ])
    def test_note_lines_under_a_label_are_annotations(self, text):
        assert self._label("", text) == "Full LQs"

    def test_another_second_line_is_no_label(self):
        assert self._label("", "Full LQs\nthe second half") is None

    def test_a_label_may_run_to_sixty_characters(self):
        assert self._label("", "x" * 60) == "x" * 60
        assert self._label("", "x" * 61) is None


class TestSubEraHeading:
    RANGE = "(2001) (Recording begins)"

    @classmethod
    def _heading(cls, *cells, col_map=None):
        return parser._sub_era_heading(_row_of(*cells), col_map or {})

    def test_a_two_line_label_beside_a_range_is_a_heading(self):
        assert self._heading("Orchard Sessions\nCut Reels", self.RANGE) == (
            ["Orchard Sessions", "Cut Reels"], self.RANGE
        )

    def test_a_third_filled_cell_is_no_heading(self):
        assert self._heading("Orchard Sessions\nCut Reels", self.RANGE, "extra") is None

    def test_a_link_makes_it_a_song_row(self):
        row = [_Cell(text="Orchard Sessions\nCut Reels", links=["https://example.test/a"]), _Cell(text=self.RANGE)]
        assert parser._sub_era_heading(row, {}) is None

    def test_each_label_line_may_run_to_sixty_characters(self):
        assert self._heading("a" * 60 + "\nCut Reels", self.RANGE) is not None
        assert self._heading("a" * 61 + "\nCut Reels", self.RANGE) is None

    def test_a_label_in_a_data_column_is_no_heading(self):
        assert self._heading("Orchard Sessions\nCut Reels", self.RANGE, col_map={"quality": 0}) is None


class TestCollabStubMatch:
    @pytest.mark.parametrize("stub,other,expected", [
        ("Collaboration with Pine Ridge", "PR Collab", True),
        ("COLLABORATION WITH Pine Ridge", "pr COLLAB ", True),
        ("Collaboration with Pine Ridge", "PR Remix", False),
        ("Pine Ridge", "PR Collab", False),
    ])
    def test_a_collaboration_stub_matches_an_abbreviated_collab_name(self, stub, other, expected):
        assert parser._is_collab_stub_match(stub, other) is expected


class TestSectionLabelText:
    @pytest.mark.parametrize("text", ["<- not at all available", "- see the notes", "* new", "Notes.", "Notes:", "x" * 41])
    def test_an_instruction_line_is_no_section_label(self, text):
        assert parser._looks_like_section_label(text) is False

    @pytest.mark.parametrize("text", ["Instrumentals", "x" * 40, "Orchard - Demos", "Orchard Notes"])
    def test_a_short_name_is_a_section_label(self, text):
        assert parser._looks_like_section_label(text) is True


# ---------------------------------------------------------------------------
# Era names, keys, merging and header fields
# ---------------------------------------------------------------------------

def _era(name, songs=0, **kw):
    return Era(
        name=name,
        sections=[Section(songs=[Song(base_name=f"s{i}", versions=[SongVersion(name=f"s{i}")]) for i in range(songs)])],
        **kw,
    )


class TestEraNamesAreRelated:
    @pytest.mark.parametrize("a,b", [
        ("Orchard Hour", "orchard hour"),
        ("Sky Lines Deluxe", "Sky"),
        ("Sky", "Sky Lines Deluxe"),
        ("Tape Phase 1", "Tape P1"),
        ("Tape One", "Tape Two"),
    ])
    def test_equal_prefix_and_shared_first_word_names_are_related(self, a, b):
        assert parser._era_names_are_related(a, b) is True

    @pytest.mark.parametrize("a,b", [
        ("", ""),
        ("", "Orchard"),
        ("Orchard", ""),
        ("Orchard", "Velvet Atlas"),
        ("Orchard Hour", "Orchardist"),
        ("Sky Lines", "Sky Dust"),  # a three-letter first word is too thin to relate
    ])
    def test_other_names_are_not(self, a, b):
        assert parser._era_names_are_related(a, b) is False


class TestTransferEraMetadata:
    def test_a_target_missing_fields_takes_them_from_the_source(self):
        source = Era(
            name="Orchard", description="desc", art_url="https://example.test/a.png", alt_names=["Alt"],
            timeline=[TimelineEvent(date="2001", event="e")], stats_raw="3 Full",
            stats=parser.parse_era_stats("3 Full"),
        )
        target = Era(name="Orchard", alt_names=["Alt", "Other"])
        parser._transfer_era_metadata(source, target)
        assert (target.description, target.art_url, target.stats_raw) == ("desc", "https://example.test/a.png", "3 Full")
        assert target.timeline == source.timeline
        assert target.stats == source.stats
        assert target.alt_names == ["Alt", "Other"]

    def test_a_target_keeps_the_fields_it_has(self):
        source = Era(
            name="Orchard", description="source", art_url="https://example.test/a.png", alt_names=["New"],
            timeline=[TimelineEvent(date="2001", event="e")], stats_raw="3 Full",
            stats=parser.parse_era_stats("3 Full"),
        )
        own_timeline = [TimelineEvent(date="2002", event="own")]
        target = Era(
            name="Orchard", description="own", art_url="https://example.test/own.png", timeline=own_timeline,
            stats_raw="9 Full", stats=parser.parse_era_stats("9 Full"),
        )
        parser._transfer_era_metadata(source, target)
        assert (target.description, target.art_url, target.stats_raw) == ("own", "https://example.test/own.png", "9 Full")
        assert target.timeline == own_timeline
        assert target.stats == parser.parse_era_stats("9 Full")
        assert target.alt_names == ["New"]

    @pytest.mark.parametrize("source,target,expected", [
        ("Orchard Hour Deluxe", "Orchard", "Orchard Hour Deluxe"),
        ("Orchard", "Orchard Hour", "Orchard Hour"),
        ("Aaaaaa", "Bbbbbb", "Bbbbbb"),
        ("Orchard Hour [V10]", "Orchard [V1]", "Orchard [V1]"),
        ("Orchard Hour Deluxe", "Orchard [V1]", "Orchard Hour Deluxe"),
        ("Orchard [V1](Extended cut)", "Orchard [V1]", "Orchard [V1](Extended cut)"),
    ])
    def test_the_fuller_name_wins_unless_the_versions_differ(self, source, target, expected):
        into = Era(name=target)
        parser._transfer_era_metadata(Era(name=source), into)
        assert into.name == expected


class TestMergeStubEras:
    def test_a_stub_hands_its_metadata_to_the_related_era_after_it(self):
        stub, real = _era("Orchard Hour Deluxe", description="stub text"), _era("Orchard", songs=1)
        assert parser._merge_stubs_forward([stub, real]) == [real]
        assert (real.name, real.description) == ("Orchard Hour Deluxe", "stub text")

    def test_the_stub_merges_into_the_era_right_after_it(self):
        other, stub, real = _era("Velvet Atlas", songs=1), _era("Orchard Hour"), _era("Orchard", songs=1)
        assert parser._merge_stubs_forward([other, stub, real]) == [other, real]
        assert other.name == "Velvet Atlas"

    def test_a_collaboration_stub_merges_into_an_abbreviated_collab_era(self):
        stub, real = _era("Collaboration with Pine Ridge"), _era("PR Collab", songs=1)
        assert parser._merge_stubs_forward([stub, real]) == [real]

    def test_a_stub_stays_without_a_related_era_with_songs_after_it(self):
        trailing = _era("Orchard Hour")
        eras = [_era("Orchard", songs=1), trailing]
        assert parser._merge_stubs_forward(eras) == eras
        eras = [_era("Orchard Hour"), _era("Orchard")]
        assert parser._merge_stubs_forward(eras) == eras
        eras = [_era("Orchard Hour"), _era("Velvet Atlas", songs=1)]
        assert parser._merge_stubs_forward(eras) == eras

    def test_a_nameless_stub_is_not_merged_into_a_nameless_era_with_songs(self):
        # Pins malformed input: an empty name has no key to match on.
        eras = [_era("", description="stub text"), _era("", songs=1)]
        assert parser._merge_tagged_stubs(eras) == eras


class TestConsolidateGroupLabels:
    @staticmethod
    def _section(name, songs=0):
        return Section(name=name, songs=[Song(base_name=f"s{i}", versions=[SongVersion(name=f"s{i}")]) for i in range(songs)])

    def test_a_lone_section_is_left_as_it_is(self):
        era = Era(name="Orchard", sections=[self._section("Orchard Mixes")])
        parser._consolidate_group_labels(era)
        assert [s.name for s in era.sections] == ["Orchard Mixes"]

    def test_a_songless_label_groups_the_sections_after_it(self):
        era = Era(name="Orchard", sections=[
            self._section("Surfaced", songs=1), self._section("Orchard Mixes"), self._section("Demos", songs=1),
        ])
        parser._consolidate_group_labels(era)
        assert [(s.name, s.group) for s in era.sections] == [("Surfaced", None), ("Demos", "Orchard Mixes")]

    def test_two_sections_are_enough_to_group(self):
        era = Era(name="Orchard", sections=[self._section("Orchard Mixes"), self._section("Demos", songs=1)])
        parser._consolidate_group_labels(era)
        assert [(s.name, s.group) for s in era.sections] == [("Demos", "Orchard Mixes")]

    def test_an_empty_standard_section_is_dropped_and_labels_nothing(self):
        era = Era(name="Orchard", sections=[self._section("Unavailable"), self._section("Demos", songs=1)])
        parser._consolidate_group_labels(era)
        assert [(s.name, s.group) for s in era.sections] == [("Demos", None)]


class TestEraMatchKeyEdges:
    @pytest.mark.parametrize("name,key", [
        ("Orchard Hour (a) (b)", "orchard hour"),
        ("A(b)", "a"),
        ("(Alpha) (Beta)", "alpha"),
        ("()", ""),  # pins malformed input: an empty parenthetical leaves no key
        ("Lantern*", "lantern"),
        ("Orchard Hour *", "orchard hour"),
        ("Orchard X", "orchard x"),
    ])
    def test_the_key_cuts_at_the_first_parenthesis_and_drops_a_trailing_star(self, name, key):
        assert _era_match_key(name) == key


class TestEraTagKey:
    @pytest.mark.parametrize("name,expected", [
        ("Moon Tape [V2]", "moon tape [v2]"),
        ("Moon Tape [V2]\nNinth Edition", "moon tape [v2]"),
        ("Moon Tape [V1] [Alt]", "moon tape [v1] [alt]"),
        ("Moon Tape", ""),
        ("[V2]", ""),
    ])
    def test_the_key_is_the_stripped_name_plus_each_lowercased_tag(self, name, expected):
        assert parser._era_tag_key(name) == expected


class TestFuzzyEraMatchAcronym:
    ERA = _era("x")

    def test_an_acronym_names_an_era_with_its_spaces_ignored(self):
        by_key = {"reach for the moon high for": self.ERA}
        assert parser._fuzzy_era_match("rftmhf", by_key) is self.ERA
        assert parser._fuzzy_era_match("rftm hf", by_key) is self.ERA

    def test_an_acronym_of_three_letters_is_enough(self):
        assert parser._fuzzy_era_match("bbw", {"big bad wolf": self.ERA}) is self.ERA


class TestRegisterEraKeys:
    def test_an_era_is_filed_under_its_stripped_full_and_alt_name_keys(self):
        era = Era(name="Orchard Hour (Deluxe)", alt_names=["Working Title"])
        by_key, fallback = {}, {}
        parser._register_era_keys(era, era.name, by_key, fallback)
        assert by_key == {"orchard hour": era, "orchard hour (deluxe)": era, "working title": era}
        assert fallback == {}

    def test_an_alias_list_and_slash_parts_go_to_the_fallback_keys(self):
        era = Era(name="Orchard / Velvet", alt_names=["Moon Walk, Sun Rise"])
        by_key, fallback = {}, {}
        parser._register_era_keys(era, era.name, by_key, fallback)
        assert set(fallback) == {"moon walk", "sun rise", "orchard", "velvet"}


class TestEraOwnKeys:
    def test_the_keys_hold_the_stripped_and_the_lowercased_full_name(self):
        assert parser._era_own_keys(Era(name="Orchard Hour (Deluxe)")) == {"orchard hour", "orchard hour (deluxe)"}


class TestEraHeaderExtras:
    def test_producers_are_read_from_a_highlighted_cell_and_the_longest_text_describes(self):
        row = _row_of("", "", "", "Highlighted Producers:\n- Ada\n- ???\n- Ben", "short note", "a much longer descriptive note")
        assert parser._era_header_extras(row, None, 2) == (None, ["Ada", "Ben"], "a much longer descriptive note")

    @pytest.mark.parametrize("text", ["Producer credits are unknown", "Highlighted rows are in green"])
    def test_a_cell_naming_only_one_of_the_words_is_a_description(self, text):
        assert parser._era_header_extras(_row_of("", "", "", text), None, 2) == (None, [], text)

    def test_a_cell_image_stands_in_when_the_era_has_no_art(self):
        row = [_Cell(), _Cell(), _Cell(), _Cell(text="note", images=["https://example.test/a.png"])]
        assert parser._era_header_extras(row, None, 2)[0] == "https://example.test/a.png"
        assert parser._era_header_extras(row, "https://example.test/own.png", 2)[0] == "https://example.test/own.png"


class TestEraHeaderNames:
    @pytest.mark.parametrize("full,expected", [
        ("Orchard Hour", ("Orchard Hour", [], False)),
        ("", ("", [], True)),
        ("(Working Title)", ("", ["Working Title"], True)),
        ("(Working Title)\n(Working Title)", ("", ["Working Title"], True)),
        ("(Working Title)\n(Other)", ("", ["Working Title", "Other"], True)),
    ])
    def test_the_first_line_names_the_era_and_later_lines_alias_it(self, full, expected):
        assert parser._era_header_names(full) == expected


class TestParseEraHeaderRow:
    IMG = "https://example.test/cover.png"

    def test_the_name_and_notes_come_from_the_columns_the_map_names(self):
        row = _row_of("3 Full\n2 Snippet(s)", "wrong", "junk", "Orchard Hour", "(2001) (Recording begins)")
        era, backfill = parser._parse_era_header_row(row, {"name": 3, "notes": 4})
        assert (era.name, backfill) == ("Orchard Hour", False)
        assert era.timeline == [TimelineEvent(date="2001", event="Recording begins")]
        assert era.stats_raw == "3 Full\n2 Snippet(s)"
        assert era.stats == parser.parse_era_stats("3 Full\n2 Snippet(s)")
        assert era.sections == [Section()]

    def test_without_map_entries_the_name_is_the_second_column_and_notes_the_third(self):
        row = _row_of("3 Full", "Orchard Hour", "(2001) (Recording begins)", "(2002) (Other)")
        era, _ = parser._parse_era_header_row(row, {})
        assert era.name == "Orchard Hour"
        assert [e.date for e in era.timeline] == ["2001"]

    def test_a_row_without_stats_has_none(self):
        era, _ = parser._parse_era_header_row(_row_of("", "Orchard Hour"), {})
        assert (era.stats_raw, era.stats) == (None, None)

    def test_a_name_cell_image_is_the_cover_when_text_names_the_era(self):
        row = [_Cell("3 Full"), _Cell("Orchard Hour", images=[self.IMG, "https://example.test/second.png"])]
        assert parser._parse_era_header_row(row, {})[0].art_url == self.IMG

    def test_a_parenthesised_name_with_an_image_is_a_title_not_a_cover(self):
        row = [_Cell("3 Full"), _Cell("(Working Title)", images=[self.IMG])]
        era, backfill = parser._parse_era_header_row(row, {})
        assert (era.art_url, era.alt_names, backfill) == (None, ["Working Title"], True)

    def test_highlighted_producers_after_the_notes_column_are_kept(self):
        row = _row_of("3 Full", "Orchard Hour", "", "Highlighted Producers:\n- Ada")
        assert parser._parse_era_header_row(row, {})[0].highlighted_producers == ["Ada"]


class TestAbsolutizeEraArt:
    def test_a_relative_cover_resolves_and_an_absolute_one_is_left_exactly_alone(self):
        relative = Era(name="a", art_url="/assets/c.png")
        absolute = Era(name="b", art_url="https://cdn.example.test/c.png")
        parser._absolutize_era_art([relative, absolute], "https://tracker.example.test/sheet")
        assert relative.art_url == "https://tracker.example.test/assets/c.png"
        assert absolute.art_url == "https://cdn.example.test/c.png"


    def test_a_protocol_relative_cover_resolves_to_https(self):
        era = Era(name="a", art_url="//cdn.example.test/c.png")
        parser._absolutize_era_art([era], "https://tracker.example.test/sheet")
        assert era.art_url == "https://cdn.example.test/c.png"

    def test_the_art_tab_collector_resolves_every_url_shape_the_same_way(self):
        shapes = {
            "/p/a.png": "https://tab.example/p/a.png",
            "//cdn.example/a.png": "https://cdn.example/a.png",
            "https://img.example/a.png": "https://img.example/a.png",
        }
        for url, want in shapes.items():
            collector = parser._ArtCollector(None, None)
            collector.add([_Cell(text="Moon Tape"), _Cell(images=[url])])
            assert dict(collector.result("https://tab.example/x")) == {"moon tape": want}
            era = Era(name="a", art_url=url)
            parser._absolutize_era_art([era], "https://tab.example/x")
            assert era.art_url == want


class TestResolveRowEra:
    @staticmethod
    def _resolve(row_era, current, eras=(), by_key=None, fallback=None):
        return parser._resolve_row_era(row_era, current, list(eras), by_key or {}, fallback or {}, {}, parser._TagIndex())

    def test_the_current_eras_own_name_stays_current(self):
        current = _era("Orchard Hour")
        assert self._resolve("Orchard Hour", current) == (current, False, False)

    def test_a_tagged_row_hops_to_the_sibling_that_carries_its_tag(self):
        first, second = _era("Orchard [V1]"), _era("Orchard [V2]")
        resolved = self._resolve("Orchard [V2]", first, [first, second])
        assert resolved[0] is second
        assert resolved[1:] == (False, True)

    def test_the_current_eras_stripped_key_stays_current(self):
        current = _era("Orchard Hour")
        assert self._resolve("Orchard Hour (Deluxe)", current) == (current, False, False)

    def test_a_registered_full_key_resolves_without_a_fuzzy_match(self):
        other = _era("Orchard Hour (Deluxe)")
        resolved = self._resolve("Orchard Hour (Deluxe)", _era("Velvet Atlas"), by_key={"orchard hour (deluxe)": other})
        assert resolved[0] is other
        assert resolved[1:] == (False, False)


class TestFuzzyRowEra:
    def test_a_positional_hit_on_the_current_era_is_registered_for_the_rows_that_follow(self):
        current, fallback = _era("Orchard Hour"), {}
        resolved = parser._fuzzy_row_era("orchard hour deluxe", "orchard hour deluxe", current, {}, fallback)
        assert resolved == (current, True, False)
        assert fallback == {"orchard hour deluxe": current}

    def test_a_hit_among_all_eras_and_a_miss(self):
        era = _era("Orchard Hour")
        assert parser._fuzzy_row_era("orchard hour deluxe", "x", None, {"orchard hour": era}, {}) == (era, True, False)
        assert parser._fuzzy_row_era("velvet atlas", "x", None, {"orchard hour": era}, {}) == (None, False, False)


class TestLookaheadEraTag:
    @staticmethod
    def _tag(*rows):
        return parser._lookahead_era_tag(_misc_rows(*rows), 0, 0)

    def test_the_first_era_value_below_the_heading_gives_the_tag(self):
        assert self._tag(["", "h"], ["", ""], ["Surfaced", ""], ["Orchard [V2]", "Song"]) == "orchard [v2]"

    def test_an_era_header_below_the_heading_ends_the_look(self):
        assert self._tag(["", "h"], ["3 Full", "Orchard Hour"], ["Orchard [V2]", "Song"]) is None

    def test_a_row_of_up_to_three_filled_cells_is_skipped_and_a_longer_one_ends_the_look(self):
        assert self._tag(["", "h"], ["", "a", "b"], ["Orchard [V2]"]) == "orchard [v2]"
        assert self._tag(["", "h"], ["", "a", "b", "c"], ["Orchard [V2]"]) == "orchard [v2]"
        assert self._tag(["", "h"], ["", "a", "b", "c", "d"], ["Orchard [V2]"]) is None


class TestHeadsTaggedEraColumn:
    CURRENT = _era("Velvet Atlas")

    def _heads(self, rows, col_map):
        return parser._heads_tagged_era("Orchard [V2]", _misc_rows(*rows), 0, col_map, self.CURRENT, set())

    def test_the_era_column_comes_from_the_map(self):
        assert self._heads([["", "Orchard [V2]", ""], ["x", "Song", "Orchard [V2]"]], {"era": 2}) is True

    def test_the_era_column_defaults_to_the_first(self):
        assert self._heads([["", "Orchard [V2]"], ["Orchard [V2]", "Song"]], {"name": 1}) is True


class TestStatsLessEra:
    def test_the_timeline_comes_from_notes_and_else_from_the_name_cell(self):
        both = _row_of("", "(2002) (Name event)", "(2001) (Notes event)")
        assert [e.date for e in parser._stats_less_era(both, "Orchard", {}).timeline] == ["2001"]
        name_only = _row_of("", "(2002) (Name event)", "")
        assert [e.date for e in parser._stats_less_era(name_only, "Orchard", {}).timeline] == ["2002"]

    def test_the_notes_column_comes_from_the_map(self):
        row = _row_of("", "Name", "(1999) (Junk)", "(2001) (Notes event)")
        assert [e.date for e in parser._stats_less_era(row, "Orchard", {"notes": 3}).timeline] == ["2001"]

    def test_the_notes_column_defaults_to_the_third(self):
        row = _row_of("", "Name", "(2001) (Notes event)", "(1999) (Junk)")
        assert [e.date for e in parser._stats_less_era(row, "Orchard", {}).timeline] == ["2001"]

    def test_the_name_column_comes_from_the_map_when_notes_are_empty(self):
        row = _row_of("", "(1999) (Junk)", "", "(2001) (Name event)")
        assert [e.date for e in parser._stats_less_era(row, "Orchard", {"name": 3}).timeline] == ["2001"]

    def test_the_era_takes_the_name_the_first_image_and_one_section(self):
        row = [_Cell(), _Cell(text="n", images=["https://example.test/a.png"])]
        era = parser._stats_less_era(row, "Orchard", {})
        assert (era.name, era.art_url, era.sections) == ("Orchard", "https://example.test/a.png", [Section()])


# ---------------------------------------------------------------------------
# The sheet walk: era headers, separators and unclaimed era values
# ---------------------------------------------------------------------------

_WALK_COLS = {"era": 0, "name": 1, "notes": 2}


def _open_walk(*rows):
    """A walk with one stats header era open and its tab in not-flat mode."""
    return _walk(["h"], ["3 Full", "Orchard Hour"], *rows, col_map=_WALK_COLS)


class TestSheetWalkEraRows:
    def test_an_era_header_ends_a_footer(self):
        walk = _open_walk()
        walk.in_footer = True
        assert walk._era_header(_row_of("3 Full", "Velvet Atlas")) is True
        assert walk.in_footer is False

    def test_a_separator_makes_one_section_and_is_consumed_even_with_no_era_open(self):
        walk = _open_walk(["", "Surfaced"])
        assert [s.name for s in walk.eras[0].sections] == ["", "Surfaced"]
        bare = _walk(["h"], col_map=_WALK_COLS)
        assert bare._section_separator(_row_of("", "Surfaced")) is True
        assert bare.eras == []

    def test_an_era_value_on_the_open_eras_own_key_joins_it_without_song_data(self):
        walk = _open_walk()
        current = walk.eras[0]
        walk._unknown_era_under_current(_row_of("ORCHARD HOUR", "Song A"), "ORCHARD HOUR", current)
        assert len(walk.eras) == 1
        assert [s.base_name for s in current.songs] == ["Song A"]

    def test_a_song_under_a_label_that_is_no_era_name_joins_the_open_era(self):
        walk = _open_walk()
        walk._unknown_era_under_current(_row_of("Legend", "Song A"), "Legend", walk.eras[0])
        assert len(walk.eras) == 1
        assert [s.base_name for s in walk.eras[0].songs] == ["Song A"]

    def test_an_era_like_value_with_no_song_is_a_section_up_to_two_cells_and_an_era_at_three(self):
        walk = _open_walk()
        current = walk.eras[0]
        walk._unknown_era_under_current(_row_of("Velvet Atlas", "", "note"), "Velvet Atlas", current)
        assert [s.name for s in current.sections] == ["", "Velvet Atlas"]
        assert len(walk.eras) == 1
        walk._unknown_era_under_current(_row_of("Velvet Atlas", "", "note", "extra"), "Velvet Atlas", current)
        assert [e.name for e in walk.eras] == ["Orchard Hour", "Velvet Atlas"]

    def test_a_two_character_value_with_no_song_data_opens_an_era_and_one_character_is_a_typo(self):
        walk = _open_walk()
        current = walk.eras[0]
        walk._plausible_new_era("x", SongVersion(name="Song A"), current)
        assert [s.name for s in current.sections] == ["", "Song A"]
        walk._plausible_new_era("Ab", SongVersion(name="Song B"), current)
        assert [e.name for e in walk.eras] == ["Orchard Hour", "Ab"]


class TestSheetWalkStatsLessHeader:
    A, B, D = "https://example.test/a.png", "https://example.test/b.png", "https://example.test/d.png"

    def _header(self, cells, col_map, heads_tagged=False):
        walk = _walk(["h"], col_map=col_map)
        walk._stats_less_header(_row_of(*cells), "Orchard Hour (2001)", "Orchard Hour", heads_tagged)
        return walk

    def _cells(self):
        return [
            _Cell(images=[self.A]), _Cell(images=[self.B]), _Cell(text="the notes"),
            _Cell(text="Orchard Hour", images=[self.D]),
        ]

    def test_the_era_art_prefers_the_image_in_the_name_column_the_map_names(self):
        era = self._header(self._cells(), {"name": 3, "notes": 2}).eras[0]
        assert era.art_url == self.D

    def test_the_name_column_defaults_to_the_second(self):
        era = self._header(self._cells(), {"notes": 2}).eras[0]
        assert era.art_url == self.B

    def test_the_description_comes_from_the_notes_column_the_map_names(self):
        cells = ["", "Orchard Hour", "wrong", "the notes"]
        assert self._header(cells, {"name": 1, "notes": 3}).eras[0].description == "the notes"

    def test_the_notes_column_defaults_to_the_third(self):
        cells = ["", "Orchard Hour", "the notes", "wrong"]
        assert self._header(cells, {"name": 1}).eras[0].description == "the notes"

    def test_a_header_without_notes_has_no_description_and_one_section(self):
        era = self._header(["", "Orchard Hour", ""], {"name": 1, "notes": 2}).eras[0]
        assert era.description is None
        assert era.sections == [Section()]

    def test_a_tagged_heading_aliases_the_era_in_the_fallback_keys_only(self):
        tagged = self._header(["", "Orchard Hour"], {"name": 1}, heads_tagged=True)
        assert "orchard hour" in tagged.era_by_key_fallback and "orchard hour" not in tagged.era_by_key
        plain = self._header(["", "Orchard Hour"], {"name": 1})
        assert "orchard hour" in plain.era_by_key


class TestSheetWalkSectionOrSpill:
    def test_a_lone_parenthesised_timeline_row_continues_the_timeline(self):
        walk = _open_walk()
        assert walk._section_or_spill(_row_of("", "", "(2001) (More events)")) is True
        assert [e.date for e in walk.eras[0].timeline] == ["2001"]

    def test_a_timeline_text_beside_another_cell_is_not_a_spill(self):
        walk = _open_walk()
        walk._section_or_spill(_row_of("(2001) (More events)", "x"))
        assert walk.eras[0].timeline == []

    def test_a_label_in_the_notes_column_is_a_section(self):
        walk = _open_walk()
        assert walk._section_or_spill(_row_of("", "", "Orchard Mixes")) is True
        assert [s.name for s in walk.eras[0].sections] == ["", "Orchard Mixes"]

    def test_a_tab_without_era_headers_reads_no_sub_era_heading(self):
        walk = _walk(["h"], ["Era One", "Song A"], col_map=_WALK_COLS)
        assert walk.flat_era_mode
        walk._section_or_spill(_row_of("", "Cut Reels\nSurfaced Cuts", "(2001) (Recording begins)"))
        assert "Cut Reels" not in [s.name for s in walk.eras[0].sections]


# ---------------------------------------------------------------------------
# Era names across a tracker, cover art and version order
# ---------------------------------------------------------------------------

class TestDisambiguateEraNames:
    def test_duplicate_names_get_counted_suffixes(self):
        eras = [_era("Orchard"), _era("Orchard"), _era("Orchard")]
        assert [e.name for e in parser._disambiguate_era_names(eras)] == ["Orchard", "Orchard (2)", "Orchard (3)"]

    def test_an_era_whose_name_is_already_unique_is_not_copied(self):
        eras = [_era("Orchard"), _era("Velvet Atlas")]
        out = parser._disambiguate_era_names(eras)
        assert out[0] is eras[0] and out[1] is eras[1]


class TestDerivedEraNames:
    def test_a_named_era_derives_no_name(self):
        named = Era(name="Orchard", description="Glass Garden is the debut album by SynthWave.")
        assert parser._derived_era_names([named]) == [None]


    @pytest.mark.parametrize("placeholder", sorted(parser._PLACEHOLDER_BASE_NAMES) + ["Unknown", "TBA", "???"])
    def test_a_placeholder_is_not_an_era_name(self, placeholder):
        from_description = Era(name="", description=f"{placeholder} is the debut album by SynthWave.")
        from_timeline = Era(name="", timeline=[TimelineEvent(date="2001", event=f"{placeholder} is released")])
        assert parser._derived_era_names([from_description, from_timeline]) == [None, None]


class TestSortEraVersions:
    def test_each_multi_version_song_sorts_and_untagged_versions_keep_sheet_order(self):
        def version(name, tag):
            return SongVersion(name=name, version_tag=tag)

        era = Era(name="Orchard", sections=[Section(songs=[
            Song(base_name="alone", versions=[version("only", "V2")]),
            Song(base_name="pair", versions=[version("second", "V2"), version("first", "V1")]),
            Song(base_name="many", versions=[
                version("v2", "V2"), version("plain-1", None), version("v1", "V1"), version("plain-2", None),
            ]),
        ])])
        parser._sort_era_versions(era)
        songs = era.sections[0].songs
        assert [v.name for v in songs[1].versions] == ["first", "second"]
        assert [v.name for v in songs[2].versions] == ["v1", "v2", "plain-1", "plain-2"]


class TestArtHeaderColumnCells:
    def test_a_trailing_colon_and_repeated_spaces_do_not_hide_a_header(self):
        assert parser._art_header_columns(_row_of("Name", "Era:", "Project   Type")) == (1, 2)

    def test_the_first_era_header_wins_and_a_name_cell_is_no_era_header(self):
        assert parser._art_header_columns(_row_of("Name", "Era", "Album")) == (1, None)


class TestArtCollectorEraName:
    def test_an_image_row_without_any_text_files_nothing_when_there_is_no_era_column(self):
        collector = parser._ArtCollector(None, None)
        collector.add([_Cell(text="", images=["https://example.test/a.png"])])
        assert collector.era_info == {}


class TestEraArtCandidate:
    URL = "https://example.test/a.png"

    def test_a_plain_dict_without_synthetic_keys_resolves_a_versioned_era_by_its_stripped_key(self):
        art = {"orchard hour": self.URL}
        assert parser._era_art_candidate(Era(name="Orchard Hour [V2]"), art) == self.URL
        assert parser._era_art_candidate(Era(name="Velvet Atlas [V2]"), art) is None

    def test_an_alias_is_tried_when_the_name_finds_nothing(self):
        art = {"orchard hour": self.URL}
        assert parser._era_art_candidate(Era(name="Velvet Atlas", alt_names=["Orchard Hour"]), art) == self.URL

    def test_a_synthetic_key_never_stands_in_for_a_versioned_era(self):
        art = parser.ArtMap({"orchard hour": self.URL})
        art.synthetic.add("orchard hour")
        assert parser._era_art_candidate(Era(name="Orchard Hour [V2]"), art) is None
        assert parser._era_art_candidate(Era(name="Orchard Hour"), art) == self.URL

    def test_an_alias_is_tried_after_a_synthetic_key_is_refused_for_the_name(self):
        art = parser.ArtMap({"orchard hour": self.URL, "velvet atlas": "https://example.test/b.png"})
        art.synthetic.add("orchard hour")
        era = Era(name="Orchard Hour [V2]", alt_names=["Velvet Atlas"])
        assert parser._era_art_candidate(era, art) == "https://example.test/b.png"

    def test_a_real_key_stands_in_for_a_versioned_era(self):
        art = parser.ArtMap({"orchard hour": self.URL})
        assert parser._era_art_candidate(Era(name="Orchard Hour [V2]"), art) == self.URL


class TestHeaderLabel:
    def test_the_label_is_the_first_line_cut_at_the_first_parenthesis_and_capped(self):
        label = parser._header_label
        assert label(_Cell(text=" Alpha \nBeta")) == "Alpha"
        assert label(_Cell(text="Notes (a) (b)")) == "Notes"
        assert label(_Cell(text="x(links)")) == "x"
        assert label(_Cell(text="(links)")) == "(links)"  # nothing precedes the parenthesis: kept whole
        assert label(_Cell(text="a" * 61)) == "a" * 60


class TestDroppedColumnKeys:
    def test_an_unmapped_header_is_judged_after_its_whitespace_and_trailing_colon_are_normalised(self):
        header = [_Cell(text="Name"), _Cell(text="Notes"), _Cell(text="Notes:"), _Cell(text="Leak Date"),
                  _Cell(text="Leak   Date")]
        unknown, duplicate = parser.detect_dropped_columns(header, detect_columns(header))
        assert unknown == []
        assert duplicate == ["Notes:", "Leak   Date"]


class TestIsAlertLine:
    @pytest.mark.parametrize("line", [
        "the server is down fix soon",  # a head with its tail after it
        "we are working on it soon",
        "this is broken",
    ])
    def test_alert(self, line):
        assert parser._is_alert_line(line) is True

    @pytest.mark.parametrize("line", ["a plain note", "soon we fix", "fix it"])
    def test_not_alert(self, line):
        assert parser._is_alert_line(line) is False


class TestNoticeCollector:
    def test_a_notice_keeps_its_link_kind_and_unwrapped_text(self):
        c = parser._NoticeCollector()
        c.add("(Orchard Hour notes)", "https://example.test/a")
        c.add("  the server is down fix soon  ")
        assert [(n.text, n.link, n.kind) for n in c.notices] == [
            ("Orchard Hour notes", "https://example.test/a", "info"),
            ("the server is down fix soon", None, "alert"),
        ]

    def test_text_under_ten_characters_and_case_insensitive_repeats_are_dropped(self):
        c = parser._NoticeCollector()
        for text in ("123456789", "1234567890", "Same Notice Here", "same notice here", "SAME NOTICE HERE"):
            c.add(text)
        assert [n.text for n in c.notices] == ["1234567890", "Same Notice Here"]

    def test_the_alert_check_is_per_line(self):
        c = parser._NoticeCollector()
        c.add("this is down for now\nplease fix this later")
        assert c.notices[0].kind == "info"


class TestExtractHeaderNotices:
    def test_each_header_line_is_a_notice_with_the_link_of_its_own_line(self):
        cell = _Cell(text="Name\nFirst notice line\nSecond notice line", links=["https://example.test/b"],
                     link_lines=[2])
        notices = parser._extract_header_notices([cell], [], "")
        assert [(n.text, n.link) for n in notices] == [
            ("First notice line", None), ("Second notice line", "https://example.test/b")]

    def test_a_pre_header_cell_naming_the_artist_is_skipped_whatever_its_case(self):
        rows = _misc_rows(["Orchard Hour Band", "Another pre-header note"])
        notices = parser._extract_header_notices([], rows, "Orchard Hour Band")
        assert [n.text for n in notices] == ["Another pre-header note"]

    def test_a_pre_header_cell_is_split_into_lines_with_per_line_links(self):
        cell = _Cell(text="First pre-header line\nSecond pre-header line", links=["https://example.test/c"],
                     link_lines=[1])
        notices = parser._extract_header_notices([], [[cell]], "x")
        assert [(n.text, n.link) for n in notices] == [
            ("First pre-header line", None), ("Second pre-header line", "https://example.test/c")]

    def test_a_short_tracker_title_is_skipped_but_other_short_text_and_a_long_title_are_not(self):
        at_39 = "Orchard Hour Archive Tracker Notes Here"
        at_40 = at_39 + "!"
        assert (len(at_39), len(at_40)) == (39, 40)
        for text, kept in [("Orchard Hour Tracker", False), ("Please read the rules first", True),
                           (at_39, False), (at_40, True)]:
            got = parser._extract_header_notices([], _misc_rows([text]), "x")
            assert [n.text for n in got] == ([text] if kept else []), text


class TestIsContactLine:
    @pytest.mark.parametrize(("line", "expected"), [
        ("@orchard a b c", True),  # a handle on a line of at most four words
        ("@orchard a b c d", False),
        ("pillows.su", True),
        ("Example.COM", True),
        ("see file.xyz", False),  # a dotted word without a contact TLD
        ("no dots at all", False),
    ])
    def test_is_contact_line(self, line, expected):
        assert parser._is_contact_line(line) is expected


class TestIsTrackerFooter:
    def test_a_keyword_opens_a_line_of_a_multi_line_cell(self):
        assert parser._is_tracker_footer(_misc_rows(["intro\nChangelog v2"])[0]) is True
        assert parser._is_tracker_footer(_misc_rows(["intro changelog"])[0]) is False


class TestDetectHeaderRow:
    def test_the_first_row_with_two_columns_wins_over_a_later_richer_one(self):
        rows = _misc_rows(["Name", "Era"], ["Name", "Era", "Notes"])
        assert parser._detect_header_row(rows) == (0, {"name": 0, "era": 1})

    def test_the_scan_starts_at_the_second_row_and_takes_two_columns(self):
        assert parser._detect_header_row(_misc_rows(["x"], ["Name", "Era"])) == (1, {"name": 0, "era": 1})
        assert parser._detect_header_row(_misc_rows(["x"], ["y"], ["Name", "Era"])) == (2, {"name": 0, "era": 1})


class TestSheetWalkMetaBanner:
    def test_a_lone_banner_cell_becomes_one_info_notice(self):
        walk = parser._SheetWalk(_misc_rows(["h"]), 0, {}, [])
        row = _misc_rows(["", "|Last Updated: MAX|"])[0]
        assert walk._meta_banner(row) is True
        assert walk._meta_banner(row) is True
        assert [(n.text, n.link, n.kind) for n in walk.notices] == [("Last Updated: MAX", None, "info")]
        assert walk._meta_banner(_misc_rows(["a note", "|Last Updated: MAX|"])[0]) is False


class TestSheetWalkFooter:
    @staticmethod
    def _walk_with(col_map, monkeypatch):
        monkeypatch.setattr(parser, "_NAME_FOOTER_KEYWORDS", frozenset({"hub row"}))
        return parser._SheetWalk(_misc_rows(["h"]), 0, col_map, [])

    def test_the_name_column_is_read_from_the_mapped_index_case_insensitively(self, monkeypatch):
        walk = self._walk_with({"name": 2}, monkeypatch)
        assert walk._footer(_misc_rows(["a", "filler", " Hub Row "])[0]) is True
        assert walk._footer(_misc_rows(["a", "hub row", "song"])[0]) is True  # the flag stays set

    def test_without_a_name_mapping_the_second_column_is_read(self, monkeypatch):
        walk = self._walk_with({}, monkeypatch)
        assert walk._footer(_misc_rows(["a", "hub row", ""])[0]) is True
        walk = self._walk_with({}, monkeypatch)
        assert walk._footer(_misc_rows(["a", "", "hub row"])[0]) is False

    def test_footer_rows_count_every_footer_row(self, monkeypatch):
        walk = self._walk_with({}, monkeypatch)
        for _ in range(3):
            walk._footer(_misc_rows(["a", "hub row"])[0])
        assert walk.footer_rows == 3


class TestGlobalStatsOfRow:
    ROW = ["3 Total Links\n2 Missing Links", "5 Lossless\n1 CD Quality", "7 Total Full\n4 OG Files",
           "6 Best Of\n2 Grails"]

    def test_each_group_text_reaches_its_own_stat_fields(self):
        stats = parser._global_stats_of_row(_misc_rows(self.ROW)[0])
        assert (stats.total_links, stats.lossless, stats.total_full, stats.best_of) == (3, 5, 7, 6)

    def test_one_parsed_field_is_not_a_stats_row_and_two_are(self):
        assert parser._global_stats_of_row(_misc_rows(["3 Total Links"])[0]) is None
        assert parser._global_stats_of_row(_misc_rows(["3 Total Links\n2 Lossless"])[0]) is not None

    def test_an_era_header_row_needs_all_four_fields_to_count_as_stats(self):
        era_name = "Orchard Hour"
        two = _misc_rows(["3 Total Links\n2 Total Full", era_name])[0]
        four = _misc_rows(["3 Total Links\n2 Lossless\n5 Total Full\n1 Grails", era_name])[0]
        assert parser._is_era_header(two) and parser._is_era_header(four)
        assert parser._global_stats_of_row(two) is None
        assert parser._global_stats_of_row(four) is not None


class TestFindGlobalStats:
    def test_either_label_makes_a_row_a_candidate_and_without_one_it_is_not(self):
        links_only = _misc_rows(["3 Total Links\n2 Lossless"])
        full_only = _misc_rows(["5 Total Full\n2 Lossless"])
        neither = _misc_rows(["2 Lossless\n3 CD Quality"])
        assert parser._find_global_stats(links_only).total_links == 3
        assert parser._find_global_stats(full_only).total_full == 5
        assert parser._find_global_stats(neither) is None
