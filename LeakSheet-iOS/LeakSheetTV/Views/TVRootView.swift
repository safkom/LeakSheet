import SwiftUI

struct TVRootView: View {
    enum Tab: Hashable {
        case browse, recents, favourites, addURL, settings
    }

    @State private var selection: Tab = .browse

    var body: some View {
        TabView(selection: $selection) {
            SwiftUI.Tab("Browse", systemImage: "music.note.list", value: Tab.browse) { TVBrowseView() }
            SwiftUI.Tab("Recents", systemImage: "clock", value: Tab.recents) { TVRecentsView() }
            SwiftUI.Tab("Favourites", systemImage: "heart.fill", value: Tab.favourites) { TVFavouritesView() }
            SwiftUI.Tab("Add URL", systemImage: "link", value: Tab.addURL) { TVURLEntryView() }
            SwiftUI.Tab("Settings", systemImage: "gearshape", value: Tab.settings) { TVSettingsView() }
        }
        .tabViewStyle(.sidebarAdaptable)
        .background(Color.lsBackground)
        .safeAreaBar(edge: .bottom) {
            TVMiniPlayerBar()
        }
    }
}

enum TVRoute: Hashable {
    case artist(Artist, notice: String? = nil)
    case song(SongDetailPayload, VersionStrip? = nil)

    @MainActor
    @ViewBuilder
    var destination: some View {
        switch self {
        case .artist(let artist, let notice):
            TVArtistView(artist: artist, notice: notice)
        case .song(let payload, let strip):
            TVSongDetailView(payload: payload, strip: strip ?? VersionStrip(ownVersionsOf: payload))
        }
    }
}
