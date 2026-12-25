import AVFoundation

extension AudioEngine {
    func checkFile(_ link: String) {
        fileCheckTask = Task { [weak self, inspector] in
            guard let verdict = await inspector.verdict(for: link), let self, !Task.isCancelled else { return }
            if verdict == .video { hasVideo = true }
            guard let problem = verdict.problem, player?.currentItem?.status != .readyToPlay else { return }
            let wasPaused = player?.timeControlStatus == .paused
            giveUp(problem)
            if wasPaused { player?.pause() }
        }
    }

    func giveUp(_ problem: String) {
        if skipsUnplayable {
            advance(orShow: problem)
        } else {
            show(problem)
        }
    }

    func advance(orShow problem: String?) {
        var next = logic.next()
        while case .play(let target) = next, isKnownUnplayable(target) { next = logic.next() }
        syncQueue()
        switch next {
        case .play(let target):
            play(target, skipsUnplayable: true)
        case .restart:
            seekTo(0)
        case .stop:
            if let problem { show(problem) } else { stopTrack() }
        }
    }

    func previousPlayable() -> PlaybackQueueLogic.Advance {
        var back = logic
        var step = back.previous(currentTime: currentTime)
        while case .play(let target) = step, isKnownUnplayable(target) { step = back.previous(currentTime: 0) }
        if case .play = step { logic = back }
        return step
    }

    private func show(_ problem: String) {
        stopWithoutStream()
        awaitingHostCheck = false
        error = problem
    }

    private func isKnownUnplayable(_ target: PlaybackQueueLogic.Target) -> Bool {
        target.version.streamableLink.flatMap(inspector.known)?.problem != nil
    }
}
