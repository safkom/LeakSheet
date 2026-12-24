import SwiftUI

struct MiniPlayerBar: View {
    @Environment(PlayerViewModel.self) private var player
    @Environment(ArtistViewModel.self) private var artistVM: ArtistViewModel?
    #if !os(macOS)
    @State private var showNowPlaying = false
    #endif
    #if os(macOS)
    @Environment(\.openWindow) private var openWindow
    #endif

    var body: some View {
        Group {
        if let track = player.currentTrack {
            VStack(spacing: 0) {
                if player.duration > 0 {
                    ScrubberSlider(compact: true)
                        .frame(height: 16)
                        .padding(.horizontal, 16)
                        .padding(.top, 6)
                }

                HStack(spacing: 10) {
                    Button {
                        #if os(macOS)
                        openWindow(id: "now-playing")
                        #else
                        showNowPlaying = true
                        #endif
                    } label: {
                        HStack(spacing: 10) {
                            if !player.artUrl.isEmpty {
                                CachedImage(
                                    url: APIClient.shared.imageProxyURL(for: player.artUrl, width: 128),
                                    maxPixelSize: 128
                                ) {
                                    artPlaceholder
                                }
                                .frame(width: 40, height: 40)
                                .clipShape(RoundedRectangle(cornerRadius: 6))
                            } else {
                                artPlaceholder
                                    .frame(width: 40, height: 40)
                            }

                            VStack(alignment: .leading, spacing: 2) {
                                TrackTitle(version: track)
                                    .font(.subheadline.weight(.medium))
                                if !player.error.isEmpty {
                                    Text(player.error)
                                        .font(.caption2)
                                        .foregroundStyle(Color.lsError)
                                        .lineLimit(1)
                                } else {
                                HStack(spacing: 4) {
                                    Text(
                                        player.eraName.isEmpty
                                            ? player.artistName
                                            : "\(player.artistName) · \(player.eraName)"
                                    )
                                        .font(.caption2)
                                        .foregroundStyle(.secondary)
                                        .lineLimit(1)
                                    if player.duration > 0 {
                                        PlaybackElapsedText()
                                    }
                                }
                                }
                            }

                            Spacer(minLength: 0)
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)

                    HStack(spacing: transportSpacing) {
                        Button {
                            player.playPrevious()
                        } label: {
                            Image(systemName: "backward.fill")
                                .font(.body)
                                .foregroundStyle(.primary)
                                .frame(width: Metrics.hitTarget, height: Metrics.hitTarget)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Previous track")

                        Button {
                            player.togglePlay()
                        } label: {
                            Image(systemName: player.isPlaying ? "pause.circle.fill" : "play.circle.fill")
                                .font(.system(size: Metrics.hitTarget * 0.86))
                                .foregroundStyle(Color.lsAccent)
                                .opacity(player.loading ? 0 : 1)
                                .frame(width: Metrics.hitTarget, height: Metrics.hitTarget)
                                .overlay {
                                    if player.loading {
                                        ProgressView()
                                            .controlSize(.regular)
                                            .tint(Color.lsAccent)
                                    }
                                }
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel(player.isPlaying || player.loading ? "Pause" : "Play")

                        Button {
                            player.playNext()
                        } label: {
                            Image(systemName: "forward.fill")
                                .font(.body)
                                .foregroundStyle(.primary)
                                .frame(width: Metrics.hitTarget, height: Metrics.hitTarget)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Next track")
                    }

                    #if os(macOS)
                    MacOutputControls()
                    #endif
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 8)
            }
            .glassEffect(in: .rect(cornerRadius: 16))
            .padding(.horizontal, 12)
            .padding(.bottom, 4)
        }
        }
        #if !os(macOS)
        .sheet(isPresented: $showNowPlaying) {
            NowPlayingView()
                .environment(PlayerViewModel.shared)
                .environment(FavouritesManager.shared)
                .environment(artistVM)
                .presentationDetents([.large])
                .presentationDragIndicator(.visible)
        }
        #endif
    }

    private var transportSpacing: CGFloat {
        #if os(macOS)
        Metrics.hitTarget / 2
        #else
        0
        #endif
    }

    private var artPlaceholder: some View {
        ArtworkPlaceholder(cornerRadius: 6)
            .frame(width: 40, height: 40)
    }
}
