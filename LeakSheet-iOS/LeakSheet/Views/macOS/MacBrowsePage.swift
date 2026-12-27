#if os(macOS)
import SwiftUI

struct MacBrowsePage<Head: View, Strip: View>: View {
    let opening: [String]
    let onPick: (DiscoveryArtist) -> Void
    private let head: Head
    private let strip: Strip

    @State private var model: BrowseViewModel
    @State private var position = ScrollPosition(edge: .top)
    @FocusState private var searchFocused: Bool

    private static var columns: [GridItem] {
        [GridItem(.adaptive(minimum: 112, maximum: 140), spacing: 14, alignment: .top)]
    }

    init(
        model: BrowseViewModel = BrowseViewModel(), opening: [String],
        onPick: @escaping (DiscoveryArtist) -> Void,
        @ViewBuilder head: () -> Head, @ViewBuilder strip: () -> Strip
    ) {
        _model = State(initialValue: model)
        self.opening = opening
        self.onPick = onPick
        self.head = head()
        self.strip = strip()
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                if !model.isSearching {
                    head
                    library.padding(.horizontal, Metrics.pageMargin)
                }
                trackers
            }
            .padding(.top, MacPage.top)
            .padding(.bottom, 24)
            .frame(maxWidth: Metrics.contentMaxWidth)
            .frame(maxWidth: .infinity)
        }
        .scrollPosition($position)
        .safeAreaInset(edge: .top, spacing: 0) { VStack(spacing: 0) { strip } }
        .background(Color.lsBackground)
        .searchable(text: $model.searchText, prompt: "Search trackers...")
        .searchFocused($searchFocused)
        .onChange(of: MacUIState.shared.focusSearchToken) { _, _ in searchFocused = true }
        .onChange(of: model.searchText) { _, _ in position.scrollTo(edge: .top) }
        .task { await model.load() }
        .onDisappear { model.cancel() }
    }

    @ViewBuilder
    private var library: some View {
        switch model.libraryAccess {
        case .unknown:
            Button("Find trackers for my music library", systemImage: "music.note.list") {
                Task { await model.recommendFromLibrary(request: true) }
            }
            .padding(.bottom, 16)
        case .denied:
            Label(
                "Music access is off, so there are no recommendations from your library.",
                systemImage: "music.note.list"
            )
            .font(.footnote)
            .foregroundStyle(.secondary)
            .padding(.bottom, 16)
        case .granted:
            EmptyView()
        }
    }

    @ViewBuilder
    private var trackers: some View {
        if model.loading && model.artists.isEmpty {
            VStack(spacing: 12) {
                ProgressView()
                Text("Loading trackers...")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 48)
        } else if let error = model.error {
            ContentUnavailableView {
                Label("Failed to Load", systemImage: "wifi.exclamationmark")
            } description: {
                Text(error)
            } actions: {
                Button("Retry") { Task { await model.load() } }
                    .buttonStyle(.borderedProminent)
            }
        } else if model.isSearching {
            if model.filtered.isEmpty {
                ContentUnavailableView.search(text: model.searchText)
            } else {
                tiles(model.filtered)
            }
        } else if model.recommended.isEmpty {
            tiles(model.artists)
        } else {
            section("For you", model.recommended)
            section("All trackers", model.artists)
        }
    }

    @ViewBuilder
    private func section(_ title: String, _ artists: [DiscoveryArtist]) -> some View {
        Text(title)
            .font(.headline)
            .foregroundStyle(.secondary)
            .accessibilityAddTraits(.isHeader)
            .padding(.horizontal, Metrics.pageMargin)
            .padding(.bottom, 12)
        tiles(artists)
            .padding(.bottom, 24)
    }

    private func tiles(_ artists: [DiscoveryArtist]) -> some View {
        LazyVGrid(columns: Self.columns, alignment: .leading, spacing: 18) {
            ForEach(artists) { artist in
                MacTrackerTile(artist: artist, isOpening: opening.contains(artist.url)) { onPick(artist) }
            }
        }
        .padding(.horizontal, Metrics.pageMargin)
    }
}
#endif
