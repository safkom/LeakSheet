import Foundation

nonisolated struct PlaybackQueueLogic {
    struct Target: Hashable, Sendable {
        let version: SongVersion
        let artistName: String
        let eraName: String
        let artUrl: String
        let artistSlug: String
    }

    enum Advance: Hashable, Sendable {
        case play(Target)
        case restart
        case stop
    }

    private(set) var queue: [QueueItem] = []
    private(set) var eraSongs: EraSongContext?
    private(set) var playbackList: [PlaybackListItem]?
    private var erasByArtist: [String: [EraSongContext]] = [:]

    private static func artistKey(_ context: EraSongContext) -> String {
        if let slug = context.artistSlug, !slug.isEmpty { return slug }
        return context.artistName
    }

    private var eraIndex: Int?
    private var songIndex: Int?
    private var listIndex: Int?
    private var queueIdCounter = 0

    // MARK: - Context

    private static func indexOfEra(_ context: EraSongContext, in eras: [EraSongContext]) -> Int? {
        let matches = eras.indices.filter { index in
            eras[index].eraName == context.eraName
                && eras[index].artistName == context.artistName
                && eras[index].artUrl == context.artUrl
        }
        guard matches.count > 1 else { return matches.first }
        return matches.first { eras[$0].versions.count == context.versions.count } ?? matches.first
    }

    mutating func setEraSongs(_ context: EraSongContext) {
        playbackList = nil
        listIndex = nil
        eraSongs = context
        songIndex = nil
        eraIndex = Self.indexOfEra(context, in: erasByArtist[Self.artistKey(context)] ?? [])
    }

    mutating func playInEra(_ version: SongVersion, context: EraSongContext) -> Target? {
        setEraSongs(context)
        songIndex = context.versions.firstIndex(of: version)
        return Target(
            version: version,
            artistName: context.artistName,
            eraName: context.eraName,
            artUrl: context.artUrl,
            artistSlug: context.artistSlug ?? ""
        )
    }

    mutating func playInList(_ items: [PlaybackListItem], startAt index: Int) -> Target? {
        guard items.indices.contains(index) else { return nil }
        playbackList = items
        listIndex = index
        eraSongs = nil
        songIndex = nil
        eraIndex = nil
        return Self.target(for: items[index])
    }

    func upcoming(limit: Int) -> [PlaybackListItem] {
        guard limit > 0 else { return [] }
        if let list = playbackList {
            guard let idx = listIndex else { return [] }
            return Array(list.dropFirst(idx + 1).prefix(limit))
        }
        guard let context = eraSongs, let idx = songIndex else { return [] }
        return context.versions.dropFirst(idx + 1).prefix(limit).map {
            PlaybackListItem(
                version: $0, artistName: context.artistName, eraName: context.eraName,
                artUrl: context.artUrl, artistSlug: context.artistSlug
            )
        }
    }

    var upcomingCount: Int {
        if let list = playbackList { return listIndex.map { list.count - $0 - 1 } ?? 0 }
        guard let context = eraSongs, let idx = songIndex else { return 0 }
        return context.versions.count - idx - 1
    }

    mutating func playUpcoming(at offset: Int) -> Target? {
        guard offset >= 0, offset < upcomingCount else { return nil }
        if let list = playbackList, let idx = listIndex {
            listIndex = idx + 1 + offset
            return Self.target(for: list[idx + 1 + offset])
        }
        guard let context = eraSongs, let idx = songIndex else { return nil }
        songIndex = idx + 1 + offset
        return Self.target(for: context.versions[idx + 1 + offset], in: context)
    }

    mutating func setArtistEras(_ eras: [EraSongContext]) {
        guard let artist = eras.first.map(Self.artistKey) else { return }
        erasByArtist[artist] = eras
        registrationOrder.removeAll { $0 == artist }
        registrationOrder.append(artist)
        while registrationOrder.count > Self.maxRetainedArtists {
            let evicted = registrationOrder.removeFirst()
            if evicted != eraSongs.map(Self.artistKey) {
                erasByArtist[evicted] = nil
            } else {
                registrationOrder.append(evicted)
                break
            }
        }
        if eraSongs.map(Self.artistKey) == artist {
            eraIndex = nil
        }
    }

    private static let maxRetainedArtists = 4
    private var registrationOrder: [String] = []

    mutating func clearContexts() {
        eraSongs = nil
        playbackList = nil
        songIndex = nil
        listIndex = nil
        eraIndex = nil
    }

    // MARK: - Queue

    mutating func addToQueue(
        _ version: SongVersion,
        artistName: String,
        eraName: String,
        artUrl: String,
        artistSlug: String = "",
        playNext: Bool = false
    ) {
        queueIdCounter += 1
        let item = QueueItem(
            id: queueIdCounter,
            version: version,
            artistName: artistName,
            eraName: eraName,
            artUrl: artUrl,
            artistSlug: artistSlug
        )
        if playNext { queue.insert(item, at: 0) } else { queue.append(item) }
    }

    mutating func removeFromQueue(at index: Int) {
        guard queue.indices.contains(index) else { return }
        queue.remove(at: index)
    }

    mutating func clearQueue() {
        queue.removeAll()
    }

    mutating func moveInQueue(from source: IndexSet, to destination: Int) {
        let moving = source.sorted().compactMap { queue.indices.contains($0) ? queue[$0] : nil }
        guard !moving.isEmpty else { return }
        let movingIds = Set(moving.map(\.id))
        let insertAt = queue.prefix(min(destination, queue.count))
            .filter { !movingIds.contains($0.id) }
            .count
        var remaining = queue.filter { !movingIds.contains($0.id) }
        remaining.insert(contentsOf: moving, at: min(insertAt, remaining.count))
        queue = remaining
    }

    mutating func playFromQueue(at index: Int) -> Target? {
        guard queue.indices.contains(index) else { return nil }
        let item = queue.remove(at: index)
        return Target(
            version: item.version,
            artistName: item.artistName,
            eraName: item.eraName,
            artUrl: item.artUrl,
            artistSlug: item.artistSlug
        )
    }

    // MARK: - Advance

    mutating func next() -> Advance {
        if !queue.isEmpty, let target = playFromQueue(at: 0) {
            return .play(target)
        }

        if let target = playUpcoming(at: 0) { return .play(target) }
        guard playbackList == nil, let context = eraSongs else { return .stop }
        if let nextEra = advanceToNextEra(after: context) {
            eraSongs = nextEra
            songIndex = 0
            if let first = nextEra.versions.first {
                return .play(Self.target(for: first, in: nextEra))
            }
        }
        return .stop
    }

    mutating func previous(currentTime: TimeInterval) -> Advance {
        if currentTime > 3 { return .restart }

        if let list = playbackList {
            if let idx = listIndex, idx > 0, list.indices.contains(idx - 1) {
                listIndex = idx - 1
                return .play(Self.target(for: list[idx - 1]))
            }
            return .restart
        }

        if let context = eraSongs, let idx = songIndex, idx > 0,
           context.versions.indices.contains(idx - 1) {
            songIndex = idx - 1
            return .play(Self.target(for: context.versions[idx - 1], in: context))
        }
        return .restart
    }

    private mutating func advanceToNextEra(after current: EraSongContext) -> EraSongContext? {
        let eras = erasByArtist[Self.artistKey(current)] ?? []
        let startIdx: Int
        if let idx = eraIndex, eras.indices.contains(idx) {
            startIdx = idx + 1
        } else if let idx = Self.indexOfEra(current, in: eras) {
            startIdx = idx + 1
        } else {
            return nil
        }
        for idx in startIdx..<eras.count where !eras[idx].versions.isEmpty {
            eraIndex = idx
            return eras[idx]
        }
        return nil
    }

    // MARK: - Helpers

    private static func target(for item: PlaybackListItem) -> Target {
        Target(
            version: item.version,
            artistName: item.artistName,
            eraName: item.eraName,
            artUrl: item.artUrl,
            artistSlug: item.artistSlug ?? ""
        )
    }

    private static func target(for version: SongVersion, in context: EraSongContext) -> Target {
        Target(
            version: version,
            artistName: context.artistName,
            eraName: context.eraName,
            artUrl: context.artUrl,
            artistSlug: context.artistSlug ?? ""
        )
    }
}
