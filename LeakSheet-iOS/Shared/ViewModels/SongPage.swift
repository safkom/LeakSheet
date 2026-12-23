import Foundation

nonisolated struct SongPage: Sendable {
    typealias Entry = VersionStrip.Entry

    struct Row: Identifiable, Sendable {
        let entry: Entry
        let eraHeading: String?
        var id: Entry.ID { entry.id }
    }

    let card: Entry?
    let cardHeading: String?
    let rows: [Row]
    let openedID: Entry.ID
    let summary: String
    private let strip: VersionStrip

    init(strip: VersionStrip, payload: SongDetailPayload, cardHeading: String? = nil) {
        let entries = strip.entries
        let version = payload.version.playing(nil)
        let listed = entries.selected(id: nil, versionID: version.id, eraName: payload.eraName)
            ?? entries.first { $0.version.id == version.id }
            ?? entries.first { $0.version.sharesPlayableLink(with: version) }
        let card = listed == nil ? Entry(
            version: payload.version, song: payload.song, eraName: payload.eraName, eraArt: payload.eraArt, place: -1
        ) : nil
        self.strip = strip
        self.card = card
        self.cardHeading = card == nil ? nil : cardHeading
        self.openedID = (listed ?? card)?.id ?? ""
        self.rows = entries.enumerated().map { index, entry in
            let startsRun = index == 0 || entries[index - 1].eraName != entry.eraName
            return Row(entry: entry, eraHeading: startsRun ? entry.eraName : nil)
        }
        self.summary = entries.isEmpty ? payload.eraName : Self.summary(of: entries)
    }

    private static func summary(of entries: [Entry]) -> String {
        let titles = Set(entries.map { Song.nameKey($0.version.titleWithoutTag) }).count
        let eras = Set(entries.map(\.eraName)).count
        return [
            entries.count == 1 ? "1 version" : "\(entries.count) versions",
            titles > 1 ? "\(titles) titles" : nil,
            eras > 1 ? "\(eras) eras" : nil
        ].compactMap(\.self).joined(separator: " · ")
    }

    private var entries: [Entry] { [card].compactMap(\.self) + strip.entries }

    func entry(_ id: Entry.ID?) -> Entry? { entries.first { $0.id == id } }

    func open(_ version: SongVersion, id: Entry.ID?, eraName: String) -> (entry: Entry, version: SongVersion) {
        let entry = entries.selected(id: id, versionID: version.playing(nil).id, eraName: eraName)
            ?? entry(openedID) ?? entries[0]
        guard let link = version.chosenLink, entry.version.links?.contains(link) == true else {
            return (entry, entry.version)
        }
        return (entry, entry.version.playing(link))
    }

    private var playable: [Entry] {
        (strip.entries.isEmpty ? [card].compactMap(\.self) : strip.entries).filter(\.version.isStreamable)
    }

    func evolutionPlayback(artistName: String, artistSlug: String?) -> [PlaybackListItem] {
        playable.map { $0.playbackItem(artistName: artistName, artistSlug: artistSlug) }
    }

    func playback(
        from entry: Entry, version: SongVersion, artistName: String, artistSlug: String?
    ) -> (items: [PlaybackListItem], start: Int) {
        guard entry.id != card?.id else {
            return ([entry.playbackItem(playing: version, artistName: artistName, artistSlug: artistSlug)], 0)
        }
        return strip.playback(from: entry, playing: version, artistName: artistName, artistSlug: artistSlug)
    }

    func playLabel(locale: Locale = .current) -> String? {
        let lengths = playable.map { AudioEngine.parseDuration($0.version.trackLength) }
        guard lengths.count > 1 else { return lengths.isEmpty ? nil : "Play" }
        let label = "Play evolution · \(lengths.count) versions"
        guard lengths.allSatisfy({ $0 > 0 }) else { return label }
        let total = Duration.seconds(max(lengths.reduce(0, +), 60))
        let style = Duration.UnitsFormatStyle.units(allowed: [.hours, .minutes], width: .abbreviated).locale(locale)
        return "\(label), \(total.formatted(style))"
    }
}
