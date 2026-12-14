import AVFoundation
import Foundation

// MARK: - Supporting Types

nonisolated struct StreamFormatInfo: Equatable, Sendable {
    let codec: String?
    let sampleRateHz: Double?
    let channels: Int?
    let indicatedBitrateBps: Double?
    let trackKey: String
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
