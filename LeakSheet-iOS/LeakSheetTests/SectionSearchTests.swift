import Foundation
import Testing

@testable import LeakSheet

struct SectionSearchTests: SectionSearchFixture {
    // MARK: - Groups

    @Test func `groups follow the tracker and leave out sections without a match`() {
        let content = find("paper lantern")
        #expect(content.page == .groups)
        #expect(content.searchGroups.map(\.name) == ["Unreleased", "Stems", "Music Videos", "Fakes", "Misc"])
        #expect(content.searchGroups.map(\.count) == [10, 4, 1, 1, 2])
    }

    @Test func `the open section comes first`() {
        let content = find("paper lantern") { $0.tabKey = misc.id }
        #expect(content.page == .groups)
        #expect(content.searchGroups.map(\.name) == ["Misc", "Unreleased", "Stems", "Music Videos", "Fakes"])
    }

    @Test func `stems come last and closed when asked`() throws {
        let group = try #require(find("paper lantern") { $0.stemsLast = true }.searchGroups.last)
        #expect(group.name == "Stems")
        #expect(group.count == 4)
        #expect(group.previewRows.isEmpty)
    }

    @Test func `open stems come first and show rows`() throws {
        let content = find("paper lantern") { state in
            state.stemsLast = true
            state.tabKey = stems.id
        }
        let group = try #require(content.searchGroups.first)
        #expect(group.name == "Stems")
        #expect(group.previewRows.count == 3)
    }

    @Test func `previews are short and the group keeps every match`() {
        let groups = find("paper lantern").searchGroups
        #expect(groups[0].previewRows.count == 8)
        #expect(groups[0].songs.count == 10)
        #expect(groups[1].previewRows.count == 3)
        #expect(groups[1].entries.count == 4)
    }

    // MARK: - Matching

    @Test func `titles rank above notes`() {
        #expect(find("paper lantern").searchGroups.last?.entries.map(\.name) == ["Paper Lantern Demo", "Studio Clip"])
    }

    @Test(arguments: ["cafe senor", "CAFÉ", "señor"])
    func `entry titles ignore accents and case`(query: String) {
        #expect(find(query).miscResults.map(\.name) == ["Café Señor"])
    }

    @Test func `hide snippets and badges reach every group`() {
        let full = find("paper lantern") { $0.noSnippets = true }
        #expect(full.searchGroups.first { $0.name == "Stems" }?.count == 3)
        let worst = find("paper lantern") { $0.worstOf = true }
        #expect(worst.searchGroups.isEmpty)
        #expect(worst.page == .groups)
    }

    @Test func `punctuation alone matches only names that contain it`() {
        let content = find("???")
        #expect(content.searchResults.map(\.song.baseName) == ["???"])
        #expect(content.searchGroups.map(\.count) == [1])
    }

    @Test func `the prepared index finds the same as none`() {
        let prepared = ArtistViewModel.Precomputed(artist: sections)
        for query in ["paper lantern", "studio", "café", "???", "era a", "background"] {
            let state = FilterState(query: query)
            let indexed = ArtistViewModel.computeContent(
                artist: sections, state: state, eraStats: [:],
                searchIndex: prepared.searchIndex, entryIndex: prepared.entryIndex
            )
            #expect(indexed == find(query), "results differ for \(query)")
        }
    }

    // MARK: - Pages

    @Test func `one matching section shows its whole list`() {
        #expect(find("tin roof").page == .songResults)
        let clip = find("studio clip")
        #expect(clip.page == .entries(tabKey: misc.id))
        #expect(clip.miscResults.map(\.name) == ["Studio Clip"])
        #expect(clip.miscEraGroups.map(\.eraName) == ["Era A"])
    }

    @Test func `narrowing shows every match of that section`() {
        let entries = find("paper lantern") { $0.narrowed = .tab(stems.id) }
        #expect(entries.page == .entries(tabKey: stems.id))
        #expect(entries.miscResults.count == 4)
        #expect(entries.searchGroups.count == 5)
        #expect(find("paper lantern") { $0.narrowed = .unreleased }.page == .songResults)
    }

    @Test func `narrowing to a section without a match keeps the page`() {
        let content = find("tin roof") { $0.narrowed = .tab(fakes.id) }
        #expect(content.page == .entries(tabKey: fakes.id))
        #expect(content.miscResults.isEmpty)
    }

    @Test func `a tracker without tabs never shows groups`() {
        let plain = sectioned(nil)
        #expect(find("paper lantern", in: plain).page == .songResults)
        let nothing = find("no such song", in: plain)
        #expect(nothing.page == .groups)
        #expect(nothing.searchGroups.isEmpty)
    }

    @Test func `without a search the page follows the tab, then recents`() {
        #expect(find("").page == .eras)
        #expect(find("") { $0.recents = true }.page == .recents)
        #expect(find("") { $0.tabKey = misc.id }.page == .entries(tabKey: misc.id))
    }

    @Test func `the shown section is the open tab, or the narrowed one during a search`() {
        #expect(find("").section == .unreleased)
        #expect(find("") { $0.tabKey = misc.id }.section == .tab(misc.id))
        #expect(find("paper lantern") { $0.tabKey = misc.id }.section == nil)
        #expect(find("paper lantern") { $0.narrowed = .tab(stems.id) }.section == .tab(stems.id))
    }

    @Test func `punctuation is found inside longer names, and never in notes`() {
        let artist = Artist(
            name: "Nova Vale", slug: "nova-vale", sourceUrl: nil,
            eras: [era("Era A", songs: [
                song("Who???", versions: [version("Who???")]),
                song("???", versions: [version("???")]),
                song("Tin Roof", versions: [version("Tin Roof")])
            ])],
            trackerStats: nil, notices: nil, totalSongs: nil, totalVersions: nil,
            tabs: [tab("misc", "Misc", [
                entry("??? (Demo)", tab: "Misc", row: 0),
                entry("Studio Clip", tab: "Misc", row: 1, notes: "Recorded in ???")
            ])]
        )
        let content = find("???", in: artist)
        #expect(content.searchResults.map(\.song.baseName) == ["???", "Who???"])
        #expect(content.searchGroups.last?.entries.map(\.name) == ["??? (Demo)"])
    }

    // MARK: - Rows and playback

    @Test func `a row of a group plays its own section, also past the preview`() throws {
        let groups = find("paper lantern").searchGroups
        for group in groups where !group.previewRows.isEmpty {
            for row in group.previewRows {
                let list = group.playback(from: row.item, artistName: "Nova", artistSlug: "nova") { _ in nil }
                switch row.item {
                case .song(let result):
                    #expect((list != nil) == result.version.isStreamable)
                    #expect(list.map { $0.items[$0.start].version.id == result.version.id } ?? true)
                    #expect(list.map { $0.items.count == group.songs.filter(\.version.isStreamable).count } ?? true)
                case .entry(let entry):
                    #expect((list != nil) == entry.isStreamable)
                    #expect(list.map { $0.items[$0.start].version.name == entry.name } ?? true)
                    #expect(list.map { $0.items.count == group.entries.filter(\.isStreamable).count } ?? true)
                }
            }
        }
        #expect(groups.contains { !$0.songs.isEmpty } && groups.contains { !$0.entries.isEmpty })
    }

    @Test func `the full song list does not depend on tabs or narrowing`() {
        let plain = find("paper lantern", in: sectioned(nil)).searchResults
        #expect(plain.count == 10)
        #expect(find("paper lantern").searchResults == plain)
        #expect(find("paper lantern") { $0.narrowed = .tab(stems.id) }.searchResults == plain)
    }

    @Test func `a preview row has another id than the full list`() {
        let groups = find("paper lantern").searchGroups
        let full = groups.flatMap { $0.songs.map(\.id) + $0.entries.map(\.id) }
        let previews = groups.flatMap { $0.previewRows.map(\.id) }
        #expect(Set(previews).count == 15)
        #expect(previews.count == 15)
        #expect(Set(previews).isDisjoint(with: full))
    }

    @Test func `preview rows know where an era starts and ends`() {
        let mixed = tab("misc", "Misc", ["Era A", "Era A", "Era B"].enumerated().map {
            entry("Glass Harbor", tab: "Misc", row: $0.offset, era: $0.element)
        })
        let rows = find("glass harbor", in: sectioned([mixed])).searchGroups[0].previewRows
        #expect(rows.map(\.startsEra) == [true, false, true])
        #expect(rows.map(\.endsEra) == [false, true, true])
    }

    @Test func `playing a result continues through matches not on screen`() throws {
        let songs = find("paper lantern").searchGroups[0].songs
        let list = try #require(songs.playback(from: songs[7].id, artistName: "Nova Vale", artistSlug: "nova-vale"))
        #expect(list.items.count == 10)
        #expect(list.start == 7)
        #expect(list.items[7].version.versionTag == songs[7].version.versionTag)
    }
}
