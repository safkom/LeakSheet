import SwiftUI

struct ContentView: View {
    @State private var path: [Artist] = []
    @State private var showFavourites = false
    @State private var showSettings = false
    @State private var showBrowse = false
    @State private var pendingBrowse: PendingBrowse?
    @Environment(\.colorScheme) private var colorScheme
    @State private var preparedBox = PreparedArtist()
    private var prepared: (slug: String, vm: ArtistViewModel)? { preparedBox.value }
    @State private var miniPlayerHeight: CGFloat = 0

    private var vmForCurrentPlayback: ArtistViewModel? {
        guard let prepared, prepared.slug == PlayerViewModel.shared.artistSlug else { return nil }
        return prepared.vm
    }

    private func consumeDeepLink() {
        guard let pending = DeepLinkRouter.shared.pending else { return }
        DeepLinkRouter.shared.pending = nil
        showFavourites = false
        showSettings = false
        showBrowse = false
        path.removeAll()
        pendingBrowse = pending
    }

    var body: some View {
        NavigationStack(path: $path) {
            LandingView(
                onArtistLoaded: { artist, notice in
                    let viewModel = await ArtistViewModel.make(artist: artist, openingOn: .remembered())
                    viewModel.loadNotice = notice
                    preparedBox.value = (artist.slug, viewModel)
                    withAnimation { path.append(artist) }
                },
                onBrowseTapped: { showBrowse = true },
                pendingBrowse: $pendingBrowse
            )
            .navigationDestination(for: Artist.self) { artist in
                ArtistView(
                    artist: artist,
                    preparedVM: prepared?.slug == artist.slug ? prepared?.vm : nil
                )
            }
            .toolbar {
                ToolbarItemGroup(placement: .primaryAction) {
                    Button {
                        showFavourites = true
                    } label: {
                        Image(systemName: "heart.fill")
                    }
                    .accessibilityLabel("Favourites")
                    Button {
                        showSettings = true
                    } label: {
                        Image(systemName: "gearshape")
                    }
                    .accessibilityLabel("Settings")
                }
            }
        }
        .environment(\.miniPlayerInset, PlayerViewModel.shared.currentTrack == nil ? 0 : miniPlayerHeight)
        .environment(PlayerViewModel.shared)
        .environment(FavouritesManager.shared)
        .environment(RecentTrackersManager.shared)
        .safeAreaBar(edge: .bottom) {
            MiniPlayerBar()
                .environment(PlayerViewModel.shared)
                .environment(vmForCurrentPlayback)
                .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { miniPlayerHeight = $0 }
        }
        .sheet(isPresented: $showFavourites) {
            FavouritesView()
                .environment(FavouritesManager.shared)
                .environment(PlayerViewModel.shared)
                .environment(vmForCurrentPlayback)
        }
        .sheet(isPresented: $showSettings) {
            SettingsView(presenterScheme: colorScheme)
        }
        .onChange(of: DeepLinkRouter.shared.pending) { _, _ in consumeDeepLink() }
        .onAppear { consumeDeepLink() }
        .sheet(isPresented: $showBrowse) {
            BrowseArtistsView { pickedUrl, pickedName in
                showBrowse = false
                pendingBrowse = PendingBrowse(url: pickedUrl, name: pickedName)
            }
        }
    }
}

@Observable
final class PreparedArtist {
    var value: (slug: String, vm: ArtistViewModel)?
}

extension EnvironmentValues {
    @Entry var miniPlayerInset: CGFloat = 0
}
