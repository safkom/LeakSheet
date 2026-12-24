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

    func playback(
        from entry: Entry, artistName: String, artistSlug: String?,
        version: (Entry) -> SongVersion = { $0.version }
    ) -> (items: [PlaybackListItem], start: Int) {
        let playable = entries.filter {
            $0.eraName == entry.eraName && $0.song == entry.song && $0.version.isStreamable
        }
        let items = playable.map {
            $0.playbackItem(version: version($0), artistName: artistName, artistSlug: artistSlug)
        }
        return (items, playable.firstIndex { $0.id == entry.id } ?? 0)
    }
}

extension ArtistViewModel.CrossEraVersion {
    nonisolated func playbackItem(
        version: SongVersion, artistName: String, artistSlug: String?
    ) -> PlaybackListItem {
        PlaybackListItem(
            version: version, artistName: artistName, eraName: eraName,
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
}

extension [VersionStrip.Entry] {
    nonisolated func selected(id: String?, versionID: String, eraName: String) -> VersionStrip.Entry? {
        first { $0.id == id } ?? first { $0.version.id == versionID && $0.eraName == eraName }
    }
}
