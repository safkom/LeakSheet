import AVFoundation
import Network

extension AudioEngine {
    private static let lookahead = 10

    private static let network = {
        let monitor = NWPathMonitor()
        monitor.start(queue: .global(qos: .utility))
        return monitor
    }()

    static var networkSavesData: Bool { network.currentPath.isConstrained }

    static func autoplaysNext(in defaults: UserDefaults = .standard) -> Bool {
        defaults.object(forKey: autoplayNextKey) == nil || defaults.bool(forKey: autoplayNextKey)
    }

    static func prefersOriginalQuality(in defaults: UserDefaults = .standard) -> Bool {
        defaults.object(forKey: originalQualityKey) == nil || defaults.bool(forKey: originalQualityKey)
    }

    static func playbackURL(for link: String) -> URL? {
        guard let url = StreamResolver.streamURL(for: link) else { return nil }
        return prefersOriginalQuality() ? StreamResolver.originalQualityURL(for: link) ?? url : url
    }

    func prepareNext() {
        prepareTask?.cancel()
        guard currentTrack != nil, Self.autoplaysNext(), !savesData() else {
            dropPrepared()
            return
        }
        prepareTask = Task { [weak self] in await self?.prepareFirstPlayable() }
    }

    func dropPrepared() {
        prepareTask?.cancel()
        if let prepared { player?.remove(prepared.item) }
        prepared = nil
    }

    func takeItem(for url: URL) -> AVPlayerItem {
        prepareTask?.cancel()
        if let prepared, prepared.url == url, prepared.item.isPlaybackLikelyToKeepUp {
            return prepared.item
        }
        dropPrepared()
        return Self.playerItem(for: url)
    }

    private func prepareFirstPlayable() async {
        guard !Task.isCancelled else { return }
        var ahead = logic
        for _ in 0..<Self.lookahead {
            guard case .play(let target) = ahead.next(),
                  let link = target.version.streamableLink,
                  let url = playbackURL(link) else { break }
            let verdict = await inspector.verdict(for: link)
            guard !Task.isCancelled else { return }
            if verdict?.problem == nil {
                enqueue(url)
                return
            }
        }
        if !Task.isCancelled { dropPrepared() }
    }

    private func enqueue(_ url: URL) {
        guard prepared?.url != url else { return }
        dropPrepared()
        guard let player, let current = player.currentItem else { return }
        let item = Self.playerItem(for: url)
        guard player.canInsert(item, after: current) else { return }
        player.insert(item, after: current)
        prepared = (url, item)
    }

    private static func playerItem(for url: URL) -> AVPlayerItem {
        let item = AVPlayerItem(url: url)
        item.preferredForwardBufferDuration = 10
        return item
    }
}
