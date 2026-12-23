import AVFoundation
import Foundation

// MARK: - Supporting Types

nonisolated struct StreamFormatInfo: Equatable, Sendable {
    let codec: String?
    let sampleRateHz: Double?
    let channels: Int?
    let indicatedBitrateBps: Double?
    let trackKey: String

    func badge(for trackKey: String?) -> String? {
        guard trackKey == self.trackKey, let codec else { return nil }
        if ["FLAC", "ALAC", "PCM"].contains(codec) {
            return (sampleRateHz ?? 0) > 48_000 ? "Hi-Res Lossless" : "Lossless"
        }
        guard let bitrate = indicatedBitrateBps, bitrate >= 1000 else { return codec }
        return "\(codec) \(Int((bitrate / 1000).rounded()))"
    }
}

struct QueueItem: Identifiable, Equatable, Sendable {
    let id: Int
    let version: SongVersion
    let artistName: String
    let eraName: String
    let artUrl: String
    let artistSlug: String
}

struct EraSongContext: Sendable {
    let eraName: String
    let artistName: String
    let artUrl: String
    let versions: [SongVersion]
    var artistSlug: String? = nil
}

nonisolated struct PlaybackListItem: Equatable, Sendable {
    let version: SongVersion
    let artistName: String
    let eraName: String
    let artUrl: String
    var artistSlug: String? = nil
    var isInserted: Bool = false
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

extension [ArtistViewModel.SearchResult] {
    nonisolated func playback(
        from id: String, artistName: String, artistSlug: String
    ) -> (items: [PlaybackListItem], start: Int)? {
        let playable = filter(\.version.isStreamable)
        guard let start = playable.firstIndex(where: { $0.id == id }) else { return nil }
        let items = playable.map {
            PlaybackListItem(
                version: $0.version, artistName: artistName, eraName: $0.era.name,
                artUrl: $0.era.artUrl ?? "", artistSlug: artistSlug
            )
        }
        return (items, start)
    }
}

extension SearchGroup {
    nonisolated func playback(
        from item: Item, artistName: String, artistSlug: String, eraArt: (String) -> String?
    ) -> (items: [PlaybackListItem], start: Int)? {
        switch item {
        case .song(let result):
            songs.playback(from: result.id, artistName: artistName, artistSlug: artistSlug)
        case .entry(let entry):
            entries.playback(from: entry, artistName: artistName, artistSlug: artistSlug, eraArt: eraArt)
        }
    }
}
