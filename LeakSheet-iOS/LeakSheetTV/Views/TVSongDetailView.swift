import SwiftUI

struct TVSongDetailView: View {
    let payload: SongDetailPayload
    let strip: VersionStrip

    @Environment(PlayerViewModel.self) private var player
    @Environment(FavouritesManager.self) private var favourites

    @State private var selected: VersionStrip.Entry
    @State private var qrItem: QRItem?

    init(payload: SongDetailPayload, strip: VersionStrip) {
        self.payload = payload
        self.strip = strip
        let opened = strip.entries.first { $0.version.id == payload.version.id && $0.eraName == payload.eraName }
        _selected = State(initialValue: opened ?? VersionStrip.Entry(
            version: payload.version, song: payload.song, eraName: payload.eraName, eraArt: payload.eraArt
        ))
    }

    private var version: SongVersion { selected.version }

    private var slug: String {
        payload.artistSlug ?? payload.artistName.slugified
    }

    private var isFavourite: Bool {
        favourites.isFavouritedByVersion(version, artistSlug: slug, eraName: selected.eraName)
    }

    var body: some View {
        ScrollView {
            HStack(alignment: .top, spacing: 48) {
                artwork
                VStack(alignment: .leading, spacing: 24) {
                    titleBlock
                    actions
                    if strip.entries.count > 1 { versionPicker }
                    metadata
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(60)
        }
        .background(Color.lsBackground)
        .navigationTitle(selected.song?.baseName ?? version.name)
        .sheet(item: $qrItem) { QRCodeSheet(item: $0) }
    }

    // MARK: - Pieces

    @ViewBuilder
    private var artwork: some View {
        Group {
            if let art = selected.eraArt,
               let url = APIClient.shared.imageProxyURL(for: art, width: 640) {
                CachedImage(url: url, maxPixelSize: 640) {
                    ArtworkPlaceholder(cornerRadius: 16)
                }
                .aspectRatio(contentMode: .fill)
            } else {
                ArtworkPlaceholder(cornerRadius: 16)
            }
        }
        .frame(width: 420, height: 420)
        .clipShape(RoundedRectangle(cornerRadius: 16))
    }

    private var titleBlock: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(version.titleWithoutTag)
                .font(.largeTitle.bold())
                .lineLimit(3)
            Text("\(payload.artistName) · \(selected.eraName)")
                .font(.title3)
                .foregroundStyle(.secondary)
            BadgeRowView(version: version)
            CreditTagsView(version: version)
        }
    }

    private var actions: some View {
        HStack(spacing: 16) {
            Button {
                let playback = strip.playback(
                    from: selected, artistName: payload.artistName, artistSlug: payload.artistSlug
                )
                player.playInList(playback.items, startAt: playback.start)
            } label: {
                Label("Play", systemImage: "play.fill")
            }
            .disabled(!version.isStreamable)

            Button {
                player.addToQueue(
                    version,
                    artistName: payload.artistName,
                    eraName: selected.eraName,
                    artUrl: selected.eraArt ?? "",
                    artistSlug: payload.artistSlug ?? ""
                )
            } label: {
                Label("Queue", systemImage: "text.append")
            }
            .disabled(!version.isStreamable)

            Button {
                favourites.toggleFromVersion(
                    version: version,
                    artistSlug: slug,
                    artistName: payload.artistName,
                    sourceUrl: nil,
                    eraName: selected.eraName,
                    eraArt: selected.eraArt
                )
            } label: {
                Label(
                    isFavourite ? "Favourited" : "Favourite",
                    systemImage: isFavourite ? "heart.fill" : "heart"
                )
            }

            if let link = version.links?.first, let url = URL(string: link) {
                Button {
                    qrItem = QRItem(url: url, title: version.name)
                } label: {
                    Label("Open on phone", systemImage: "qrcode")
                }
            }
        }
        .focusSection()
    }

    private var versionPicker: some View {
        let showsTitles = strip.showsTitles
        return VStack(alignment: .leading, spacing: 10) {
            Text(strip.heading)
                .font(.headline)
                .foregroundStyle(.secondary)
            ScrollViewReader { proxy in
                ScrollView(.horizontal) {
                    HStack(spacing: 14) {
                        ForEach(strip.entries) { entry in
                            versionChip(entry, label: entry.label(showsTitle: showsTitles))
                        }
                    }
                    .padding(.vertical, 6)
                }
                .scrollClipDisabled()
                .clipShape(Rectangle().inset(by: -24))
                .onAppear { proxy.scrollTo(selected.id, anchor: .center) }
            }
            .focusSection()
        }
    }

    private func versionChip(_ entry: VersionStrip.Entry, label: VersionStrip.Entry.Label) -> some View {
        Button {
            selected = entry
        } label: {
            VStack(alignment: .leading, spacing: 6) {
                Text(label.title)
                    .lineLimit(1)
                Text(label.detail)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                BadgeRowView(version: entry.version)
            }
            .frame(width: 280, alignment: .leading)
            .padding(16)
            .background(entry.id == selected.id ? Color.lsPrimary.opacity(0.25) : Color.lsCard)
            .clipShape(RoundedRectangle(cornerRadius: 12))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    @ViewBuilder
    private var metadata: some View {
        let rows: [(String, String)] = [
            ("Quality", version.quality),
            ("Available", version.availableLength),
            ("Length", version.trackLength),
            ("Leak date", version.leakDate),
            ("File date", version.fileDate),
            ("Type", version.type)
        ].compactMap { label, value in
            guard let value = DisplayValue.known(value) else { return nil }
            return (label, value)
        }

        if !rows.isEmpty || !(version.notes ?? "").isEmpty {
            VStack(alignment: .leading, spacing: 12) {
                ForEach(rows, id: \.0) { label, value in
                    HStack(alignment: .top, spacing: 20) {
                        Text(label)
                            .font(.callout)
                            .foregroundStyle(.secondary)
                            .frame(width: 200, alignment: .leading)
                        Text(value)
                            .font(.callout)
                    }
                }
                if let notes = version.notes, !notes.isEmpty {
                    Text(notes)
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .padding(.top, 8)
                }
            }
        }
    }
}
