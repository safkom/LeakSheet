import AVFoundation
import Foundation
import Testing

@testable import LeakSheet

@MainActor
@Suite(.serialized, .audioReady, .timeLimit(.minutes(1)))
struct AudioEnginePrepareTests {
    private func preparedName(_ engine: AudioEngine) -> String? {
        engine.prepared?.url.deletingPathExtension().lastPathComponent
    }

    private func playing(_ names: [String], zips: Set<String> = []) async throws -> AudioEngine {
        let files = try AudioFixture()
        let list = try names.map { zips.contains($0) ? try files.zip($0) : try files.song($0) }
        let engine = files.engine(zips: zips)
        engine.playInList(list.map(AudioFixture.item), startAt: 0)
        #expect(await AudioFixture.waitUntil { engine.isPlaying })
        return engine
    }

    @Test func `the next song is ready and takes over as it is`() async throws {
        let engine = try await playing(["one", "two", "three"])
        #expect(await AudioFixture.waitUntil { engine.prepared?.item.isPlaybackLikelyToKeepUp == true })
        let ready = try #require(engine.prepared?.item)
        engine.playNext()
        #expect(engine.currentPlayer?.currentItem === ready)
        #expect(engine.isPlaying && !engine.loading)
        #expect(await AudioFixture.waitUntil { engine.duration > 29 && engine.streamFormat != nil })
        #expect(await AudioFixture.waitUntil { preparedName(engine) == "three" })
        #expect(engine.player?.items().count == 2)
        engine.stopTrack()
    }

    @Test func `the end of a song moves on to the ready one`() async throws {
        let engine = try await playing(["one", "two"])
        #expect(await AudioFixture.waitUntil { engine.prepared?.item.isPlaybackLikelyToKeepUp == true })
        engine.seekTo(29.8)
        #expect(await AudioFixture.waitUntil { engine.currentTrack?.name == "two" && engine.isPlaying })
        #expect(await AudioFixture.waitUntil { engine.currentTime > 0.1 })
        engine.stopTrack()
    }

    @Test func `a changed queue changes the ready song`() async throws {
        let engine = try await playing(["one", "two"])
        #expect(await AudioFixture.waitUntil { preparedName(engine) == "two" })
        engine.addToQueue(SongVersion(name: "queued", links: ["https://pillows.su/f/queued"]), playNext: true)
        #expect(await AudioFixture.waitUntil { preparedName(engine) == "queued" })
        engine.clearQueue()
        #expect(await AudioFixture.waitUntil { preparedName(engine) == "two" })
        #expect(engine.player?.items().count == 2)
        engine.stopTrack()
    }

    @Test func `a zip ahead is passed over`() async throws {
        let engine = try await playing(["one", "stems", "two"], zips: ["stems"])
        #expect(await AudioFixture.waitUntil { preparedName(engine) == "two" })
        engine.playNext()
        #expect(engine.currentTrack?.name == "two")
        engine.stopTrack()
    }

    @Test func `picking another song drops the ready one`() async throws {
        let engine = try await playing(["one", "two", "three"])
        #expect(await AudioFixture.waitUntil { preparedName(engine) == "two" })
        engine.playTrack(SongVersion(name: "three", links: ["https://pillows.su/f/three"]))
        #expect(engine.prepared == nil)
        #expect(engine.player?.items().count == 1)
        #expect(await AudioFixture.waitUntil { engine.isPlaying })
        #expect(engine.currentTrack?.name == "three")
        engine.stopTrack()
        #expect(engine.player?.items().isEmpty == true)
    }

    @Test func `a ready song that cannot play is loaded afresh`() async throws {
        let engine = try await playing(["one", "two"])
        #expect(await AudioFixture.waitUntil { engine.prepared != nil })
        let broken = AVPlayerItem(url: URL(filePath: "/invented/missing.wav"))
        engine.prepared?.item = broken
        engine.playNext()
        #expect(engine.currentPlayer?.currentItem !== broken)
        #expect(await AudioFixture.waitUntil { engine.isPlaying })
        engine.stopTrack()
    }

    @Test func `a song that loads has a time limit and one that plays has none`() async throws {
        let engine = try await playing(["one", "two"])
        #expect(engine.loadingTimeoutTask == nil)
        #expect(await AudioFixture.waitUntil { engine.prepared?.item.isPlaybackLikelyToKeepUp == true })
        engine.playNext()
        #expect(engine.loadingTimeoutTask == nil)
        engine.playPrevious()
        #expect(engine.loading && engine.loadingTimeoutTask != nil)
        engine.stopTrack()
        #expect(engine.loadingTimeoutTask == nil)
    }

    @Test func `nothing is loaded ahead in Low Data Mode, and what was ready goes`() async throws {
        let files = try AudioFixture()
        let list = try ["one", "two"].map { AudioFixture.item(try files.song($0)) }
        var savesData = false
        let engine = files.engine(savesData: { savesData })
        engine.playInList(list, startAt: 0)
        #expect(await AudioFixture.waitUntil { preparedName(engine) == "two" })
        savesData = true
        engine.prepareNext()
        #expect(engine.prepared == nil)
        engine.stopTrack()
    }

    @Test func `nothing is loaded ahead without autoplay`() async throws {
        let engine = try await playing(["one", "two"])
        #expect(await AudioFixture.waitUntil { preparedName(engine) == "two" })
        let stored = UserDefaults.standard.object(forKey: AudioEngine.autoplayNextKey)
        defer { UserDefaults.standard.set(stored, forKey: AudioEngine.autoplayNextKey) }
        UserDefaults.standard.set(false, forKey: AudioEngine.autoplayNextKey)
        engine.prepareNext()
        #expect(engine.prepared == nil)
        engine.stopTrack()
    }

    @Test func `the last song has nothing ready`() async throws {
        let engine = try await playing(["one"])
        try await Task.sleep(for: .milliseconds(200))
        #expect(engine.prepared == nil)
        engine.stopTrack()
    }
}
