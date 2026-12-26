extension FavouritesManager {
    func isFavourite(playingIn player: PlayerViewModel) -> Bool {
        guard let track = player.currentTrack else { return false }
        return isFavouritedByVersion(track, artistSlug: player.artistSlug, eraName: player.eraName)
    }

    func toggleFavourite(playingIn player: PlayerViewModel) {
        guard let track = player.currentTrack else { return }
        toggleFromVersion(
            version: track, artistSlug: player.artistSlug, artistName: player.artistName, sourceUrl: nil,
            eraName: player.eraName, eraArt: player.artUrl.isEmpty ? nil : player.artUrl
        )
    }
}
