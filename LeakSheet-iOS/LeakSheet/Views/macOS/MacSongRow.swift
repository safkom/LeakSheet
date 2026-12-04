#if os(macOS)
import SwiftUI

/// A song or version row for the Mac list: content only until the pointer is over
/// it, then Play and the menu (macOS has no swipeActions). Selection, ↑↓, ⏎ and
/// double-click come from the enclosing `List`.
struct MacSongRow: View {
    let song: Song
    let version: SongVersion?
    let artistName: String
    let artistSlug: String
    let sourceUrl: String?
    let eraName: String
    let eraArt: String?
    /// Show the version tag inline — flat lists (search, recents, an expanded
    /// version) name the version; grouped era rows name the song.
    var showVersionBadge = false
    /// Indent for a version nested under its song.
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

    /// A collapsed multi-version row speaks for its best playable take, as its badges do.
    private var isHeard: Bool {
        let shown = hasMultiple && !showVersionBadge ? song.bestPlayableVersion : version
        guard let shown else { return false }
        return ListeningHistory.shared.isHeard(shown, artistSlug: artistSlug, eraName: eraName)
    }
    private var hasMultiple: Bool { song.hasMultipleVersions }

    /// First alternate title that differs from the base name.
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
                        // Plain `.primary`, never the accent: SwiftUI inverts a primary label on a
                        // selected row, while an accent title on the accent selection is blue on blue.
                        // `backgroundProminence` doesn't reach this read, so the speaker glyph marks playing.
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
                            // .tertiary falls under 2:1 on the light background.
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                            .accessibilityLabel("Also known as \(aka)")
                    }
                }

                // One flowing line, badges then credits.
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    if !hasMultiple || showVersionBadge, let shown = version {
                        BadgeRowView(version: shown)
                        CreditTagsView(version: shown, inline: true)
                    } else if let best = song.bestPlayableVersion {
                        // Collapsed multi-version row: badge the version a play
                        // action would actually reach, not versions.first.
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

    /// Shared by the right-click menu and the hover ellipsis. Nil-version rows
    /// (a song whose every version was filtered out) get no actions.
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

    /// Hidden until hover. `opacity` rather than `if`: removing the buttons changes the
    /// row height and makes the list twitch as the pointer crosses it.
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
                // Links exist but none is playable: DECISIONS.md::SongRowView.swift::SongPlayControl.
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
        // The heart is state, not a control — it stays visible.
        // Invisible controls stay out of the key-view loop and VoiceOver; the row's
        // context menu and Return/Space keep every action reachable.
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
