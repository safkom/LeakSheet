import SwiftUI

struct ArtistView: View {
    let artist: Artist
    var preparedVM: ArtistViewModel?
    @State private var displayed: Artist?
    @State private var viewModel: ArtistViewModel?
    @State private var lastUpdated: Date?
    @State private var refresher = TrackerLoader()
    @State private var refreshHandle = RefreshHandle()
    @Environment(RecentTrackersManager.self) private var recents

    private var current: Artist { displayed ?? artist }

    var body: some View {
        Group {
            if let viewModel = viewModel ?? preparedVM {
                ArtistContentView(
                    artist: current, viewModel: viewModel,
                    lastUpdated: lastUpdated,
                    refreshHandle: refreshHandle
                )
            } else {
                ProgressView("Preparing…")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .background(Color.lsBackground)
            }
        }
        .task(id: artist.slug) {
            if viewModel == nil {
                displayed = artist
                if let preparedVM {
                    viewModel = preparedVM
                } else {
                    viewModel = await ArtistViewModel.make(artist: artist, openingOn: .remembered())
                }
                if let url = artist.sourceUrl {
                    lastUpdated = await CacheService.shared.getCachedMeta(for: url)?.timestamp
                }
            }
            await viewModel?.warmEraArt()
        }
        .onAppear { refreshHandle.run = refresh }
        .onDisappear { refreshHandle.run = nil }
    }

    private func refresh() async {
        guard let url = current.sourceUrl, !url.isEmpty else { return }
        let fresh = await refresher.load(url, artistName: current.name, forceRefresh: true, recents: recents)
        guard let fresh, refresher.staleNotice == nil else {
            (viewModel ?? preparedVM)?.loadNotice = refresher.error ?? refresher.staleNotice
            return
        }
        let refreshedVM = await ArtistViewModel.make(artist: fresh)
        if let old = viewModel ?? preparedVM { await refreshedVM.adoptUserState(from: old) }
        displayed = fresh
        viewModel = refreshedVM
        lastUpdated = .now
    }
}

private struct ArtistContentView: View {
    let artist: Artist
    @Bindable var viewModel: ArtistViewModel
    let lastUpdated: Date?
    let refreshHandle: RefreshHandle

    @State private var showDescription: DescriptionSheet.Payload?
    @State private var eraInfo: EraRef?
    @State private var showQueue = false
    @State private var showStats = false
    @State private var showTimeline = false
    @State private var showLegend = false
    @State private var showEras = false
    @State private var scrollTarget: String?
    @State private var activeEraColor: Color?
    @State private var safariItem: SafariItem?
    @State private var embedItem: EmbedItem?

    private var hasTimeline: Bool {
        artist.eras.contains { !($0.timeline ?? []).isEmpty }
    }
    @Environment(PlayerViewModel.self) private var player
    @Environment(\.miniPlayerInset) private var miniPlayerInset
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.colorScheme) private var colorScheme

    private let eraArtByLowercasedName: [String: String?]

    init(artist: Artist, viewModel: ArtistViewModel, lastUpdated: Date?, refreshHandle: RefreshHandle) {
        self.artist = artist
        self.viewModel = viewModel
        self.lastUpdated = lastUpdated
        self.refreshHandle = refreshHandle
        var eraArt: [String: String?] = [:]
        for era in artist.eras {
            let key = era.name.lowercased()
            if eraArt[key] == nil { eraArt[key] = era.artUrl }
        }
        self.eraArtByLowercasedName = eraArt
    }

    private func openLink(_ link: MiscLink) {
        if let embed = EmbedItem(link) {
            embedItem = embed
        } else {
            safariItem = URL(string: link.url).map(SafariItem.init)
        }
    }

    private func jump(to eraName: String) {
        Task {
            await viewModel.jumpToEra(eraName)
            scrollTarget = eraName
        }
    }

    var body: some View {
        ScrollViewReader { proxy in
            page
                .onChange(of: scrollTarget) { _, eraName in
                    guard let eraName else { return }
                    withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.3)) {
                        proxy.scrollTo(EraRow.cardID(eraName), anchor: .top)
                    }
                    scrollTarget = nil
                }
                .onChange(of: viewModel.content.section) {
                    proxy.scrollTo(Self.topID, anchor: .top)
                }
        }
    }

    private static let topID = "tracker-top"

    private var page: some View {
        ScrollView {
            LazyVStack(spacing: 0) {
                if let notices = artist.notices, !notices.isEmpty {
                    NoticesView(notices: notices) { safariItem = SafariItem(url: $0) }
                }

                ArtistStatsBarView(
                    stats: viewModel.visibleStats,
                    unit: viewModel.isShowingTabEntries ? "entries" : "tracks",
                    onTap: artist.trackerStats != nil ? { showStats = true } : nil
                )

                TimelineView(.periodic(from: .now, by: 15)) { _ in
                Text(
                    viewModel.loadNotice
                        ?? lastUpdated.map { "Updated \($0.formatted(.relative(presentation: .named)))" }
                        ?? " "
                )
                    .font(.caption2)
                    .foregroundStyle(viewModel.loadNotice == nil ? Color.secondary : Color.lsError)
                    .multilineTextAlignment(.center)
                    .frame(maxWidth: .infinity, alignment: .center)
                    .padding(.top, 1)
                    .opacity(viewModel.loadNotice == nil && lastUpdated == nil ? 0 : 1)
                    .accessibilityHidden(viewModel.loadNotice == nil && lastUpdated == nil)
                }

                TrackerControlLine(viewModel: viewModel) { showEras = true }

                switch viewModel.content.page {
                case .entries(let tabKey):
                    MiscListView(
                        viewModel: viewModel,
                        artistName: artist.name,
                        artistSlug: artist.slug,
                        eraArtByLowercasedName: eraArtByLowercasedName,
                        onShowDescription: { showDescription = $0 },
                        onOpenLink: { openLink($0) }
                    )
                    .id(tabKey)
                case .groups:
                    SearchGroupsView(
                        viewModel: viewModel,
                        artistName: artist.name,
                        artistSlug: artist.slug,
                        sourceUrl: artist.sourceUrl,
                        eraArt: { eraArtByLowercasedName[$0.lowercased()] ?? nil },
                        onShowDescription: { showDescription = $0 },
                        onOpenLink: { openLink($0) }
                    )
                case .songResults:
                    SearchResultsListView(
                        viewModel: viewModel,
                        artistName: artist.name,
                        artistSlug: artist.slug,
                        sourceUrl: artist.sourceUrl,
                        onShowDescription: { showDescription = $0 }
                    )
                case .recents:
                    RecentsListView(
                        viewModel: viewModel,
                        artistName: artist.name,
                        artistSlug: artist.slug,
                        sourceUrl: artist.sourceUrl,
                        onShowDescription: { showDescription = $0 }
                    )
                case .eras:
                    ErasListView(
                        viewModel: viewModel,
                        artistName: artist.name,
                        artistSlug: artist.slug,
                        sourceUrl: artist.sourceUrl,
                        onShowDescription: { showDescription = $0 },
                        onShowEraInfo: { eraInfo = EraRef(name: $0) },
                        onColorExtracted: { color in
                            if activeEraColor == nil {
                                withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.4)) {
                                    activeEraColor = color
                                }
                            }
                        }
                    )
                }
            }
            .id(Self.topID)
        }
        .scrollDismissesKeyboard(.immediately)
        .refreshable { [refreshHandle] in await refreshHandle.run?() }
        .scrollEdgeEffectStyle(.soft, for: .bottom)
        .safeAreaPadding(.bottom, miniPlayerInset)
        .background(
            ZStack {
                Color.lsBackground
                if let color = activeEraColor {
                    LinearGradient(
                        colors: [color.opacity(0.15), Color.clear],
                        startPoint: .top,
                        endPoint: UnitPoint(x: 0.5, y: 0.7)
                    )
                    .ignoresSafeArea()
                    .animation(reduceMotion ? nil : .easeInOut(duration: 0.5), value: activeEraColor)
                }
            }
        )
        .overlay(alignment: .bottom) {
            if viewModel.isFiltering {
                ProgressView()
                    .controlSize(.small)
                    .padding(8)
                    .background(.thinMaterial, in: Capsule())
                    .padding(.bottom, 12 + miniPlayerInset)
                    .transition(.opacity)
            }
        }
        .onChange(of: colorScheme, initial: true) { _, scheme in
            viewModel.setColorScheme(scheme)
        }
        .onChange(of: ObjectIdentifier(viewModel)) {
            viewModel.setColorScheme(colorScheme)
        }
        .swipeActionsContainer()
        .navigationTitle(artist.name)
        .navigationSubtitle(viewModel.shownCountLabel)
        #if os(iOS)
        .toolbarTitleDisplayMode(.large)
        #endif
        .toolbar {
            ToolbarItemGroup(placement: .primaryAction) {
                if !viewModel.sections.isEmpty {
                    SectionsMenu(viewModel: viewModel) {
                        Image(systemName: "square.stack")
                            .foregroundStyle(viewModel.currentSection == .unreleased ? Color.primary : .lsAccent)
                    }
                }
                Menu {
                    if artist.trackerStats != nil {
                        Button { showStats = true } label: { Label("Stats", systemImage: "chart.bar.xaxis") }
                    }
                    if hasTimeline {
                        Button { showTimeline = true } label: { Label("Timeline", systemImage: "clock") }
                    }
                    Button { showLegend = true } label: { Label("Badge Legend", systemImage: "info.circle") }
                    Button { player.playNewestLeaks(viewModel.artist) } label: {
                        Label("Newest Leaks", systemImage: "clock.arrow.circlepath")
                    }
                } label: {
                    Image(systemName: "ellipsis")
                }
                .accessibilityLabel("More")

                Button {
                    showQueue = true
                } label: {
                    Image(systemName: "list.bullet")
                }
                .accessibilityLabel("Queue")
            }
        }
        #if os(iOS)
        .searchable(
            text: $viewModel.searchQuery,
            placement: .navigationBarDrawer(displayMode: .always),
            prompt: "Search this tracker…"
        )
        .toolbarMinimizationBehavior(.onScrollDown, for: .navigationBar)
        .toolbarMinimizationSafeAreaAdjustment(.disabled, for: .navigationBar)
        #else
        .searchable(text: $viewModel.searchQuery, prompt: "Search this tracker…")
        #endif
        .sheet(item: $eraInfo) { ref in
            EraInfoSheet(eraName: ref.name)
                .environment(viewModel)
        }
        .sheet(item: $showDescription) { payload in
            SongDescriptionSheet(payload: payload)
                .environment(viewModel)
        }
        .sheet(isPresented: $showQueue) {
            QueueSheet()
        }
        .sheet(isPresented: $showStats) {
            if let trackerStats = artist.trackerStats {
                TrackerStatsSheet(stats: trackerStats, artist: artist)
            }
        }
        .sheet(isPresented: $showTimeline) {
            TrackerTimelineSheet(artist: artist)
        }
        .sheet(isPresented: $showLegend) {
            BadgeLegendSheet()
        }
        .sheet(isPresented: $showEras) {
            EraGridSheet(viewModel: viewModel, onPick: jump)
        }
        .webSheet(item: $safariItem)
        .sheet(item: $embedItem) { item in
            EmbedPlayerView(item: item)
        }
        .onChange(of: viewModel.eraPlaybackRevision) {
            player.setArtistEras(viewModel.eraPlaybackContexts)
        }
        .task(id: ObjectIdentifier(viewModel)) {
            player.setArtistEras(viewModel.eraPlaybackContexts)
            if activeEraColor == nil {
                if let first = artist.eras.first(where: { viewModel.eraDisplay[$0.name] != nil }) {
                    activeEraColor = viewModel.eraDisplay[first.name]?.dominant
                }
            }
        }
    }
}

final class RefreshHandle {
    var run: (() async -> Void)?
}

private struct EraRef: Identifiable {
    let name: String
    var id: String { name }
}
