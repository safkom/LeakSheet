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
        var place = 0
        var id: String { "\(eraName)::\(version.id)::\(place)" }
    }

    nonisolated struct RelatedGroup: Identifiable, Hashable, Sendable {
        let tab: TabSection.ID
        let name: String
        let entries: [MiscEntry]
        var id: TabSection.ID { tab }
    }

    nonisolated struct TabEntry: Sendable {
        let evolution: Int?
        let tabName: String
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
        var entriesByEvolution: [Int: [RelatedGroup]] = [:]
        var tabEntries: [MiscEntry.ID: TabEntry] = [:]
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

        mutating func add(_ tab: TabSection) {
            for entry in tab.entries {
                for id in [entry.id, entry.rowlessID] where tabEntries[id] == nil {
                    tabEntries[id] = TabEntry(evolution: entry.evolution, tabName: tab.name)
                }
            }
            for (evolution, entries) in Dictionary(grouping: tab.entries, by: \.evolution) {
                guard let evolution else { continue }
                entriesByEvolution[evolution, default: []].append(
                    RelatedGroup(tab: tab.id, name: tab.name, entries: entries)
                )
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
        let evolutionEntries: [Int: [RelatedGroup]]
        let tabEntries: [MiscEntry.ID: TabEntry]
        let baseNameEras: [String: [CrossEraRef]]
        let versionOwners: [String: String]
        let titleKeySongs: [String: [CrossEraRef]]
        let altTitleKeySongs: [String: [CrossEraRef]]
        let eraOrder: [String: Int]
        let searchIndex: [[SongSearchFields]]
        let entryIndex: [String: [EntrySearchFields]]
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
                index.add(tab)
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
            self.evolutionEntries = index.entriesByEvolution
            self.tabEntries = index.tabEntries
            self.baseNameEras = index.byBaseName
            self.versionOwners = index.owners.resolved
            self.titleKeySongs = index.byTitleKey
            self.altTitleKeySongs = index.byAltTitleKey
            self.eraOrder = Dictionary(
                artist.eras.enumerated().map { ($1.name, $0) }, uniquingKeysWith: { first, _ in first }
            )
            self.searchIndex = artist.eras.map { $0.allSongs.map(SongSearchFields.init(song:)) }
            self.entryIndex = Dictionary(
                ArtistViewModel.sectionTabs(of: artist, stemsLast: false).map {
                    ($0.id, $0.entries.map(EntrySearchFields.init(entry:)))
                },
                uniquingKeysWith: { first, _ in first }
            )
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

    func songPage(for payload: SongDetailPayload) -> SongPage {
        guard let entry = payload.entry else {
            return SongPage(strip: versionStrip(for: payload), payload: payload)
        }
        let isAlone = crossEraRefs(for: payload).isEmpty
        return SongPage(
            strip: isAlone ? VersionStrip(entries: [], isEvolution: false) : versionStrip(for: payload),
            payload: payload, cardHeading: listed(entry)?.tabName
        )
    }

    func relatedGroups(for payload: SongDetailPayload) -> [RelatedGroup] {
        evolution(of: payload).flatMap { evolutionEntries[$0] } ?? []
    }

    private func evolution(of payload: SongDetailPayload) -> Int? {
        payload.entry.flatMap { listed($0)?.evolution } ?? liveSong(for: payload)?.evolution
    }

    private func listed(_ entry: MiscEntry) -> TabEntry? {
        tabEntries[entry.id] ?? tabEntries[entry.rowlessID]
    }

    func versionStrip(for payload: SongDetailPayload) -> VersionStrip {
        let refs = crossEraRefs(for: payload)
        guard !refs.isEmpty else { return VersionStrip(ownVersionsOf: payload) }
        let entries = Self.versions(of: refs)
        let order = refs.flatMap { $0.song.evolutionOrder ?? [] }
        let isOrdered = refs[0].song.evolution != nil
            && refs.allSatisfy { $0.song.evolutionOrder?.count == $0.song.allVersions.count }
        return VersionStrip(
            entries: isOrdered ? zip(order, entries).sorted { $0.0 < $1.0 }.map(\.1) : entries,
            isEvolution: refs.count > 1 && refs[0].song.evolution != nil
        )
    }

    private static func versions(of refs: [CrossEraRef]) -> [CrossEraVersion] {
        refs.flatMap { ref in
            ref.song.allVersions.map {
                CrossEraVersion(version: $0, song: ref.song, eraName: ref.eraName, eraArt: ref.eraArt)
            }
        }
    }

    func liveSong(for payload: SongDetailPayload) -> Song? {
        let name = payload.song?.baseName ?? ownerBaseName(of: payload)
        let named = baseNameEras[name] ?? sameTitleRefs(for: payload)
        let opened = payload.version.playing(nil).id
        let holding = named.filter { $0.song.allVersions.contains { $0.id == opened } }
        let match = holding.first { $0.eraName == payload.eraName }
            ?? named.first { $0.eraName == payload.eraName }
            ?? holding.first ?? named.first
        return match?.song
    }

    func crossEraRefs(for payload: SongDetailPayload) -> [CrossEraRef] {
        if let evolution = evolution(of: payload), let refs = evolutionSongs[evolution] {
            return refs
        }
        return sameTitleRefs(for: payload)
    }

    private func sameTitleRefs(for payload: SongDetailPayload) -> [CrossEraRef] {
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

    func linkedSongs(for payload: SongDetailPayload) -> [CrossEraVersion] {
        var evolutions: Set<Int> = []
        let songs = linkedRefs(for: payload).filter { ref in
            ref.song.evolution.map { evolutions.insert($0).inserted } ?? true
        }
        return VersionStrip(
            entries: songs.compactMap { Self.versions(of: [$0]).first }, isEvolution: false
        ).entries
    }

    func linkedRefs(for payload: SongDetailPayload) -> [CrossEraRef] {
        let family = crossEraRefs(for: payload)
        let named = family + sameTitleRefs(for: payload)
        let ownSongs = named.isEmpty ? payload.song.map { [$0] } ?? [] : named.map(\.song)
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
