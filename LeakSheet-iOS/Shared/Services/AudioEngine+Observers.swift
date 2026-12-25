import AVFoundation
import MediaPlayer
import Observation
import OSLog
import SwiftUI

extension AudioEngine {
    // MARK: - Private Setup

    func setupPlayer(with item: AVPlayerItem, restoreTime: TimeInterval = 0, autoPlay: Bool = false) {
        resetPlayerObservers()
        if player == nil {
            player = AVQueuePlayer()
            player?.allowsExternalPlayback = false
            player?.automaticallyWaitsToMinimizeStalling = true
            player?.volume = volume
        }
        let wasReady = prepared?.item === item
        if wasReady {
            prepared = nil
            player?.advanceToNextItem()
        } else {
            player?.replaceCurrentItem(with: item)
        }
        player?.actionAtItemEnd = .none
        installTimeObserver()
        observeItem(item, restoreTime: restoreTime, autoPlay: autoPlay)
        observeTimeControlStatus(for: ObjectIdentifier(item))
        installEndOfTrackObserver(for: item)
        if wasReady, let player { handleTimeControlStatus(player.timeControlStatus) }
    }

    private func resetPlayerObservers() {
        loadingTimeoutTask?.cancel()
        loadingTimeoutTask = nil
        cancelPendingSeek()
        observations.forEach { $0.invalidate() }
        observations = []
        if let observer = timeObserver {
            player?.removeTimeObserver(observer)
            timeObserver = nil
        }
    }

    private func installTimeObserver() {
        var tickCount = 0
        timeObserver = player?.addPeriodicTimeObserver(
            forInterval: CMTime(seconds: 0.1, preferredTimescale: 600),
            queue: .main
        ) { [weak self] time in
            MainActor.assumeIsolated {
                guard let self, self.player?.currentItem != nil else { return }
                if !self.seekInFlight {
                    self.currentTime = time.seconds
                }
                self.accumulateListening(to: time.seconds)
                tickCount += 1
                if tickCount % 30 == 0 {
                    self.updateNowPlayingInfo()
                }
            }
        }
    }

    private func observeItem(_ item: AVPlayerItem, restoreTime: TimeInterval, autoPlay: Bool) {
        let itemID = ObjectIdentifier(item)

        observations.append(item.observe(\.duration, options: .initial) { @Sendable [weak self] item, _ in
            let dur = item.duration
            Task { @MainActor [weak self] in
                guard let self,
                      self.isCurrentItem(itemID),
                      dur.isValid,
                      !dur.isIndefinite,
                      dur.seconds > 0 else { return }
                self.duration = dur.seconds
            }
        })

        observations.append(item.observe(\.status, options: .initial) { @Sendable [weak self] item, _ in
            let status = item.status
            let dur = item.duration
            let errDesc = item.error?.localizedDescription
            Task { @MainActor [weak self] in
                guard let self, self.isCurrentItem(itemID) else { return }
                self.handleItemStatus(
                    status,
                    duration: dur,
                    error: errDesc,
                    restoreTime: restoreTime,
                    autoPlay: autoPlay
                )
            }
        })

        observations.append(item.observe(\.isPlaybackBufferEmpty) { @Sendable [weak self] item, _ in
            let empty = item.isPlaybackBufferEmpty
            Task { @MainActor [weak self] in
                guard let self, self.isCurrentItem(itemID) else { return }
                if empty {
                    self.loading = true
                    self.startLoadingTimeout()
                }
            }
        })
        let keepsUp = \AVPlayerItem.isPlaybackLikelyToKeepUp
        observations.append(item.observe(keepsUp, options: .initial) { @Sendable [weak self] item, _ in
            let keepUp = item.isPlaybackLikelyToKeepUp
            Task { @MainActor [weak self] in
                guard let self, self.isCurrentItem(itemID) else { return }
                if keepUp {
                    self.loading = false
                    self.loadingTimeoutTask?.cancel()
                    self.loadingTimeoutTask = nil
                }
            }
        })
    }

    func reportFailure(_ message: String) {
        let item = player?.currentItem
        let link = currentTrack?.streamableLink
        let url = streamUrl
        Task {
            if let link, await inspector.verdict(for: link)?.problem != nil { return }
            let httpStatus = await item?.errorLog?.events.last?.errorStatusCode
            Telemetry.report(message, category: "Playback", attributes: Self.failureAttributes(
                error: item?.error as NSError?, httpStatus: httpStatus, link: link, streamUrl: url
            ))
        }
    }

    static func failureAttributes(
        error: NSError?, httpStatus: Int?, link: String?, streamUrl: String
    ) -> [String: String] {
        func label(_ error: NSError?) -> String { error.map { "\($0.domain) \($0.code)" } ?? "-" }
        return [
            "host": URL(string: link ?? "")?.host ?? "-",
            "error": label(error),
            "underlying": label(error?.userInfo[NSUnderlyingErrorKey] as? NSError),
            "http": httpStatus.map(String.init) ?? "-",
            "route": streamUrl.hasPrefix(APIClient.baseURL) ? "server" : "direct"
        ]
    }

    private func handleItemStatus(
        _ status: AVPlayerItem.Status, duration dur: CMTime, error errDesc: String?,
        restoreTime: TimeInterval, autoPlay: Bool
    ) {
        switch status {
        case .readyToPlay:
            loading = false
            loadingTimeoutTask?.cancel()
            loadingTimeoutTask = nil
            if dur.isValid, !dur.isIndefinite, dur.seconds > 0 {
                duration = dur.seconds
            }
            if let currentItem = player?.currentItem {
                Task { await self.captureStreamFormat(for: currentItem) }
            }
            if restoreTime > 0 {
                seekTo(restoreTime)
            }
            if autoPlay {
                player?.play()
            }
        case .failed:
            loading = false
            isPlaying = false
            loadingTimeoutTask?.cancel()
            loadingTimeoutTask = nil
            awaitingHostCheck = true
            error = errDesc ?? "Playback failed"
            reportFailure("Playback failed: \(errDesc ?? "unknown")")
            explainIfHostDown()
        default:
            break
        }
    }

    private func observeTimeControlStatus(for itemID: ObjectIdentifier) {
        guard let player else { return }
        observations.append(player.observe(\.timeControlStatus, changeHandler: { @Sendable [weak self] player, _ in
            let status = player.timeControlStatus
            Task { @MainActor [weak self] in
                guard let self, self.isCurrentItem(itemID) else { return }
                self.handleTimeControlStatus(status)
            }
        }))
    }

    private func handleTimeControlStatus(_ status: AVPlayer.TimeControlStatus) {
        switch status {
        case .playing:
            isPlaying = true
            loading = false
            error = ""
            prepareNext()
        case .paused:
            isPlaying = false
            loading = false
            loadingTimeoutTask?.cancel()
            loadingTimeoutTask = nil
        case .waitingToPlayAtSpecifiedRate:
            isPlaying = false
            loading = true
            startLoadingTimeout()
        @unknown default:
            break
        }
        updateNowPlayingInfo()
    }

    private func installEndOfTrackObserver(for item: AVPlayerItem) {
        if let observer = endOfTrackObserver {
            NotificationCenter.default.removeObserver(observer)
            endOfTrackObserver = nil
        }
        endOfTrackObserver = NotificationCenter.default.addObserver(
            forName: AVPlayerItem.didPlayToEndTimeNotification,
            object: item,
            queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated {
                self?.handleEndOfTrack()
            }
        }
    }

    private func handleEndOfTrack() {
        isPlaying = false
        currentTime = 0
        guard Self.autoplaysNext() else {
            player?.pause()
            player?.seek(to: .zero)
            return
        }
        playNext()
    }

    // MARK: - Stream format capture

    private struct AudioTrackFormat {
        var codec: String?
        var sampleRate: Double?
        var channels: Int?
        var bitrateBps: Double?
    }

    private static func aspectRatio(of videoTrack: AVAssetTrack) async -> CGFloat? {
        guard let size = try? await videoTrack.load(.naturalSize),
              let transform = try? await videoTrack.load(.preferredTransform) else { return nil }
        let transformed = size.applying(transform)
        let width = abs(transformed.width)
        let height = abs(transformed.height)
        return width > 0 && height > 0 ? width / height : nil
    }

    private static func audioFormat(of audioTrack: AVAssetTrack) async -> AudioTrackFormat {
        var format = AudioTrackFormat()
        if let descriptions = try? await audioTrack.load(.formatDescriptions),
           let description = descriptions.first {
            if let asbd = CMAudioFormatDescriptionGetStreamBasicDescription(description)?.pointee {
                format.sampleRate = asbd.mSampleRate > 0 ? asbd.mSampleRate : nil
                format.channels = asbd.mChannelsPerFrame > 0 ? Int(asbd.mChannelsPerFrame) : nil
            }
            format.codec = codecName(CMFormatDescriptionGetMediaSubType(description))
        }
        if let rate = try? await audioTrack.load(.estimatedDataRate), rate > 0 {
            format.bitrateBps = Double(rate)
        }
        return format
    }

    private func captureStreamFormat(for item: AVPlayerItem) async {
        guard let trackKey = currentTrack?.id else { return }
        if streamFormat?.trackKey == trackKey { return }

        let loadedTracks = try? await item.asset.load(.tracks)
        if let loadedTracks, currentTrack?.id == trackKey {
            hasVideo = loadedTracks.contains { $0.mediaType == .video }
        }
        if let videoTrack = loadedTracks?.first(where: { $0.mediaType == .video }),
           let ratio = await Self.aspectRatio(of: videoTrack), currentTrack?.id == trackKey {
            videoAspectRatio = ratio
        }
        var format = AudioTrackFormat()
        if let audioTrack = loadedTracks?.first(where: { $0.mediaType == .audio }) {
            format = await Self.audioFormat(of: audioTrack)
        }
        var bitrateBps = format.bitrateBps
        if bitrateBps == nil {
            let log = await item.accessLog
            let indicated = log?.events.last?.indicatedBitrate ?? -1
            bitrateBps = indicated > 0 ? indicated : nil
        }

        guard currentTrack?.id == trackKey, player?.currentItem === item else { return }
        streamFormat = StreamFormatInfo(
            codec: format.codec,
            sampleRateHz: format.sampleRate,
            channels: format.channels,
            indicatedBitrateBps: bitrateBps,
            trackKey: trackKey
        )
    }

    nonisolated static func codecName(_ fourCC: FourCharCode) -> String? {
        switch fourCC {
        case kAudioFormatMPEGLayer3: return "MP3"
        case kAudioFormatMPEG4AAC: return "AAC"
        case kAudioFormatMPEG4AAC_HE, kAudioFormatMPEG4AAC_HE_V2: return "AAC (HE)"
        case kAudioFormatFLAC: return "FLAC"
        case kAudioFormatAppleLossless: return "ALAC"
        case kAudioFormatLinearPCM: return "PCM"
        case kAudioFormatOpus: return "Opus"
        default:
            let bytes = [
                UInt8((fourCC >> 24) & 0xFF), UInt8((fourCC >> 16) & 0xFF),
                UInt8((fourCC >> 8) & 0xFF), UInt8(fourCC & 0xFF)
            ]
            guard bytes.allSatisfy({ $0 >= 0x20 && $0 < 0x7F }) else { return nil }
            return String(decoding: bytes, as: UTF8.self).trimmingCharacters(in: .whitespaces).uppercased()
        }
    }
}
