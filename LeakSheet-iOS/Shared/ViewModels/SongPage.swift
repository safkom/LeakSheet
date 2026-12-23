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
    var chosenLinks: [Entry.ID: String] = [:]

    init(strip: VersionStrip, payload: SongDetailPayload, cardHeading: String? = nil) {
        let entries = strip.entries
        let sameAudio = { entries.first { $0.version.sharesPlayableLink(with: payload.version) } }
        let listed = payload.entry != nil ? sameAudio()
            : Self.find(payload.version, in: entries, eraName: payload.eraName)
                ?? entries.first { $0.version.id == payload.version.playing(nil).id }
                ?? sameAudio()
                ?? Self.sameTag(payload.version, in: entries, eraName: payload.eraName)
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

    private static func find(_ version: SongVersion, in entries: [Entry], eraName: String) -> Entry? {
        entries.selected(id: nil, versionID: version.playing(nil).id, eraName: eraName)
    }

    private static func sameTag(_ version: SongVersion, in entries: [Entry], eraName: String) -> Entry? {
        let same = entries.filter {
            $0.eraName == eraName && $0.version.name == version.name && $0.version.versionTag == version.versionTag
        }
        return same.count == 1 ? same[0] : nil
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
        let entry = entry(id) ?? Self.find(version, in: entries, eraName: eraName)
            ?? Self.sameTag(version, in: entries, eraName: eraName) ?? entry(openedID) ?? entries[0]
        guard let link = version.chosenLink, entry.version.links?.contains(link) == true else {
            return (entry, entry.version)
        }
        return (entry, entry.version.playing(link))
    }

    mutating func choose(_ link: String?, for id: Entry.ID) { chosenLinks[id] = link }

    func version(of entry: Entry) -> SongVersion {
        guard let link = chosenLinks[entry.id], entry.version.links?.contains(link) == true else {
            return entry.version
        }
        return entry.version.playing(link)
    }

    private var playable: [Entry] { strip.entries.filter(\.version.isStreamable) }

    func single(open id: Entry.ID?) -> Entry? {
        let playable = playable
        guard playable.count < 2 else { return nil }
        if let open = entry(id), open.version.isStreamable { return open }
        return playable.first ?? card.flatMap { $0.version.isStreamable ? $0 : nil }
    }

    func evolutionPlayback(artistName: String, artistSlug: String?) -> [PlaybackListItem] {
        playable.map { $0.playbackItem(version: version(of: $0), artistName: artistName, artistSlug: artistSlug) }
    }

    func playback(
        from entry: Entry, artistName: String, artistSlug: String?
    ) -> (items: [PlaybackListItem], start: Int) {
        guard entry.id != card?.id else {
            let item = entry.playbackItem(version: version(of: entry), artistName: artistName, artistSlug: artistSlug)
            return ([item], 0)
        }
        return strip.playback(from: entry, artistName: artistName, artistSlug: artistSlug, version: version(of:))
    }

    func playLabel(open id: Entry.ID?, locale: Locale = .current) -> String? {
        let lengths = playable.map { AudioEngine.parseDuration($0.version.trackLength) }
        guard lengths.count > 1 else {
            return single(open: id).map { $0.id == id ? "Play" : "Play \($0.version.versionTag ?? $0.version.name)" }
        }
        let label = "Play evolution · \(lengths.count) versions"
        guard lengths.allSatisfy({ $0 > 0 }) else { return label }
        let total = Duration.seconds(max(lengths.reduce(0, +), 60))
        let style = Duration.UnitsFormatStyle.units(allowed: [.hours, .minutes], width: .abbreviated).locale(locale)
        return "\(label), \(total.formatted(style))"
    }
}
