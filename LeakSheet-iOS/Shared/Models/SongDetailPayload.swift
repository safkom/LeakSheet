import Foundation

struct SongDetailPayload: Identifiable, Hashable {
    let id = UUID()
    let song: Song?
    let version: SongVersion
    let artistName: String
    let artistSlug: String?
    let eraName: String
    let eraArt: String?
    var entry: MiscEntry? = nil
}
