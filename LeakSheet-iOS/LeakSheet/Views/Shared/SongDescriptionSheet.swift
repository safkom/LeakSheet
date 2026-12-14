import SwiftUI

typealias DescriptionSheet = SongDescriptionSheet

struct SongDescriptionSheet: View {
    let payload: Payload

    let embedded: Bool

    typealias Payload = SongDetailPayload

    struct ActiveVersion {
        var version: SongVersion
        var song: Song?
        var eraName: String
        var eraArt: String?
    }

    @State var active: ActiveVersion

    init(payload: Payload, embedded: Bool = false) {
        self.payload = payload
        self.embedded = embedded
        _active = State(initialValue: ActiveVersion(
            version: payload.version, song: payload.song,
            eraName: payload.eraName, eraArt: payload.eraArt
        ))
    }

    @Environment(\.dismiss) var dismiss
    @Environment(PlayerViewModel.self) var player
    @Environment(FavouritesManager.self) var favourites
    @Environment(\.colorScheme) var colorScheme

    @State var accentColor: Color?
    @State var safariItem: SafariItem?
    @State var creditSheet: CreditRef?
    @Environment(ArtistViewModel.self) var environmentVM: ArtistViewModel?

    var artistVM: ArtistViewModel? {
        guard let viewModel = environmentVM,
              let slug = payload.artistSlug,
              viewModel.artist.slug == slug else { return nil }
        return viewModel
    }

    var pickerVersions: [ArtistViewModel.CrossEraVersion] {
        if let viewModel = artistVM {
            let refs = viewModel.crossEraRefs(for: payload)
            if !refs.isEmpty {
                return refs.flatMap { ref in
                    ref.song.allVersions.map {
                        .init(version: $0, song: ref.song, eraName: ref.eraName, eraArt: ref.eraArt)
                    }
                }
            }
            if let resolved = viewModel.resolvedSong(for: payload) {
                return resolved.allVersions.map {
                    .init(version: $0, song: resolved, eraName: payload.eraName, eraArt: payload.eraArt)
                }
            }
        }
        let versions = payload.song?.allVersions ?? [payload.version]
        return versions.map {
            .init(version: $0, song: payload.song, eraName: payload.eraName, eraArt: payload.eraArt)
        }
    }

    var linkedVersions: [ArtistViewModel.CrossEraVersion] {
        guard let viewModel = artistVM else { return [] }
        return viewModel.linkedRefs(for: payload).flatMap { ref in
            ref.song.allVersions.map {
                .init(version: $0, song: ref.song, eraName: ref.eraName, eraArt: ref.eraArt)
            }
        }
    }

    var badgeInfo: (emoji: String, label: String)? {
        guard let rawBadge = active.version.badge, let badge = Badge(rawValue: rawBadge) else { return nil }
        return (badge.emoji, badge.label)
    }

    var displayName: String {
        let name = active.version.name
        if let tag = active.version.versionTag, name.hasSuffix(" [\(tag)]") {
            return String(name.dropLast(tag.count + 3))
        }
        return name
    }

    var subtitle: String? {
        active.version.altTitles?.first
    }

    var canStream: Bool {
        active.version.isStreamable
    }

    var activeBaseID: String {
        active.version.playing(nil).id
    }

    func play() {
        Haptics.light()
        if let song = active.song {
            let streamable = song.allVersions.filter(\.isStreamable)
            if let idx = streamable.firstIndex(where: { $0.id == activeBaseID }) {
                let items = streamable.enumerated().map { index, version in
                    PlaybackListItem(
                        version: index == idx ? active.version : version,
                        artistName: payload.artistName,
                        eraName: active.eraName,
                        artUrl: active.eraArt ?? "",
                        artistSlug: payload.artistSlug
                    )
                }
                player.playInList(items, startAt: idx)
                return
            }
        }
        player.playTrack(
            active.version,
            artistName: payload.artistName,
            eraName: active.eraName,
            artUrl: active.eraArt ?? "",
            artistSlug: payload.artistSlug ?? ""
        )
    }

    var body: some View {
        if embedded {
            content
                .webSheet(item: $safariItem)
                .sheet(item: $creditSheet) { CreditPageSheet(ref: $0) }
        } else {
            NavigationStack {
                content
                    .navigationTitle("Details")
                    #if os(iOS)
                    .toolbarTitleDisplayMode(.inline)
                    #endif
                    .toolbar { chromeToolbar }
                    .navigationDestination(for: CreditRef.self) { CreditPageView(ref: $0) }
            }
            .presentationDetents([.large])
            .presentationDragIndicator(.visible)
            .webSheet(item: $safariItem)
        }
    }

    var content: some View {
            VStack(spacing: 0) {
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        artHeader
                        titleBlock
                        creditsSection
                        statusBadges
                        versionPicker
                        detailGrid
                        streamInfo
                        storySections
                        linkSections
                    }
                    .padding(20)
                }
                bottomBar
            }
            .background(
                ZStack {
                    Color.lsBackground
                    if let accent = accentColor {
                        LinearGradient(
                            colors: [accent.opacity(0.15), Color.clear],
                            startPoint: .top,
                            endPoint: .center
                        )
                    }
                }
                .ignoresSafeArea()
            )
    }
}
