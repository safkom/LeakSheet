import SwiftUI

typealias DescriptionSheet = SongDescriptionSheet

struct SongDescriptionSheet: View {
    let payload: Payload

    let presentation: Presentation
    private let onOpenSong: ((Payload) -> Void)?

    enum Presentation { case sheet, inspector, pushed }

    typealias Payload = SongDetailPayload

    struct ActiveVersion {
        var version: SongVersion
        var song: Song?
        var eraName: String
        var eraArt: String?
        var entryID: String?
    }

    @State var active: ActiveVersion
    @State var page: SongPage?
    @State private var related: [ArtistViewModel.RelatedGroup] = []
    @State private var linkedSongs: [SongPage.Entry] = []
    @State private var path = NavigationPath()
    @State private var inspectedSong: Payload?
    @State var showsFileDetails = false
    @State private var hasScrolled = false

    init(payload: Payload, presentation: Presentation = .sheet, onOpenSong: ((Payload) -> Void)? = nil) {
        self.payload = payload
        self.presentation = presentation
        self.onOpenSong = onOpenSong
        _active = State(initialValue: ActiveVersion(
            version: payload.version, song: payload.song,
            eraName: payload.eraName, eraArt: payload.eraArt
        ))
    }

    @Environment(\.dismiss) var dismiss
    @Environment(PlayerViewModel.self) var player
    @Environment(FavouritesManager.self) var favourites
    @Environment(\.colorScheme) var colorScheme
    @Environment(\.accessibilityReduceMotion) var reduceMotion

    @State var accentColor: Color?
    @State var creditSheet: CreditRef?
    @Environment(ArtistViewModel.self) var environmentVM: ArtistViewModel?

    var artistVM: ArtistViewModel? {
        guard let viewModel = environmentVM,
              let slug = payload.artistSlug,
              viewModel.artist.slug == slug else { return nil }
        return viewModel
    }

    private func openSong(_ song: Payload) {
        switch presentation {
        case .sheet: path.append(song)
        case .inspector: inspectedSong = song
        case .pushed: onOpenSong?(song)
        }
    }

    private func eraArt(_ eraName: String) -> String? {
        artistVM?.artist.eras.first { $0.name.lowercased() == eraName.lowercased() }?.artUrl
    }

    private func loadPage() {
        var loaded = artistVM?.songPage(for: payload)
            ?? SongPage(strip: VersionStrip(ownVersionsOf: payload), payload: payload)
        let (entry, version) = loaded.open(active.version, id: active.entryID, eraName: active.eraName)
        loaded.chosenLinks = page?.chosenLinks ?? [:]
        loaded.choose(version.chosenLink, for: entry.id)
        page = loaded
        related = artistVM?.relatedGroups(for: payload) ?? []
        linkedSongs = artistVM?.linkedSongs(for: payload) ?? []
        open(entry)
    }

    func open(_ entry: SongPage.Entry) {
        active = ActiveVersion(
            version: page?.version(of: entry) ?? entry.version, song: entry.song,
            eraName: entry.eraName, eraArt: entry.eraArt, entryID: entry.id
        )
    }

    var displayName: String {
        active.version.titleWithoutTag
    }

    var canStream: Bool {
        active.version.isStreamable
    }

    func play() {
        guard let entry = page?.entry(active.entryID) else { return }
        play(entry)
    }

    func play(_ entry: SongPage.Entry) {
        guard let page, entry.version.isStreamable else { return }
        Haptics.light()
        let list = page.playback(from: entry, artistName: payload.artistName, artistSlug: payload.artistSlug)
        player.playInList(list.items, startAt: list.start)
    }

    func playFromBar(_ page: SongPage) {
        if let single = page.single(open: active.entryID) {
            play(single)
            if single.id == active.entryID, presentation == .sheet { dismiss() }
        } else {
            Haptics.light()
            let items = page.evolutionPlayback(artistName: payload.artistName, artistSlug: payload.artistSlug)
            player.playAll(items)
        }
    }

    var body: some View {
        switch presentation {
        case .sheet:
            NavigationStack(path: $path) {
                pushable
                    .toolbar { chromeToolbar }
                    .navigationDestination(for: CreditRef.self) { CreditPageView(ref: $0) }
                    .navigationDestination(for: Payload.self) {
                        SongDescriptionSheet(payload: $0, presentation: .pushed) { path.append($0) }
                    }
            }
            .macSheetSize()
            .presentationDetents([.large])
            .presentationDragIndicator(.visible)
        case .pushed:
            pushable.toolbar { overflowToolbar }
        case .inspector:
            content
                .sheet(item: $creditSheet) { CreditPageSheet(ref: $0) }
                .sheet(item: $inspectedSong) { SongDescriptionSheet(payload: $0) }
                .sheet(isPresented: $showsFileDetails) {
                    NavigationStack {
                        fileDetails.toolbar {
                            ToolbarItem(placement: .confirmationAction) {
                                Button("Done") { showsFileDetails = false }
                            }
                        }
                    }
                    .macSheetSize()
                }
        }
    }

    private var pushable: some View {
        content
            .navigationTitle("Song")
            #if os(iOS)
            .toolbarTitleDisplayMode(.inline)
            #endif
            .navigationDestination(isPresented: $showsFileDetails) { fileDetails }
    }

    private var fileDetails: some View {
        SongFileDetails(
            version: active.version, artistName: payload.artistName,
            playingLink: player.isNowPlaying(active.version, inEra: active.eraName)
                ? player.currentTrack?.streamableLink : nil
        ) { link in
            guard let id = active.entryID else { return }
            page?.choose(link, for: id)
            active.version = active.version.playing(link)
            play()
        }
    }

    var content: some View {
        VStack(spacing: 0) {
            if let page {
                ScrollViewReader { proxy in
                    ScrollView {
                        VStack(alignment: .leading, spacing: 20) {
                            header(page)
                            timeline(page)
                            SongRelatedSection(
                                groups: related, linkedSongs: linkedSongs, artistName: payload.artistName,
                                artistSlug: payload.artistSlug ?? payload.artistName.slugified,
                                eraArt: eraArt, onOpen: openSong
                            )
                        }
                        .padding(20)
                    }
                    .onAppear {
                        guard !hasScrolled else { return }
                        hasScrolled = true
                        proxy.scrollTo(page.openedID, anchor: UnitPoint(x: 0.5, y: 0.25))
                    }
                    .onChange(of: active.entryID) { _, opened in
                        withAnimation(reduceMotion ? nil : .snappy(duration: 0.25)) { proxy.scrollTo(opened) }
                    }
                }
                bottomBar(page)
            } else {
                Spacer()
            }
        }
        .frame(maxWidth: .infinity)
        .onChange(of: artistVM.map(ObjectIdentifier.init), initial: true) { loadPage() }
        .background(
            ZStack {
                Color.lsBackground
                if let accent = accentColor {
                    LinearGradient(
                        colors: [accent.opacity(0.15), Color.clear],
                        startPoint: .top,
                        endPoint: .center
                    )
                }
            }
            .ignoresSafeArea()
        )
    }
}
