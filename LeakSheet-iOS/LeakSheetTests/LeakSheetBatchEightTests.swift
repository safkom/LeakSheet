import Foundation
import Testing

@testable import LeakSheet

private func make(
    _ name: String, tag: String? = nil, links: [String]? = nil, og: [String]? = nil, notes: String? = nil
) -> SongVersion {
    SongVersion(name: name, versionTag: tag, notes: notes, ogFilenames: og, links: links)
}

// MARK: - Placeholder mirror

struct PlaceholderMirrorTests {
    /// Copy of the backend's `_PLACEHOLDER_BASE_NAMES` (leaksheet/parser.py): the sets must stay equal.
    @Test func `the placeholder set equals the backend's`() {
        #expect(Song.placeholderBaseNames == [
            "???", "??", "?", "unknown", "untitled", "tba", "n/a", "multiple unknown"
        ])
    }

    /// Every spelling `_is_placeholder_name` accepts or refuses (tests/unit/test_song_identity.py).
    @Test(arguments: [
        ("???", true), ("??", true), ("?", true), ("????", true), ("Unknown", true), ("UNTITLED", true),
        ("TBA", true), ("N/A", true), ("Multiple Unknown", true),
        ("Untitled*", true), ("[Unknown]", true), ("[Multiple Unknown]", true), ("[ ??? ]", true),
        ("Nova Vale - ???", true), ("Nova Vale - Unknown*", true), ("Nova Vale -", true),
        ("\u{1F396}\u{FE0F} ???", true), ("\u{2728}\u{FE0F}Untitled", true), ("\u{1F4BF} Nova Vale - ???", true),
        ("Unknown [A Collaborations]", true),
        ("Moon Tape", false), ("", false), ("[]", false), ("???.", false), ("Unknown Pleasures", false),
        ("Moon - Tape", false), ("\u{1F4BF}", false), ("??? Moon", false), ("Nova - Moon Tape", false)
    ] as [(String, Bool)])
    func `placeholder spelling table`(name: String, expected: Bool) {
        #expect(Song.isPlaceholderName(name) == expected, "\(name.debugDescription)")
    }
}

// MARK: - Favourites for link-less placeholders

struct LinklessPlaceholderFavouriteTests {
    private func key(_ version: SongVersion) -> String {
        FavouritesManager.key(
            artistSlug: "t", eraName: "Era", baseName: "???",
            discriminator: FavouritesManager.discriminator(for: version)
        )
    }

    @Test func `two link-less placeholder songs get two keys`() {
        let a = make("???", og: ["moon_demo.mp3"])
        let b = make("???", og: ["nova_demo.mp3"])
        #expect(key(a) != key(b))
        let c = make("???", notes: "Hummed over a drum loop")
        let d = make("???", notes: "Chopped sample flip")
        #expect(key(c) != key(d))
    }

    @Test func `a file link stays the discriminator, unchanged`() {
        let v = make("???", links: ["https://pillows.su/f/abc123"], og: ["moon_demo.mp3"])
        #expect(FavouritesManager.discriminator(for: v) == "https://pillows.su/f/abc123")
    }

    @Test func `a row with nothing to tell it apart has no discriminator`() {
        #expect(FavouritesManager.discriminator(for: make("???")) == nil)
        #expect(FavouritesManager.discriminator(for: nil) == nil)
    }
}

// MARK: - Shared display check

struct DisplayValueTests {
    @Test(arguments: [nil, "", "  ", "?:??", "N/A", "n/a", " N/A "] as [String?])
    func `missing values are dropped`(raw: String?) {
        #expect(DisplayValue.known(raw) == nil)
    }

    @Test func `real values pass through, multi-line ones on one line`() {
        #expect(DisplayValue.known("3:14") == "3:14")
        #expect(DisplayValue.known("Spring") == "Spring")
        #expect(DisplayValue.line("O: Jun 6, 2026\nC: Aug 30, 2026") == "O: Jun 6, 2026; C: Aug 30, 2026")
        #expect(DisplayValue.line("N/A") == nil)
    }
}

// MARK: - Lengths

struct DurationShapeTests {
    @Test(arguments: [
        ("3:14", 194.0), ("1:02:03", 3723.0), ("~3:00", 180.0), ("≈7:00", 420.0), ("2:21*", 141.0),
        ("2:30+", 150.0), ("~2:30+", 150.0), (" 3:00 ", 180.0), ("<1:00", 60.0), ("3:00?", 180.0),
        ("?:??", 0.0), ("", 0.0), ("N/A", 0.0), ("soon", 0.0)
    ] as [(String, Double)])
    func `length shapes`(raw: String, seconds: Double) {
        #expect(AudioEngine.parseDuration(raw) == seconds, "\(raw)")
    }
}

// MARK: - Dates

struct LeakDateShapeTests {
    private func parse(_ raw: String) -> TimeInterval { ArtistViewModel.parseLeakDate(raw) }

    @Test func `O and C values read as the O date`() {
        let ref = parse("Jun 6, 2026")
        #expect(ref > parse("2026"))
        #expect(parse("O: Jun 6, 2026\nC: Aug 30, 2026") == ref)
        #expect(parse("O: Jun 6, 2026") == ref)
    }

    @Test func `month and year with a comma`() {
        #expect(parse("Mar, 2025") == parse("Mar 2025"))
        #expect(parse("Mar, 2025") > parse("2025"))
    }

    @Test(arguments: ["Jan 4/5, 2025", "Jan 4-5, 2025", "Jan 4 - 5, 2025", "Jan 4–5, 2025", "Jan 4 & 5, 2025"])
    func `a day range reads as its first day`(raw: String) {
        #expect(parse(raw) == parse("Jan 4, 2025"), "\(raw)")
        #expect(parse(raw) > parse("2025"))
    }

    @Test(arguments: ["< Jan 4, 2025", ">Jan 4, 2025", "<Jan 4, 2025", "~Jan 4, 2025", "c. Jan 4, 2025"])
    func `a bound or approximate prefix is ignored`(raw: String) {
        #expect(parse(raw) == parse("Jan 4, 2025"), "\(raw)")
    }

    @Test(arguments: ["Feb 11th, 2025", "Feb 11th 2025", "Feb 11th, 2025?", "Feb 11th, 2025\n"])
    func `ordinals keep day precision`(raw: String) {
        #expect(parse(raw) == parse("Feb 11, 2025"), "\(raw)")
    }

    @Test func `garbage still sorts last`() {
        #expect(parse("Info Needed") == 0)
        #expect(parse("-") == 0)
    }
}

// MARK: - Credit names

struct CreditNameShapeTests {
    @Test func `a name containing and stays whole`() {
        #expect(CreditNames.split("Moon Vale and the Tides") == ["Moon Vale and the Tides"])
        #expect(CreditNames.split("A and B") == ["A and B"])
        #expect(CreditNames.split("Moon Vale and the Tides, Nova") == ["Moon Vale and the Tides", "Nova"])
        #expect(CreditNames.split("A x B") == ["A", "B"])
    }

    @Test func `invisible format characters never make a second page`() {
        let plain = CreditNames.key("Nova Vale")
        for invisible in ["\u{200B}", "\u{200C}", "\u{200D}", "\u{2060}", "\u{FEFF}", "\u{00AD}"] {
            #expect(CreditNames.key("Nova\(invisible) Vale") == plain, "\(invisible.unicodeScalars.first!.value)")
            #expect(CreditNames.key("\(invisible)Nova Vale") == plain)
            #expect(Song.nameKey("Nova Vale\(invisible)") == Song.nameKey("Nova Vale"))
        }
    }

    @Test func `an invisible-only name keeps a non-empty key`() {
        #expect(Song.nameKey("???") == "???")
    }
}

// MARK: - Vocabulary

struct VocabularyCorpusTests {
    @Test(arguments: [
        ("Unconfirmed", BadgeVariant.rumored), ("Unconfirmed / Unrecorded", .rumored),
        ("Unconfirmed (Instrumental)", .rumored), ("Unrecorded", .unavailable),
        ("Confirmed", .confirmed), ("Self-Bounce", .stem), ("Instrumental", .beatonly),
        ("Questionable", .rumored), ("Incomplete", .partial), ("Incomplete (Unofficial)", .partial),
        ("Master File", .ogfile), ("Multiple", .conflicting), ("Vocals Only", .stem),
        // Unchanged neighbours.
        ("OG File", .ogfile), ("Full", .full), ("Tagged", .tagged), ("Snippet", .snippet), ("Cut", .partial),
        ("Lost", .unavailable), ("Conflicting Sources", .conflicting), ("N/A", .notAvailable),
        ("Rumored", .rumored), ("Rumoured", .rumored)
    ] as [(String, BadgeVariant)])
    func `availability vocabulary`(raw: String, expected: BadgeVariant) {
        #expect(availabilityVariant(raw) == expected, "\(raw)")
    }

    @Test(arguments: [
        ("Inaudible", BadgeVariant.rec), ("Performance", .rec), ("Recording", .rec),
        ("Lossless", .lossless), ("CD Quality", .cdQuality), ("High Quality", .highQuality),
        ("Low Quality", .lowQuality), ("Not Available", .notAvailable), ("N/A", .notAvailable)
    ] as [(String, BadgeVariant)])
    func `quality vocabulary`(raw: String, expected: BadgeVariant) {
        #expect(qualityVariant(raw) == expected, "\(raw)")
    }

    @Test func `an unconfirmed version is not counted as confirmed`() throws {
        let json = """
        {"name": "E", "sections": [{"name": "S", "songs": [
          {"base_name": "A", "versions": [{"name": "A", "available_length": "Unconfirmed"}]},
          {"base_name": "B", "versions": [{"name": "B", "available_length": "Confirmed"}]},
          {"base_name": "C", "versions": [{"name": "C", "available_length": "Unconfirmed / Unrecorded"}]}
        ]}]}
        """
        let era = try JSONDecoder().decode(Era.self, from: Data(json.utf8))
        #expect(ArtistViewModel.computeEraStats(era).confirmed == 1)
    }
}

// MARK: - No playable link

struct NoPlayableLinkTests {
    @Test func `links on hosts the app cannot play are flagged`() {
        #expect(make("A", links: ["https://mega.nz/file/abc#key"]).hasOnlyUnplayableLinks)
        #expect(make("A", links: ["https://exoshare.org/f/abc", "https://mega.nz/file/abc#key"]).hasOnlyUnplayableLinks)
    }

    @Test func `a playable link, or no link at all, is not flagged`() {
        #expect(!make("A", links: ["https://mega.nz/file/abc#key", "https://pillows.su/f/abc123"]).hasOnlyUnplayableLinks)
        #expect(!make("A", links: ["https://pillows.su/f/abc123"]).hasOnlyUnplayableLinks)
        #expect(!make("A").hasOnlyUnplayableLinks)
        #expect(!make("A", links: []).hasOnlyUnplayableLinks)
    }
}

// MARK: - Timeline

struct TimelineEventTextTests {
    @Test func `an empty event draws no text`() {
        #expect(!EraTimelineList.hasEvent(""))
        #expect(!EraTimelineList.hasEvent("  \n"))
        #expect(EraTimelineList.hasEvent("Album release"))
    }
}

// MARK: - derivedBaseName contract

private struct BaseNameVector: Decodable {
    let name: String
    let versionTag: String?
    let baseName: String
    enum CodingKeys: String, CodingKey { case name, versionTag = "version_tag", baseName = "base_name" }
}

private struct BaseNameVectors: Decodable {
    let descriptiveTags: [String]
    let vectors: [BaseNameVector]
    enum CodingKeys: String, CodingKey { case descriptiveTags = "descriptive_tags", vectors }
}

/// Replays Fixtures/base_names.json, which tests/parse/test_base_name_contract.py builds from the
/// backend's grouping code: a name the two sides derive differently fails here.
struct DerivedBaseNameContractTests {
    private final class BundleToken {}

    private func vectors() throws -> BaseNameVectors {
        let url = try #require(Bundle(for: BundleToken.self).url(forResource: "base_names", withExtension: "json"))
        return try JSONDecoder().decode(BaseNameVectors.self, from: Data(contentsOf: url))
    }

    @Test func `the descriptive tags equal the backend's`() throws {
        #expect(SongVersion.descriptiveTags == (try vectors().descriptiveTags))
    }

    @Test func `every vector derives the backend's base name`() throws {
        let all = try vectors().vectors
        #expect(!all.isEmpty)
        for v in all {
            #expect(make(v.name, tag: v.versionTag).derivedBaseName == v.baseName,
                    "\(v.name.debugDescription) [\(v.versionTag ?? "nil")]")
        }
    }
}
