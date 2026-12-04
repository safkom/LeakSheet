import Foundation

/// A labeled evidence link from a tracker's Sources column — provenance for
/// how a leak is known ("First Mention (Screenshot)"), distinct from listen links.
nonisolated struct SourceRef: Codable, Hashable, Sendable {
    let label: String
    let url: String
}

nonisolated struct SongVersion: Codable, Identifiable, Hashable, Sendable {
    let name: String
    let versionTag: String?
    let badge: String?
    let featuring: String?
    let producers: String?
    let collaboration: String?
    let refs: String?
    /// Director credit, from "[dir. Name]" on music-video and visual rows.
    let director: String?
    let engineer: String?
    /// Performer from a dedicated Artist / Credited Artist column (collab-style
    /// trackers), distinct from `featuring`.
    let creditedArtists: String?
    let altTitles: [String]?
    let notes: String?
    let ogFilename: String?
    let ogFilenames: [String]?
    let samples: [String]?
    let trackLength: String?
    let fileDate: String?
    let leakDate: String?
    /// When a snippet/preview first surfaced; the only date a preview-only version has.
    let previewDate: String?
    let availableLength: String?
    let quality: String?
    /// Streaming Yes/No from a main-tab Streaming column.
    let streaming: Bool?
    let links: [String]?
    let dateOfRecording: String?
    let recordingLocation: String?
    let type: String?
    /// Labeled evidence links (Sources column, Travis-style trackers).
    /// Optional so payloads persisted before the field existed still decode.
    let sources: [SourceRef]?
    /// Fan star rating 1-5 extracted from the availability cell.
    let rating: Int?
    /// The source the user (or the recents list) picked to play; nil plays the
    /// first playable link. Local only: not in CodingKeys.
    private(set) var chosenLink: String? = nil

    /// Memberwise init with every field but `name` defaulted to nil — most
    /// callers (favourites, misc entries) only ever populate a handful.
    init(
        name: String,
        versionTag: String? = nil,
        badge: String? = nil,
        featuring: String? = nil,
        producers: String? = nil,
        collaboration: String? = nil,
        refs: String? = nil,
        director: String? = nil,
        engineer: String? = nil,
        creditedArtists: String? = nil,
        altTitles: [String]? = nil,
        notes: String? = nil,
        ogFilename: String? = nil,
        ogFilenames: [String]? = nil,
        samples: [String]? = nil,
        trackLength: String? = nil,
        fileDate: String? = nil,
        leakDate: String? = nil,
        previewDate: String? = nil,
        availableLength: String? = nil,
        quality: String? = nil,
        streaming: Bool? = nil,
        links: [String]? = nil,
        dateOfRecording: String? = nil,
        recordingLocation: String? = nil,
        type: String? = nil,
        sources: [SourceRef]? = nil,
        rating: Int? = nil
    ) {
        self.name = name
        self.versionTag = versionTag
        self.badge = badge
        self.featuring = featuring
        self.producers = producers
        self.collaboration = collaboration
        self.refs = refs
        self.director = director
        self.engineer = engineer
        self.creditedArtists = creditedArtists
        self.altTitles = altTitles
        self.notes = notes
        self.ogFilename = ogFilename
        self.ogFilenames = ogFilenames
        self.samples = samples
        self.trackLength = trackLength
        self.fileDate = fileDate
        self.leakDate = leakDate
        self.previewDate = previewDate
        self.availableLength = availableLength
        self.quality = quality
        self.streaming = streaming
        self.links = links
        self.dateOfRecording = dateOfRecording
        self.recordingLocation = recordingLocation
        self.type = type
        self.sources = sources
        self.rating = rating
    }

    /// Name + tag alone is not unique (untagged same-name versions are common);
    /// the file link tells them apart. A chosen source is a different track to the player.
    var id: String { "\(name)::\(versionTag ?? "")::\(chosenLink ?? links?.first ?? "")" }

    /// This version set to play `link` (nil: its first playable link).
    func playing(_ link: String?) -> SongVersion {
        var copy = self
        copy.chosenLink = link
        return copy
    }

    /// Every playable link, in sheet order.
    var streamableLinks: [String] {
        var seen = Set<String>()
        return (links ?? []).filter { link in
            StreamResolver.isStreamableURL(link)
                && !(URL(string: link).map { Self.pathHasNonAudioExtension($0.path) } ?? false)
                && seen.insert(link).inserted
        }
    }

    /// The link a recent leak most likely refers to. Snippet-type rows append each new
    /// leak after the older ones; a full file's row leads with the file itself
    /// (DECISIONS.md::Models.swift::recent-leak-link).
    var recentLeakLink: String? {
        guard (links?.count ?? 0) > 1 else { return nil }
        let links = streamableLinks
        guard links.count > 1 else { return nil }
        let availability = availableLength?.lowercased() ?? ""
        let appendsLeaks = ["snippet", "partial", "stem"].contains { availability.contains($0) }
        return appendsLeaks ? links.last : nil
    }

    /// File extensions that identify the linked file as NOT playable audio: such a
    /// version hides Play actions and opens the description sheet instead.
    static let nonAudioExtensions: [String] = [
        ".zip", ".rar", ".7z", ".tar", ".gz", ".tgz",
        ".pdf", ".txt", ".doc", ".docx", ".rtf",
        ".exe", ".dmg", ".iso", ".pkg",
        ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp",
        ".mp4", ".mov", ".mkv", ".avi", ".webm"
    ]

    private static func pathHasNonAudioExtension(_ path: String) -> Bool {
        let lower = path.lowercased()
        return SongVersion.nonAudioExtensions.contains(where: lower.hasSuffix)
    }

    /// Links exist but none is on a host the app plays: the row says so instead of showing nothing.
    var hasOnlyUnplayableLinks: Bool {
        !(links ?? []).isEmpty && !isStreamable
    }

    var isStreamable: Bool {
        if allOgFilenames.contains(where: Self.pathHasNonAudioExtension) { return false }
        guard let link = streamableLink else { return false }
        if let urlPath = URL(string: link)?.path, Self.pathHasNonAudioExtension(urlPath) {
            return false
        }
        return true
    }

    var streamableLink: String? {
        if let chosenLink { return chosenLink }
        guard let links else { return nil }
        return links.first { StreamResolver.isStreamableURL($0) }
    }

    /// Tags that name a different cut and so stay in the song's name. Mirrors the backend's
    /// `DESCRIPTIVE_TAGS`; Fixtures/base_names.json pins the list.
    nonisolated static let descriptiveTags = [
        "Music Video", "Tour Version", "Tour Mix", "Rehearsal", "Promotional Demo", "Sample Clearance Version",
        "EDM Remix", "Jersey Club", "Rock Style", "Deep Voice", "Freestyle"
    ]

    /// The backend's `VERSION_TAG_PATTERN` (leaksheet/models.py), case-insensitive; the vectors in
    /// Fixtures/base_names.json pin the families.
    private nonisolated static let tagRegex: NSRegularExpression? = {
        let descriptive = descriptiveTags.map(NSRegularExpression.escapedPattern(for:)).joined(separator: "|")
        let pattern = #"\[([Vv]\d+\?*(?:-[Vv]?(?:\d+\?*|\?+))?|[Vv]\?+(?:-[Vv]?\d+)?|OG|File \d+|Tagged|Pre-Master"#
            + #"|Alt\.?|Radio Mix|Unfinished|Master File|MASTER|CD VERSION|Album|Clean|Song \d+"#
            + #"|Demos?(?:\s+\d+(?:\s*-\s*\d+)?)?(?:\s*[-/]\s*[^\[\]\s][^\[\]]*)?"#
            + "|\(descriptive)"
            + #"|OG File|Instrumental|Rough Mix|Final Mix(?:\s+\d+)?|Final|Remix|Mix [A-Z]\b|Live)\]"#
        return try? NSRegularExpression(pattern: pattern, options: [.caseInsensitive])
    }()

    /// *text* without its version tags, and the tags as written.
    nonisolated static func splitTags(_ text: String) -> (base: String, tags: [String]) {
        let matches = tagRegex?.matches(in: text, range: NSRange(text.startIndex..., in: text)) ?? []
        var pieces: [String] = []
        var cursor = text.startIndex
        var tags: [String] = []
        for match in matches {
            guard let full = Range(match.range, in: text), let tag = Range(match.range(at: 1), in: text) else { continue }
            pieces.append(String(text[cursor..<full.lowerBound]))
            tags.append(String(text[tag]))
            cursor = full.upperBound
        }
        pieces.append(String(text[cursor...]))
        let base = pieces.map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty }
            .joined(separator: " ")
        return (base, tags)
    }

    /// What tells two rows with the same placeholder name apart: the file link, else (for a
    /// link-less row) its OG filename or notes: DECISIONS.md::FavouritesManager.swift::linkless-discriminator.
    var discriminator: String? {
        if let link = links?.first, !link.isEmpty { return link }
        if let og = allOgFilenames.first { return "og:" + og }
        if let notes = notes?.trimmingCharacters(in: .whitespacesAndNewlines), !notes.isEmpty {
            return "notes:" + notes
        }
        return nil
    }

    /// Era + name + tag + discriminator: the key of the version-to-song index
    /// (DECISIONS.md::SongResolver.swift::owner-index).
    func ownerKey(era: String) -> String {
        "\(era)::\(name)::\(versionTag ?? "")::\(discriminator ?? "")".lowercased()
    }

    /// The parser's `Song.base_name` for this version, so favourites keyed from a bare version
    /// (player, description sheet) agree with song rows: the name without its version tags, plus
    /// the descriptive ones from `versionTag` or the name: DECISIONS.md::SongVersion.swift::derivedBaseName.
    var derivedBaseName: String {
        let (base, nameTags) = Self.splitTags(name)
        if Song.isPlaceholderName(base) { return base }
        // The row's tags first, the name's after: a repeated tag keeps the later spelling.
        var found: [String: String] = [:]  // lower-case key → tag as written
        let tags = (versionTag ?? "").components(separatedBy: ", ") + nameTags
        for tag in tags where Self.descriptiveTags.contains(where: { $0.lowercased() == tag.lowercased() }) {
            found[tag.lowercased()] = tag
        }
        return ([base] + found.keys.sorted().map { "[\(found[$0] ?? $0)]" }).joined(separator: " ")
    }

    /// All OG filenames — prefers the plural field, falls back to the legacy
    /// singular one for responses from older backends.
    var allOgFilenames: [String] {
        if let list = ogFilenames, !list.isEmpty { return list }
        if let single = ogFilename, !single.isEmpty { return [single] }
        return []
    }

    enum CodingKeys: String, CodingKey {
        case name, badge, featuring, producers, collaboration, refs, director, engineer, notes, samples
        case quality, streaming, links, type, sources, rating
        case creditedArtists = "credited_artists"
        case versionTag = "version_tag"
        case altTitles = "alt_titles"
        case ogFilename = "og_filename"
        case ogFilenames = "og_filenames"
        case trackLength = "track_length"
        case fileDate = "file_date"
        case leakDate = "leak_date"
        case previewDate = "preview_date"
        case availableLength = "available_length"
        case dateOfRecording = "date_of_recording"
        case recordingLocation = "recording_location"
    }
}
