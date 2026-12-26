import Foundation
import Testing

@testable import LeakSheet

@MainActor
@Suite(.serialized)
struct AudioEngineRetryTests {
    @Test func `retryCurrent keeps the era context so auto-advance survives`() throws {
        let files = try AudioFixture()
        let engine = files.engine()
        let a = try files.song("A"), b = try files.song("B")
        engine.playInEra(a, eraName: "E", artistName: "X", artUrl: "", versions: [a, b])

        engine.retryCurrent()
        #expect(engine.currentTrack?.name == "A")
        #expect(engine.error.isEmpty)

        engine.playNext()
        #expect(engine.currentTrack?.name == "B")
        engine.stopTrack()
    }

    @Test func `retryCurrent replaces the player item`() throws {
        let files = try AudioFixture()
        let engine = files.engine()
        engine.playTrack(try files.song("A"), artistName: "X")
        let first = try #require(engine.currentPlayer?.currentItem)

        engine.retryCurrent()
        let second = try #require(engine.currentPlayer?.currentItem)
        #expect(first !== second)
        engine.stopTrack()
    }

    @Test func `retryCurrent without a track does nothing`() throws {
        let engine = try AudioFixture().engine()
        engine.retryCurrent()
        engine.resumePlayback()
        #expect(engine.currentTrack == nil)
    }
}
