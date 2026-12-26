import AVFoundation
import Foundation
import Observation

@MainActor
@Observable
final class PlayerViewModel {
    static let shared = PlayerViewModel()

    private let engine: AudioEngine
    @ObservationIgnored private var smartShuffleGeneration = 0

    var currentTrack: SongVersion? { engine.currentTrack }
    var artistName: String { engine.artistName }
    var artistSlug: String { engine.artistSlug }
    var eraName: String { engine.eraName }

    var detailPayload: SongDetailPayload? {
        currentTrack.map {
            SongDetailPayload(
                song: nil, version: $0, artistName: artistName, artistSlug: artistSlug,
                eraName: eraName, eraArt: artUrl.isEmpty ? nil : artUrl
            )
        }
    }

    func queueCurrentTrack() {
        guard let currentTrack else { return }
        addToQueue(
            currentTrack, artistName: artistName, eraName: eraName, artUrl: artUrl, artistSlug: artistSlug
        )
    }

    func isNowPlaying(_ version: SongVersion?, inEra era: String) -> Bool {
        guard let version, let current = currentTrack else { return false }
        guard current.name == version.name,
              current.versionTag == version.versionTag else { return false }
        if !eraName.isEmpty, !era.isEmpty, eraName != era { return false }
        return current.links == version.links
    }
    var artUrl: String { engine.artUrl }
    var isPlaying: Bool { engine.isPlaying }
    var currentTime: TimeInterval { engine.currentTime }
    var duration: TimeInterval { engine.duration }
    var volume: Float {
        get { engine.volume }
        set { engine.volume = newValue }
    }
    var loading: Bool { engine.loading }
    var error: String { engine.error }
    var queue: [QueueItem] { engine.queue }
    var upNext: [PlaybackListItem] { engine.upNext }
    var upNextCount: Int { engine.upNextCount }
    var streamFormat: StreamFormatInfo? { engine.streamFormat }
    var hasVideo: Bool { engine.hasVideo }
    var videoAspectRatio: Double? { engine.videoAspectRatio }
    var avPlayer: AVPlayer? { engine.currentPlayer }

    var seeking: Bool = false
    var seekValue: TimeInterval = 0
    var displayTime: TimeInterval { seeking ? seekValue : currentTime }

    var scrubPosition: TimeInterval {
        get { displayTime }
        set { seekValue = newValue }
    }

    init(engine: AudioEngine = .shared) {
        self.engine = engine
    }

    func playTrack(
        _ version: SongVersion,
        artistName: String = "",
        eraName: String = "",
        artUrl: String = "",
        artistSlug: String = ""
    ) {
        engine.playTrack(version, artistName: artistName, eraName: eraName, artUrl: artUrl, artistSlug: artistSlug)
    }

    func togglePlay() {
        engine.togglePlay()
    }

    func retryCurrent() {
        engine.retryCurrent()
    }

    func seekTo(_ time: TimeInterval) {
        engine.seekTo(time)
    }

    func addToQueue(
        _ version: SongVersion,
        artistName: String = "",
        eraName: String = "",
        artUrl: String = "",
        artistSlug: String = "",
        playNext: Bool = false
    ) {
        engine.addToQueue(
            version,
            artistName: artistName,
            eraName: eraName,
            artUrl: artUrl,
            artistSlug: artistSlug,
            playNext: playNext
        )
    }

    func removeFromQueue(at index: Int) {
        engine.removeFromQueue(at: index)
    }

    func clearQueue() {
        engine.clearQueue()
    }

    func moveInQueue(from source: IndexSet, to destination: Int) {
        engine.moveInQueue(from: source, to: destination)
    }

    func playFromQueue(at index: Int) {
        engine.playFromQueue(at: index)
    }

    func playUpNext(_ item: PlaybackListItem, at offset: Int) {
        engine.playUpNext(item, at: offset)
    }

    func playNext() {
        engine.playNext()
    }

    func playPrevious() {
        engine.playPrevious()
    }

    func playInEra(
        _ version: SongVersion,
        eraName: String,
        artistName: String,
        artUrl: String,
        versions: [SongVersion],
        artistSlug: String? = nil,
        skipping: Bool = false
    ) {
        engine.playInEra(
            version,
            eraName: eraName,
            artistName: artistName,
            artUrl: artUrl,
            versions: versions,
            artistSlug: artistSlug,
            skipping: skipping
        )
    }

    func setArtistEras(_ eras: [EraSongContext]) {
        engine.setArtistEras(eras)
    }

    func playInList(_ items: [PlaybackListItem], startAt index: Int) {
        engine.playInList(items, startAt: index)
    }

    func playAll(_ items: [PlaybackListItem]) {
        engine.playInList(items, startAt: 0, skipping: true)
    }

    // MARK: - Whole-era actions

    func playEra(_ era: FilteredEra, artistName: String, artistSlug: String) {
        let versions = era.streamableVersions
        guard let first = versions.first else { return }
        playInEra(first, eraName: era.era.name, artistName: artistName, artUrl: era.era.artUrl ?? "",
                  versions: versions, artistSlug: artistSlug, skipping: true)
    }

    func shuffleEra(_ era: FilteredEra, artistName: String, artistSlug: String) {
        let items = era.streamableVersions.shuffled().map {
            PlaybackListItem(version: $0, artistName: artistName, eraName: era.era.name,
                             artUrl: era.era.artUrl ?? "", artistSlug: artistSlug)
        }
        playAll(items)
    }

    // MARK: - Radio

    func playEraRadio(_ era: FilteredEra, artistName: String, artistSlug: String) {
        var rng = SystemRandomNumberGenerator()
        playAll(RadioBuilder.eraRadio(era: era, artistName: artistName, artistSlug: artistSlug, using: &rng))
    }

    func playCreditRadio(_ versions: [CreditProfile.Credited], artistName: String, artistSlug: String) {
        var rng = SystemRandomNumberGenerator()
        playAll(RadioBuilder.creditRadio(versions: versions, artistName: artistName, artistSlug: artistSlug,
                                         using: &rng))
    }

    func playNewestLeaks(_ artist: Artist) {
        playAll(RadioBuilder.newestLeaks(artist: artist))
    }

    func playSmartShuffle(_ entries: [FavouritesManager.FavouriteEntry]) async {
        smartShuffleGeneration += 1
        let generation = smartShuffleGeneration
        let playingAtStart = engine.currentTrack?.id
        let favourites: [PlaybackListItem] = entries.compactMap { entry in
            guard let version = entry.toSongVersion, version.isStreamable else { return nil }
            return PlaybackListItem(version: version, artistName: entry.artistName, eraName: entry.eraName,
                                    artUrl: entry.eraArt ?? "", artistSlug: entry.artistSlug)
        }
        var artists: [Artist] = []
        for url in Set(entries.compactMap(\.sourceUrl)) {
            if let artist = await CacheService.shared.getCachedArtist(for: url) { artists.append(artist) }
        }
        var rng = SystemRandomNumberGenerator()
        let station = RadioBuilder.smartShuffle(
            favourites: favourites,
            candidatesByEra: RadioBuilder.candidatesByEra(artists: artists),
            isHeard: { ListeningHistory.shared.isHeard(
                $0.version,
                artistSlug: $0.artistSlug ?? "",
                eraName: $0.eraName
            ) },
            using: &rng
        )
        guard generation == smartShuffleGeneration, engine.currentTrack?.id == playingAtStart else { return }
        playAll(station)
    }

    func queueEra(_ era: FilteredEra, artistName: String, artistSlug: String) {
        for version in era.streamableVersions {
            addToQueue(version, artistName: artistName, eraName: era.era.name,
                       artUrl: era.era.artUrl ?? "", artistSlug: artistSlug)
        }
    }
}
