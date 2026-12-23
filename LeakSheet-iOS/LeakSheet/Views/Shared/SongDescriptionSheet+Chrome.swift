import SwiftUI

extension SongDescriptionSheet {
    // MARK: - Chrome

    @ToolbarContentBuilder
    var overflowToolbar: some ToolbarContent {
        ToolbarItem(placement: .primaryAction) {
            Menu {
                overflowItems
            } label: {
                Image(systemName: "ellipsis.circle")
            }
            .accessibilityLabel("More options")
        }
    }

    @ToolbarContentBuilder
    var chromeToolbar: some ToolbarContent {
        overflowToolbar
        ToolbarItem(placement: .confirmationAction) {
            Button("Done") { dismiss() }
        }
    }

    @ViewBuilder
    var overflowItems: some View {
        if canStream {
            Button {
                play()
            } label: {
                Label("Play", systemImage: "play.fill")
            }
            Button {
                player.addToQueue(
                    active.version,
                    artistName: payload.artistName,
                    eraName: active.eraName,
                    artUrl: active.eraArt ?? "",
                    artistSlug: payload.artistSlug ?? ""
                )
                Haptics.light()
            } label: {
                Label("Add to Queue", systemImage: "text.append")
            }
        }
        Button {
            toggleFavourite()
            Haptics.light()
        } label: {
            let isFav = favourites.isFavouritedByVersion(
                active.version,
                artistSlug: payload.artistSlug ?? payload.artistName.slugified,
                eraName: active.eraName
            )
            Label(isFav ? "Remove from Favourites" : "Favourite", systemImage: isFav ? "heart.slash" : "heart")
        }
        if let link = active.version.shareLink {
            Button {
                Pasteboard.copy(link)
            } label: {
                Label("Copy Link", systemImage: "doc.on.doc")
            }
        }
    }
}
