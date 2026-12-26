import Foundation
import SwiftUI
import Observation

extension ArtistViewModel {
    // MARK: - Era expand/collapse

    func toggleEra(_ name: String) {
        expandedEra = expandedEra == name ? nil : name
        rebuildEraRows()
    }

    func openEra(_ name: String?) {
        guard expandedEra != name else { return }
        expandedEra = name
        rebuildEraRows()
        applyFilters()
    }

    func sort(by key: SongSort.Key) {
        songSort = SongSort.afterClick(on: key, showing: currentFilterState.sort)
        applyFilters()
    }

    private func closeEra() {
        guard !filtersStayInEra || expandedEra == nil else { return }
        expandedEra = nil
        songSort = nil
    }

    func eraChoices() async -> [FilteredEra] {
        var state = currentFilterState
        state.recents = false
        state.query = ""
        if state == content.state { return content.eras }
        let artist = self.artist
        let eraStats = self.eraStatsByName
        return await Task.detached(priority: .userInitiated) { [state] in
            ArtistViewModel.computeContent(artist: artist, state: state, eraStats: eraStats).eras
        }.value
    }

    func jumpToEra(_ name: String) async {
        recents = false
        expandedEra = name
        applyFilters()
        await filterTask?.value
    }

    func isEraExpanded(_ name: String) -> Bool {
        expandedEra == name
    }

    func isSongExpanded(eraName: String, ordinal: Int) -> Bool {
        expandedSongs.contains("\(eraName)::\(ordinal)")
    }

    func toggleSongExpansion(eraName: String, ordinal: Int) {
        let key = "\(eraName)::\(ordinal)"
        if expandedSongs.contains(key) {
            expandedSongs.remove(key)
        } else {
            expandedSongs.insert(key)
        }
        rebuildEraRows()
    }

    func filteredEra(named name: String) -> FilteredEra? {
        content.eras.first { $0.era.name == name }
    }

    func toggleBestOf() {
        bestOf.toggle()
        if bestOf { worstOf = false; grails = false }
        closeEra()
        applyFilters()
    }

    func toggleWorstOf() {
        worstOf.toggle()
        if worstOf { bestOf = false; grails = false }
        closeEra()
        applyFilters()
    }

    func toggleGrails() {
        grails.toggle()
        if grails { bestOf = false; worstOf = false }
        closeEra()
        applyFilters()
    }

    func toggleRecents() {
        recents.toggle()
        closeEra()
        applyFilters()
    }

    func toggleNoSnippets() {
        noSnippets.toggle()
        applyFilters()
    }

    func selectTab(_ key: String?) {
        selectedTabKey = key
        if selectedTabKey != nil {
            bestOf = false
            worstOf = false
            grails = false
            recents = false
        }
        if selectedTabKey == nil && !isBadgeFilterActive && !recents {
            expandedEra = nil
            rebuildEraRows()
        }
        applyFilters()
    }

    // MARK: - Row building (main thread, cheap appends only)

    func rebuildEraRows() {
        var rows: [EraRow] = []
        rows.reserveCapacity(content.eras.count * 3)
        for filtered in content.eras {
            let eraName = filtered.era.name
            let eraArt = filtered.era.artUrl
            let expanded = isEraExpanded(eraName)
            rows.append(.card(filtered, expanded: expanded))
            if expanded {
                rows.append(.divider(eraName: eraName))
                let startCount = rows.count
                var ordinal = 0
                if let order = filtered.order {
                    let songs = filtered.allSongs
                    for position in order {
                        ordinal = position
                        appendSongRows(
                            &rows, songs: [songs[position]], eraName: eraName, eraArt: eraArt, ordinal: &ordinal
                        )
                    }
                } else if filtered.sections.isEmpty {
                    appendSongRows(&rows, songs: filtered.songs, eraName: eraName, eraArt: eraArt, ordinal: &ordinal)
                } else {
                    var previousGroup: String?
                    var seen: [String: Int] = [:]
                    for section in filtered.sections {
                        let startsRun = section.group != nil && section.group != previousGroup
                        if startsRun, let group = section.group {
                            let key = "grp:\(group)"
                            rows.append(.groupHeader(text: group, eraName: eraName, occurrence: seen[key, default: 0]))
                            seen[key, default: 0] += 1
                        }
                        previousGroup = section.group
                        if !section.name.isEmpty {
                            let key = "sec:\(section.group ?? ""):\(section.name)"
                            rows.append(.sectionHeader(
                                name: section.name, eraName: eraName, group: startsRun ? section.group : nil,
                                occurrence: seen[key, default: 0], notes: section.notes
                            ))
                            seen[key, default: 0] += 1
                        }
                        appendSongRows(&rows, songs: section.songs, eraName: eraName, eraArt: eraArt, ordinal: &ordinal)
                    }
                }
                if rows.count > startCount {
                    rows[rows.count - 1] = markedLast(rows[rows.count - 1])
                }
            }
            rows.append(.eraGap(eraName: eraName))
        }
        eraRows = rows
    }

    private func appendSongRows(
        _ rows: inout [EraRow],
        songs: [Song],
        eraName: String,
        eraArt: String?,
        ordinal: inout Int
    ) {
        for song in songs {
            let hasMultiple = song.hasMultipleVersions
            let expanded = hasMultiple && isSongExpanded(eraName: eraName, ordinal: ordinal)
            rows.append(.song(
                song, eraName: eraName, eraArt: eraArt,
                expanded: expanded, hasMultiple: hasMultiple, isLast: false, ordinal: ordinal
            ))
            if expanded {
                for (idx, version) in song.versions.enumerated() {
                    rows.append(.version(
                        version, index: idx, song: song,
                        eraName: eraName, eraArt: eraArt, isLast: false, songOrdinal: ordinal
                    ))
                }
            }
            ordinal += 1
        }
    }

    private func markedLast(_ row: EraRow) -> EraRow {
        switch row {
        case .song(let song, let eraName, let eraArt, let expanded, let hasMultiple, _, let ordinal):
            return .song(song, eraName: eraName, eraArt: eraArt,
                         expanded: expanded, hasMultiple: hasMultiple, isLast: true, ordinal: ordinal)
        case .version(let version, let index, let song, let eraName, let eraArt, _, let songOrdinal):
            return .version(version, index: index, song: song,
                            eraName: eraName, eraArt: eraArt, isLast: true, songOrdinal: songOrdinal)
        default:
            return row
        }
    }
}
