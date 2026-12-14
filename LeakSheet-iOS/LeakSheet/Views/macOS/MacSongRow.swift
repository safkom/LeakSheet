#if os(macOS)
import SwiftUI

struct MacSongRow: View {
    let song: Song
    let version: SongVersion?
    let artistName: String
    let artistSlug: String
    let sourceUrl: String?
    let eraName: String
    let eraArt: String?
    var showVersionBadge = false
    var indented = false
    var onPlay: ((SongVersion) -> Void)?
    var onShowDescription: (DescriptionSheet.Payload) -> Void

    @Environment(PlayerViewModel.self) private var player
    @Environment(FavouritesManager.self) private var favourites

    @State private var hovering = false

    private var showsControls: Bool { hovering || isFavourited }

    private var isPlaying: Bool {
        player.isNowPlaying(version, inEra: eraName)
    }

    private var canStream: Bool { version?.isStreamable ?? false }

    private var isHeard: Bool {
        let shown = hasMultiple && !showVersionBadge ? song.bestPlayableVersion : version
        guard let shown else { return false }
        return ListeningHistory.shared.isHeard(shown, artistSlug: artistSlug, eraName: eraName)
    }
    private var hasMultiple: Bool { song.hasMultipleVersions }

    private var akaTitle: String? {
        for version in song.versions {
            if let alt = version.altTitles?.first(where: {
                !$0.isEmpty && $0.caseInsensitiveCompare(song.baseName) != .orderedSame
            }) {
                return alt
            }
        }
        return nil
    }

    var body: some View {
        HStack(spacing: 8) {
            leadingIcon
                .frame(width: 18)

            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 5) {
                    Text(song.baseName)
                        .font(.subheadline)
                        .foregroundStyle(.primary)
                        .lineLimit(1)
                    if isHeard {
                        HeardDot()
                    }
                    if showVersionBadge, let tag = version?.versionTag {
                        Text("[\(tag)]")
                            .font(.caption.weight(.bold).monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                    if let aka = akaTitle, !indented {
                        Text(aka)
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                            .accessibilityLabel("Also known as \(aka)")
                    }
                }

                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    if !hasMultiple || showVersionBadge, let shown = version {
                        BadgeRowView(version: shown)
                        CreditTagsView(version: shown, inline: true)
                    } else if let best = song.bestPlayableVersion {
                        BadgeRowView(version: best)
                        Text("\(song.versions.count) versions")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            trailingControls
        }
        .padding(.vertical, Metrics.rowVerticalPadding)
        .padding(.leading, indented ? 28 : 0)
        .contentShape(Rectangle())
        .onHover { hovering = $0 }
        .contextMenu { menuItems }
    }

    // MARK: - Pieces

    @ViewBuilder
    private var menuItems: some View {
        if let shown = version {
            SongContextMenu(
                version: shown, song: song,
                artistName: artistName, artistSlug: artistSlug, sourceUrl: sourceUrl,
                eraName: eraName, eraArt: eraArt,
                onPlay: onPlay, onShowDescription: onShowDescription
            )
        }
    }

    @ViewBuilder
    private var leadingIcon: some View {
        if isPlaying {
            if player.loading {
                ProgressView()
                    .controlSize(.mini)
                    .tint(Color.lsAccent)
            } else {
                Image(systemName: player.isPlaying ? "speaker.wave.2.fill" : "pause.fill")
                    .font(.caption)
                    .foregroundStyle(Color.lsAccent)
            }
        } else if showVersionBadge {
            if let rawBadge = version?.badge, let badge = Badge(rawValue: rawBadge) {
                Text(badge.emoji).font(.caption)
            } else {
                Color.clear
            }
        } else if let badge = song.computedBadge {
            Text(badge.emoji).font(.caption)
        } else {
            Color.clear
        }
    }

    @ViewBuilder
    private var trailingControls: some View {
        HStack(spacing: 2) {
            if canStream, let shown = version {
                let downHost = HostHealthStore.shared.downHost(for: shown.streamableLink)
                Button {
                    play(shown)
                } label: {
                    Image(systemName: "play.fill")
                        .font(.caption)
                        .foregroundStyle(downHost == nil ? Color.primary : Color.secondary)
                        .frame(width: Metrics.hitTarget, height: Metrics.hitTarget)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help(downHost.map { "\($0) is down right now" } ?? "Play")
                .accessibilityLabel(downHost.map { "Play \(song.baseName). \($0) is down" } ?? "Play \(song.baseName)")
            } else if version?.hasOnlyUnplayableLinks == true {
                Image(systemName: "play.slash")
                    .font(.caption)
                    .frame(width: Metrics.hitTarget, height: Metrics.hitTarget)
                    .help("No playable link")
                    .accessibilityLabel("No playable link for \(song.baseName)")
            }

            if version != nil {
                Menu {
                    menuItems
                } label: {
                    Image(systemName: "ellipsis")
                        .font(.caption)
                        .frame(width: Metrics.hitTarget, height: Metrics.hitTarget)
                        .contentShape(Rectangle())
                }
                .menuStyle(.borderlessButton)
                .menuIndicator(.hidden)
                .frame(width: Metrics.hitTarget)
                .accessibilityLabel("Song options")
            }

            if isFavourited {
                Image(systemName: "heart.fill")
                    .font(.caption2)
                    .foregroundStyle(Color.lsFavourite)
                    .accessibilityLabel("Favourited")
            }
        }
        .foregroundStyle(.secondary)
        .disabled(!showsControls)
        .accessibilityHidden(!showsControls)
        .opacity(showsControls ? 1 : 0)
    }

    private var isFavourited: Bool {
        favourites.isFavourited(song: song, artistSlug: artistSlug, eraName: eraName)
    }

    private func play(_ version: SongVersion) {
        if let onPlay {
            onPlay(version)
        } else {
            player.playTrack(
                version,
                artistName: artistName,
                eraName: eraName,
                artUrl: eraArt ?? "",
                artistSlug: artistSlug
            )
        }
    }
}
#endif
