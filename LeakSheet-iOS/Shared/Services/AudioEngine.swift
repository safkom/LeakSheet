import AVFoundation
import MediaPlayer
import Observation
import OSLog
import SwiftUI

@MainActor
@Observable
final class AudioEngine {
    static let shared = AudioEngine()

    static let autoplayNextKey = "leaksheet_autoplay_next"
    static let originalQualityKey = "leaksheet_streaming_mode"

    nonisolated static let log = Logger(subsystem: "si.safko.LeakSheet", category: "Audio")

    // MARK: - State

    var volume: Float = UserDefaults.standard.object(forKey: "playerVolume") as? Float ?? 1 {
        didSet {
            player?.volume = volume
            UserDefaults.standard.set(volume, forKey: "playerVolume")
        }
    }

    var currentTrack: SongVersion?
    var artistName = ""
    private(set) var artistSlug = ""
    var eraName = ""
    var artUrl = ""
    var isPlaying = false
    var currentTime: TimeInterval = 0
    var duration: TimeInterval = 0
    var loading = false
    var error = "" {
        didSet {
            guard !error.isEmpty, error != oldValue, !awaitingHostCheck else { return }
            AccessibilityNotification.Announcement(error).post()
        }
    }
    var streamUrl = ""
    var streamFormat: StreamFormatInfo?

    var logic = PlaybackQueueLogic()

    private(set) var queue: [QueueItem] = []
    private(set) var upNext: [PlaybackListItem] = []
    private(set) var upNextCount = 0

    // MARK: - Private
    var audioCategoryConfigured = false

    var player: AVQueuePlayer?
    @ObservationIgnored var prepared: (url: URL, item: AVPlayerItem)?
    @ObservationIgnored var prepareTask: Task<Void, Never>?
    @ObservationIgnored let inspector: FileInspector
    @ObservationIgnored let playbackURL: (String) -> URL?
    @ObservationIgnored let savesData: () -> Bool
    @ObservationIgnored var skipsUnplayable = false
    var currentPlayer: AVPlayer? { player }
    var hasVideo = false
    var videoAspectRatio: Double?
    var timeObserver: Any?
    var observations: [NSKeyValueObservation] = []
    var endOfTrackObserver: (any NSObjectProtocol)?
    var interruptionObserver: (any NSObjectProtocol)?
    var resumptionObserver: (any NSObjectProtocol)?
    @ObservationIgnored var resumeAfterInterruption = false
    @ObservationIgnored var awaitingHostCheck = false
    var loadingTimeoutTask: Task<Void, Never>?
    @ObservationIgnored var fileCheckTask: Task<Void, Never>?
    var routeChangeObserver: (any NSObjectProtocol)?
    var seekInFlight = false
    @ObservationIgnored private var listenedSeconds: TimeInterval = 0
    @ObservationIgnored private var lastTickTime: TimeInterval?
    @ObservationIgnored private var recordedThisLoad = false
    private var seekGeneration = 0
    var cachedArtworkUrl: String?
    var cachedArtwork: MPMediaItemArtwork?
    var artworkAttemptedUrl: String?

    init(
        inspector: FileInspector = .shared,
        playbackURL: @escaping (String) -> URL? = { AudioEngine.playbackURL(for: $0) },
        savesData: @escaping () -> Bool = { AudioEngine.networkSavesData }
    ) {
        self.savesData = savesData
        self.inspector = inspector
        self.playbackURL = playbackURL
        _ = savesData()
        setupRemoteCommands()
        setupInterruptionHandling()
    }

    // MARK: - Playback

    func playTrack(
        _ version: SongVersion?,
        artistName: String = "",
        eraName: String = "",
        artUrl: String = "",
        artistSlug: String = "",
        preservingQueueContext: Bool = false,
        skipsUnplayable: Bool = false,
        resumeAt: TimeInterval = 0
    ) {
        self.skipsUnplayable = skipsUnplayable
        fileCheckTask?.cancel()
        if !preservingQueueContext {
            logic.clearContexts()
            syncQueue()
        }
        resetTrackState(version, artistName: artistName, eraName: eraName, artUrl: artUrl, artistSlug: artistSlug)
        guard let version, let link = version.streamableLink else {
            stopWithoutStream()
            return
        }
        guard let url = playbackURL(link) else {
            error = "Stream host not supported"
            Telemetry.report(
                "Unsupported stream host",
                category: "Playback",
                attributes: ["host": URL(string: link)?.host ?? "-"]
            )
            stopWithoutStream()
            return
        }

        if let problem = inspector.known(link)?.problem {
            giveUp(problem)
            return
        }

        activateAudioSession()

        streamUrl = url.absoluteString
        loading = true

        setupPlayer(with: takeItem(for: url), restoreTime: resumeAt)
        if loading { startLoadingTimeout() }
        player?.play()
        updateNowPlayingInfo()
        Task { await HostHealthStore.shared.refresh() }

        checkFile(link)
    }

    func pause() {
        guard let player, player.timeControlStatus != .paused else { return }
        resumeAfterInterruption = false
        player.pause()
        isPlaying = false
    }

    func togglePlay() {
        guard let player, let item = player.currentItem, item.status != .failed else {
            retryCurrent()
            return
        }

        if player.timeControlStatus != .paused {
            resumeAfterInterruption = false
            player.pause()
            isPlaying = false
        } else {
            player.play()
        }
    }

    func retryCurrent() {
        guard let track = currentTrack else { return }
        track.streamableLink.map(inspector.forget)
        playTrack(track, artistName: artistName, eraName: eraName, artUrl: artUrl,
                  artistSlug: artistSlug, preservingQueueContext: true, resumeAt: currentTime)
    }

    func resumePlayback() {
        guard !isPlaying else { return }
        guard let player, let item = player.currentItem, item.status != .failed else {
            retryCurrent()
            return
        }
        player.play()
    }

    func seekTo(_ time: TimeInterval) {
        guard let player else { return }

        let cmTime = CMTime(seconds: time, preferredTimescale: 600)
        seekGeneration &+= 1
        let generation = seekGeneration
        seekInFlight = true
        currentTime = time
        player.seek(to: cmTime, toleranceBefore: .zero, toleranceAfter: .zero) { [weak self] _ in
            Task { @MainActor [weak self] in
                guard let self, generation == self.seekGeneration else { return }
                self.seekInFlight = false
                self.updateNowPlayingInfo()
            }
        }
    }

    func cancelPendingSeek() {
        seekGeneration &+= 1
        seekInFlight = false
    }

    func stopTrack() {
        streamFormat = nil
        cancelPendingSeek()
        loadingTimeoutTask?.cancel()
        loadingTimeoutTask = nil
        fileCheckTask?.cancel()
        dropPrepared()
        observations.forEach { $0.invalidate() }
        observations = []
        if let observer = timeObserver {
            player?.removeTimeObserver(observer)
            timeObserver = nil
        }
        if let observer = endOfTrackObserver {
            NotificationCenter.default.removeObserver(observer)
            endOfTrackObserver = nil
        }
        player?.pause()
        if let asset = player?.currentItem?.asset as? AVURLAsset {
            asset.cancelLoading()
        }
        player?.replaceCurrentItem(with: nil)
        currentTrack = nil
        isPlaying = false
        currentTime = 0
        duration = 0
        loading = false
        error = ""
        streamUrl = ""
        artUrl = ""
        artistSlug = ""
        cachedArtworkUrl = nil
        cachedArtwork = nil
        artworkAttemptedUrl = nil
        hasVideo = false
        videoAspectRatio = nil
        logic.clearContexts()
        syncQueue()
        clearNowPlayingInfo()
    }

    func syncQueue() {
        queue = logic.queue
        upNext = logic.upcoming(limit: Self.upNextLimit)
        upNextCount = logic.upcomingCount
    }

    private static let upNextLimit = 50

    func handleForegrounding() {
        FavouritesManager.shared.reloadIfUnread()
        ListeningHistory.shared.reloadIfUnread()
    }

    func handleBackgrounding() {
        #if canImport(UIKit)
        let assertion = UIApplication.shared.beginBackgroundTask(withName: "Flush saved state") { [weak self] in
            self?.endFlushAssertions()
        }
        flushAssertions.insert(assertion)
        #endif
        Task {
            await FavouritesManager.shared.flush()
            await ListeningHistory.shared.flush()
            await EraColorExtractor.shared.flush()
            #if canImport(UIKit)
            if flushAssertions.remove(assertion) != nil { UIApplication.shared.endBackgroundTask(assertion) }
            #endif
        }
    }

    #if canImport(UIKit)
    private var flushAssertions: Set<UIBackgroundTaskIdentifier> = []

    private func endFlushAssertions() {
        flushAssertions.forEach(UIApplication.shared.endBackgroundTask)
        flushAssertions.removeAll()
    }
    #endif

    func accumulateListening(to position: TimeInterval) {
        defer { lastTickTime = position }
        guard isPlaying, let last = lastTickTime else { return }
        let delta = position - last
        guard delta > 0, delta < 1 else { return }
        listenedSeconds += delta
        guard !recordedThisLoad, let track = currentTrack,
              PlayThreshold.reached(listened: listenedSeconds, duration: duration)
        else { return }
        recordedThisLoad = true
        ListeningHistory.shared.record(
            track, artistSlug: artistSlug, artistName: artistName,
            eraName: eraName, eraArt: artUrl.isEmpty ? nil : artUrl
        )
    }
}

extension AudioEngine {
    private func resetTrackState(
        _ version: SongVersion?, artistName: String, eraName: String, artUrl: String, artistSlug: String
    ) {
        currentTrack = version
        self.artistName = artistName
        self.artistSlug = artistSlug.isEmpty ? artistName.slugified : artistSlug
        self.eraName = eraName
        self.artUrl = artUrl
        currentTime = 0
        error = ""
        streamFormat = nil
        hasVideo = false
        videoAspectRatio = nil
        duration = Self.parseDuration(version?.trackLength)
        listenedSeconds = 0
        lastTickTime = nil
        recordedThisLoad = false
    }

    func stopWithoutStream() {
        dropPrepared()
        loadingTimeoutTask?.cancel()
        loadingTimeoutTask = nil
        player?.pause()
        player?.replaceCurrentItem(with: nil)
        streamUrl = ""
        isPlaying = false
        loading = false
        updateNowPlayingInfo()
    }
}
