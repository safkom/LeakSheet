import Foundation
import SwiftUI
import Testing

@testable import LeakSheet

@Suite("Leak date parsing")
struct LeakDateParsingTests {
    @Test func abbreviatedMonthDayParsesToFullPrecision() {
        let a = ArtistViewModel.parseLeakDate("Mar 20, 2023")
        let b = ArtistViewModel.parseLeakDate("Mar 21, 2023")
        #expect(a > 0)
        #expect(b - a == 86_400)
    }

    @Test func `a year on the second line is not read, the first time or later`() {
        for _ in 0..<2 {
            #expect(ArtistViewModel.parseLeakDate("Aug 21,\n2025") == 0)
        }
    }

    @Test func fullMonthDayParses() {
        #expect(ArtistViewModel.parseLeakDate("March 20, 2023") ==
                ArtistViewModel.parseLeakDate("Mar 20, 2023"))
    }

    @Test func abbreviatedMonthYearParses() {
        let v = ArtistViewModel.parseLeakDate("Mar 2023")
        #expect(v == ArtistViewModel.parseLeakDate("March 2023"))
        #expect(v > 0)
    }

    @Test func irregularMonthDayShapesKeepDayPrecision() {
        let ref = ArtistViewModel.parseLeakDate("Sep 13, 1996")
        for raw in ["Sept 13, 1996", "Sept 13th, 1996", "Sep. 13, 1996", "Sep 13 1996",
                    "September 13th, 1996", "13 September 1996", "13th Sep 1996"] {
            #expect(ArtistViewModel.parseLeakDate(raw) == ref, "\(raw)")
        }
    }

    @Test func twoDigitYearSlashDates() {
        #expect(ArtistViewModel.parseLeakDate("03/20/23") == ArtistViewModel.parseLeakDate("03/20/2023"))
        #expect(ArtistViewModel.parseLeakDate("3/5/19") == ArtistViewModel.parseLeakDate("03/05/2019"))
    }

    @Test(arguments: [("3-14-20", "03/14/2020"), ("3-14-2020", "03/14/2020"), ("9-9-99", "09/09/1999")])
    func `dashed dates read like slashed ones`(dashed: String, slashed: String) {
        #expect(ArtistViewModel.parseLeakDate(dashed) == ArtistViewModel.parseLeakDate(slashed))
        #expect(ArtistViewModel.parseLeakDate(dashed) > 0)
    }

    @Test func `an ISO date is not read as a short one`() {
        #expect(ArtistViewModel.parseLeakDate("2020-03-14") == ArtistViewModel.parseLeakDate("03/14/2020"))
    }

    @Test func existingFormatsStillParse() {
        #expect(ArtistViewModel.parseLeakDate("03/20/2023") > 0)
        #expect(ArtistViewModel.parseLeakDate("2023-03-20") > 0)
        #expect(ArtistViewModel.parseLeakDate("March 2023") > 0)
        #expect(ArtistViewModel.parseLeakDate("2023") > 0)
    }

    @Test func yearFallbackAndGarbage() {
        #expect(ArtistViewModel.parseLeakDate("sometime in 2019?") > 0)
        #expect(ArtistViewModel.parseLeakDate("n/a") == 0)
        #expect(ArtistViewModel.parseLeakDate("") == 0)
    }

    @Test func iso8601WithTimeParsesToDayPrecision() {
        let a = ArtistViewModel.parseLeakDate("2023-03-20T14:30:00Z")
        let b = ArtistViewModel.parseLeakDate("2023-03-21T14:30:00Z")
        #expect(a > 0)
        #expect(b - a == 86_400)
    }

    @Test func dayFirstOrderingParsesToDayPrecision() {
        let a = ArtistViewModel.parseLeakDate("20 Mar 2023")
        #expect(a == ArtistViewModel.parseLeakDate("Mar 20, 2023"))
    }

    @Test func leniencyAcceptedFormsKeepDayPrecision() {
        #expect(ArtistViewModel.parseLeakDate("Mar 20 2023") ==
                ArtistViewModel.parseLeakDate("Mar 20, 2023"))
        #expect(ArtistViewModel.parseLeakDate("2023/03/20") ==
                ArtistViewModel.parseLeakDate("2023-03-20"))
    }
}

@Suite("Badge dedupe")
struct BadgeLogicTests {
    @Test func qualityIsPrimaryWhenMeaningful() {
        let p = BadgeLogic.primaryPill(quality: "CD Quality", availability: "Full")
        #expect(p == BadgeLogic.Pill(text: "CD Quality", isQuality: true))
    }

    @Test(arguments: ["", "Not Available", "n/a", "N/A"])
    func availabilityStandsInWhenQualityIsEmptyOrNA(_ quality: String) {
        let p = BadgeLogic.primaryPill(quality: quality, availability: "Snippet")
        #expect(p == BadgeLogic.Pill(text: "Snippet", isQuality: false))
    }

    @Test func noPillWhenBothAreEmptyOrNA() {
        #expect(BadgeLogic.primaryPill(quality: nil, availability: nil) == nil)
        #expect(BadgeLogic.primaryPill(quality: "N/A", availability: "n/a") == nil)
    }

    @Test func availabilityPillSuppressedWhenItDuplicatesQuality() {
        #expect(BadgeLogic.availabilityPill(quality: "OG File", availability: "OG File") == nil)
    }

    @Test func availabilityPillSuppressedWhenItAddsNothing() {
        #expect(BadgeLogic.availabilityPill(quality: "CD Quality", availability: "Yes") == nil)
        #expect(BadgeLogic.availabilityPill(quality: "CD Quality", availability: "n/a") == nil)
    }

    @Test func availabilityPillShownWhenItAddsInformation() {
        let p = BadgeLogic.availabilityPill(quality: "CD Quality", availability: "Snippet")
        #expect(p == BadgeLogic.Pill(text: "Snippet", isQuality: false))
    }

    @Test func availabilityPillSuppressedWhenNoQualityPillIsShown() {
        #expect(BadgeLogic.availabilityPill(quality: "", availability: "Full") == nil)
    }

    @Test func filteredRowTakesItsBadgeFromTheKeptVersions() {
        func v(_ tag: String, _ badge: String?) -> SongVersion {
            SongVersion(
                name: "Hurricane", versionTag: tag, badge: badge, featuring: nil,
                producers: nil, collaboration: nil, refs: nil, director: nil, creditedArtists: nil,
                altTitles: nil, notes: nil, ogFilename: nil, ogFilenames: nil,
                samples: nil, trackLength: nil, fileDate: nil, leakDate: nil, previewDate: nil,
                availableLength: "Full", quality: "CD Quality", streaming: nil,
                links: nil, dateOfRecording: nil, type: nil, sources: nil, rating: nil
            )
        }
        let song = Song(
            baseName: "Hurricane", songKey: "hurricane",
            versions: [v("V78", "worst"), v("V99", "special"), v("V101", nil)],
            badge: "worst"
        )
        let bestOf = song.withFilteredVersions { $0.badge == "special" || $0.badge == "best" }
        #expect(bestOf?.computedBadge == .special)

        let worstOf = song.withFilteredVersions { $0.badge == "worst" }
        #expect(worstOf?.computedBadge == .worst)

        let plain = song.withFilteredVersions { $0.badge == nil }
        #expect(plain?.computedBadge == .worst)
    }

    @Test func mostSignificantPrefersPositiveBadges() {
        func v(_ badge: String?) -> SongVersion {
            SongVersion(
                name: "x", versionTag: nil, badge: badge, featuring: nil,
                producers: nil, collaboration: nil, refs: nil, director: nil, creditedArtists: nil,
                altTitles: nil, notes: nil, ogFilename: nil, ogFilenames: nil,
                samples: nil, trackLength: nil, fileDate: nil, leakDate: nil, previewDate: nil,
                availableLength: nil, quality: nil, streaming: nil, links: nil,
                dateOfRecording: nil, type: nil, sources: nil, rating: nil
            )
        }
        #expect(Badge.mostSignificant(in: [v("worst"), v("best")]) == .best)
        #expect(Badge.mostSignificant(in: [v("ai"), v("grail"), v("best")]) == .grail)
        #expect(Badge.mostSignificant(in: [v(nil), v(nil)]) == nil)
    }

    @Test func britishRumouredSpellingIsClassified() {
        #expect(availabilityVariant("Rumoured") == .rumored)
        #expect(availabilityVariant("Rumored") == .rumored)
    }
}
