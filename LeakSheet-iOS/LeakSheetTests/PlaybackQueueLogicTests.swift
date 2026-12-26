import Foundation
import Testing

@testable import LeakSheet

// MARK: - Fixtures

private func version(_ name: String, tag: String? = nil, notes: String? = nil) -> SongVersion {
    SongVersion(
        name: name, versionTag: tag, badge: nil, featuring: nil, producers: nil,
        collaboration: nil, refs: nil, director: nil, creditedArtists: nil, altTitles: nil, notes: notes,
        ogFilename: nil,
        ogFilenames: nil, samples: nil, trackLength: nil, fileDate: nil, leakDate: nil, previewDate: nil,
        availableLength: nil, quality: nil, streaming: nil, links: nil,
        dateOfRecording: nil, type: nil, sources: nil, rating: nil
    )
}

private func era(_ name: String, versions: [SongVersion], artist: String = "Ye") -> EraSongContext {
    EraSongContext(eraName: name, artistName: artist, artUrl: "art:\(name)", versions: versions, artistSlug: "ye")
}

private func listItem(_ v: SongVersion, era: String = "Donda") -> PlaybackListItem {
    PlaybackListItem(version: v, artistName: "Ye", eraName: era, artUrl: "", artistSlug: "ye")
}

private func playedName(_ advance: PlaybackQueueLogic.Advance) -> String? {
    if case .play(let t) = advance { return t.version.name }
    return nil
}

// MARK: - Tests

struct PlaybackQueueLogicTests {
    @Test func `play next goes ahead of queued items and dequeues first`() {
        var logic = PlaybackQueueLogic()
        logic.addToQueue(version("Q1"), artistName: "", eraName: "", artUrl: "")
        logic.addToQueue(version("Q2"), artistName: "", eraName: "", artUrl: "")
        logic.addToQueue(version("Next"), artistName: "", eraName: "", artUrl: "", playNext: true)
        #expect(logic.queue.map(\.version.name) == ["Next", "Q1", "Q2"])
        #expect(playedName(logic.next()) == "Next")
        #expect(playedName(logic.next()) == "Q1")
    }

    @Test func `the queue takes a long era whole`() {
        var logic = PlaybackQueueLogic()
        for i in 0..<737 {
            logic.addToQueue(version("Q\(i)"), artistName: "", eraName: "", artUrl: "")
        }
        logic.addToQueue(version("Next"), artistName: "", eraName: "", artUrl: "", playNext: true)
        #expect(logic.queue.count == 738)
        #expect(logic.queue.first?.version.name == "Next")
    }

    @Test func `era advance walks versions in order and stops after last era`() {
        var logic = PlaybackQueueLogic()
        let songs = [version("A"), version("B"), version("C")]
        let ctx = era("Yeezus", versions: songs)
        logic.setArtistEras([ctx])
        _ = logic.playInEra(songs[0], context: ctx)

        #expect(playedName(logic.next()) == "B")
        #expect(playedName(logic.next()) == "C")
        #expect(logic.next() == .stop)
    }

    @Test func `era advance rolls over into the next non-empty era`() {
        var logic = PlaybackQueueLogic()
        let first = era("Yeezus", versions: [version("A")])
        let empty = era("Cruel Winter", versions: [])
        let second = era("Donda", versions: [version("X"), version("Y")])
        logic.setArtistEras([first, empty, second])
        _ = logic.playInEra(first.versions[0], context: first)

        #expect(playedName(logic.next()) == "X")
        #expect(playedName(logic.next()) == "Y")
        #expect(logic.next() == .stop)
    }

    @Test func `era rollover survives a filter trimming the era`() {
        var logic = PlaybackQueueLogic()
        let full = era("Yeezus", versions: [version("A"), version("B"), version("C")])
        let second = era("Donda", versions: [version("X")])
        logic.setArtistEras([full, second])

        let filtered = era("Yeezus", versions: [version("A")])
        _ = logic.playInEra(filtered.versions[0], context: filtered)

        #expect(playedName(logic.next()) == "X")
    }

    @Test func `duplicate name-tag pairs advance by position, not first match`() {
        var logic = PlaybackQueueLogic()
        let dup1 = version("???", tag: "V1", notes: "first mystery")
        let dup2 = version("???", tag: "V1", notes: "second mystery")
        let ctx = era("Donda", versions: [dup1, dup2, version("C")])
        _ = logic.playInEra(dup2, context: ctx)

        #expect(playedName(logic.next()) == "C")
    }

    @Test func `queue interlude does not lose the era position`() {
        var logic = PlaybackQueueLogic()
        let songs = [version("A"), version("B"), version("C")]
        let ctx = era("Yeezus", versions: songs)
        _ = logic.playInEra(songs[0], context: ctx)

        logic.addToQueue(version("Queued"), artistName: "Other", eraName: "", artUrl: "")
        #expect(playedName(logic.next()) == "Queued")
        #expect(playedName(logic.next()) == "B")
    }

    @Test func `queue always wins over list and era contexts`() {
        var logic = PlaybackQueueLogic()
        _ = logic.playInList([listItem(version("L1")), listItem(version("L2"))], startAt: 0)
        logic.addToQueue(version("Q"), artistName: "", eraName: "", artUrl: "")

        #expect(playedName(logic.next()) == "Q")
        #expect(playedName(logic.next()) == "L2")
    }

    @Test func `list advance stops at end without era rollover`() {
        var logic = PlaybackQueueLogic()
        logic.setArtistEras([era("Yeezus", versions: [version("A")])])
        _ = logic.playInList([listItem(version("L1")), listItem(version("L2"))], startAt: 1)

        #expect(logic.next() == .stop)
    }

    @Test func `previous restarts when more than three seconds in`() {
        var logic = PlaybackQueueLogic()
        let ctx = era("Yeezus", versions: [version("A"), version("B")])
        _ = logic.playInEra(ctx.versions[1], context: ctx)

        #expect(logic.previous(currentTime: 5) == .restart)
        #expect(playedName(logic.previous(currentTime: 1)) == "A")
        #expect(logic.previous(currentTime: 1) == .restart)
    }

    @Test func `previous steps back up an ad-hoc list`() {
        var logic = PlaybackQueueLogic()
        _ = logic.playInList([listItem(version("L1")), listItem(version("L2"))], startAt: 1)

        #expect(playedName(logic.previous(currentTime: 0)) == "L1")
        #expect(logic.previous(currentTime: 0) == .restart)
    }

    @Test func `queue mutations — add remove move clear and cap`() {
        var logic = PlaybackQueueLogic()
        for i in 0..<3 {
            logic.addToQueue(version("Q\(i)"), artistName: "", eraName: "", artUrl: "")
        }
        #expect(logic.queue.map(\.version.name) == ["Q0", "Q1", "Q2"])
        #expect(Set(logic.queue.map(\.id)).count == 3)

        logic.moveInQueue(from: IndexSet(integer: 2), to: 0)
        #expect(logic.queue.map(\.version.name) == ["Q2", "Q0", "Q1"])

        logic.removeFromQueue(at: 1)
        #expect(logic.queue.map(\.version.name) == ["Q2", "Q1"])

        logic.removeFromQueue(at: 99)
        #expect(logic.queue.count == 2)

        logic.clearQueue()
        #expect(logic.queue.isEmpty)
    }

    @Test func `playFromQueue dequeues the tapped item`() {
        var logic = PlaybackQueueLogic()
        logic.addToQueue(version("Q0"), artistName: "", eraName: "", artUrl: "")
        logic.addToQueue(version("Q1"), artistName: "", eraName: "", artUrl: "")

        let target = logic.playFromQueue(at: 1)
        #expect(target?.version.name == "Q1")
        #expect(logic.queue.map(\.version.name) == ["Q0"])
        #expect(logic.playFromQueue(at: 5) == nil)
    }

    @Test func `next with no contexts stops`() {
        var logic = PlaybackQueueLogic()
        #expect(logic.next() == .stop)
    }

    @Test func `setArtistEras after setEraSongs still rolls over via name match`() {
        var logic = PlaybackQueueLogic()
        let first = era("Yeezus", versions: [version("A")])
        let second = era("Donda", versions: [version("X")])
        _ = logic.playInEra(first.versions[0], context: first)
        logic.setArtistEras([first, second])

        #expect(playedName(logic.next()) == "X")
    }

    @Test func `duplicate era names disambiguate via recorded position`() {
        var logic = PlaybackQueueLogic()
        let bonusA = era("Bonus Tracks", versions: [version("A1"), version("A2")])
        let lp = era("The Album", versions: [version("T1")])
        let bonusB = era("Bonus Tracks", versions: [version("B1")], artist: "Ye")
        logic.setArtistEras([bonusA, lp, bonusB])
        _ = logic.playInEra(bonusB.versions[0], context: bonusB)

        #expect(logic.next() == .stop)
    }
}

@Suite("Cross-artist era list")
struct CrossArtistEraListTests {
    private func version(_ name: String) -> SongVersion {
        SongVersion(
            name: name, versionTag: nil, badge: nil, featuring: nil, producers: nil,
            collaboration: nil, refs: nil, director: nil, creditedArtists: nil,
            altTitles: nil, notes: nil, ogFilename: nil, ogFilenames: nil, samples: nil,
            trackLength: nil, fileDate: nil, leakDate: nil, previewDate: nil, availableLength: "Full",
            quality: nil, streaming: nil, links: ["https://pillows.su/f/abc123"],
            dateOfRecording: nil, type: nil, sources: nil, rating: nil
        )
    }

    private func era(_ name: String, artist: String, _ songs: [String]) -> EraSongContext {
        EraSongContext(
            eraName: name, artistName: artist, artUrl: "",
            versions: songs.map(version), artistSlug: artist.lowercased()
        )
    }

    @Test func `browsing another artist does not replace the playing artist's eras`() {
        var logic = PlaybackQueueLogic()
        let aEras = [era("A1", artist: "Alpha", ["a1"]), era("A2", artist: "Alpha", ["a2"])]
        logic.setArtistEras(aEras)
        _ = logic.playInEra(aEras[0].versions[0], context: aEras[0])

        logic.setArtistEras([era("B1", artist: "Beta", ["b1"])])

        guard case .play(let target) = logic.next() else {
            Issue.record("expected rollover into the next era, got a stop")
            return
        }
        #expect(target.eraName == "A2")
    }

    @Test func `the era list is replaced normally when nothing is playing`() {
        var logic = PlaybackQueueLogic()
        logic.setArtistEras([era("A1", artist: "Alpha", ["a1"])])
        let bEras = [era("B1", artist: "Beta", ["b1"]), era("B2", artist: "Beta", ["b2"])]
        logic.setArtistEras(bEras)
        _ = logic.playInEra(bEras[0].versions[0], context: bEras[0])
        guard case .play(let target) = logic.next() else {
            Issue.record("expected rollover")
            return
        }
        #expect(target.eraName == "B2")
    }

    @Test func `a refresh that inserts an earlier era still rolls into the next one`() {
        var logic = PlaybackQueueLogic()
        let before = [
            era("A1", artist: "Alpha", ["a1"]),
            era("A2", artist: "Alpha", ["a2"]),
            era("A3", artist: "Alpha", ["a3"])
        ]
        logic.setArtistEras(before)
        _ = logic.playInEra(before[0].versions[0], context: before[0])
        #expect(playedName(logic.next()) == "a2")
        logic.setArtistEras([era("A0", artist: "Alpha", ["a0"])] + before)
        #expect(playedName(logic.next()) == "a3")
    }

    @Test func `re-registering the same artist's eras still refreshes them`() {
        var logic = PlaybackQueueLogic()
        let first = [era("A1", artist: "Alpha", ["a1"])]
        logic.setArtistEras(first)
        _ = logic.playInEra(first[0].versions[0], context: first[0])
        logic.setArtistEras([era("A1", artist: "Alpha", ["a1"]), era("A2", artist: "Alpha", ["a2"])])
        guard case .play(let target) = logic.next() else {
            Issue.record("expected the refreshed list to be used")
            return
        }
        #expect(target.eraName == "A2")
    }

    // MARK: - Up next

    @Test func `upcoming lists the list remainder after the cursor`() {
        var logic = PlaybackQueueLogic()
        let items = ["a", "b", "c", "d"].map { listItem(version($0)) }
        _ = logic.playInList(items, startAt: 1)
        #expect(logic.upcoming(limit: 10).map(\.version.name) == ["c", "d"])
    }

    @Test func `upcoming respects the limit`() {
        var logic = PlaybackQueueLogic()
        let items = ["a", "b", "c", "d", "e"].map { listItem(version($0)) }
        _ = logic.playInList(items, startAt: 0)
        #expect(logic.upcoming(limit: 2).map(\.version.name) == ["b", "c"])
    }

    @Test func `upcoming is empty at the end of the list`() {
        var logic = PlaybackQueueLogic()
        let items = ["a", "b"].map { listItem(version($0)) }
        _ = logic.playInList(items, startAt: 1)
        #expect(logic.upcoming(limit: 10).isEmpty)
    }

    @Test func `upcoming leaves the manual queue out and it still plays first`() {
        var logic = PlaybackQueueLogic()
        let items = ["a", "b", "c"].map { listItem(version($0)) }
        _ = logic.playInList(items, startAt: 0)
        logic.addToQueue(version("Q"), artistName: "", eraName: "", artUrl: "")
        #expect(logic.upcoming(limit: 10).map(\.version.name) == ["b", "c"])
        #expect(playedName(logic.next()) == "Q")
        #expect(playedName(logic.next()) == "b")
    }

    @Test func `upcoming lists the rest of the playing era`() {
        var logic = PlaybackQueueLogic()
        let ctx = EraSongContext(
            eraName: "Yeezus",
            artistName: "Ye",
            artUrl: "",
            versions: [version("A"), version("B"), version("C")]
        )
        _ = logic.playInEra(ctx.versions[0], context: ctx)
        #expect(logic.upcoming(limit: 10).map(\.version.name) == ["B", "C"])
        #expect(logic.upcoming(limit: 10).allSatisfy { $0.eraName == "Yeezus" })
        _ = logic.next()
        #expect(logic.upcoming(limit: 1).map(\.version.name) == ["C"])
    }

    @Test func `upcoming is empty with no context`() {
        #expect(PlaybackQueueLogic().upcoming(limit: 10).isEmpty)
    }

    @Test func `the count goes past the songs that are listed`() {
        var logic = PlaybackQueueLogic()
        _ = logic.playInList((0..<84).map { listItem(version("\($0)")) }, startAt: 0)
        #expect(logic.upcomingCount == 83)
        #expect(logic.upcoming(limit: 50).count == 50)
    }

    @Test func `the count is zero with nothing playing`() {
        #expect(PlaybackQueueLogic().upcomingCount == 0)
    }

    @Test func `a jump skips the songs before it and keeps the queue`() {
        var logic = PlaybackQueueLogic()
        _ = logic.playInList(["a", "b", "c", "d", "e"].map { listItem(version($0)) }, startAt: 0)
        logic.addToQueue(version("Q"), artistName: "", eraName: "", artUrl: "")
        #expect(logic.playUpcoming(at: 2)?.version.name == "d")
        #expect(logic.upcoming(limit: 10).map(\.version.name) == ["e"])
        #expect(playedName(logic.next()) == "Q")
        #expect(playedName(logic.next()) == "e")
    }

    @Test func `a jump works in an era and Previous goes one song back`() {
        var logic = PlaybackQueueLogic()
        let era = EraSongContext(
            eraName: "Donda", artistName: "Ye", artUrl: "", versions: ["A", "B", "C", "D"].map { version($0) }
        )
        _ = logic.playInEra(era.versions[0], context: era)
        #expect(logic.upcomingCount == 3)
        #expect(logic.playUpcoming(at: 1)?.version.name == "C")
        #expect(logic.upcomingCount == 1)
        #expect(playedName(logic.previous(currentTime: 0)) == "B")
    }

    @Test(arguments: [9, 2, -1]) func `a jump past the end changes nothing`(offset: Int) {
        var logic = PlaybackQueueLogic()
        _ = logic.playInList(["a", "b", "c"].map { listItem(version($0)) }, startAt: 0)
        #expect(logic.playUpcoming(at: offset) == nil)
        #expect(logic.upcoming(limit: 10).map(\.version.name) == ["b", "c"])
    }

    @MainActor
    @Test func `a jump plays only the song that was clicked`() {
        let engine = AudioEngine()
        let items = ["a", "b", "c"].map { listItem(version($0)) }
        _ = engine.logic.playInList(items, startAt: 0)
        engine.syncQueue()
        #expect(engine.upNextCount == 2)
        engine.playUpNext(items[2], at: 0)
        #expect(engine.currentTrack == nil, "the queue moved on under the click")
        engine.playUpNext(items[2], at: 1)
        #expect(engine.currentTrack?.name == "c")
        #expect(engine.upNextCount == 0)
        engine.playUpNext(items[2], at: 0)
        #expect(engine.currentTrack?.name == "c")
    }
}
