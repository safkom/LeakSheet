#if os(macOS)
import SwiftUI

struct MacHeaderContent: Equatable {
    var era: String?
    var notices = false
    var numbers = false
}

extension MacArtistView {
    // MARK: - Page header

    var headerContent: MacHeaderContent {
        if let openEra { return MacHeaderContent(era: openEra) }
        guard !viewModel.showsSearch else { return MacHeaderContent() }
        return MacHeaderContent(notices: true, numbers: !isFlatMode)
    }

    @ViewBuilder
    var pageHeader: some View {
        let shown = headerContent
        VStack(alignment: .leading, spacing: 10) {
            FlowLayout(spacing: 8) {
                sectionChips
                MacFilterChip(
                    label: "Best Of",
                    icon: "star.fill",
                    isActive: viewModel.bestOf,
                    tint: .filterBestOf
                ) {
                    viewModel.toggleBestOf()
                    viewModel.songFilter?.remember()
                }
                MacFilterChip(
                    label: "Worst Of",
                    icon: "hand.thumbsdown",
                    isActive: viewModel.worstOf,
                    tint: .filterWorstOf
                ) { viewModel.toggleWorstOf() }
                MacFilterChip(
                    label: "Grails & Wanted",
                    icon: "trophy.fill",
                    isActive: viewModel.grails,
                    tint: .filterGrail
                ) { viewModel.toggleGrails() }
                if viewModel.selectedTabKey == nil || viewModel.recents {
                    MacFilterChip(
                        label: "Recent",
                        icon: "clock",
                        isActive: viewModel.recents,
                        tint: .filterRecent
                    ) {
                        viewModel.toggleRecents()
                        viewModel.songFilter?.remember()
                    }
                }
                MacFilterChip(
                    label: "Hide Snippets",
                    icon: "waveform.slash",
                    isActive: viewModel.noSnippets,
                    tint: .filterNoSnippets
                ) { viewModel.toggleNoSnippets() }
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            if let notice = viewModel.loadNotice {
                Text(notice)
                    .font(.caption2)
                    .foregroundStyle(Color.lsError)
            }
            if let era = shown.era { eraHeader(era) }
            if shown.notices { notices }
            if shown.numbers { numbers }
        }
        .padding(.bottom, 10)
    }

    var scrolledHeader: some View {
        pageHeader
            .padding(.horizontal, Metrics.pageMargin)
            .padding(.top, MacPage.top)
    }

    @ViewBuilder
    private var sectionChips: some View {
        let sections = viewModel.sections
        if !sections.isEmpty {
            let current = sections.first { $0.section == viewModel.currentSection }
            SectionsMenu(viewModel: viewModel) {
                Label {
                    Text("\(viewModel.currentSectionName) \(Image(systemName: "chevron.down"))")
                } icon: {
                    Image(systemName: current?.icon ?? "square.stack")
                }
                .modifier(MacChipStyle(
                    isActive: current.map { $0.section != .unreleased } ?? false, tint: .filterMisc
                ))
                .contentShape(Capsule())
            }
            .menuStyle(.button)
            .buttonStyle(.plain)
            .menuIndicator(.hidden)
            .fixedSize()
        }
        if viewModel.hasSearchText, viewModel.narrowed != nil {
            MacFilterChip(label: "All results", icon: "chevron.backward", isActive: false) {
                viewModel.showAllResults()
            }
        }
    }

    @ViewBuilder
    private var notices: some View {
        if let notices = artist.notices, !notices.isEmpty {
            VStack(spacing: 4) {
                ForEach(notices) { notice in
                    NoticeBannerView(notice: notice) { safariItem = SafariItem(url: $0) }
                }
            }
        }
    }

    @ViewBuilder
    private var numbers: some View {
        statRow(viewModel.artistStats)
        if viewModel.loadNotice == nil, let lastUpdated {
            TimelineView(.periodic(from: .now, by: 15)) { _ in
                Text("Updated \(lastUpdated.formatted(.relative(presentation: .named)))")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
        }
    }

    private func eraHeader(_ name: String) -> some View {
        MacEraHeader(
            name: name,
            era: artist.eras.first { $0.name == name },
            counts: viewModel.eraStatsByName[name].map {
                "\($0.total) tracks · \($0.available) available · \($0.snippets) snippets"
            },
            onInfo: { showEraInfo(name) },
            onPlay: playShownSongs(of: name)
        )
    }

    private func playShownSongs(of eraName: String) -> (() -> Void)? {
        if viewModel.content.page == .recents {
            let items = viewModel.content.recentPlaybackItems
            return items.isEmpty ? nil : { player.playAll(items) }
        }
        guard let filtered = viewModel.filteredEra(named: eraName), !filtered.streamableVersions.isEmpty else {
            return nil
        }
        return { player.playEra(filtered, artistName: artist.name, artistSlug: artist.slug) }
    }

    private func statRow(_ stats: ArtistViewModel.Stats) -> some View {
        FlowLayout(spacing: 8) {
            statTile(stats.total, "Total", .secondary)
            statTile(stats.available, "Available", Color.lsSuccess)
            statTile(stats.snippets, "Snippets", Color.lsWarning)
            statTile(stats.fullHQ, "Full HQ", .lsAccent)
        }
    }

    @ViewBuilder
    private func statTile(_ value: Int, _ label: String, _ color: Color) -> some View {
        if artist.trackerStats != nil {
            Button { showStats = true } label: { statTileBody(value, label, color) }
                .buttonStyle(.plain)
                .help("Show tracker stats")
        } else {
            statTileBody(value, label, color)
        }
    }

    private func statTileBody(_ value: Int, _ label: String, _ color: Color) -> some View {
        VStack(spacing: 1) {
            Text("\(value)")
                .font(.subheadline.weight(.semibold).monospacedDigit())
                .foregroundStyle(color)
            Text(label)
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
        .frame(minWidth: 76)
        .padding(.vertical, 6)
        .background(Color.lsCard, in: RoundedRectangle(cornerRadius: 8))
    }

    @ToolbarContentBuilder
    var toolbarItems: some ToolbarContent {
        if openEra != nil {
            ToolbarItem(placement: .navigation) {
                Button {
                    viewModel.openEra(nil)
                    uiState.selectedSong = nil
                } label: {
                    Label("All Eras", systemImage: "chevron.backward")
                }
                .keyboardShortcut("[", modifiers: .command)
                .help("Back to all eras (⌘[)")
            }
        }
        ToolbarItem {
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
                Label("More", systemImage: "ellipsis")
            }
        }
    }
}
#endif
