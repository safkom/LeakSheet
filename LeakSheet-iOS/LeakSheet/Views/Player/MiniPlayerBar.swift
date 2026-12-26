import SwiftUI

struct MiniPlayerBar: View {
    @Environment(PlayerViewModel.self) private var player
    @Environment(ArtistViewModel.self) private var artistVM: ArtistViewModel?
    #if os(macOS)
    var uiState = MacUIState.shared
    #else
    @State private var showNowPlaying = false
    #endif

    var body: some View {
        Group {
        if let track = player.currentTrack {
            VStack(spacing: 0) {
                if player.duration > 0 {
                    timeline
                        .frame(height: 16)
                        .padding(.horizontal, 16)
                        .padding(.top, 6)
                }

                transport(for: track)
                    .padding(.horizontal, 16)
                    .padding(.vertical, 8)
            }
            .glassEffect(in: .rect(cornerRadius: 16))
            .padding(.horizontal, 12)
            .padding(.bottom, 4)
            .frame(minWidth: 0, maxWidth: .infinity)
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

    private var timeline: some View {
        #if os(macOS)
        HStack(spacing: 8) {
            PlaybackElapsedText()
                .fixedSize()
            ScrubberSlider(compact: true)
            Text(Format.time(player.duration))
                .font(.caption2.monospacedDigit())
                .foregroundStyle(.secondary)
                .fixedSize()
                .accessibilityHidden(true)
        }
        #else
        ScrubberSlider(compact: true)
        #endif
    }

    @ViewBuilder
    private func transport(for track: SongVersion) -> some View {
        #if os(macOS)
        if uiState.isShowing(.playing) {
            controls(for: track)
        } else {
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 10) {
                    controls(for: track)
                        .frame(idealWidth: 260, maxWidth: .infinity)
                    MacOutputControls()
                }
                controls(for: track)
            }
        }
        #else
        controls(for: track)
        #endif
    }

    private func controls(for track: SongVersion) -> some View {
        HStack(spacing: 10) {
            Button {
                #if os(macOS)
                uiState.toggle(.playing)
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
                        subtitle
                    }

                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            #if os(macOS)
            .help("Show the playing song and the queue")
            #endif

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
        }
    }

    @ViewBuilder
    private var subtitle: some View {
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
                #if !os(macOS)
                if player.duration > 0 {
                    PlaybackElapsedText()
                        .fixedSize()
                }
                #endif
            }
        }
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
