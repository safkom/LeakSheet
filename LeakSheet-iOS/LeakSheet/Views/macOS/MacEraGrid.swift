#if os(macOS)
import SwiftUI

struct MacEraGrid: View {
    let viewModel: ArtistViewModel
    let onSelect: (String) -> Void
    let onInfo: (String) -> Void

    @Environment(PlayerViewModel.self) private var player

    private static let columns = [GridItem(.adaptive(minimum: 168, maximum: 240), spacing: 16, alignment: .top)]

    var body: some View {
        if viewModel.content.eras.isEmpty {
            ContentUnavailableView {
                Label(
                    hasActiveFilters ? "No Matches" : "No Songs",
                    systemImage: hasActiveFilters ? "line.3.horizontal.decrease.circle" : "music.note.list"
                )
            } description: {
                Text(hasActiveFilters
                     ? "No songs match the current filters."
                     : "This tracker has no songs yet.")
            }
            .frame(maxWidth: .infinity)
            .padding(.top, 48)
        } else {
            LazyVGrid(columns: Self.columns, spacing: 16) {
                ForEach(viewModel.content.eras) { filtered in
                    MacEraTile(
                        era: filtered.era,
                        songCount: filtered.allSongs.count,
                        displayColors: viewModel.eraDisplay[filtered.era.name],
                        actions: EraAction.all(
                            for: filtered, artistName: viewModel.artist.name, artistSlug: viewModel.artist.slug,
                            player: player, onInfo: { onInfo(filtered.era.name) }
                        ),
                        onSelect: { onSelect(filtered.era.name) },
                        onColorExtracted: { viewModel.setEraColor(eraName: filtered.era.name, dominant: $0) }
                    )
                }
            }
            .padding(.horizontal, Metrics.pageMargin)
            .padding(.bottom, 24)
        }
    }

    private var hasActiveFilters: Bool {
        viewModel.bestOf || viewModel.worstOf || viewModel.grails || viewModel.noSnippets
    }
}

private struct MacEraTile: View {
    let era: Era
    let songCount: Int
    let displayColors: EraDisplayColors?
    let actions: [EraAction]
    let onSelect: () -> Void
    let onColorExtracted: (Color) -> Void

    @State private var hovering = false

    var body: some View {
        Button(action: onSelect) {
            VStack(alignment: .leading, spacing: 8) {
                Color.clear
                    .aspectRatio(1, contentMode: .fit)
                    .overlay { cover }
                    .clipShape(RoundedRectangle(cornerRadius: 10))
                    .overlay {
                        RoundedRectangle(cornerRadius: 10)
                            .stroke(displayColors?.border ?? Color.lsBorder, lineWidth: 1)
                    }
                    .shadow(color: .black.opacity(hovering ? 0.45 : 0.25), radius: hovering ? 12 : 6, y: 4)
                    .scaleEffect(hovering ? 1.02 : 1)

                VStack(alignment: .leading, spacing: 2) {
                    EraTitle(era: era, maxHeight: 32) {
                        Text(era.name)
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(.primary)
                            .lineLimit(2)
                            .multilineTextAlignment(.leading)
                    }
                    Text(Format.count(songCount, "song"))
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .animation(.easeOut(duration: 0.12), value: hovering)
        .onHover { hovering = $0 }
        .accessibilityLabel("\(era.name), \(Format.count(songCount, "song"))")
        .accessibilityHint("Show this era's songs")
        .accessibilityActions {
            ForEach(actions) { action in Button(action.id, action: action.run) }
        }
        .contextMenu { EraContextMenu(actions: actions) }
        .help(era.altNames?.joined(separator: " · ") ?? era.name)
    }

    @ViewBuilder
    private var cover: some View {
        if let artUrl = era.artUrl,
           let url = APIClient.shared.imageProxyURL(for: artUrl, width: 480) {
            MacEraCover(url: url, cacheKey: artUrl, onColorExtracted: onColorExtracted)
        } else {
            ArtworkPlaceholder(cornerRadius: 0)
        }
    }
}

struct MacEraCover: View {
    let url: URL
    let cacheKey: String
    let onColorExtracted: (Color) -> Void

    @State private var image: CGImage?

    var body: some View {
        Group {
            if let image {
                Image(decorative: image, scale: 1)
                    .resizable()
                    .aspectRatio(contentMode: .fill)
            } else {
                ArtworkPlaceholder(cornerRadius: 0)
            }
        }
        .task(id: url) {
            if let cached = await ImageCache.shared.cachedImage(for: url, maxPixelSize: 480) {
                image = cached
                extract(cached)
                return
            }
            if let loaded = await ImageCache.shared.loadImage(from: url, maxPixelSize: 480) {
                image = loaded
                extract(loaded)
            }
        }
    }

    private func extract(_ img: CGImage) {
        Task {
            if let color = await EraColorExtractor.shared.extractColor(fromImage: img, cacheKey: cacheKey) {
                await MainActor.run { onColorExtracted(color) }
            }
        }
    }
}
#endif
