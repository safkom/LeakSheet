import Foundation
import SwiftUI
import Observation

extension ArtistViewModel {
    // MARK: - Nested types

    nonisolated struct CrossEraRef: Equatable, Sendable, Identifiable {
        let eraName: String
        let eraArt: String?
        let song: Song
        var id: String { eraName }
    }

    nonisolated struct CrossEraVersion: Identifiable, Hashable, Sendable {
        let version: SongVersion
        let song: Song?
        let eraName: String
        let eraArt: String?
        var order: Int? = nil
        var id: String { "\(eraName)::\(version.id)" + (order.map { "::\($0)" } ?? "") }
    }

    nonisolated struct CreditHit: Hashable, Sendable {
        let era: Int
        let section: Int
        let song: Int
        let version: Int
    }

    nonisolated enum CreditRole: Hashable, Sendable {
        case producer, feature
    }

    nonisolated struct TrackerIndex {
        var creditIndex: [CreditRole: [String: [CreditHit]]] = [:]
        var spellings: [String: [String: Int]] = [:]
        var keyEras: [String: [CrossEraRef]] = [:]
        var byEvolution: [Int: [CrossEraRef]] = [:]
        var byBaseName: [String: [CrossEraRef]] = [:]
        var owners = Claims<String>()
        var byTitleKey: [String: [CrossEraRef]] = [:]
        var byAltTitleKey: [String: [CrossEraRef]] = [:]

        mutating func add(_ era: Era, at eraIndex: Int) {
            for (sectionIndex, section) in (era.sections ?? []).enumerated() {
                for (songIndex, song) in section.songs.enumerated() {
                    for (versionIndex, version) in song.versions.enumerated() {
                        Precomputed.indexCredits(
                            version, at: CreditHit(
                                era: eraIndex,
                                section: sectionIndex,
                                song: songIndex,
                                version: versionIndex
                            ),
                            into: &creditIndex, spellings: &spellings
                        )
                    }
                    add(song, in: era)
                }
            }
        }

        private mutating func add(_ song: Song, in era: Era) {
            let ref = CrossEraRef(eraName: era.name, eraArt: era.artUrl, song: song)
            for version in song.allVersions { owners.claim(version.ownerKey(era: era.name), song.baseName) }
            for key in song.titleKeys { byTitleKey[key, default: []].append(ref) }
            for key in song.altTitleKeys { byAltTitleKey[key, default: []].append(ref) }
            if let evolution = song.evolution { byEvolution[evolution, default: []].append(ref) }
            guard !song.isPlaceholder else { return }
            byBaseName[song.baseName, default: []].append(ref)
            guard let key = song.songKey, !key.isEmpty, keyEras[key]?.last?.eraName != era.name else { return }
            keyEras[key, default: []].append(ref)
        }
    }

    nonisolated struct Precomputed: Sendable {
        let eraStatsByName: [String: Stats]
        let artistStats: Stats
        let tabStatsByKey: [String: Stats]
        let content: FilteredContent
        let songKeyEras: [String: [CrossEraRef]]
        let evolutionSongs: [Int: [CrossEraRef]]
        let baseNameEras: [String: [CrossEraRef]]
        let versionOwners: [String: String]
        let titleKeySongs: [String: [CrossEraRef]]
        let altTitleKeySongs: [String: [CrossEraRef]]
        let eraOrder: [String: Int]
        let searchIndex: [[SongSearchFields]]
        let eraPlaybackContexts: [EraSongContext]
        let creditIndex: [CreditRole: [String: [CreditHit]]]
        let creditDisplayNames: [String: String]

        static func indexCredits(
            _ version: SongVersion, at hit: CreditHit,
            into index: inout [CreditRole: [String: [CreditHit]]],
            spellings: inout [String: [String: Int]]
        ) {
            let roles: [(CreditRole, [String?])] = [
                (.producer, [version.producers]),
                (.feature, [version.featuring, version.creditedArtists, version.collaboration])
            ]
            for (role, fields) in roles {
                var keys = Set<String>()
                for field in fields {
                    for name in CreditNames.split(field) {
                        let key = CreditNames.key(name)
                        guard !key.isEmpty else { continue }
                        keys.insert(key)
                        spellings[key, default: [:]][name, default: 0] += 1
                    }
                }
                for key in keys {
                    index[role, default: [:]][key, default: []].append(hit)
                }
            }
        }

        init(artist: Artist) {
            var index = TrackerIndex()
            var statsByName: [String: Stats] = [:]
            var eraStats: [Stats] = []
            for (eraIndex, era) in artist.eras.enumerated() {
                let stats = ArtistViewModel.computeEraStats(era)
                statsByName[era.name] = stats
                eraStats.append(stats)
                index.add(era, at: eraIndex)
            }
            let total = eraStats.reduce(0) { $0 + $1.total }
            let available = eraStats.reduce(0) { $0 + $1.available }
            let snippets = eraStats.reduce(0) { $0 + $1.snippets }
            let confirmed = eraStats.reduce(0) { $0 + $1.confirmed }
            let fullHQ = eraStats.reduce(0) { $0 + $1.fullHQ }
            self.creditIndex = index.creditIndex
            self.creditDisplayNames = index.spellings.mapValues { counts in
                counts.max { lhs, rhs in lhs.value != rhs.value ? lhs.value < rhs.value : lhs.key > rhs.key }?.key ?? ""
            }
            self.eraStatsByName = statsByName
            var tabStats: [String: Stats] = [:]
            for tab in artist.tabs ?? [] {
                tabStats[tab.id] = ArtistViewModel.computeTabStats(tab.entries)
            }
            self.tabStatsByKey = tabStats
            self.artistStats = Stats(
                total: total, available: available, snippets: snippets,
                confirmed: confirmed, fullHQ: fullHQ
            )
            self.content = ArtistViewModel.computeContent(
                artist: artist, state: FilterState(), eraStats: statsByName
            )
            self.songKeyEras = index.keyEras.filter { $0.value.count > 1 }
            self.evolutionSongs = index.byEvolution
            self.baseNameEras = index.byBaseName
            self.versionOwners = index.owners.resolved
            self.titleKeySongs = index.byTitleKey
            self.altTitleKeySongs = index.byAltTitleKey
            self.eraOrder = Dictionary(
                artist.eras.enumerated().map { ($1.name, $0) }, uniquingKeysWith: { first, _ in first }
            )
            self.searchIndex = artist.eras.map { $0.allSongs.map(SongSearchFields.init(song:)) }
            self.eraPlaybackContexts = Self.playbackContexts(artist)
        }

        static func playbackContexts(_ artist: Artist) -> [EraSongContext] {
            artist.eras.map { era in
                EraSongContext(
                    eraName: era.name,
                    artistName: artist.name,
                    artUrl: era.artUrl ?? "",
                    versions: era.allSongs.flatMap(\.versions).filter(\.isStreamable),
                    artistSlug: artist.slug
                )
            }
        }
    }

    // MARK: - Song lookup

    func versionStrip(for payload: SongDetailPayload) -> VersionStrip {
        let refs = crossEraRefs(for: payload)
        guard !refs.isEmpty else { return VersionStrip(ownVersionsOf: payload) }
        let entries = refs.flatMap { ref in
            let versions = ref.song.allVersions
            let order = ref.song.evolutionOrder.flatMap { $0.count == versions.count ? $0 : nil }
            return versions.indices.map {
                CrossEraVersion(
                    version: versions[$0], song: ref.song, eraName: ref.eraName, eraArt: ref.eraArt, order: order?[$0]
                )
            }
        }
        let ordered = entries.allSatisfy { $0.order != nil }
        return VersionStrip(
            entries: ordered ? entries.sorted { ($0.order ?? 0) < ($1.order ?? 0) } : entries,
            isEvolution: refs.count > 1 && refs[0].song.evolution != nil
        )
    }

    func liveSong(for payload: SongDetailPayload) -> Song? {
        let name = payload.song?.baseName ?? ownerBaseName(of: payload)
        let inEra = (baseNameEras[name] ?? []).filter { $0.eraName == payload.eraName }.map(\.song)
        let opened = payload.version.playing(nil).id
        return inEra.first { $0.allVersions.contains { $0.id == opened } } ?? inEra.first
    }

    func crossEraRefs(for payload: SongDetailPayload) -> [CrossEraRef] {
        if let evolution = liveSong(for: payload)?.evolution, let refs = evolutionSongs[evolution] {
            return refs
        }
        if let payloadSong = payload.song {
            if let key = payloadSong.songKey, !key.isEmpty, let refs = songKeyEras[key] {
                return refs
            }
            guard !payloadSong.isPlaceholder else { return [] }
            return baseNameEras[payloadSong.baseName] ?? []
        }
        let owner = ownerBaseName(of: payload)
        guard !Song.isPlaceholderName(owner) else { return [] }
        return baseNameEras[owner] ?? []
    }

    private func ownerBaseName(of payload: SongDetailPayload) -> String {
        versionOwners[payload.version.ownerKey(era: payload.eraName)] ?? payload.version.derivedBaseName
    }

    func linkedRefs(for payload: SongDetailPayload) -> [CrossEraRef] {
        let family = crossEraRefs(for: payload)
        let ownSongs = family.isEmpty ? payload.song.map { [$0] } ?? [] : family.map(\.song)
        var titles: Set<String> = []
        var names: Set<String> = []
        if ownSongs.isEmpty {
            let owner = ownerBaseName(of: payload)
            if !Song.isPlaceholderName(owner) {
                titles = Song.nameKeys(ofTitle: owner)
            }
            names = titles
            for alt in payload.version.altTitles ?? [] {
                names.formUnion(Song.nameKeys(ofTitle: alt))
            }
        } else {
            for song in ownSongs {
                titles.formUnion(song.titleKeys)
                names.formUnion(song.titleKeys)
                names.formUnion(song.altTitleKeys)
            }
        }

        func identity(_ ref: CrossEraRef) -> String {
            "\(ref.eraName)::\(ref.song.baseName)::\(ref.song.allVersions.first?.id ?? "")"
        }
        var seen = Set(family.map(identity))
        if let own = payload.song {
            seen.insert(identity(CrossEraRef(eraName: payload.eraName, eraArt: payload.eraArt, song: own)))
        }
        var linked: [CrossEraRef] = []
        for key in names {
            for ref in titleKeySongs[key] ?? [] where seen.insert(identity(ref)).inserted {
                linked.append(ref)
            }
        }
        for key in titles {
            for ref in altTitleKeySongs[key] ?? [] where seen.insert(identity(ref)).inserted {
                linked.append(ref)
            }
        }
        linked.sort {
            let (lhsOrder, rhsOrder) = (eraOrder[$0.eraName] ?? .max, eraOrder[$1.eraName] ?? .max)
            return lhsOrder != rhsOrder ? lhsOrder < rhsOrder : $0.song.baseName < $1.song.baseName
        }
        return Array(linked.prefix(Self.maxLinkedSongs))
    }

    nonisolated static let maxLinkedSongs = 32
}
