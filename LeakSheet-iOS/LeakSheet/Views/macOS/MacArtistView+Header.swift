#if os(macOS)
import SwiftUI

extension MacArtistView {
    // MARK: - Page header

    @ViewBuilder
    var pageHeader: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let openEra {
                eraHeader(openEra)
            } else {
                trackerHeader
            }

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
        }
        .padding(.horizontal, 20)
        .padding(.top, 14)
        .padding(.bottom, 10)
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
    private var trackerHeader: some View {
        if let notices = artist.notices, !notices.isEmpty {
            VStack(spacing: 4) {
                ForEach(notices) { notice in
                    NoticeBannerView(notice: notice) { safariItem = SafariItem(url: $0) }
                }
            }
        }
        statRow(viewModel.artistStats)
        if let notice = viewModel.loadNotice {
            Text(notice)
                .font(.caption2)
                .foregroundStyle(Color.lsError)
        } else if let lastUpdated {
            TimelineView(.periodic(from: .now, by: 15)) { _ in
                Text("Updated \(lastUpdated.formatted(.relative(presentation: .named)))")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
        }
    }

    private func eraCover(_ artUrl: String?) -> some View {
        Group {
            if let artUrl, let url = APIClient.shared.imageProxyURL(for: artUrl, width: 240) {
                CachedImage(url: url, maxPixelSize: 240) { ArtworkPlaceholder(cornerRadius: 0) }
            } else {
                ArtworkPlaceholder(cornerRadius: 0)
            }
        }
        .frame(width: 72, height: 72)
        .clipShape(RoundedRectangle(cornerRadius: 8))
    }

    private func eraTitles(_ name: String, _ era: Era?) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(name)
                .font(.title2.weight(.semibold))
                .lineLimit(2)
            if let alts = era?.altNames, !alts.isEmpty {
                Text(alts.joined(separator: " · "))
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            if let stats = viewModel.eraStatsByName[name] {
                Text("\(stats.total) tracks · \(stats.available) available · \(stats.snippets) snippets")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
    }

    @ViewBuilder
    private func eraHeader(_ name: String) -> some View {
        let era = artist.eras.first { $0.name == name }
        HStack(alignment: .center, spacing: 14) {
            eraCover(era?.artUrl)
            eraTitles(name, era)

            Spacer(minLength: 8)

            Button {
                showEraInfo(name)
            } label: {
                Image(systemName: "info.circle")
            }
            .buttonStyle(.borderless)
            .accessibilityLabel("\(name) info")
            .help("About this era")

            if let play = playShownSongs(of: name) {
                Button(action: play) {
                    Label("Play", systemImage: "play.fill")
                }
                .buttonStyle(.borderedProminent)
                .help("Play this era")
            }
        }

        if let desc = era?.description, !desc.isEmpty {
            Text(desc)
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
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
        HStack(spacing: 8) {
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
        ToolbarItemGroup {
            if openEra != nil {
                Button {
                    viewModel.openEra(nil)
                    uiState.selectedSong = nil
                } label: {
                    Label("All Eras", systemImage: "chevron.backward")
                }
                .keyboardShortcut("[", modifiers: .command)
                .help("Back to all eras (⌘[)")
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
                Label("More", systemImage: "ellipsis")
            }

            Button {
                uiState.inspectorTab = .queue
                uiState.showInspector = true
            } label: {
                Label("Queue", systemImage: "list.bullet")
            }
            .help("Show the queue")
        }
    }
}
#endif
