#if os(macOS)
import SwiftUI

struct MacRootView: View {
    @Environment(RecentTrackersManager.self) private var recents

    @State private var uiState = MacUIState.shared
    @State private var loader = TrackerLoader()
    @State private var selectToken = 0
    @State private var paneLoad: Task<Void, Never>?
    @State private var browseURL: String?

    private var vmForCurrentPlayback: ArtistViewModel? {
        uiState.trackers[PlayerViewModel.shared.artistSlug]?.viewModel
    }

    private var vmForInspector: ArtistViewModel? {
        if let slug = uiState.selectedSlug, let viewModel = uiState.tracker(slug)?.viewModel { return viewModel }
        return vmForCurrentPlayback
    }

    private var selectedEntry: RecentTrackersManager.RecentTracker? {
        recents.trackers.first { $0.slug == uiState.selectedSlug }
    }

    var body: some View {
        NavigationSplitView {
            MacSidebar(selection: $uiState.selection)
        } detail: {
            GeometryReader { proxy in
                detail
                    .frame(width: proxy.size.width, height: proxy.size.height, alignment: .top)
            }
            .safeAreaBar(edge: .bottom) {
                MiniPlayerBar()
                    .environment(PlayerViewModel.shared)
                    .environment(vmForCurrentPlayback)
            }
            .background(Color.lsBackground)
        }
        .inspector(isPresented: $uiState.showInspector) {
            MacInspector()
                .environment(PlayerViewModel.shared)
                .environment(FavouritesManager.shared)
                .environment(vmForInspector)
                .inspectorColumnWidth(min: 280, ideal: 340, max: 460)
        }
        .frame(minWidth: 900, minHeight: 620)
        .onChange(of: uiState.pastedURL) { _, pasted in
            guard let pasted else { return }
            uiState.pastedURL = nil
            uiState.selection = .browse
            loader.url = pasted
            Task { await open(pasted) }
        }
        .onChange(of: DeepLinkRouter.shared.pending) { _, _ in consumeDeepLink() }
        .onAppear { consumeDeepLink() }
        .onChange(of: uiState.selection) { left, selection in
            uiState.selectedSong = nil
            uiState.selectedEra = nil
            if !Self.keepsBrowseError(leaving: left, loading: loader.loading) { browseURL = nil }
            if selection == .browse || selection == nil,
               uiState.inspectorTab != .queue { uiState.showInspector = false }
            if case .tracker(let slug) = selection { uiState.touch(slug) }
            guard case .tracker(let slug) = selection, uiState.tracker(slug) == nil,
                  let entry = selectedEntry
            else { return }
            paneLoad = Task { await open(entry.sourceUrl, artistName: entry.name, select: false) }
        }
        .onChange(of: uiState.refreshToken) { _, _ in
            guard let slug = uiState.selectedSlug,
                  let url = uiState.tracker(slug)?.artist.sourceUrl ?? selectedEntry?.sourceUrl
            else { return }
            guard !(loader.loading && loader.loadingURL == url) else { return }
            paneLoad = Task { await open(url, forceRefresh: true, select: false) }
        }
    }

    static func keepsBrowseError(leaving left: MacSelection?, loading: Bool) -> Bool {
        loading || (left != .browse && left != nil)
    }

    private func consumeDeepLink() {
        guard let pending = DeepLinkRouter.shared.pending else { return }
        DeepLinkRouter.shared.pending = nil
        uiState.selection = .browse
        Task { await open(pending.url, artistName: pending.name) }
    }

    // MARK: - Detail column

    @ViewBuilder
    private var detail: some View {
        switch uiState.selection {
        case .browse, nil:
            browsePane
        case .favourites:
            FavouritesView(
                embedded: true,
                onShowDescription: { payload in
                    uiState.selectedSong = payload
                    uiState.inspectorTab = .details
                    uiState.showInspector = true
                }
            )
            .environment(FavouritesManager.shared)
            .environment(vmForCurrentPlayback)
        case .tracker(let slug):
            if let loaded = uiState.tracker(slug) {
                MacArtistView(artist: loaded.artist, viewModel: loaded.viewModel)
                    .id(slug)
            } else {
                loadingPane
            }
        }
    }

    private var loadingPane: some View {
        VStack(spacing: 10) {
            if let error = loader.error(for: selectedEntry?.sourceUrl) {
                Text(error)
                    .font(.callout)
                    .foregroundStyle(Color.lsError)
                    .multilineTextAlignment(.center)
                    .padding(.horizontal, 24)
                Button("Try Again") { uiState.refreshToken += 1 }
            } else {
                if let phase = loader.loadPhase, loader.loadingURL == selectedEntry?.sourceUrl {
                    LoadPhaseRow(phase: phase)
                        .fixedSize()
                } else {
                    ProgressView()
                    Text("Loading tracker…")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                }
                Button("Cancel") {
                    paneLoad?.cancel()
                    uiState.selection = .browse
                }
                .controlSize(.small)
                .keyboardShortcut(.cancelAction)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .navigationTitle(selectedEntry?.name ?? "Tracker")
    }

    private var browsePane: some View {
        VStack(spacing: 0) {
            TrackerInputView(
                url: $loader.url,
                loading: loader.loading,
                loadPhase: loader.loadPhase
            ) {
                await open(loader.url)
            }
            .padding(16)
            .frame(maxWidth: Metrics.contentMaxWidth)

            if let error = loader.error(for: browseURL) {
                Text(error)
                    .font(.callout)
                    .foregroundStyle(Color.lsError)
                    .multilineTextAlignment(.center)
                    .padding(.horizontal, 20)
                    .padding(.bottom, 8)
            }

            RecentPlaysShelfView { payload in
                uiState.selectedSong = payload
                uiState.inspectorTab = .details
                uiState.showInspector = true
            }
            .fixedSize(horizontal: false, vertical: true)
            .padding(.bottom, 12)
            .frame(maxWidth: Metrics.contentMaxWidth)

            Divider().overlay(Color.lsBorder)
                .frame(maxWidth: Metrics.contentMaxWidth)

            BrowseArtistsView(
                onPick: { pickedUrl, pickedName in
                    Task { await open(pickedUrl, artistName: pickedName) }
                },
                embedded: true
            )
            .frame(maxWidth: Metrics.contentMaxWidth)
        }
        .navigationTitle("Browse")
    }

    // MARK: - Loading

    private func open(
        _ url: String,
        artistName: String? = nil,
        forceRefresh: Bool = false,
        select: Bool = true
    ) async {
        let shown = uiState.selectedSlug.flatMap { uiState.tracker($0) }
        if select {
            selectToken += 1
            browseURL = url
        }
        let token = selectToken
        guard let artist = await loader.load(
            url, artistName: artistName, forceRefresh: forceRefresh, waitForInFlight: true, recents: recents
        ) else {
            if let shown, shown.artist.sourceUrl == url, let error = loader.error(for: url) {
                shown.viewModel.loadNotice = error
            }
            return
        }
        let notice = loader.staleNotice
        let refreshed = forceRefresh ? uiState.tracker(artist.slug)?.viewModel : nil
        let viewModel = await loader.preparing {
            guard let refreshed else {
                return await ArtistViewModel.make(
                    artist: artist, openingOn: .remembered(), filtersStayInEra: true
                )
            }
            let fresh = await ArtistViewModel.make(artist: artist, filtersStayInEra: true)
            await fresh.adoptUserState(from: refreshed)
            return fresh
        }
        viewModel.loadNotice = notice
        uiState.store(LoadedTracker(artist: artist, viewModel: viewModel))
        if select && token == selectToken {
            browseURL = nil
            uiState.selection = .tracker(slug: artist.slug)
        }
    }
}
#endif
