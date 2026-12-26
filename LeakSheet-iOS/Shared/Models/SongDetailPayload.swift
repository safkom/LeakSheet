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

    func showsSameSong(as other: SongDetailPayload) -> Bool {
        song == other.song && version == other.version && artistSlug == other.artistSlug
            && eraName == other.eraName && entry == other.entry
    }
}
