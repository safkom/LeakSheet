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
    let columns: [MacSongColumn]
    var arrow: MacRowArrow.State?
    let selection: MacListSelection
    let rowID: MacListRow.ID
    var onPlay: ((SongVersion) -> Void)?
    var onShowDescription: (DescriptionSheet.Payload) -> Void

    @Environment(PlayerViewModel.self) private var player
    @Environment(FavouritesManager.self) private var favourites

    @State private var hovering = false

    private var isPlaying: Bool {
        player.isNowPlaying(version, inEra: eraName)
    }

    private var canStream: Bool { version?.isStreamable ?? false }

    private var isHeard: Bool {
        guard let version else { return false }
        return ListeningHistory.shared.isHeard(version, artistSlug: artistSlug, eraName: eraName)
    }
    private var hasMultiple: Bool { song.hasMultipleVersions }

    private var standsFor: SongVersion? { showVersionBadge ? version : song.onlyShownVersion }

    private var title: String { song.title(standingFor: standsFor) }

    private var akaTitle: String? { song.altTitle(standingFor: standsFor) }

    private var countsVersions: Bool { hasMultiple && !showVersionBadge }

    var body: some View {
        HStack(spacing: MacSongColumn.spacing) {
            if let arrow {
                MacRowArrow(state: arrow)
            }
            leadingIcon
                .frame(width: MacSongColumn.iconWidth, height: Metrics.hitTarget)
            titleCell
            ForEach(columns, id: \.self) { column in
                HStack(spacing: 0) { cell(column) }
                    .frame(width: column.width, alignment: column.alignment)
            }
        }
        .padding(.leading, indented ? 20 : 0)
        .padding(.vertical, 2)
        .contentShape(Rectangle())
        .onHover { hovering = $0 }
        .contextMenu { menuItems }
    }

    // MARK: - Cells

    private var titleCell: some View {
        HStack(spacing: 5) {
            Text(title)
                .font(.body)
                .foregroundStyle(.primary)
                .lineLimit(1)
                .layoutPriority(1)
            if isHeard {
                HeardDot()
            }
            if let tag = standsFor?.versionTag {
                Text("[\(tag)]")
                    .font(.caption.weight(.bold).monospacedDigit())
                    .foregroundStyle(.secondary)
                    .fixedSize()
            }
            if countsVersions {
                Text("\(song.versions.count) versions")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize()
            }
            if let aka = akaTitle, !indented {
                Text(aka)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .accessibilityLabel("Also known as \(aka)")
            }
            Spacer(minLength: 0)
            if isFavourited {
                Image(systemName: "heart.fill")
                    .font(.caption2)
                    .foregroundStyle(Color.lsFavourite)
                    .accessibilityLabel("Favourited")
            }
            MacRowButtons(selection: selection, rowID: rowID, isHovered: hovering) { rowButtons }
        }
        .frame(maxWidth: .infinity, minHeight: Metrics.hitTarget, alignment: .leading)
    }

    @ViewBuilder
    private func cell(_ column: MacSongColumn) -> some View {
        switch column {
        case .quality:
            if let version {
                BadgeRowView(version: version)
                    .frame(width: column.width, height: 20, alignment: .topLeading)
                    .clipped()
            }
        case .credits:
            if let version {
                CreditLineView(version: version, font: .subheadline, lineLimit: 1)
                    .help(version.listedCredits.map { "\($0.type.label) \($0.text)" }.joined(separator: " · "))
            }
        case .era:
            fact(eraName, spoken: "Era \(eraName)")
        case .length:
            if let length = DisplayValue.line(version?.trackLength) {
                fact(length, spoken: "Length \(length)")
            }
        case .leaked:
            if let date = version?.listedDate {
                fact(date.text, spoken: date.spoken)
            }
        }
    }

    private func fact(_ text: String, spoken: String) -> some View {
        Text(text)
            .font(.subheadline.monospacedDigit())
            .foregroundStyle(.secondary)
            .lineLimit(1)
            .help(text)
            .accessibilityLabel(spoken)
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
    private var rowButtons: some View {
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
                .accessibilityLabel(downHost.map { "Play \(title). \($0) is down" } ?? "Play \(title)")
            } else if version?.hasOnlyUnplayableLinks == true {
                Image(systemName: "play.slash")
                    .font(.caption)
                    .frame(width: Metrics.hitTarget, height: Metrics.hitTarget)
                    .help("No playable link")
                    .accessibilityLabel("No playable link for \(title)")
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
        }
        .foregroundStyle(.secondary)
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

struct MacRowArrow: View {
    enum State {
        case none, closed, open
    }

    let state: State

    var body: some View {
        Group {
            if state == .none {
                Color.clear.frame(height: 1)
            } else {
                Image(systemName: "chevron.right")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
                    .rotationEffect(.degrees(state == .open ? 90 : 0))
                    .accessibilityLabel("Versions")
                    .accessibilityValue(state == .open ? "Open" : "Closed")
            }
        }
        .frame(width: MacSongColumn.arrowWidth)
    }
}

private struct MacRowButtons<Buttons: View>: View {
    let selection: MacListSelection
    let rowID: MacListRow.ID
    let isHovered: Bool
    @ViewBuilder let buttons: () -> Buttons

    var body: some View {
        if isHovered || selection.id == rowID {
            buttons()
        }
    }
}

private extension ListedDate {
    var spoken: String {
        let date = DisplayValue.line(raw) ?? raw
        return switch kind {
        case .leaked: "Leaked \(date)"
        case .file: "File date \(date)"
        case .preview: "Preview date \(date)"
        }
    }
}
#endif
