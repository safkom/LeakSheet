import AVKit
import SwiftUI

extension NowPlayingView {
    @ViewBuilder
    var progressBar: some View {
        VStack(spacing: 4) {
            ScrubberSlider(tint: readableAccent ?? Color.lsAccent)

            HStack {
                PlaybackElapsedText()
                Spacer()
                Text(
                    player.duration > 0
                        ? Format.time(player.duration)
                        : (player.currentTrack?.trackLength ?? "--:--")
                )
                    .font(.caption2.monospacedDigit())
                    .foregroundStyle(.secondary)
            }
        }
        .padding(.horizontal, 32)
    }

    @ViewBuilder
    var transportControls: some View {
        HStack(spacing: 40) {
            Button {
                player.playPrevious()
            } label: {
                Image(systemName: "backward.fill")
                    .font(.title2)
                    .foregroundStyle(.primary)
                    .frame(width: 44, height: 44)
            }
            .buttonStyle(.glass)
            .accessibilityLabel("Previous track")

            Button {
                player.togglePlay()
            } label: {
                if player.loading {
                    ProgressView()
                        .controlSize(.regular)
                        .tint(Color.preferredText(on: accentColor ?? Color.lsAccent, in: colorScheme))
                        .frame(width: 56, height: 56)
                } else {
                    Image(systemName: player.isPlaying ? "pause.fill" : "play.fill")
                        .font(.title2.weight(.semibold))
                        .foregroundStyle(Color.preferredText(
                            on: accentColor ?? Color.lsAccent,
                            in: colorScheme
                        ))
                        .frame(width: 56, height: 56)
                        .contentTransition(.symbolEffect(.replace))
                }
            }
            .buttonStyle(.glassProminent)
            .tint(accentColor ?? Color.lsAccent)
            .accessibilityLabel(player.isPlaying ? "Pause" : "Play")

            Button {
                player.playNext()
            } label: {
                Image(systemName: "forward.fill")
                    .font(.title2)
                    .foregroundStyle(.primary)
                    .frame(width: 44, height: 44)
            }
            .buttonStyle(.glass)
            .accessibilityLabel("Next track")
        }
    }

    @ViewBuilder
    var secondaryControls: some View {
        HStack(spacing: 16) {
            Button {
                #if os(macOS)
                MacUIState.shared.show(.playing)
                openWindow(id: "main")
                #else
                showQueue = true
                #endif
            } label: {
                Image(systemName: "list.bullet")
                    .font(.body)
                    .foregroundStyle(.primary)
                    .frame(width: 44, height: 44)
            }
            .buttonStyle(.glass)
            .accessibilityLabel("Queue")

            if player.currentTrack != nil {
                let isFav = favourites.isFavourite(playingIn: player)
                Button {
                    favourites.toggleFavourite(playingIn: player)
                    Haptics.light()
                } label: {
                    Image(systemName: isFav ? "heart.fill" : "heart")
                        .font(.body)
                        .foregroundStyle(isFav ? Color.lsFavourite : .primary)
                        .frame(width: 44, height: 44)
                }
                .buttonStyle(.glass)
                .accessibilityLabel(isFav ? "Remove from favourites" : "Add to favourites")
            }

            Button {
                showDescription = player.detailPayload
            } label: {
                Image(systemName: "info.circle")
                    .font(.body)
                    .foregroundStyle(.primary)
                    .frame(width: 44, height: 44)
            }
            .buttonStyle(.glass)
            .accessibilityLabel("Track details")
        }
    }

    @ToolbarContentBuilder
    var overflowMenu: some ToolbarContent {
                ToolbarItem(placement: .primaryAction) {
                    Menu {
                        if player.currentTrack != nil {
                            let isFav = favourites.isFavourite(playingIn: player)
                            Button {
                                player.queueCurrentTrack()
                                Haptics.light()
                            } label: {
                                Label("Add to Queue", systemImage: "text.append")
                            }
                            Button {
                                favourites.toggleFavourite(playingIn: player)
                                Haptics.light()
                            } label: {
                                Label(
                                    isFav ? "Unfavourite" : "Favourite", systemImage: isFav ? "heart.fill" : "heart"
                                )
                            }
                        }
                        if let link = player.currentTrack?.shareLink {
                            Button {
                                Pasteboard.copy(link)
                            } label: {
                                Label("Copy Link", systemImage: "doc.on.doc")
                            }
                        }
                    } label: {
                        Image(systemName: "ellipsis.circle")
                    }
                    .accessibilityLabel("More options")
                }
    }

    @ViewBuilder
    var artworkView: some View {
        if player.hasVideo, let avPlayer = player.avPlayer {
            VideoSurfaceView(player: avPlayer)
                .aspectRatio(player.videoAspectRatio ?? 16.0 / 9.0, contentMode: .fit)
                .frame(maxWidth: .infinity)
                .clipShape(RoundedRectangle(cornerRadius: 16))
                .padding(.horizontal, 16)
                .overlay(alignment: .topTrailing) {
                    Image(systemName: "arrow.up.left.and.arrow.down.right")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(.white)
                        .padding(6)
                        .background(.ultraThinMaterial, in: Circle())
                        .padding(24)
                }
                .contentShape(Rectangle())
                .onTapGesture { showFullScreenVideo = true }
                .accessibilityAddTraits(.isButton)
                .accessibilityLabel("Play video full screen")
                .background(
                    NativeFullScreenVideoPresenter(
                        player: avPlayer, isPresented: $showFullScreenVideo
                    )
                )
        } else if !player.artUrl.isEmpty {
            CachedImage(url: APIClient.shared.imageProxyURL(for: player.artUrl, width: 1600), maxPixelSize: 1600) {
                artPlaceholder
            }
            .modifier(ArtworkSquare())
        } else {
            artPlaceholder
                .modifier(ArtworkSquare())
        }
    }

    private var artPlaceholder: some View {
        ArtworkPlaceholder(cornerRadius: 0)
            .font(.system(size: 48))
    }
}
