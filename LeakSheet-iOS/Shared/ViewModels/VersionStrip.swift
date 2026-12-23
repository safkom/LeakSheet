import Foundation

nonisolated struct VersionStrip: Hashable, Sendable {
    typealias Entry = ArtistViewModel.CrossEraVersion

    let entries: [Entry]
    let isEvolution: Bool

    init(entries: [Entry], isEvolution: Bool) {
        self.entries = entries.enumerated().map { place, entry in
            var placed = entry
            placed.place = place
            return placed
        }
        self.isEvolution = isEvolution
    }

    init(ownVersionsOf payload: SongDetailPayload) {
        self.init(
            entries: (payload.song?.allVersions ?? [payload.version]).map {
                Entry(version: $0, song: payload.song, eraName: payload.eraName, eraArt: payload.eraArt)
            },
            isEvolution: false
        )
    }

    var heading: String { isEvolution ? "Evolution" : "Versions" }

    var showsTitles: Bool { Set(entries.map(\.version.titleWithoutTag)).count > 1 }

    func playback(
        from entry: Entry, playing chosen: SongVersion? = nil, artistName: String, artistSlug: String?
    ) -> (items: [PlaybackListItem], start: Int) {
        let playable = entries.filter {
            $0.eraName == entry.eraName && $0.song == entry.song && $0.version.isStreamable
        }
        let items = playable.map {
            $0.playbackItem(playing: $0.id == entry.id ? chosen : nil, artistName: artistName, artistSlug: artistSlug)
        }
        return (items, playable.firstIndex { $0.id == entry.id } ?? 0)
    }
}

extension ArtistViewModel.CrossEraVersion {
    nonisolated struct Label: Equatable, Sendable {
        let title: String
        let detail: String
    }

    nonisolated func playbackItem(
        playing chosen: SongVersion? = nil, artistName: String, artistSlug: String?
    ) -> PlaybackListItem {
        PlaybackListItem(
            version: chosen ?? version, artistName: artistName, eraName: eraName,
            artUrl: eraArt ?? "", artistSlug: artistSlug
        )
    }

    nonisolated var spokenSummary: String {
        [
            version.versionTag, version.titleWithoutTag,
            version.badge.flatMap(Badge.init(rawValue:))?.label,
            DisplayValue.line(version.trackLength), DisplayValue.line(version.quality),
            DisplayValue.line(version.availableLength), version.isStreamable ? nil : "no audio",
            DisplayValue.line(version.notes)
        ].compactMap(\.self).joined(separator: ", ")
    }

    nonisolated func label(showsTitle: Bool) -> Label {
        guard showsTitle, let tag = version.versionTag else {
            return Label(
                title: showsTitle ? version.titleWithoutTag : version.versionTag ?? version.name, detail: eraName
            )
        }
        return Label(title: version.titleWithoutTag, detail: "\(tag) · \(eraName)")
    }
}

extension [VersionStrip.Entry] {
    nonisolated func selected(id: String?, versionID: String, eraName: String) -> VersionStrip.Entry? {
        first { $0.id == id } ?? first { $0.version.id == versionID && $0.eraName == eraName }
    }
}
