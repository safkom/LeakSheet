#if os(macOS)
import SwiftUI

struct MacPlayingTab: View {
    private static let margin: CGFloat = 12

    @Environment(PlayerViewModel.self) private var player
    @Environment(FavouritesManager.self) private var favourites

    static func coverSide(in panel: CGSize) -> CGFloat {
        max(0, min(panel.width - 2 * margin, panel.height / 3))
    }

    static func isEmpty(_ player: PlayerViewModel) -> Bool {
        player.currentTrack == nil && player.queue.isEmpty && player.upNext.isEmpty
    }

    var body: some View {
        if Self.isEmpty(player) {
            ContentUnavailableView(
                "Nothing Playing",
                systemImage: "play.circle",
                description: Text("Double-click a song to play it, or right-click it to add it to the queue.")
            )
        } else {
            GeometryReader { panel in
                VStack(spacing: 0) {
                    if player.currentTrack != nil {
                        VStack(spacing: 12) {
                            picture(in: panel.size)
                            PlayingTrackInfo()
                            actions
                        }
                        .padding(Self.margin)
                        Divider().overlay(Color.lsBorder)
                    }
                    QueueList()
                }
            }
        }
    }

    @ViewBuilder
    private func picture(in panel: CGSize) -> some View {
        let side = Self.coverSide(in: panel)
        Group {
            if player.hasVideo, let avPlayer = player.avPlayer {
                VideoSurfaceView(player: avPlayer)
                    .aspectRatio(player.videoAspectRatio ?? 16.0 / 9.0, contentMode: .fit)
                    .frame(maxHeight: panel.height / 3)
            } else {
                CachedImage(
                    url: player.artUrl.isEmpty ? nil : APIClient.shared.imageProxyURL(for: player.artUrl, width: 1600),
                    maxPixelSize: 1600
                ) {
                    ArtworkPlaceholder(cornerRadius: 0).font(.system(size: 48))
                }
                .frame(width: side, height: side)
                .accessibilityHidden(true)
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: 10))
    }

    private var actions: some View {
        let isFavourite = favourites.isFavourite(playingIn: player)
        return HStack(spacing: 4) {
            MacOutputControls()
            Spacer(minLength: 0)
            Button {
                favourites.toggleFavourite(playingIn: player)
            } label: {
                icon(isFavourite ? "heart.fill" : "heart")
                    .foregroundStyle(isFavourite ? Color.lsFavourite : .primary)
            }
            .help(isFavourite ? "Remove from favourites" : "Add to favourites")
            .accessibilityLabel(isFavourite ? "Remove from favourites" : "Add to favourites")
            Button {
                if let payload = player.detailPayload { MacUIState.shared.inspect(payload) }
            } label: {
                icon("info.circle")
            }
            .help("Show song details")
            .accessibilityLabel("Show song details")
            Menu {
                Button("Add to Queue", systemImage: "text.append") { player.queueCurrentTrack() }
                if let link = player.currentTrack?.shareLink {
                    Button("Copy Link", systemImage: "doc.on.doc") { Pasteboard.copy(link) }
                }
            } label: {
                icon("ellipsis")
            }
            .menuIndicator(.hidden)
            .fixedSize()
            .help("More options")
            .accessibilityLabel("More options")
        }
        .buttonStyle(.plain)
    }

    private func icon(_ name: String) -> some View {
        Image(systemName: name)
            .frame(width: 28, height: 28)
            .contentShape(Rectangle())
    }
}
#endif
