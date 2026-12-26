import AVFoundation
import MediaPlayer
import Observation
import OSLog
import SwiftUI

extension AudioEngine {
    // MARK: - Queue

    func addToQueue(
        _ version: SongVersion,
        artistName: String = "",
        eraName: String = "",
        artUrl: String = "",
        artistSlug: String = "",
        playNext: Bool = false
    ) {
        logic.addToQueue(
            version,
            artistName: artistName,
            eraName: eraName,
            artUrl: artUrl,
            artistSlug: artistSlug,
            playNext: playNext
        )
        queueChanged()
    }

    func removeFromQueue(at index: Int) {
        logic.removeFromQueue(at: index)
        queueChanged()
    }

    func clearQueue() {
        logic.clearQueue()
        queueChanged()
    }

    private func queueChanged() {
        syncQueue()
        if isPlaying { prepareNext() }
    }

    func moveInQueue(from source: IndexSet, to destination: Int) {
        logic.moveInQueue(from: source, to: destination)
        queueChanged()
    }

    func playFromQueue(at index: Int) {
        guard let target = logic.playFromQueue(at: index) else { return }
        syncQueue()
        play(target)
    }

    func playUpNext(_ item: PlaybackListItem, at offset: Int) {
        guard upNext.indices.contains(offset), upNext[offset] == item,
              let target = logic.playUpcoming(at: offset) else { return }
        play(target)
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
        let context = EraSongContext(
            eraName: eraName,
            artistName: artistName,
            artUrl: artUrl,
            versions: versions,
            artistSlug: artistSlug
        )
        guard let target = logic.playInEra(version, context: context) else { return }
        play(target, skipsUnplayable: skipping)
    }

    func playInList(_ items: [PlaybackListItem], startAt index: Int, skipping: Bool = false) {
        guard let target = logic.playInList(items, startAt: index) else { return }
        play(target, skipsUnplayable: skipping)
    }

    func setArtistEras(_ eras: [EraSongContext]) {
        logic.setArtistEras(eras)
        if isPlaying { prepareNext() }
    }

    func play(_ target: PlaybackQueueLogic.Target, skipsUnplayable: Bool = false) {
        syncQueue()
        playTrack(
            target.version,
            artistName: target.artistName,
            eraName: target.eraName,
            artUrl: target.artUrl,
            artistSlug: target.artistSlug,
            preservingQueueContext: true,
            skipsUnplayable: skipsUnplayable
        )
    }
}
