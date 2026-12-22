import SwiftUI

struct VersionRowView: View {
    let version: SongVersion
    var versionIndex: Int? = nil
    let song: Song
    let artistName: String
    let artistSlug: String
    let sourceUrl: String?
    let eraName: String
    let eraArt: String?
    var onPlay: ((SongVersion) -> Void)? = nil
    var onShowDescription: (DescriptionSheet.Payload) -> Void

    @Environment(PlayerViewModel.self) private var player

    private var isPlaying: Bool {
        player.isNowPlaying(version, inEra: eraName)
    }

    private var canStream: Bool {
        version.isStreamable
    }

    private var heard: Bool {
        ListeningHistory.shared.isHeard(version, artistSlug: artistSlug, eraName: eraName)
    }

    private var versionLabel: String? {
        if let tag = version.versionTag { return tag }
        if let idx = versionIndex { return "#\(idx + 1)" }
        return nil
    }

    private var ownTitle: String? { song.ownTitle(of: version) }

    private var detail: String? {
        let parts = [version.trackLength, version.leakDate].compactMap(DisplayValue.line)
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    private var payload: DescriptionSheet.Payload {
        DescriptionSheet.Payload(
            song: song, version: version,
            artistName: artistName, artistSlug: artistSlug, eraName: eraName, eraArt: eraArt
        )
    }

    var body: some View {
        HStack(spacing: 8) {
            SongPlayControl(
                isCurrent: isPlaying,
                isLoading: player.loading,
                isPlaying: player.isPlaying,
                canStream: canStream,
                title: version.name,
                link: version.streamableLink,
                noPlayableLink: version.hasOnlyUnplayableLinks,
                play: play
            )

            VStack(alignment: .leading, spacing: 3) {
                HStack(alignment: .firstTextBaseline, spacing: 5) {
                    if let label = versionLabel {
                        Text(label)
                            .font(.caption.weight(.bold).monospacedDigit())
                            .foregroundStyle(isPlaying ? Color.lsAccent : .secondary)
                            .fixedSize()
                    }
                    if let ownTitle {
                        Text(ownTitle)
                            .font(.subheadline)
                            .foregroundStyle(isPlaying ? Color.lsAccent : .primary)
                            .lineLimit(1)
                            .truncationMode(.tail)
                    }
                    if let rawBadge = version.badge, let badge = Badge(rawValue: rawBadge) {
                        Text(badge.emoji)
                            .font(.caption)
                    }
                    if heard {
                        HeardDot()
                    }
                }
                BadgeRowView(version: version, trailing: detail)
                CreditLineView(version: version)
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            ThreeDotMenu(
                version: version, song: song,
                artistName: artistName, artistSlug: artistSlug, sourceUrl: sourceUrl,
                eraName: eraName, eraArt: eraArt,
                onPlay: onPlay, onShowDescription: onShowDescription
            )
        }
        .padding(.vertical, 3)
        .padding(.leading, 24)
        .padding(.trailing, 2)
        .background(isPlaying ? Color.lsAccent.opacity(0.06) : Color.clear)
        .clipShape(RoundedRectangle(cornerRadius: 6))
        .rowHoverHighlight()
        .contentShape(Rectangle())
        .onTapGesture { onShowDescription(payload) }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(accessibilitySummary)
        .accessibilityValue(isPlaying ? "Now playing" : "")
        .accessibilityAddTraits(.isButton)
        .accessibilityHint("Shows details")
        .accessibilityActions {
            if canStream {
                Button("Play", action: play)
                Button("Play Next", action: playNext)
                Button("Add to Queue", action: queue)
            }
        }
        .swipeActions(edge: .trailing) {
            if canStream {
                Button(action: queue) {
                    Image(systemName: "text.append")
                }
                .tint(.lsAccent)
                .accessibilityLabel("Add \(version.name) to queue")
            }
        }
        .swipeActions(edge: .leading) {
            if canStream {
                Button(action: play) {
                    Image(systemName: "play.fill")
                }
                .tint(.green)
                .accessibilityLabel("Play \(version.name)")

                Button(action: playNext) {
                    Image(systemName: "text.insert")
                }
                .tint(.orange)
                .accessibilityLabel("Play \(version.name) next")
            }
        }
        .contextMenu {
            SongContextMenu(
                version: version, song: song,
                artistName: artistName, artistSlug: artistSlug, sourceUrl: sourceUrl,
                eraName: eraName, eraArt: eraArt,
                onPlay: onPlay, onShowDescription: onShowDescription
            )
        }
    }

    private var accessibilitySummary: String {
        var parts = ["Version \(versionLabel ?? "")"]
        if let ownTitle { parts.append(ownTitle) }
        if let rawBadge = version.badge, let badge = Badge(rawValue: rawBadge) { parts.append(badge.label) }
        if let quality = version.quality, !quality.isEmpty { parts.append(quality) }
        if let availability = version.availableLength, !availability.isEmpty { parts.append(availability) }
        if let detail { parts.append(detail) }
        if heard { parts.append("played") }
        return parts.joined(separator: ", ")
    }

    private func play() {
        guard canStream else { return }
        Haptics.light()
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

    private func queue() { enqueue(next: false) }

    private func playNext() { enqueue(next: true) }

    private func enqueue(next: Bool) {
        guard canStream else { return }
        player.addToQueue(
            version,
            artistName: artistName,
            eraName: eraName,
            artUrl: eraArt ?? "",
            artistSlug: artistSlug,
            playNext: next
        )
        Haptics.light()
    }
}
