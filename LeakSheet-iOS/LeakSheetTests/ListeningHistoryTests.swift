import Foundation
import Testing

@testable import LeakSheet

private func version(_ name: String, tag: String? = nil, link: String? = nil) -> SongVersion {
    SongVersion(
        name: name, versionTag: tag, badge: nil, featuring: nil, producers: nil,
        collaboration: nil, refs: nil, director: nil, creditedArtists: nil, altTitles: nil, notes: nil, ogFilename: nil,
        ogFilenames: nil, samples: nil, trackLength: nil, fileDate: nil, leakDate: nil, previewDate: nil,
        availableLength: nil, quality: nil, streaming: nil, links: link.map { [$0] },
        dateOfRecording: nil, type: nil, sources: nil, rating: nil
    )
}

@MainActor
private func makeHistory(enabled: Bool = true) -> (ListeningHistory, URL) {
    let file = FileManager.default.temporaryDirectory
        .appendingPathComponent("listening-\(UUID().uuidString).json")
    let suite = UserDefaults(suiteName: "listening-\(UUID().uuidString)")!
    suite.set(enabled, forKey: ListeningHistory.enabledKey)
    return (ListeningHistory(fileURL: file, defaults: suite), file)
}

struct PlayThresholdTests {
    @Test(arguments: [
        (29.0, 0.0, false),
        (30.0, 0.0, true),
        (19.0, 40.0, false),
        (20.0, 40.0, true),
        (29.0, 200.0, false),
        (30.0, 200.0, true)
    ] as [(TimeInterval, TimeInterval, Bool)])
    func `reaches at 30 seconds or half the duration`(
        listened: TimeInterval, duration: TimeInterval, expected: Bool
    ) {
        #expect(PlayThreshold.reached(listened: listened, duration: duration) == expected)
    }
}

@MainActor
struct ListeningHistoryTests {
    @Test func `increments the count and moves last forward`() {
        let (history, _) = makeHistory()
        let song = version("Hurricane", tag: "V4")
        let first = Date(timeIntervalSince1970: 1_000)
        let second = Date(timeIntervalSince1970: 2_000)

        history.record(song, artistSlug: "artist", artistName: "Artist", eraName: "Era", eraArt: nil, at: first)
        history.record(song, artistSlug: "artist", artistName: "Artist", eraName: "Era", eraArt: nil, at: second)

        let tally = history.entries(for: "artist").values.first
        #expect(tally?.count == 2)
        #expect(tally?.last == second)
        #expect(history.isHeard(song, artistSlug: "artist", eraName: "Era"))
        #expect(!history.isHeard(song, artistSlug: "other", eraName: "Era"))
    }

    @Test func `two placeholder versions with different files stay apart`() {
        let (history, _) = makeHistory()
        let first = version("???", link: "https://example.test/a")
        let second = version("???", link: "https://example.test/b")

        history.record(first, artistSlug: "artist", artistName: "Artist", eraName: "Era", eraArt: nil)

        #expect(history.isHeard(first, artistSlug: "artist", eraName: "Era"))
        #expect(!history.isHeard(second, artistSlug: "artist", eraName: "Era"))
    }

    @Test func `recording while disabled does nothing`() {
        let (history, _) = makeHistory(enabled: false)
        let song = version("Hurricane")

        history.record(song, artistSlug: "artist", artistName: "Artist", eraName: "Era", eraArt: nil)

        #expect(!history.isHeard(song, artistSlug: "artist", eraName: "Era"))
        #expect(history.recent.isEmpty)
    }

    @Test func `clear removes plays and recent`() {
        let (history, _) = makeHistory()
        history.record(version("Hurricane"), artistSlug: "artist", artistName: "Artist", eraName: "Era", eraArt: nil)

        history.clear()

        #expect(history.recent.isEmpty)
        #expect(history.entries(for: "artist").isEmpty)
    }

    @Test func `recent keeps the newest 30 distinct versions`() {
        let (history, _) = makeHistory()
        for index in 0..<35 {
            history.record(
                version("Song \(index)"), artistSlug: "artist", artistName: "Artist", eraName: "Era", eraArt: nil
            )
        }

        #expect(history.recent.count == 30)
        #expect(history.recent.first?.version.name == "Song 34")
        #expect(history.recent.last?.version.name == "Song 5")
    }

    @Test func `an unreadable recent play does not cost the play counts`() throws {
        let json = #"{"plays":{"a":{"k":{"count":3,"last":0}}},"recent":[{"id":7}]}"#
        let snapshot = try JSONDecoder().decode(ListeningHistory.Snapshot.self, from: Data(json.utf8))
        #expect(snapshot.plays["a"]?["k"]?.count == 3)
        #expect(snapshot.recent.isEmpty)
    }

    @Test func `save and load round trip`() async {
        let (history, file) = makeHistory()
        let song = version("Hurricane", tag: "V4")
        history.record(song, artistSlug: "artist", artistName: "Artist", eraName: "Era", eraArt: "art.jpg")
        await history.flush()

        let reloaded = ListeningHistory(
            fileURL: file,
            defaults: UserDefaults(suiteName: "listening-\(UUID().uuidString)")!
        )

        #expect(reloaded.isHeard(song, artistSlug: "artist", eraName: "Era"))
        #expect(reloaded.recent.first?.artistName == "Artist")
        #expect(reloaded.recent.first?.eraArt == "art.jpg")
    }
}

@MainActor
struct UnreadableHistoryTests {
    private let defaults = UserDefaults(suiteName: "listening-\(UUID().uuidString)")!

    private func lock(_ file: URL, _ locked: Bool) throws {
        try FileManager.default.setAttributes([.posixPermissions: locked ? 0 : 0o644], ofItemAtPath: file.path)
    }

    private func savedHistory() async -> URL {
        let (history, file) = makeHistory()
        history.record(version("Paper Lantern"), artistSlug: "a", artistName: "A", eraName: "E", eraArt: nil)
        await history.flush()
        return file
    }

    @Test func `a file that cannot be read yet is not overwritten and loads later`() async throws {
        let file = await savedHistory()
        let before = try Data(contentsOf: file)
        try lock(file, true)
        let history = ListeningHistory(fileURL: file, defaults: defaults)
        #expect(history.recent.isEmpty)
        await history.flush()
        try lock(file, false)
        #expect(try Data(contentsOf: file) == before)

        history.reloadIfUnread()
        #expect(history.recent.map(\.version.name) == ["Paper Lantern"])
        history.record(version("Glass Harbor"), artistSlug: "a", artistName: "A", eraName: "E", eraArt: nil)
        await history.flush()
        #expect(ListeningHistory(fileURL: file, defaults: defaults).recent.count == 2)
    }

    @Test func `a file that stays unreadable is set aside so new plays are saved`() async throws {
        let file = await savedHistory()
        try lock(file, true)
        let history = ListeningHistory(fileURL: file, defaults: defaults)
        history.reloadIfUnread()
        history.record(version("Glass Harbor"), artistSlug: "a", artistName: "A", eraName: "E", eraArt: nil)
        await history.flush()
        #expect(ListeningHistory(fileURL: file, defaults: defaults).recent.map(\.version.name) == ["Glass Harbor"])
        let aside = file.deletingPathExtension().appendingPathExtension("unreadable.json")
        #expect(FileManager.default.fileExists(atPath: aside.path))
    }
}

@MainActor
struct ListeningSummaryTests {
    private func era(_ name: String, songs: [Song]) -> Era {
        Era(
            name: name, altNames: nil, description: nil, timeline: nil, artUrl: nil,
            sections: [Section(name: "", group: nil, songs: songs)],
            songCount: nil, versionCount: nil
        )
    }

    private func song(_ baseName: String, _ versions: [SongVersion]) -> Song {
        Song(baseName: baseName, songKey: nil, versions: versions, badge: nil)
    }

    private func artist(_ eras: [Era]) -> Artist {
        Artist(
            name: "Artist", slug: "artist", sourceUrl: nil, eras: eras, trackerStats: nil,
            notices: nil, totalSongs: nil, totalVersions: nil, tabs: nil
        )
    }

    @Test func `era listening counts heard versions, plays and the latest play`() {
        let (history, _) = makeHistory()
        let eraA = era("Era A", songs: [
            song("Alpha", [version("Alpha", tag: "V1"), version("Alpha", tag: "V2")]),
            song("Beta", [version("Beta", tag: "V1")])
        ])
        let early = Date(timeIntervalSince1970: 1_000)
        let late = Date(timeIntervalSince1970: 3_000)
        history.record(
            version("Alpha", tag: "V1"),
            artistSlug: "artist",
            artistName: "Artist",
            eraName: "Era A",
            eraArt: nil,
            at: early
        )
        history.record(
            version("Alpha", tag: "V1"),
            artistSlug: "artist",
            artistName: "Artist",
            eraName: "Era A",
            eraArt: nil,
            at: early
        )
        history.record(
            version("Beta", tag: "V1"),
            artistSlug: "artist",
            artistName: "Artist",
            eraName: "Era A",
            eraArt: nil,
            at: late
        )

        let listening = ListeningHistory.eraListening(eraA, entries: history.entries(for: "artist"))

        #expect(listening == ListeningHistory.EraListening(heard: 2, versions: 3, plays: 3, last: late))
    }

    @Test func `era listening is empty for an era never played`() {
        let (history, _) = makeHistory()
        let eraB = era("Era B", songs: [song("Gamma", [version("Gamma")])])

        let listening = ListeningHistory.eraListening(eraB, entries: history.entries(for: "artist"))

        #expect(listening.heard == 0)
        #expect(listening.plays == 0)
        #expect(listening.last == nil)
        #expect(listening.versions == 1)
    }

    @Test func `top eras rank by plays, drop unplayed eras and cap the count`() {
        let (history, _) = makeHistory()
        let eras = [
            era("Quiet", songs: [song("Q", [version("Q")])]),
            era("Loud", songs: [song("L", [version("L")])]),
            era("Middle", songs: [song("M", [version("M")])]),
            era("Unplayed", songs: [song("U", [version("U")])])
        ]
        for _ in 0..<3 { history.record(
            version("L"),
            artistSlug: "artist",
            artistName: "Artist",
            eraName: "Loud",
            eraArt: nil
        ) }
        history.record(version("M"), artistSlug: "artist", artistName: "Artist", eraName: "Middle", eraArt: nil)
        history.record(version("M"), artistSlug: "artist", artistName: "Artist", eraName: "Middle", eraArt: nil)
        history.record(version("Q"), artistSlug: "artist", artistName: "Artist", eraName: "Quiet", eraArt: nil)

        let ranked = ListeningHistory.topEras(in: artist(eras), entries: history.entries(for: "artist"), limit: 2)

        #expect(ranked.map(\.name) == ["Loud", "Middle"])
        #expect(ranked.map(\.plays) == [3, 2])
    }

    @Test func `top eras break ties by name`() {
        let (history, _) = makeHistory()
        let eras = [
            era("Zeta", songs: [song("Z", [version("Z")])]),
            era("Alpha", songs: [song("A", [version("A")])])
        ]
        history.record(version("Z"), artistSlug: "artist", artistName: "Artist", eraName: "Zeta", eraArt: nil)
        history.record(version("A"), artistSlug: "artist", artistName: "Artist", eraName: "Alpha", eraArt: nil)

        let ranked = ListeningHistory.topEras(in: artist(eras), entries: history.entries(for: "artist"))

        #expect(ranked.map(\.name) == ["Alpha", "Zeta"])
    }
}

struct ErrorCodeTests {
    @Test func aFileErrorIsReportedWithoutItsPath() {
        let error = CocoaError(.fileReadNoPermission, userInfo: [NSFilePathErrorKey: "/Users/somebody/history.json"])
        #expect(Telemetry.code(of: error) == "NSCocoaErrorDomain 257")
    }
}
