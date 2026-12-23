import SwiftUI

struct MiscEntryRowView: View {
    let entry: MiscEntry
    let artistName: String
    let artistSlug: String
    let sourceUrl: String?
    let eraArt: String?
    var onPlay: ((SongVersion) -> Void)?
    var onShowDescription: (DescriptionSheet.Payload) -> Void
    var onSelectLink: ((MiscLink) -> Void)?

    @Environment(PlayerViewModel.self) private var player
    @Environment(FavouritesManager.self) private var favourites

    private let version: SongVersion
    private let previewURL: URL?
    private let hasVideoLink: Bool
    private let extraLinks: [MiscLink]

    init(
        entry: MiscEntry,
        artistName: String,
        artistSlug: String,
        sourceUrl: String? = nil,
        eraArt: String? = nil,
        onPlay: ((SongVersion) -> Void)? = nil,
        onShowDescription: @escaping (DescriptionSheet.Payload) -> Void,
        onSelectLink: ((MiscLink) -> Void)? = nil
    ) {
        self.entry = entry
        self.artistName = artistName
        self.artistSlug = artistSlug
        self.sourceUrl = sourceUrl
        self.eraArt = eraArt
        self.onPlay = onPlay
        self.onShowDescription = { payload in
            var payload = payload
            payload.entry = entry
            onShowDescription(payload)
        }
        self.onSelectLink = onSelectLink
        self.version = entry.asSongVersion
        let links = entry.mediaLinks
        self.previewURL = entry.previewImageURL.flatMap(URL.init(string:))
        self.hasVideoLink = links.contains { $0.kind == .video }
        self.extraLinks = links.filter { $0.kind != .stream }
    }

    private var isPlaying: Bool {
        player.isNowPlaying(version, inEra: entry.eraName)
    }

    private var canStream: Bool { version.isStreamable }

    private var metaLine: String? {
        var parts = [entry.date, entry.length].compactMap(DisplayValue.line)
        if entry.streaming == true { parts.append("Streaming") }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    var body: some View {
        HStack(spacing: 8) {
            leadingIcon

            VStack(alignment: .leading, spacing: 3) {
                Text(entry.name)
                    .font(.subheadline)
                    .foregroundStyle(isPlaying ? Color.lsAccent : .primary)
                    .fixedSize(horizontal: false, vertical: true)

                if let metaLine {
                    Text(metaLine)
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.tail)
                }

                FlowLayout(spacing: 5) {
                    if let type = entry.entryType, !type.isEmpty {
                        BadgePill(text: type, variant: .entryType, accessibilityPrefix: "Type")
                    }
                    DedupedBadgePills(quality: entry.quality, availability: entry.available)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            ThreeDotMenu(
                version: version, song: nil,
                artistName: artistName, artistSlug: artistSlug,
                sourceUrl: sourceUrl, eraName: entry.eraName, eraArt: eraArt,
                onPlay: onPlay, onShowDescription: onShowDescription,
                extraLinks: extraLinks, onSelectLink: onSelectLink
            )
        }
        .padding(.vertical, 6)
        .padding(.leading, 4)
        .padding(.trailing, 2)
        .background(isPlaying ? Color.lsAccent.opacity(0.08) : Color.clear)
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .rowHoverHighlight()
        .swipeActions(edge: .trailing) {
            Button {
                favourites.toggleFromVersion(
                    version: version, artistSlug: artistSlug,
                    artistName: artistName, sourceUrl: sourceUrl,
                    eraName: entry.eraName, eraArt: eraArt
                )
                Haptics.light()
            } label: {
                Image(systemName: isFavourited ? "heart.fill" : "heart")
            }
            .tint(Color.lsFavourite)
            .accessibilityLabel(
                isFavourited
                    ? "Remove \(entry.name) from favourites"
                    : "Add \(entry.name) to favourites"
            )

            if canStream {
                Button {
                    player.addToQueue(
                        version, artistName: artistName,
                        eraName: entry.eraName, artUrl: eraArt ?? "", artistSlug: artistSlug
                    )
                    Haptics.light()
                } label: {
                    Image(systemName: "text.append")
                }
                .tint(.lsAccent)
                .accessibilityLabel("Add \(entry.name) to queue")
            }
        }
        .swipeActions(edge: .leading) {
            if canStream {
                Button(action: play) {
                    Image(systemName: "play.fill")
                }
                .tint(.green)
                .accessibilityLabel("Play \(entry.name)")
            }
        }
        .contextMenu {
            SongContextMenu(
                version: version, song: nil,
                artistName: artistName, artistSlug: artistSlug,
                sourceUrl: sourceUrl, eraName: entry.eraName, eraArt: eraArt,
                onPlay: onPlay, onShowDescription: onShowDescription,
                extraLinks: extraLinks, onSelectLink: onSelectLink
            )
        }
        .accessibilityElement(children: .combine)
    }

    private var isFavourited: Bool {
        favourites.isFavouritedByVersion(
            version, artistSlug: artistSlug, eraName: entry.eraName
        )
    }

    // MARK: - Leading slot

    @ViewBuilder
    private var leadingIcon: some View {
        if let previewURL, !isPlaying, !canStream {
            thumbnail(url: previewURL)
                .frame(width: Metrics.hitTarget, height: Metrics.hitTarget)
        } else {
            SongPlayControl(
                isCurrent: isPlaying,
                isLoading: player.loading,
                isPlaying: player.isPlaying,
                canStream: canStream,
                title: entry.name,
                link: entry.streamableLink,
                play: play
            )
        }
    }

    private func play() {
        guard canStream else { return }
        Haptics.light()
        if let onPlay {
            onPlay(version)
        } else {
            player.playTrack(
                version, artistName: artistName,
                eraName: entry.eraName, artUrl: eraArt ?? "", artistSlug: artistSlug
            )
        }
    }

    private func thumbnail(url: URL) -> some View {
        CachedImage(
            url: APIClient.shared.imageProxyURL(for: url.absoluteString, width: 64) ?? url,
            maxPixelSize: 64
        ) {
            ArtworkPlaceholder(cornerRadius: 4)
        }
        .frame(width: 24, height: 24)
        .clipShape(RoundedRectangle(cornerRadius: 4))
        .overlay(alignment: .bottomTrailing) {
            if hasVideoLink {
                Image(systemName: "play.fill")
                    .font(.system(size: 6))
                    .foregroundStyle(.white)
                    .padding(2)
                    .background(.black.opacity(0.55), in: Circle())
            }
        }
        .accessibilityHidden(true)
    }
}
