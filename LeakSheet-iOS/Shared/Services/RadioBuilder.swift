import Foundation

nonisolated enum RadioBuilder {
    static let newestLeaksCap = 50
    static let suggestEvery = 3

    static func eraRadio(
        era: FilteredEra, artistName: String, artistSlug: String,
        using rng: inout some RandomNumberGenerator
    ) -> [PlaybackListItem] {
        let items: [PlaybackListItem] = era.allSongs.compactMap { song in
            guard let version = song.bestPlayableVersion, version.isStreamable else { return nil }
            return makeItem(version, artistName, era.era.name, era.era.artUrl ?? "", artistSlug)
        }
        return items.shuffled(using: &rng)
    }

    static func creditRadio(
        versions: [CreditProfile.Credited], artistName: String, artistSlug: String,
        using rng: inout some RandomNumberGenerator
    ) -> [PlaybackListItem] {
        versions
            .filter { $0.version.isStreamable }
            .map { makeItem($0.version, artistName, $0.eraName, $0.eraArt ?? "", artistSlug) }
            .shuffled(using: &rng)
    }

    static func newestLeaks(artist: Artist) -> [PlaybackListItem] {
        var items: [PlaybackListItem] = []
        for result in ArtistViewModel.computeRecentResults(artist: artist, state: FilterState())
        where result.version.isStreamable {
            items.append(makeItem(result.version, artist.name, result.era.name,
                                  result.era.artUrl ?? "", artist.slug))
            if items.count == newestLeaksCap { break }
        }
        return items
    }

    static func smartShuffle(
        favourites: [PlaybackListItem],
        candidatesByEra: [String: [PlaybackListItem]],
        isHeard: (PlaybackListItem) -> Bool,
        using rng: inout some RandomNumberGenerator
    ) -> [PlaybackListItem] {
        var placed = Set(favourites.map(\.version))
        var station: [PlaybackListItem] = []
        for (index, favourite) in favourites.shuffled(using: &rng).enumerated() {
            station.append(favourite)
            guard (index + 1) % suggestEvery == 0 else { continue }
            let fresh = (candidatesByEra[eraKey(favourite)] ?? []).filter {
                $0.version.isStreamable && !placed.contains($0.version) && !isHeard($0)
            }
            guard var suggestion = fresh.randomElement(using: &rng) else { continue }
            placed.insert(suggestion.version)
            suggestion.isInserted = true
            station.append(suggestion)
        }
        return station
    }

    static func candidatesByEra(artists: [Artist]) -> [String: [PlaybackListItem]] {
        var byEra: [String: [PlaybackListItem]] = [:]
        for artist in artists {
            for era in artist.eras {
                byEra[eraKey(artistSlug: artist.slug, eraName: era.name)] = era.allSongs
                    .flatMap(\.versions)
                    .filter(\.isStreamable)
                    .map { makeItem($0, artist.name, era.name, era.artUrl ?? "", artist.slug) }
            }
        }
        return byEra
    }

    static func eraKey(_ item: PlaybackListItem) -> String {
        eraKey(artistSlug: item.artistSlug ?? "", eraName: item.eraName)
    }

    static func eraKey(artistSlug: String, eraName: String) -> String {
        "\(artistSlug)::\(eraName)"
    }

    private static func makeItem(
        _ version: SongVersion, _ artistName: String, _ eraName: String,
        _ artUrl: String, _ artistSlug: String
    ) -> PlaybackListItem {
        PlaybackListItem(version: version, artistName: artistName, eraName: eraName,
                         artUrl: artUrl, artistSlug: artistSlug)
    }
}
