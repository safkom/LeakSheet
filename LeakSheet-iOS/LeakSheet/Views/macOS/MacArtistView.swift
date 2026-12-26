#if os(macOS)
import SwiftUI

struct MacArtistView: View {
    let artist: Artist
    @Bindable var viewModel: ArtistViewModel

    @State var uiState = MacUIState.shared
    @State var lastUpdated: Date?
    @State var showStats = false
    @State var showTimeline = false
    @State var showLegend = false
    @State var safariItem: SafariItem?
    @State var embedItem: EmbedItem?

    @Environment(PlayerViewModel.self) var player
    @Environment(\.colorScheme) var colorScheme
    @FocusState var searchFocused: Bool

    let eraArtByLowercasedName: [String: String?]

    init(artist: Artist, viewModel: ArtistViewModel) {
        self.artist = artist
        self.viewModel = viewModel
        var eraArt: [String: String?] = [:]
        for era in artist.eras where eraArt[era.name.lowercased()] == nil {
            eraArt[era.name.lowercased()] = era.artUrl
        }
        self.eraArtByLowercasedName = eraArt
    }

    var openEra: String? {
        switch viewModel.content.page {
        case .eras: viewModel.expandedEra
        case .recents: viewModel.content.state.era
        case .entries, .groups, .songResults: nil
        }
    }

    var isFlatMode: Bool {
        openEra == nil && (viewModel.content.page != .eras || viewModel.content.state.hasBadgeFilter)
    }

    func eraArt(_ eraName: String) -> String? {
        eraArtByLowercasedName[eraName.lowercased()] ?? nil
    }

    var hasTimeline: Bool {
        artist.eras.contains { !($0.timeline ?? []).isEmpty }
    }

    var body: some View {
        let rows = visibleRows
        content(rows)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .background(Color.lsBackground)
        .navigationTitle(openEra ?? artist.name)
        .navigationSubtitle(subtitleText)
        .searchable(text: $viewModel.searchQuery, prompt: "Search this tracker…")
        .searchFocused($searchFocused)
        .onChange(of: uiState.focusSearchToken) { _, _ in searchFocused = true }
        .onChange(of: openEra) { _, _ in
            uiState.selectedEra = nil
            uiState.selectedSong = nil
        }
        .toolbar { toolbarItems }
        .onExitCommand {
            guard openEra != nil else { return }
            viewModel.openEra(nil)
            uiState.selectedSong = nil
        }
        .sheet(isPresented: $showStats) {
            if let trackerStats = artist.trackerStats { TrackerStatsSheet(stats: trackerStats, artist: artist) }
        }
        .sheet(isPresented: $showTimeline) { TrackerTimelineSheet(artist: artist) }
        .sheet(isPresented: $showLegend) { BadgeLegendSheet() }
        .webSheet(item: $safariItem)
        .sheet(item: $embedItem) { EmbedPlayerView(item: $0) }
        .onChange(of: colorScheme, initial: true) { _, scheme in
            viewModel.setColorScheme(scheme)
        }
        .onChange(of: viewModel.eraPlaybackRevision) {
            player.setArtistEras(viewModel.eraPlaybackContexts)
        }
        .task(id: ObjectIdentifier(viewModel)) {
            if let url = artist.sourceUrl {
                lastUpdated = await CacheService.shared.getCachedMeta(for: url)?.timestamp
            }
            player.setArtistEras(viewModel.eraPlaybackContexts)
            await viewModel.warmEraArt()
        }
    }

    private var subtitleText: String {
        guard let openEra else { return viewModel.shownCountLabel }
        let count = viewModel.content.page == .recents
            ? viewModel.shownCountLabel
            : Format.count(viewModel.filteredEra(named: openEra)?.allSongs.count ?? 0, "song")
        return "\(count) · \(artist.name)"
    }
}

struct MacFilterChip: View {
    let label: String
    let icon: String
    let isActive: Bool
    var tint: Color = .lsAccent
    var onTap: () -> Void

    var body: some View {
        Button(action: onTap) {
            Label(label, systemImage: icon)
                .modifier(MacChipStyle(isActive: isActive, tint: tint))
        }
        .buttonStyle(.plain)
        .contentShape(Capsule())
        .accessibilityAddTraits(isActive ? [.isSelected] : [])
    }
}

struct MacChipStyle: ViewModifier {
    let isActive: Bool
    let tint: Color

    @Environment(\.colorScheme) private var colorScheme

    func body(content: Content) -> some View {
        content
            .font(.caption.weight(.medium))
            .padding(.horizontal, 10)
            .padding(.vertical, 4)
            .frame(minHeight: Metrics.chipHeight)
            .foregroundStyle(isActive ? Color.preferredText(on: tint, in: colorScheme) : Color.secondary)
            .background(isActive ? tint : Color.lsCard, in: Capsule())
            .overlay { Capsule().stroke(Color.lsBorder, lineWidth: isActive ? 0 : 1) }
    }
}
#endif
