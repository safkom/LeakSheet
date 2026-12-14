import SwiftUI

struct RecentPlaysShelfView: View {
    @AppStorage(ListeningHistory.enabledKey) private var historyEnabled = true
    @State private var showDescription: SongDetailPayload?
    var onShowDescription: ((SongDetailPayload) -> Void)?

    var body: some View {
        let entries = Self.oneTakePerSong(ListeningHistory.shared.recent)
        if historyEnabled, !entries.isEmpty {
            VStack(alignment: .leading, spacing: 12) {
                Text("Recently Played")
                    .font(.headline)
                    .foregroundStyle(.secondary)
                    .padding(.horizontal, 20)
                ScrollView(.horizontal) {
                    LazyHStack(spacing: 14) {
                        ForEach(entries) { entry in
                            Button { showDetails(entry) } label: { card(entry) }
                                .buttonStyle(.plain)
                        }
                    }
                    .padding(.horizontal, 20)
                }
                .scrollIndicators(.hidden)
            }
            .sheet(item: $showDescription) { payload in
                SongDescriptionSheet(payload: payload)
                    .environment(FavouritesManager.shared)
                    .environment(PlayerViewModel.shared)
            }
        }
    }

    private func card(_ entry: ListeningHistory.RecentPlay) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Group {
                if let art = entry.eraArt, let url = APIClient.shared.imageProxyURL(for: art, width: 240) {
                    CachedImage(url: url, maxPixelSize: 240) { ArtworkPlaceholder(cornerRadius: 0).font(.largeTitle) }
                } else {
                    ArtworkPlaceholder(cornerRadius: 0).font(.largeTitle)
                }
            }
            .frame(width: 120, height: 120)
            .clipShape(RoundedRectangle(cornerRadius: 10))
            .accessibilityHidden(true)
            Text(FavouritesManager.shared.displayName(of: entry.version, artistSlug: entry.artistSlug, eraName: entry.eraName))
                .font(.subheadline.weight(.medium))
                .lineLimit(1)
            Text([entry.version.versionTag, entry.artistName].compactMap { $0 }.joined(separator: " · "))
                .font(.caption)
                .foregroundStyle(.secondary)
                .lineLimit(1)
        }
        .frame(width: 120, alignment: .leading)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isButton)
        .accessibilityHint("Shows details")
    }

    static func oneTakePerSong(_ entries: [ListeningHistory.RecentPlay]) -> [ListeningHistory.RecentPlay] {
        var seen = Set<String>()
        return entries.filter {
            let name = FavouritesManager.shared.displayName(of: $0.version, artistSlug: $0.artistSlug, eraName: $0.eraName)
            return seen.insert("\($0.artistSlug)::\($0.eraName)::\(name.lowercased())").inserted
        }
    }

    private func showDetails(_ entry: ListeningHistory.RecentPlay) {
        let payload = SongDetailPayload(
            song: nil, version: entry.version, artistName: entry.artistName,
            artistSlug: entry.artistSlug, eraName: entry.eraName, eraArt: entry.eraArt
        )
        if let onShowDescription {
            onShowDescription(payload)
        } else {
            showDescription = payload
        }
    }
}
