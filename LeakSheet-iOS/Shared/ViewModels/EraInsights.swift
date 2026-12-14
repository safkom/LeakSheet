import Foundation

struct EraInsights {
    struct Count: Identifiable, Equatable {
        let label: String
        let value: Int
        var id: String { label }
    }

    struct DateRange: Equatable {
        let first: String
        let last: String
    }

    let songCount: Int
    let versionCount: Int
    let playableCount: Int
    let leakDates: DateRange?
    let fileDates: DateRange?
    let quality: [(variant: BadgeVariant, count: Int)]
    let topProducers: [Count]
    let topFeatures: [Count]
    let sections: [Count]
    let miscEntries: [MiscEntry]
    let previousEra: String?
    let nextEra: String?

    static let qualityOrder: [BadgeVariant] = [
        .lossless,
        .original,
        .cdQuality,
        .highQuality,
        .rec,
        .lowQuality,
        .beatonly,
        .notAvailable
    ]

    static func compute(era: Era, artist: Artist, topLimit: Int = 8) -> EraInsights {
        let versions = era.allSongs.flatMap(\.versions)

        var tiers: [BadgeVariant: Int] = [:]
        var producers: [String: (name: String, count: Int)] = [:]
        var features: [String: (name: String, count: Int)] = [:]
        for version in versions {
            tiers[qualityVariant(version.quality), default: 0] += 1
            for name in creditNames(version.producers) { tally(&producers, name) }
            for raw in [version.featuring, version.creditedArtists, version.collaboration] {
                for name in creditNames(raw) { tally(&features, name) }
            }
        }
        for name in selfNames(artist) { features[name] = nil }

        let eraNames = artist.eras.map(\.name)
        let index = eraNames.firstIndex(of: era.name)
        let eraKey = ArtistViewModel.eraMatchKey(era.name)
        let misc = (artist.tabs ?? []).flatMap(\.entries).filter { ArtistViewModel.eraMatchKey($0.eraName) == eraKey }

        return EraInsights(
            songCount: era.computedSongCount,
            versionCount: versions.count,
            playableCount: versions.filter(\.isStreamable).count,
            leakDates: dateRange(versions.compactMap(\.leakDate)),
            fileDates: dateRange(versions.compactMap { $0.fileDate ?? $0.dateOfRecording }),
            quality: qualityOrder.compactMap { variant in tiers[variant].map { (variant, $0) } },
            topProducers: top(producers, limit: topLimit),
            topFeatures: top(features, limit: topLimit),
            sections: (era.sections ?? []).filter { !$0.name.isEmpty }.map { Count(
                label: $0.name,
                value: $0.songs.count
            ) },
            miscEntries: misc,
            previousEra: index.flatMap { $0 > 0 ? eraNames[$0 - 1] : nil },
            nextEra: index.flatMap { $0 + 1 < eraNames.count ? eraNames[$0 + 1] : nil }
        )
    }

    static func dateRange(_ raws: [String]) -> DateRange? {
        let parsed = raws.map { ($0, ArtistViewModel.parseLeakDate($0)) }.filter { $0.1 > 0 }
        guard let first = parsed.min(by: { $0.1 < $1.1 }),
              let last = parsed.max(by: { $0.1 < $1.1 }) else { return nil }
        return DateRange(first: first.0, last: last.0)
    }

    static func selfNames(_ artist: Artist) -> Set<String> {
        let cacheKey = "\(artist.slug)|\(artist.sourceUrl ?? "")|\(artist.computedTotalVersions)"
        if let cached = selfNamesCache[cacheKey] { return cached }
        let names = computeSelfNames(artist)
        selfNamesCache = [cacheKey: names]
        return names
    }

    private static var selfNamesCache: [String: Set<String>] = [:]

    private static func computeSelfNames(_ artist: Artist) -> Set<String> {
        var counts: [String: Int] = [:]
        for version in artist.eras.flatMap(\.allSongs).flatMap(\.versions) {
            for raw in [version.featuring, version.creditedArtists, version.collaboration] {
                for name in creditNames(raw) { counts[name.lowercased(), default: 0] += 1 }
            }
        }
        let ranked = counts.sorted { $0.value > $1.value }
        var names: Set<String> = [artist.name.lowercased()]
        if ranked.count >= 2, ranked[0].value * 2 >= ranked[1].value * 3 {
            names.insert(ranked[0].key)
        }
        return names
    }

    static func creditNames(_ raw: String?) -> [String] { CreditNames.split(raw) }

    private static func tally(_ counts: inout [String: (name: String, count: Int)], _ name: String) {
        counts[name.lowercased(), default: (name, 0)].count += 1
    }

    private static func top(_ counts: [String: (name: String, count: Int)], limit: Int) -> [Count] {
        counts.values
            .sorted { $0.count != $1.count ? $0.count > $1.count : $0.name < $1.name }
            .prefix(limit)
            .map { Count(label: $0.name, value: $0.count) }
    }
}
