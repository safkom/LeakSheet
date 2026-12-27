#if os(macOS)
import AVKit
import SwiftUI
import Testing

@testable import LeakSheet

@MainActor
struct MacPanelTests: FilterPipelineFixture {
    private func payload(_ name: String, slug: String?, entry: MiscEntry? = nil) -> SongDetailPayload {
        SongDetailPayload(
            song: nil, version: version(name), artistName: "Test Artist", artistSlug: slug,
            eraName: "Era A", eraArt: nil, entry: entry
        )
    }

    private func loaded(_ slug: String) -> LoadedTracker {
        let artist = Artist(
            name: slug, slug: slug, sourceUrl: nil, eras: [era("Era A", songs: [])], trackerStats: nil,
            notices: nil, totalSongs: nil, totalVersions: nil, tabs: nil
        )
        return LoadedTracker(artist: artist, viewModel: ArtistViewModel(artist: artist))
    }

    private func releasedEntry(links: [String] = []) -> MiscEntry {
        MiscEntry(
            eraName: "Era A", rowIndex: 4, name: "Paper Moon", notes: nil, entryType: nil, date: nil, length: nil,
            available: nil, quality: nil, streaming: nil, links: links, sourceTab: "Released"
        )
    }

    @Test func `the panel button hides the panel and opens it where it was`() {
        let state = MacUIState()
        state.show(.era)
        state.togglePanel(hasTrack: true)
        #expect(!state.showInspector)
        state.togglePanel(hasTrack: true)
        #expect(state.isShowing(.era))
    }

    @Test(arguments: [(true, .playing), (false, .details)] as [(Bool, MacUIState.InspectorTab)])
    func `an empty Details gives way to the playing song`(hasTrack: Bool, tab: MacUIState.InspectorTab) {
        let state = MacUIState()
        state.togglePanel(hasTrack: hasTrack)
        #expect(state.isShowing(tab))
    }

    @Test func `a marked song opens in Details`() {
        let state = MacUIState()
        state.selectedSong = payload("Paper Moon", slug: "a")
        state.togglePanel(hasTrack: true)
        #expect(state.isShowing(.details))
    }

    @Test func `marking a song leaves the panel as it is and inspecting opens Details`() {
        let state = MacUIState()
        state.selectedSong = payload("Paper Moon", slug: "a")
        #expect(!state.showInspector)
        state.show(.playing)
        state.selectedSong = payload("Neon Echo", slug: "a")
        #expect(state.isShowing(.playing))
        state.inspect(payload("Golden Letters", slug: "a"))
        #expect(state.isShowing(.details))
        #expect(state.selectedSong?.version.name == "Golden Letters")
    }

    @Test func `marking the shown song again leaves Details where it was`() {
        let state = MacUIState()
        state.mark(payload("Paper Moon", slug: "a"))
        let shown = state.selectedSong?.id
        state.mark(payload("Paper Moon", slug: "a"))
        #expect(shown != nil && state.selectedSong?.id == shown)
        state.mark(payload("Paper Moon", slug: "b"))
        #expect(state.selectedSong?.artistSlug == "b")
        state.mark(nil)
        #expect(state.selectedSong == nil)
    }

    @Test func `a tab's own button hides the panel only when that tab is in front`() {
        let state = MacUIState()
        state.show(.details)
        state.toggle(.playing)
        #expect(state.isShowing(.playing))
        state.toggle(.playing)
        #expect(!state.showInspector)
        #expect(!state.isShowing(.playing))
    }

    @Test(arguments: [(.details, false), (.era, false), (.playing, true)] as [(MacUIState.InspectorTab, Bool)])
    func `Browse closes the panel, except for the playing song`(tab: MacUIState.InspectorTab, stays: Bool) {
        let state = MacUIState()
        state.selectedSong = payload("Paper Moon", slug: "a")
        state.selectedEra = "Era A"
        state.show(tab)
        state.pageChanged(to: .browse)
        #expect(state.showInspector == stays)
        #expect(state.selectedSong == nil && state.selectedEra == nil)
    }

    @Test func `a video that goes away lets go of the player so that the sound goes on`() throws {
        let host = NSHostingView(rootView: AnyView(VideoSurfaceView(player: AVPlayer())))
        host.frame = CGRect(x: 0, y: 0, width: 320, height: 180)
        host.layoutSubtreeIfNeeded()
        let video = try #require(host.firstDescendant(of: AVPlayerView.self))
        #expect(video.player != nil)
        host.rootView = AnyView(Text("cover"))
        host.layoutSubtreeIfNeeded()
        #expect(video.player == nil)
    }

    @Test func `another page drops the old song even while the window is closed`() {
        let state = MacUIState()
        state.selection = .tracker(slug: "a")
        state.inspect(payload("Paper Moon", slug: "a"))
        state.selection = .tracker(slug: "a")
        #expect(state.selectedSong != nil && state.showInspector, "the same page keeps the song")
        state.isWindowOpen = false
        state.selection = .browse
        #expect(state.selectedSong == nil && !state.showInspector)
    }

    @Test(arguments: [true, false])
    func `removing the shown tracker goes back to Browse`(isShown: Bool) {
        let recents = RecentTrackersManager.shared
        let entry = RecentTrackersManager.RecentTracker(
            name: "Removed", slug: "removed-in-a-test", sourceUrl: "", totalSongs: 1, artUrl: nil,
            availableCount: 0, snippetCount: 0
        )
        recents.trackers.append(entry)
        let state = MacUIState()
        state.store(loaded(entry.slug))
        state.selection = .tracker(slug: isShown ? entry.slug : "another")
        state.remove(entry, from: recents)
        #expect(state.selection == (isShown ? .browse : .tracker(slug: "another")))
        #expect(state.tracker(entry.slug) == nil)
        #expect(!recents.trackers.contains { $0.slug == entry.slug })
    }

    @Test func `a menu command opens the panel in a window that was closed with it`() {
        let state = MacUIState()
        state.show(.playing)
        state.isWindowOpen = false
        #expect(!state.isShowing(.playing))
        state.toggle(.playing)
        state.isWindowOpen = true
        #expect(state.isShowing(.playing))
        state.isWindowOpen = false
        state.togglePanel(hasTrack: true)
        state.isWindowOpen = true
        #expect(state.isShowing(.playing))
    }

    @Test func `another tracker keeps the panel and drops the old song`() {
        let state = MacUIState()
        state.inspect(payload("Paper Moon", slug: "a"))
        state.pageChanged(to: .tracker(slug: "b"))
        #expect(state.isShowing(.details))
        #expect(state.selectedSong == nil)
    }

    @Test func `Details reads the tracker of its song`() {
        let state = MacUIState()
        let first = loaded("a"), second = loaded("b")
        state.store(first)
        state.store(second)
        state.selection = .tracker(slug: "a")
        #expect(state.detailsTracker(playing: "b") === first.viewModel, "no song: the tracker in the sidebar")
        state.selectedSong = payload("Paper Moon", slug: "b")
        #expect(state.detailsTracker(playing: "a") === second.viewModel)
        state.selectedSong = payload("Paper Moon", slug: "gone")
        #expect(state.detailsTracker(playing: "a") == nil)
        state.selectedSong = nil
        state.selection = .favourites
        #expect(state.detailsTracker(playing: "b") === second.viewModel, "no tracker page: the playing one")
    }

    @Test func `a tab page marks the row of the shown entry`() {
        let state = MacUIState()
        #expect(!state.marks("one"))
        let entry = releasedEntry()
        state.selectedSong = payload("Paper Moon", slug: "a", entry: entry)
        #expect(state.marks(entry.id))
        #expect(!state.marks("other"))
        state.selectedSong = payload("Paper Moon", slug: "a")
        #expect(!state.marks(entry.id))
    }

    @Test func `a click on a tab page marks the entry and a double-click plays it`() async throws {
        let engine = AudioEngine(inspector: FileInspector { _ in nil }, playbackURL: { _ in nil })
        let player = PlayerViewModel(engine: engine)
        let entry = releasedEntry(links: ["https://pillows.su/f/abc123"])
        var marked: [String] = []
        var opened = 0
        let host = MacClickHost(
            TabEntryRow(
                entry: entry, entries: [entry], artistName: "Test Artist", artistSlug: "a", eraArt: { _ in nil },
                onShowDescription: { _ in opened += 1 }, onOpenLink: { _ in },
                onMark: { marked.append($0.version.name) }
            )
            .environment(player)
            .environment(FavouritesManager.shared),
            size: CGSize(width: 400, height: 60)
        )
        defer {
            host.close()
            engine.stopTrack()
        }
        try await host.click(at: CGPoint(x: 200, y: 30), count: 1)
        #expect(marked == ["Paper Moon"])
        #expect(player.currentTrack == nil)
        try await host.click(at: CGPoint(x: 200, y: 30), count: 2)
        #expect(player.currentTrack?.name == "Paper Moon")
        #expect(opened == 0)
    }

    // MARK: - Playing tab

    private func playing(_ name: String, tag: String? = nil) -> AudioEngine {
        let engine = AudioEngine(inspector: FileInspector { _ in nil }, playbackURL: { _ in nil })
        engine.playTrack(
            version(name, tag: tag), artistName: "Test Artist", eraName: "The Long Winter", artistSlug: "a"
        )
        return engine
    }

    private func tab(_ engine: AudioEngine) -> some View {
        MacPlayingTab().environment(PlayerViewModel(engine: engine)).environment(FavouritesManager.shared)
    }

    @Test(arguments: [
        (CGSize(width: 340, height: 600), 200), (CGSize(width: 280, height: 900), 256), (CGSize.zero, 0)
    ] as [(CGSize, CGFloat)])
    func `the cover leaves room for the queue`(panel: CGSize, side: CGFloat) {
        #expect(MacPlayingTab.coverSide(in: panel) == side)
    }

    @Test func `the tab fits the narrowest panel`() {
        let engine = playing(String(repeating: "Long Working ", count: 5), tag: "V12")
        let host = NSHostingController(rootView: tab(engine))
        #expect(host.sizeThatFits(in: CGSize(width: 280, height: 560)).width <= 280)
    }

    @Test func `the tab says when nothing plays`() {
        let engine = AudioEngine()
        let player = PlayerViewModel(engine: engine)
        #expect(MacPlayingTab.isEmpty(player))
        player.addToQueue(version("Paper Moon"), artistName: "", eraName: "", artUrl: "")
        #expect(!MacPlayingTab.isEmpty(player))
        #expect(!MacPlayingTab.isEmpty(PlayerViewModel(engine: playing("Paper Moon"))))
    }

    @Test func `the playing song opens its own details`() {
        #expect(PlayerViewModel(engine: AudioEngine()).detailPayload == nil)
        let payload = PlayerViewModel(engine: playing("Paper Moon", tag: "V2")).detailPayload
        #expect(payload?.version.versionTag == "V2")
        #expect(payload?.artistSlug == "a")
        #expect(payload?.eraName == "The Long Winter")
        #expect(payload?.eraArt == nil)
    }
}

extension MacPanelTests {
    @Test func `a double-click jumps to a song further down and keeps the own queue`() async throws {
        let engine = AudioEngine(inspector: FileInspector { _ in nil }, playbackURL: { _ in nil })
        let player = PlayerViewModel(engine: engine)
        player.playInList(["a", "b", "c", "d"].map { name in
            PlaybackListItem(version: version(name), artistName: "", eraName: "", artUrl: "", artistSlug: "")
        }, startAt: 0)
        player.addToQueue(version("Q"), artistName: "", eraName: "", artUrl: "")
        let host = MacClickHost(QueueList().environment(player), size: CGSize(width: 300, height: 400))
        defer { host.close() }
        let rowOfC = try #require(host.center(ofRow: 4))
        try await host.click(at: rowOfC, count: 1)
        #expect(player.currentTrack?.name == "a")
        try await host.click(at: rowOfC, count: 2)
        #expect(player.currentTrack?.name == "c")
        #expect(player.queue.map(\.version.name) == ["Q"])
        #expect(player.upNext.map(\.version.name) == ["d"])
    }

    @Test func `a song that starts between the two clicks never makes its neighbour play`() async throws {
        let engine = AudioEngine(inspector: FileInspector { _ in nil }, playbackURL: { _ in nil })
        let player = PlayerViewModel(engine: engine)
        player.playInList(["a", "b", "c", "d", "e"].map { name in
            PlaybackListItem(version: version(name), artistName: "", eraName: "", artUrl: "", artistSlug: "")
        }, startAt: 0)
        let host = MacClickHost(QueueList().environment(player), size: CGSize(width: 300, height: 400))
        defer { host.close() }
        let rowOfC = try #require(host.center(ofRow: 2))
        try await host.press(at: rowOfC, clickCount: 1)
        try await Task.sleep(for: .milliseconds(60))
        player.playNext()
        try await Task.sleep(for: .milliseconds(60))
        try await host.press(at: rowOfC, clickCount: 2)
        try await Task.sleep(for: .milliseconds(150))
        let playing = try #require(player.currentTrack?.name)
        #expect(["b", "c"].contains(playing))
    }

    @Test func `a click on the marked song fills the panel again and a double-click reports it once`() async throws {
        let engine = AudioEngine(inspector: FileInspector { _ in nil }, playbackURL: { _ in nil })
        let player = PlayerViewModel(engine: engine)
        let rows: [MacListRow] = ["Paper Moon", "Neon Echo"].enumerated().map { index, name in
            .song(
                song(name, versions: [version(name)]), version: version(name), eraName: "Era A", eraArt: nil,
                ordinal: index
            )
        }
        var reported: [String?] = []
        let list = MacSongList(
            rows: rows, artistName: "Test Artist", artistSlug: "a", sourceUrl: nil, columns: [],
            onPlay: { _, _ in }, onChoose: { _ in }, onOpenLink: { _ in }, onShowDescription: { _ in },
            onSelect: { reported.append($0?.payload(artistName: "Test Artist", artistSlug: "a")?.version.name) },
            header: { Text("header") }
        )
        let host = MacClickHost(
            list.environment(player).environment(FavouritesManager.shared), size: CGSize(width: 500, height: 300)
        )
        defer { host.close() }
        let row = try #require(host.center(ofRow: 1))
        try await host.click(at: row, count: 1)
        #expect(reported == ["Paper Moon"])
        try await Task.sleep(for: .milliseconds(600))
        try await host.click(at: row, count: 1)
        #expect(reported == ["Paper Moon", "Paper Moon"])
        try await Task.sleep(for: .milliseconds(600))
        try await host.click(at: row, count: 2)
        #expect(reported.count == 3)
    }
}
#endif
