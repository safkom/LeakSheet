import Foundation

nonisolated enum SectionLabel {
    static func icon(for kind: String) -> String {
        switch kind {
        case "unreleased": return "waveform"
        case "misc": return "film.stack"
        case "music_videos": return "video"
        case "released": return "music.note.list"
        case "stems": return "waveform.path"
        default: return "square.grid.2x2"
        }
    }

    static func text(for name: String) -> String {
        let rest = name.unicodeScalars.drop { scalar in
            scalar.properties.isWhitespace || (scalar.value > 0x7F && (
                scalar.properties.isEmoji || scalar.properties.isEmojiModifier
                    || scalar.value == 0xFE0F || scalar.value == 0x200D || scalar.value == 0x20E3))
        }
        let text = String(rest)
        return text.isEmpty ? name : text
    }
}

nonisolated enum TrackerSection: Hashable, Sendable {
    case unreleased
    case tab(String)
}

nonisolated enum TrackerPage: Equatable, Sendable {
    case eras, recents, groups, songResults
    case entries(tabKey: String)
}

nonisolated struct SearchGroup: Identifiable, Equatable, Sendable {
    static let songPreviewLimit = 8
    static let entryPreviewLimit = 3

    let section: TrackerSection
    let name: String
    let icon: String
    var songs: [ArtistViewModel.SearchResult] = []
    var entries: [MiscEntry] = []
    let previewLimit: Int

    var id: String {
        switch section {
        case .unreleased: "group::unreleased"
        case .tab(let key): "group::\(key)"
        }
    }

    var count: Int { songs.count + entries.count }
    var previewSongs: ArraySlice<ArtistViewModel.SearchResult> { songs.prefix(previewLimit) }
    var previewEntries: ArraySlice<MiscEntry> { entries.prefix(previewLimit) }

    func rowID(_ id: String) -> String { "\(self.id)::\(id)" }
}

extension ArtistViewModel {
    private nonisolated static let badgeTabKinds: Set<String> = [
        "best_of", "worst_of", "special", "grails", "wanted"
    ]

    nonisolated static func sectionTabs(of artist: Artist, stemsLast: Bool) -> [TabSection] {
        let tabs = (artist.tabs ?? []).filter { !badgeTabKinds.contains($0.kind) }
        guard stemsLast else { return tabs }
        return tabs.filter { $0.kind != "stems" } + tabs.filter { $0.kind == "stems" }
    }
}
