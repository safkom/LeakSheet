import SwiftUI

struct MiscListView: View {
    let viewModel: ArtistViewModel
    let artistName: String
    let artistSlug: String
    let eraArtByLowercasedName: [String: String?]
    let onShowDescription: (DescriptionSheet.Payload) -> Void
    let onOpenLink: (MiscLink) -> Void

    @Environment(PlayerViewModel.self) private var player
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var expandedEras: Set<String> = []

    private func isExpanded(_ eraName: String, groupCount: Int) -> Bool {
        viewModel.isSearching || groupCount <= 1 || expandedEras.contains(eraName)
    }

    static func emptyFilterName(_ viewModel: ArtistViewModel) -> String? {
        if viewModel.grails { return "Grails" }
        if viewModel.bestOf { return "Best Of" }
        if viewModel.worstOf { return "Worst Of" }
        return nil
    }

    private func colorKey(_ eraName: String) -> String {
        eraName.isEmpty ? "Other" : eraName
    }

    private func eraForGroup(_ group: MiscEraGroup) -> Era {
        Era(
            name: group.eraName.isEmpty ? "Other" : group.eraName,
            altNames: nil,
            description: nil,
            timeline: nil,
            artUrl: eraArtByLowercasedName[group.eraName.lowercased()] ?? nil,
            sections: nil,
            songCount: nil,
            versionCount: nil
        )
    }

    var body: some View {
        let entries = viewModel.content.miscResults

        if entries.isEmpty {
            if viewModel.isFiltering {
                ProgressView()
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 32)
            } else {
                ContentUnavailableView(
                    "No \(viewModel.selectedTabName ?? "Misc") Entries",
                    systemImage: "film.stack",
                    description: Text(
                        viewModel.noSnippets ? "Hide Snippets is on. Turn it off in Filters to see snippet entries."
                        : !viewModel.content.state.query.isEmpty ? "Nothing on this page matches your search."
                        : Self.emptyFilterName(viewModel).map { "No \($0) on this page." }
                            ?? "This page has no entries."
                    )
                )
                .padding(.top, 40)
            }
        } else {
            let groups = viewModel.content.miscEraGroups
            let playOrder = groups.flatMap(\.entries)
            ForEach(rows(for: groups)) { row in
                switch row {
                case .card(let group, let expanded):
                    EraCardView(
                        era: eraForGroup(group),
                        expanded: expanded,
                        displayColors: viewModel.eraDisplay[colorKey(group.eraName)],
                        subtitle: "\(group.entries.count.formatted()) entr\(group.entries.count == 1 ? "y" : "ies")",
                        onTap: {
                            withAnimation(reduceMotion ? nil : .spring(duration: 0.3, bounce: 0.1)) {
                                if expandedEras.contains(group.eraName) {
                                    expandedEras.remove(group.eraName)
                                } else {
                                    expandedEras.insert(group.eraName)
                                }
                            }
                        },
                        onColorExtracted: { color in
                            viewModel.setEraColor(eraName: colorKey(group.eraName), dominant: color)
                        }
                    )
                    .padding(.horizontal, 16)
                    .padding(.top, 8)
                case .section(let name, let eraName, _):
                    MiscSectionHeader(name: name, displayColors: viewModel.eraDisplay[colorKey(eraName)])
                case .entry(let entry, let eraName, let isLast):
                    MiscEntryRowView(
                        entry: entry,
                        artistName: artistName,
                        artistSlug: artistSlug,
                        eraArt: eraArtUrl(for: entry.eraName),
                        onPlay: { _ in playEntry(entry, in: playOrder) },
                        onShowDescription: onShowDescription,
                        onSelectLink: onOpenLink
                    )
                    .contentShape(Rectangle())
                    .accessibilityAddTraits(.isButton)
                    .onTapGesture { handleRowTap(entry) }
                    .songPanel(viewModel.eraDisplay[colorKey(eraName)], isLast: isLast)
                }
            }
        }
    }

    private enum MiscRow: Identifiable {
        case card(MiscEraGroup, expanded: Bool)
        case section(String, eraName: String, ordinal: Int)
        case entry(MiscEntry, eraName: String, isLast: Bool)

        var id: String {
            switch self {
            case .card(let group, _): "card::\(group.eraName)"
            case .section(let name, let era, let ordinal): "sec::\(era)::\(ordinal)::\(name)"
            case .entry(let entry, _, _): "entry::\(entry.id)"
            }
        }
    }

    private func rows(for groups: [MiscEraGroup]) -> [MiscRow] {
        var rows: [MiscRow] = []
        for group in groups {
            let expanded = isExpanded(group.eraName, groupCount: groups.count)
            rows.append(.card(group, expanded: expanded))
            guard expanded else { continue }
            var currentSection = ""
            for (index, entry) in group.entries.enumerated() {
                if let section = entry.section, !section.isEmpty, section != currentSection {
                    rows.append(.section(section, eraName: group.eraName, ordinal: rows.count))
                }
                currentSection = entry.section ?? ""
                rows.append(.entry(entry, eraName: group.eraName, isLast: index == group.entries.count - 1))
            }
        }
        return rows
    }

    private func handleRowTap(_ entry: MiscEntry) {
        onShowDescription(DescriptionSheet.Payload(
            song: nil, version: entry.asSongVersion,
            artistName: artistName, artistSlug: artistSlug,
            eraName: entry.eraName, eraArt: eraArtUrl(for: entry.eraName)
        ))
    }

    private func playEntry(_ entry: MiscEntry, in entries: [MiscEntry]) {
        Haptics.light()
        let streamable = entries.filter(\.isStreamable)
        guard let idx = streamable.firstIndex(where: { $0.id == entry.id }) else { return }
        let items = streamable.map {
            PlaybackListItem(
                version: $0.asSongVersion,
                artistName: artistName,
                eraName: $0.eraName,
                artUrl: eraArtUrl(for: $0.eraName) ?? "",
                artistSlug: artistSlug
            )
        }
        player.playInList(items, startAt: idx)
    }

    private func eraArtUrl(for eraName: String) -> String? {
        eraArtByLowercasedName[eraName.lowercased()] ?? nil
    }
}

private struct MiscSectionHeader: View {
    let name: String
    let displayColors: EraDisplayColors?

    var body: some View {
        Text(name)
            .font(.subheadline.weight(.semibold))
            .foregroundStyle(displayColors?.readableHeader ?? .secondary)
            .textCase(.uppercase)
            .tracking(0.5)
            .padding(.horizontal, 12)
            .padding(.top, 14)
            .padding(.bottom, 4)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityAddTraits(.isHeader)
            .songPanel(displayColors, isLast: false)
    }
}
