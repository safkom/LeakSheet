import Foundation
import Testing

@testable import LeakSheet

@MainActor
@Suite(.serialized, .timeLimit(.minutes(1)))
struct AudioEngineSkipTests {
    private let zipProblem = "This is a zip file, not audio"

    @Test func `playing a whole list starts at the first file that plays`() async throws {
        let files = try AudioFixture()
        let list = [try files.zip("stems"), try files.zip("session"), try files.song("song")]
        let engine = files.engine(zips: ["stems", "session"])
        engine.playInList(list.map(AudioFixture.item), startAt: 0, skipping: true)
        #expect(await AudioFixture.waitUntil { engine.isPlaying })
        #expect(engine.currentTrack?.name == "song")
        #expect(engine.error.isEmpty)
        engine.stopTrack()
    }

    @Test func `a zip the user tapped stays and says what it is`() async throws {
        let files = try AudioFixture()
        let list = [try files.zip("stems"), try files.song("song")]
        let engine = files.engine(zips: ["stems"])
        engine.playInList(list.map(AudioFixture.item), startAt: 0)
        #expect(await AudioFixture.waitUntil { engine.error == zipProblem })
        #expect(engine.currentTrack?.name == "stems")
        #expect(!engine.loading && !engine.isPlaying)
        engine.retryCurrent()
        #expect(engine.error == zipProblem)
        engine.stopTrack()
    }

    @Test func `the next button and the queue step over deleted files`() async throws {
        let files = try AudioFixture()
        let first = try files.song("first"), last = try files.song("last"), gone = try files.zip("gone")
        let engine = files.engine(gone: ["gone"])
        engine.playTrack(first, artistName: "Nova Vale")
        engine.addToQueue(gone)
        engine.addToQueue(last)
        engine.playNext()
        #expect(await AudioFixture.waitUntil { engine.isPlaying && engine.currentTrack?.name == "last" })
        #expect(engine.queue.isEmpty)
        engine.stopTrack()
    }

    @Test func `a list with nothing to play says why instead of closing`() async throws {
        let files = try AudioFixture()
        let list = [try files.zip("a"), try files.zip("b"), try files.zip("c")]
        let engine = files.engine(zips: ["a", "b", "c"])
        for _ in 0..<2 {
            engine.playInList(list.map(AudioFixture.item), startAt: 0, skipping: true)
            #expect(await AudioFixture.waitUntil { engine.error == zipProblem })
            #expect(engine.currentTrack != nil && !engine.loading)
        }
        engine.stopTrack()
    }

    @Test func `a list whose rest is known to be zips ends like any list`() async throws {
        let files = try AudioFixture()
        let list = [try files.song("song"), try files.zip("a")]
        let engine = files.engine(zips: ["a"])
        engine.playInList(list.map(AudioFixture.item), startAt: 0)
        #expect(await AudioFixture.waitUntil { engine.isPlaying })
        _ = await engine.inspector.verdict(for: "https://pillows.su/f/a")
        engine.playNext()
        #expect(engine.currentTrack == nil)
        #expect(engine.error.isEmpty)
    }

    @Test func `the previous button steps over a known zip and keeps its place`() async throws {
        let files = try AudioFixture()
        let list = [try files.zip("a"), try files.song("one"), try files.zip("b"), try files.song("two")]
        let engine = files.engine(zips: ["a", "b"])
        engine.playInList(list.map(AudioFixture.item), startAt: 0, skipping: true)
        #expect(await AudioFixture.waitUntil { engine.isPlaying })
        _ = await engine.inspector.verdict(for: "https://pillows.su/f/b")
        engine.playNext()
        #expect(engine.currentTrack?.name == "two")
        engine.playPrevious()
        #expect(engine.currentTrack?.name == "one")
        engine.playPrevious()
        #expect(engine.currentTrack?.name == "one")
        engine.playNext()
        #expect(engine.currentTrack?.name == "two")
        engine.stopTrack()
    }

    @Test func `a zip after a song starts at zero`() async throws {
        let files = try AudioFixture()
        let list = [try files.song("song"), try files.zip("stems")]
        let engine = files.engine(zips: ["stems"])
        _ = await engine.inspector.verdict(for: "https://pillows.su/f/stems")
        engine.playInList(list.map(AudioFixture.item), startAt: 0)
        #expect(await AudioFixture.waitUntil { engine.isPlaying })
        engine.seekTo(12)
        #expect(await AudioFixture.waitUntil { engine.currentTime > 12.2 })
        engine.playInList(list.map(AudioFixture.item), startAt: 1)
        try await Task.sleep(for: .milliseconds(300))
        #expect(engine.error == zipProblem)
        #expect(engine.currentTime == 0)
        engine.stopTrack()
    }

    @Test func `a late word from the player never restarts the loading sign`() async throws {
        let files = try AudioFixture()
        let list = [try files.zip("a"), try files.zip("b")].map(AudioFixture.item)
        for _ in 0..<40 {
            let engine = files.engine(zips: ["a", "b"])
            engine.playInList(list, startAt: 0, skipping: true)
            while engine.error != zipProblem { await Task.yield() }
            for _ in 0..<200 {
                try #require(!engine.loading && engine.loadingTimeoutTask == nil)
                await Task.yield()
            }
            engine.stopTrack()
        }
    }

    @Test func `a late answer about one song never moves the next`() async throws {
        let files = try AudioFixture()
        let zip = try files.zip("stems"), song = try files.song("song"), other = try files.song("other")
        let engine = files.engine(zips: ["stems"])
        engine.playInList([zip, other].map(AudioFixture.item), startAt: 0, skipping: true)
        engine.playTrack(song, artistName: "Nova Vale")
        _ = await engine.inspector.verdict(for: "https://pillows.su/f/stems")
        #expect(await AudioFixture.waitUntil { engine.isPlaying })
        #expect(engine.currentTrack?.name == "song")
        engine.stopTrack()
    }

    @Test func `a file that fails without a known reason stops the list`() async throws {
        let files = try AudioFixture()
        let list = [try files.zip("broken"), try files.song("song")]
        let engine = files.engine()
        engine.playInList(list.map(AudioFixture.item), startAt: 0, skipping: true)
        #expect(await AudioFixture.waitUntil { !engine.error.isEmpty })
        #expect(engine.currentTrack?.name == "broken")
        engine.stopTrack()
    }
}
