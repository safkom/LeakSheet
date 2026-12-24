import SwiftUI

struct TVSongRowView: View {
    let song: Song
    let eraName: String
    let eraArt: String?
    let artist: Artist
    let eraSongs: [Song]

    @Environment(PlayerViewModel.self) private var player
    @Environment(ArtistViewModel.self) private var viewModel

    private var primary: SongVersion? {
        song.versions.first(where: \.isStreamable) ?? song.versions.first
    }

    private var title: String { song.title(standingFor: song.onlyShownVersion) }

    private var isPlaying: Bool {
        guard let primary, let current = player.currentTrack else { return false }
        return current.id == primary.id
    }

    var body: some View {
        HStack(spacing: 12) {
            Button {
                play()
            } label: {
                HStack(spacing: 16) {
                    Image(systemName: isPlaying ? "speaker.wave.2.fill" : "play.circle")
                        .foregroundStyle(isPlaying ? Color.lsPrimary : .secondary)
                        .frame(width: 34)

                    VStack(alignment: .leading, spacing: 6) {
                        HStack(spacing: 8) {
                            if let badge = song.badge {
                                Text(Badge(rawValue: badge)?.emoji ?? "")
                            }
                            Text(title)
                                .lineLimit(1)
                        }
                        if let primary {
                            BadgeRowView(version: primary)
                            CreditTagsView(version: primary)
                        }
                    }

                    Spacer()

                    if song.versions.count > 1 {
                        Text("\(song.versions.count)v")
                            .font(.caption.monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                }
                .padding(.horizontal, 24)
                .padding(.vertical, 12)
                .contentShape(Rectangle())
            }
            .buttonStyle(TVRowButtonStyle())
            .disabled(!(primary?.isStreamable ?? false))

            if let payload = detailPayload {
                NavigationLink(value: TVRoute.song(payload, viewModel.versionStrip(for: payload))) {
                    Image(systemName: "info.circle")
                        .padding(18)
                        .contentShape(Rectangle())
                }
                .buttonStyle(TVRowButtonStyle())
                .accessibilityLabel("Details for \(title)")
            }
        }
        .padding(.horizontal, 36)
    }

    private var detailPayload: SongDetailPayload? {
        guard let version = song.versions.first else { return nil }
        return SongDetailPayload(
            song: song,
            version: version,
            artistName: artist.name,
            artistSlug: artist.slug,
            eraName: eraName,
            eraArt: eraArt
        )
    }

    private func play() {
        guard let primary else { return }
        player.playInEra(
            primary,
            eraName: eraName,
            artistName: artist.name,
            artUrl: eraArt ?? "",
            versions: eraSongs.flatMap { $0.versions.filter(\.isStreamable) },
            artistSlug: artist.slug
        )
    }
}

struct TVVersionRowView: View {
    let version: SongVersion
    let song: Song
    let eraName: String
    let eraArt: String?
    let artist: Artist

    @Environment(PlayerViewModel.self) private var player
    @Environment(ArtistViewModel.self) private var viewModel

    var body: some View {
        HStack(spacing: 12) {
            Button {
                player.playTrack(
                    version, artistName: artist.name, eraName: eraName,
                    artUrl: eraArt ?? "", artistSlug: artist.slug
                )
            } label: {
                HStack(spacing: 16) {
                    Image(systemName: HostHealthStore.shared.isDown(link: version.streamableLink)
                          ? "exclamationmark.circle" : "play.circle")
                        .foregroundStyle(.secondary)
                        .frame(width: 34)
                        .accessibilityLabel(HostHealthStore.shared.downHost(for: version.streamableLink)
                            .map { "\($0) is down" } ?? "Play")
                    VStack(alignment: .leading, spacing: 6) {
                        Text(version.name)
                            .lineLimit(1)
                        Text(eraName)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        BadgeRowView(version: version)
                    }
                    Spacer()
                }
                .padding(.horizontal, 24)
                .padding(.vertical, 12)
                .contentShape(Rectangle())
            }
            .buttonStyle(TVRowButtonStyle())
            .disabled(!version.isStreamable)

            NavigationLink(value: TVRoute.song(detailPayload, viewModel.versionStrip(for: detailPayload))) {
                Image(systemName: "info.circle")
                    .padding(18)
                    .contentShape(Rectangle())
            }
            .buttonStyle(TVRowButtonStyle())
            .accessibilityLabel("Details for \(version.name)")
        }
        .padding(.horizontal, 36)
    }

    private var detailPayload: SongDetailPayload {
        SongDetailPayload(
            song: song,
            version: version,
            artistName: artist.name,
            artistSlug: artist.slug,
            eraName: eraName,
            eraArt: eraArt
        )
    }
}
