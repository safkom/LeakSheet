import AVFoundation
import MediaPlayer
import Observation
import OSLog
import SwiftUI

extension AudioEngine {
    // MARK: - Audio Session

    func activateAudioSession() {
        #if os(macOS)
        #else
        let session = AVAudioSession.sharedInstance()
        if !audioCategoryConfigured {
            do {
                try session.setCategory(.playback, mode: .default, options: [])
                audioCategoryConfigured = true
            } catch {
                Self.log.warning("Failed to set audio session category: \(error)")
            }
        }
        session.activate(options: []) { @Sendable activated, error in
            if let error {
                Self.log.warning("Audio session activation failed (activated=\(activated)): \(error)")
            }
        }
        #endif
    }

    func isCurrentItem(_ id: ObjectIdentifier) -> Bool {
        player?.currentItem.map(ObjectIdentifier.init) == id
    }

    func startLoadingTimeout() {
        loadingTimeoutTask?.cancel()
        loadingTimeoutTask = Task { @MainActor [weak self] in
            try? await Task.sleep(for: .seconds(15))
            guard !Task.isCancelled, let self, self.loading else { return }
            self.loading = false
            self.isPlaying = false
            self.awaitingHostCheck = true
            self.error = "Connection timed out — try again"
            let item = self.player?.currentItem
            Telemetry.report("Stream timed out", category: "Playback", attributes: Self.failureAttributes(
                error: item?.error as NSError?,
                httpStatus: item?.errorLog()?.events.last?.errorStatusCode,
                link: self.currentTrack?.streamableLink, streamUrl: self.streamUrl
            ))
            self.player?.pause()
            self.explainIfHostDown()
        }
    }

    func explainIfHostDown() {
        let link = currentTrack?.streamableLink
        Task { [weak self] in
            await HostHealthStore.shared.refresh(force: true)
            guard let self else { return }
            self.awaitingHostCheck = false
            if let link, link == self.currentTrack?.streamableLink, !self.error.isEmpty,
               let host = HostHealthStore.shared.downHost(for: link) {
                self.error = "\(host) is down right now. Try again in a minute."
            } else if !self.error.isEmpty {
                AccessibilityNotification.Announcement(self.error).post()
            }
        }
    }

    func playNext() {
        let advance = logic.next()
        syncQueue()
        switch advance {
        case .play(let target):
            play(target)
        case .restart:
            seekTo(0)
        case .stop:
            stopTrack()
        }
    }

    func playPrevious() {
        switch logic.previous(currentTime: currentTime) {
        case .play(let target):
            play(target)
        case .restart:
            seekTo(0)
        case .stop:
            stopTrack()
        }
    }

    // MARK: - Now Playing / Remote Commands

    func setupRemoteCommands() {
        let commandCenter = MPRemoteCommandCenter.shared()

        commandCenter.playCommand.addTarget { @Sendable [weak self] _ in
            Task { @MainActor in self?.resumePlayback() }
            return .success
        }
        commandCenter.pauseCommand.addTarget { @Sendable [weak self] _ in
            Task { @MainActor in
                self?.resumeAfterInterruption = false
                self?.player?.pause()
            }
            return .success
        }
        #if !os(tvOS)
        commandCenter.togglePlayPauseCommand.addTarget { @Sendable [weak self] _ in
            Task { @MainActor in self?.togglePlay() }
            return .success
        }
        #endif
        commandCenter.nextTrackCommand.addTarget { @Sendable [weak self] _ in
            Task { @MainActor in self?.playNext() }
            return .success
        }
        commandCenter.previousTrackCommand.addTarget { @Sendable [weak self] _ in
            Task { @MainActor in self?.playPrevious() }
            return .success
        }
        commandCenter.changePlaybackPositionCommand.addTarget { @Sendable [weak self] event in
            guard let event = event as? MPChangePlaybackPositionCommandEvent else { return .commandFailed }
            let position = event.positionTime
            Task { @MainActor in self?.seekTo(position) }
            return .success
        }
        commandCenter.skipForwardCommand.isEnabled = false
        commandCenter.skipBackwardCommand.isEnabled = false
    }

    func setupInterruptionHandling() {
        #if os(macOS)
        #else
        interruptionObserver = NotificationCenter.default.addObserver(
            forName: AVAudioSession.didBecomeInactiveNotification,
            object: AVAudioSession.sharedInstance(),
            queue: .main
        ) { [weak self] notification in
            let context = notification.userInfo?[AVAudioSession.deactivationContextKey]
                as? AVAudioSession.DeactivationContext
            let systemDeactivated = context?.source == .system
            MainActor.assumeIsolated {
                guard let self, systemDeactivated else { return }
                self.resumeAfterInterruption = self.isPlaying
                self.isPlaying = false
            }
        }

        resumptionObserver = NotificationCenter.default.addObserver(
            forName: AVAudioSession.resumptionRecommendationNotification,
            object: AVAudioSession.sharedInstance(),
            queue: .main
        ) { [weak self] notification in
            let context = notification.userInfo?[AVAudioSession.resumptionContextKey]
                as? AVAudioSession.ResumptionContext
            let shouldResume = context?.recommendation == .shouldResume
            MainActor.assumeIsolated {
                guard let self, shouldResume, self.resumeAfterInterruption else { return }
                self.resumeAfterInterruption = false
                AVAudioSession.sharedInstance().activate(options: []) { @Sendable _, _ in }
                self.player?.play()
            }
        }

        routeChangeObserver = NotificationCenter.default.addObserver(
            forName: AVAudioSession.routeChangeNotification,
            object: AVAudioSession.sharedInstance(),
            queue: .main
        ) { [weak self] notification in
            let rawReason = notification.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt
            let reason = rawReason.flatMap(AVAudioSession.RouteChangeReason.init(rawValue:))
            MainActor.assumeIsolated {
                guard let self, reason == .oldDeviceUnavailable else { return }
                self.resumeAfterInterruption = false
                self.player?.pause()
                self.isPlaying = false
            }
        }
        #endif
    }

    func updateNowPlayingInfo() {
        guard let track = currentTrack else {
            clearNowPlayingInfo()
            return
        }

        var info = [String: Any]()

        var title = track.name
        if let badge = Badge(rawValue: track.badge ?? "") {
            title = "\(badge.emoji) \(title)"
        }
        if let tag = track.versionTag {
            title += " [\(tag)]"
        }

        info[MPMediaItemPropertyTitle] = title
        info[MPMediaItemPropertyArtist] = artistName
        info[MPMediaItemPropertyAlbumTitle] = eraName
        info[MPMediaItemPropertyPlaybackDuration] = duration
        info[MPNowPlayingInfoPropertyElapsedPlaybackTime] = currentTime
        info[MPNowPlayingInfoPropertyPlaybackRate] = isPlaying ? 1.0 : 0.0

        if let cached = cachedArtwork, cachedArtworkUrl == artUrl {
            info[MPMediaItemPropertyArtwork] = cached
        }

        MPNowPlayingInfoCenter.default().nowPlayingInfo = info
        #if os(macOS)
        MPNowPlayingInfoCenter.default().playbackState = isPlaying ? .playing : .paused
        #endif

        if !artUrl.isEmpty, artworkAttemptedUrl != artUrl {
            let targetUrl = artUrl
            artworkAttemptedUrl = targetUrl
            Task {
                await loadNowPlayingArtwork(targetUrl: targetUrl)
            }
        }
    }

    private nonisolated static func makeArtwork(from image: CGImage) -> MPMediaItemArtwork {
        let size = CGSize(width: image.width, height: image.height)
        return MPMediaItemArtwork(boundsSize: size) { _ in platformImage(image) }
    }

    private func loadNowPlayingArtwork(targetUrl: String) async {
        guard !targetUrl.isEmpty else { return }
        var fullURL = targetUrl
        if fullURL.hasPrefix("//") { fullURL = "https:" + fullURL }
        guard let proxyURL = APIClient.shared.imageProxyURL(for: fullURL, width: 1600) else { return }

        guard let image = await ImageCache.shared.loadImage(from: proxyURL, maxPixelSize: 1600) else { return }
        guard artUrl == targetUrl else { return }

        let artwork = Self.makeArtwork(from: image)
        cachedArtworkUrl = targetUrl
        cachedArtwork = artwork

        var info = MPNowPlayingInfoCenter.default().nowPlayingInfo ?? [:]
        info[MPMediaItemPropertyArtwork] = artwork
        MPNowPlayingInfoCenter.default().nowPlayingInfo = info
    }

    func clearNowPlayingInfo() {
        MPNowPlayingInfoCenter.default().nowPlayingInfo = nil
        #if os(macOS)
        MPNowPlayingInfoCenter.default().playbackState = .stopped
        #endif
    }

    // MARK: - Duration Parsing

    nonisolated static func parseDuration(_ str: String?) -> TimeInterval {
        let marks = CharacterSet(charactersIn: "~≈≥≤<>*+?").union(.whitespacesAndNewlines)
        guard let str = str?.trimmingCharacters(in: marks), !str.isEmpty else { return 0 }
        let parts = str.split(separator: ":")
        let nums = parts.compactMap { Double($0) }
        guard nums.count == parts.count else { return 0 }
        switch nums.count {
        case 2: return nums[0] * 60 + nums[1]
        case 3: return nums[0] * 3600 + nums[1] * 60 + nums[2]
        default: return 0
        }
    }
}
