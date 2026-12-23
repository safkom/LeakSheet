import Foundation

nonisolated struct MiscEntry: Codable, Identifiable, Hashable, Sendable {
    let eraName: String
    let rowIndex: Int?
    let name: String
    let notes: String?
    let entryType: String?
    let date: String?
    let length: String?
    let available: String?
    let quality: String?
    let streaming: Bool?
    let links: [String]
    let sourceTab: String
    var section: String? = nil
    var evolution: Int? = nil

    var id: String {
        guard let rowIndex else {
            return "\(sourceTab)::\(eraName)::\(name)::\(date ?? "")"
        }
        return "\(sourceTab)::\(rowIndex)::\(eraName)::\(name)"
    }

    var streamableLink: String? {
        links.first { StreamResolver.isStreamableURL($0) }
    }

    var isStreamable: Bool { streamableLink != nil }

    var mediaLinks: [MiscLink] {
        links.map { url in
            let kind = MiscLinkClassifier.classify(url)
            return MiscLink(url: url, kind: kind, label: MiscLinkClassifier.label(for: url))
        }
    }

    var previewImageURL: String? {
        mediaLinks.lazy.compactMap { MiscLinkClassifier.thumbnailURL(for: $0.url, kind: $0.kind) }.first
    }

    var asSongVersion: SongVersion {
        SongVersion(
            name: name,
            notes: notes,
            trackLength: length,
            leakDate: date,
            availableLength: available,
            quality: quality,
            streaming: streaming,
            links: links,
            type: entryType
        )
    }

    enum CodingKeys: String, CodingKey {
        case name, notes, date, length, available, quality, streaming, links, section, evolution
        case eraName = "era_name"
        case rowIndex = "row_index"
        case entryType = "entry_type"
        case sourceTab = "source_tab"
    }
}

extension [MiscEntry] {
    nonisolated func playback(
        from entry: MiscEntry, artistName: String, artistSlug: String, eraArt: (String) -> String?
    ) -> (items: [PlaybackListItem], start: Int)? {
        let playable = filter(\.isStreamable)
        guard let start = playable.firstIndex(where: { $0.id == entry.id }) else { return nil }
        let items = playable.map {
            PlaybackListItem(
                version: $0.asSongVersion, artistName: artistName, eraName: $0.eraName,
                artUrl: eraArt($0.eraName) ?? "", artistSlug: artistSlug
            )
        }
        return (items, start)
    }
}

nonisolated struct TabSection: Codable, Identifiable, Hashable, Sendable {
    let kind: String
    let name: String
    let entries: [MiscEntry]

    var id: String { "\(kind)::\(name)" }
}

nonisolated enum Badge: String, Codable, CaseIterable, Sendable {
    case best
    case special
    case worst
    case grail
    case wanted
    case aiGenerated = "ai"

    var emoji: String {
        switch self {
        case .best: "⭐"
        case .special: "✨"
        case .worst: "🗑️"
        case .grail: "🏆"
        case .wanted: "🏅"
        case .aiGenerated: "🤖"
        }
    }

    var isBestOf: Bool {
        self == .best || self == .special
    }

    var displayPriority: Int {
        switch self {
        case .grail: 0
        case .best: 1
        case .special: 2
        case .wanted: 3
        case .worst: 4
        case .aiGenerated: 5
        }
    }

    static func mostSignificant(in versions: [SongVersion]) -> Badge? {
        versions
            .compactMap { $0.badge.flatMap(Badge.init(rawValue:)) }
            .min { $0.displayPriority < $1.displayPriority }
    }

    var label: String {
        switch self {
        case .best: "Best Of"
        case .special: "Special"
        case .worst: "Worst Of"
        case .grail: "Grail"
        case .wanted: "Wanted"
        case .aiGenerated: "AI"
        }
    }
}

nonisolated struct TrackerStats: Codable, Hashable, Sendable {
    let totalLinks: Int?
    let missingLinks: Int?
    let sourcesNeeded: Int?
    let notAvailableLinks: Int?
    let lossless: Int?
    let cdQuality: Int?
    let highQuality: Int?
    let lowQuality: Int?
    let recordings: Int?
    let notAvailableQuality: Int?
    let ogFiles: Int?
    let stemBounces: Int?
    let full: Int?
    let totalFull: Int?
    let tagged: Int?
    let partial: Int?
    let snippets: Int?
    let unavailable: Int?
    let bestOf: Int?
    let special: Int?
    let grails: Int?
    let wanted: Int?
    let worstOf: Int?

    enum CodingKeys: String, CodingKey {
        case lossless, full, tagged, partial, snippets, unavailable, recordings, special, wanted, grails
        case totalLinks = "total_links"
        case missingLinks = "missing_links"
        case sourcesNeeded = "sources_needed"
        case notAvailableLinks = "not_available_links"
        case cdQuality = "cd_quality"
        case highQuality = "high_quality"
        case lowQuality = "low_quality"
        case notAvailableQuality = "not_available_quality"
        case ogFiles = "og_files"
        case stemBounces = "stem_bounces"
        case totalFull = "total_full"
        case bestOf = "best_of"
        case worstOf = "worst_of"
    }
}

nonisolated struct Notice: Codable, Identifiable, Hashable, Sendable {
    let text: String
    let link: String?
    let kind: String?

    var id: String { "\(kind ?? "info")::\(text)::\(link ?? "")" }

    var isAlert: Bool { kind == "alert" }
}

nonisolated struct TimelineEvent: Codable, Identifiable, Hashable, Sendable {
    let date: String
    let event: String

    var id: String { "\(date):\(event)" }
}

nonisolated struct DiscoveryArtist: Codable, Identifiable, Sendable {
    let name: String
    let url: String
    let credit: String?
    let best: Bool?
    let upToDate: Bool?
    let workingLinks: Bool?

    var id: String { url }

    enum CodingKeys: String, CodingKey {
        case name, url, credit, best
        case upToDate = "up_to_date"
        case workingLinks = "working_links"
    }
}
