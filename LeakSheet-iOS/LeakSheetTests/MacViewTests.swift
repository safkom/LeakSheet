#if os(macOS)
import AVKit
import SwiftUI
import Testing

@testable import LeakSheet

@MainActor
struct MacViewTests: FilterPipelineFixture {
    private static let settingsContentHeight: CGFloat = 520
    private static let sheetButtonBarHeight: CGFloat = 60

    private func size(_ view: some View) -> CGSize { NSHostingView(rootView: view).fittingSize }

    private func wait(until isDone: () -> Bool) async throws {
        for _ in 0..<100 where !isDone() { try await Task.sleep(for: .milliseconds(50)) }
    }

    private func playerBar(duration: TimeInterval = 200, showing tab: MacUIState.InspectorTab? = nil) -> some View {
        let engine = AudioEngine()
        engine.currentTrack = version("A Song With A Rather Long Working Title", tag: "V2")
        engine.artistName = "Test Artist"
        engine.eraName = "The Long Winter"
        engine.duration = duration
        let state = MacUIState()
        if let tab { state.show(tab) }
        return MiniPlayerBar(uiState: state).environment(PlayerViewModel(engine: engine))
    }

    private var credited: SongVersion {
        SongVersion(
            name: String(repeating: "Long Working Title ", count: 4), versionTag: "V2", featuring: "Ada Brooks",
            producers: "Sol Kestrel, Nine Lamps", collaboration: "Ivo & Lark", refs: "Mara Okoro",
            director: "Juno Static", engineer: "Wren Halloway", creditedArtists: "Milo Tran", trackLength: "3:12",
            fileDate: "Oct 14, 2027", availableLength: "OG File", quality: "CD Quality",
            links: ["https://pillows.su/f/abc123"]
        )
    }

    private func songRow(
        _ version: SongVersion? = nil, columns: [MacSongColumn], marked: Bool = false
    ) -> some View {
        let version = version ?? credited
        let selection = MacListSelection()
        selection.id = marked ? "row" : nil
        return MacSongRow(
            song: song("Long Working Title", versions: [version, version]), version: version,
            artistName: "Test Artist", artistSlug: "test-artist", sourceUrl: nil,
            eraName: "Orchard Road Sessions with the Ensemble", eraArt: nil,
            columns: columns, arrow: .closed, selection: selection, rowID: "row", onShowDescription: { _ in }
        )
        .environment(PlayerViewModel(engine: AudioEngine()))
        .environment(FavouritesManager.shared)
    }

    @Test func `a sheet opens at a size that shows its content and fits the window`() throws {
        let stats = try JSONDecoder().decode(TrackerStats.self, from: Data(#"{"lossless": 3, "full": 9}"#.utf8))
        let blank = try #require(URL(string: "about:blank"))
        let dated = Era(
            name: "Era A", altNames: nil, description: nil,
            timeline: (1...60).map { TimelineEvent(date: "Day \($0)", event: "Event \($0)") },
            artUrl: nil, sections: [], songCount: nil, versionCount: nil
        )
        let sheets: [(String, AnyView)] = [
            ("Timeline", AnyView(TrackerTimelineSheet(artist: tracker([dated])))),
            ("Stats", AnyView(TrackerStatsSheet(stats: stats, artist: artist))),
            ("Legend", AnyView(BadgeLegendSheet())),
            ("Embedded player", AnyView(
                EmbedPlayerView(item: EmbedItem(originalURL: blank, embedURL: blank, title: "Clip"))
            )),
            ("Photo Credits", AnyView(PhotoCreditsView())),
            ("Song", AnyView(SongDescriptionSheet(payload: SongDetailPayload(
                song: nil, version: version("Song"), artistName: "Test Artist", artistSlug: nil,
                eraName: "Era A", eraArt: nil
            )))),
            ("Credit page", AnyView(CreditPageSheet(ref: CreditRef(key: "nobody", role: .producer))))
        ]
        for (name, sheet) in sheets {
            let size = size(
                sheet
                    .environment(ArtistViewModel(artist: artist))
                    .environment(PlayerViewModel(engine: AudioEngine()))
                    .environment(FavouritesManager.shared)
            )
            #expect(size.width >= 400 && size.height >= 360, "\(name) opens at \(size): give it a sheet size")
            #expect(size.height <= 560, "\(name) opens at \(size): taller than the smallest window")
        }
    }

    @Test func `the photo credits fit inside the Settings window`() {
        let height = size(PhotoCreditsView()).height
        #expect(height + Self.sheetButtonBarHeight <= Self.settingsContentHeight)
    }

    @Test(arguments: [608, 328, 120] as [CGFloat], [200, 5025] as [TimeInterval])
    func `the player bar never widens its column`(column: CGFloat, duration: TimeInterval) {
        let host = NSHostingController(rootView: playerBar(duration: duration))
        #expect(host.sizeThatFits(in: CGSize(width: column, height: 200)).width <= column)
    }

    @Test(arguments: [(470, true), (328, false)] as [(CGFloat, Bool)])
    func `the volume and output controls show when there is room`(column: CGFloat, shown: Bool) {
        #expect(hasOutputControls(playerBar(), width: column) == shown)
    }

    @Test(arguments: [(.playing, false), (.details, true)] as [(MacUIState.InspectorTab, Bool)])
    func `the bar leaves the volume to the Playing tab`(tab: MacUIState.InspectorTab, shown: Bool) {
        #expect(hasOutputControls(playerBar(showing: tab), width: 900) == shown)
    }

    private func hasOutputControls(_ bar: some View, width: CGFloat) -> Bool {
        let host = NSHostingView(rootView: bar)
        host.frame = CGRect(x: 0, y: 0, width: width, height: 80)
        host.layoutSubtreeIfNeeded()
        return host.firstDescendant(of: AVRoutePickerView.self) != nil
    }

    @Test(arguments: [(288, true), (400, false), (700, false)] as [(CGFloat, Bool)])
    func `the era header moves its buttons under the name when it is narrow`(width: CGFloat, below: Bool) throws {
        let header = MacEraHeader(
            name: "The Long Winter Sessions", era: nil,
            counts: "84 tracks · 55 available · 9 snippets", onInfo: {}, onPlay: {}
        )
        let size = NSHostingController(rootView: header).sizeThatFits(in: CGSize(width: width, height: 400))
        #expect(size.width <= width)
        let host = NSHostingView(rootView: header)
        host.frame = CGRect(x: 0, y: 0, width: width, height: size.height)
        host.layoutSubtreeIfNeeded()
        let info = try #require(host.firstDescendant(of: NSButton.self))
        let frame = info.convert(info.bounds, to: host)
        let coverAndGap: CGFloat = 86
        let gapAndPlayButton: CGFloat = 80
        #expect((frame.minX == coverAndGap) == below)
        #expect(width - frame.maxX >= gapAndPlayButton, "Play keeps its full width")
    }

    @Test func `closing the window keeps the app running`() {
        #expect(!MacAppDelegate().applicationShouldTerminateAfterLastWindowClosed(NSApplication.shared))
    }

    @Test func `a failed load stays on Browse until the user leaves it`() {
        let elsewhere: [MacSelection] = [.favourites, .tracker(slug: "a")]
        for selection in elsewhere {
            #expect(MacRootView.keepsBrowseError(leaving: selection, loading: false), "coming back shows it")
        }
        for browse in [MacSelection.browse, nil] {
            #expect(MacRootView.keepsBrowseError(leaving: browse, loading: true), "the load can still fail")
            #expect(!MacRootView.keepsBrowseError(leaving: browse, loading: false))
        }
    }

    @Test func `leaving a sorted era lists the matches of every era at once`() async {
        let artist = starredTracker
        let model = await ArtistViewModel.make(artist: artist, openingOn: .all, filtersStayInEra: true)
        model.openEra("Era A")
        model.toggleBestOf()
        model.sort(by: .title)
        await model.filterTask?.value
        let page = MacArtistView(artist: artist, viewModel: model)
        #expect(page.visibleRows.count == 1)

        model.openEra(nil)
        #expect(page.visibleRows.count == 4, "two era headings with a song each, before the filter pass is done")
        await model.filterTask?.value
        #expect(page.visibleRows.count == 4)
    }

    @Test func `scrolling Recent to its end loads the next page`() async throws {
        let songs = (1...150).map { index in
            song("Song \(index)", versions: [version("Song \(index)", leakDate: "01/15/2024")])
        }
        let artist = tracker([era("Era A", songs: songs)])
        let model = await ArtistViewModel.make(artist: artist, openingOn: .recent, filtersStayInEra: true)
        let window = NSWindow(contentViewController: NSHostingController(
            rootView: MacArtistView(artist: artist, viewModel: model)
                .environment(PlayerViewModel(engine: AudioEngine()))
                .environment(FavouritesManager.shared)
        ))
        window.setContentSize(CGSize(width: 900, height: 600))
        window.orderBack(nil)
        defer { window.close() }
        var table: NSTableView? { window.contentView?.firstDescendant(of: NSTableView.self) }
        try await wait { (table?.numberOfRows ?? 0) > 60 }
        let list = try #require(table)
        #expect(model.visibleRecents.count == 60, "opening the list must not load every page")

        list.scrollRowToVisible(list.numberOfRows - 1)
        try await wait { model.visibleRecents.count > 60 }
        #expect(model.visibleRecents.count == 120)
    }

    @Test(arguments: [
        (FilterState(bestOf: true), "No Best Of songs in Paper Lanterns"),
        (FilterState(worstOf: true), "No Worst Of songs in Paper Lanterns"),
        (FilterState(grails: true), "No Grails & Wanted songs in Paper Lanterns"),
        (FilterState(recents: true), "No songs with a date in Paper Lanterns"),
        (FilterState(noSnippets: true), "Hide Snippets leaves no songs in Paper Lanterns"),
        (FilterState(bestOf: true, recents: true), "No Best Of songs in Paper Lanterns"),
        (FilterState(), nil)
    ] as [(FilterState, String?)])
    func `an era without a match says which filter is empty`(state: FilterState, title: String?) {
        #expect(MacArtistView.emptyTitle(for: state, era: "Paper Lanterns") == title)
    }

    @Test(arguments: [
        (886, [.quality, .credits, .era, .length, .leaked]), (885, [.quality, .era, .length, .leaked]),
        (685, [.quality, .length, .leaked]), (545, [.length, .leaked]), (375, [.length])
    ] as [(CGFloat, [MacSongColumn])])
    func `columns drop in a fixed order when space runs out`(width: CGFloat, shown: [MacSongColumn]) {
        #expect(MacSongColumn.fitting(MacSongColumn.allCases, in: width) == shown)
    }

    @Test func `a column without any value hides`() {
        let bare = [version("A", length: "?:??"), version("B", leakDate: "N/A")]
        #expect(MacSongColumn.filled(in: bare, mixesEras: false) == [.quality])
        #expect(MacSongColumn.filled(in: bare, mixesEras: true) == [.quality, .era])
        let full = bare + [version("C", length: "3:12"), version("D", fileDate: "2027"), credited]
        #expect(MacSongColumn.filled(in: full, mixesEras: true) == MacSongColumn.allCases)
    }

    @Test(arguments: [270, 576, 916] as [CGFloat])
    func `a song row never widens its column`(width: CGFloat) {
        let row = songRow(columns: MacSongColumn.fitting(MacSongColumn.allCases, in: width), marked: true)
        let size = NSHostingController(rootView: row).sizeThatFits(in: CGSize(width: width, height: 200))
        #expect(size.width <= width)
        #expect(size.height <= 32, "one line per song")
    }

    @Test func `a song row keeps its height when its buttons show`() {
        #expect(size(songRow(columns: [.length], marked: true)).height
            == size(songRow(columns: [.length], marked: false)).height)
    }

    @Test func `a song without a value keeps the place of that column`() {
        let bare = SongVersion(name: credited.name, versionTag: credited.versionTag)
        let columns = MacSongColumn.allCases
        #expect(size(songRow(bare, columns: columns)).width == size(songRow(columns: columns)).width)
    }

    @Test func `an arrow in the column titles tells the direction`() {
        let spoken = SongSort.Key.allCases.flatMap { key in
            [false, true].map { SongSort(key: key, isReversed: $0).spoken }
        }
        #expect(spoken == [
            "A to Z", "Z to A", "longest first", "shortest first", "newest first", "oldest first"
        ])
        #expect(SongSort(key: .title).pointsUp)
        #expect(!SongSort.newest.pointsUp)
    }

    @Test func `a measured load shows a bar`() {
        let measured = size(LoadPhaseRow(phase: .server(message: "Reading tabs…", done: 2, total: 5)).fixedSize())
        let unmeasured = size(LoadPhaseRow(phase: .server(message: "Reading tabs…", done: nil, total: nil)).fixedSize())
        #expect(measured.width - unmeasured.width >= 90)
    }
}

extension NSView {
    func firstDescendant<View: NSView>(of type: View.Type) -> View? {
        for child in subviews {
            if let match = child as? View ?? child.firstDescendant(of: type) { return match }
        }
        return nil
    }
}
#endif
