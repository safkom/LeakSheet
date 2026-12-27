#if os(macOS)
import SwiftUI

enum MacListRow: Identifiable {
    case header(String, id: String)
    case eraHeader(Era, songCount: Int)
    case song(Song, version: SongVersion?, eraName: String, eraArt: String?, ordinal: Int)
    case version(SongVersion, song: Song, eraName: String, eraArt: String?, index: Int, ordinal: Int)
    case groupHeading(SearchGroup)
    case match(SearchGroup.Row, group: SearchGroup, eraArt: String?)

    var id: String {
        switch self {
        case .header(_, let id): "h:\(id)"
        case .eraHeader(let era, _): "e:\(era.name)"
        case .song(let song, let version, let era, _, let ordinal):
            "s:\(era)::\(ordinal)::\(song.baseName)::\(version?.id ?? "")"
        case .version(let version, _, let era, _, let idx, let ordinal): "v:\(era)::\(ordinal)::\(idx)::\(version.id)"
        case .groupHeading(let group): "g:\(group.id)"
        case .match(let row, _, _): "m:\(row.id)"
        }
    }
}

struct MacSongList<Header: View>: View {
    let rows: [MacListRow]
    let artistName: String
    let artistSlug: String
    let sourceUrl: String?
    var rowsAreVersions = false
    let columns: [MacSongColumn]
    var sort: SongSort?
    var onSort: ((SongSort.Key) -> Void)?
    var isOpen: (String, Int) -> Bool = { _, _ in false }
    var onToggleExpansion: ((String, Int) -> Void)?
    let onPlay: (SongVersion, MacListRow) -> Void
    let onChoose: (SearchGroup) -> Void
    let onOpenLink: (MiscLink) -> Void
    let onShowDescription: (DescriptionSheet.Payload) -> Void
    let onSelect: (MacListRow?) -> Void
    var onRowAppear: ((Int) -> Void)?
    @ViewBuilder var header: Header

    @State private var selected = MacListSelection()
    @State private var width = Metrics.contentMaxWidth
    @FocusState private var listFocused: Bool

    private static var widthStep: CGFloat { 10 }

    private var selection: MacListRow.ID? { selected.id }

    private var shownColumns: [MacSongColumn] {
        MacSongColumn.fitting(columns, in: width - 2 * Metrics.pageMargin)
    }

    private func select(_ id: MacListRow.ID?) {
        guard id != selected.id || !MacClick.isDouble else { return }
        selected.id = id
        onSelect(id.flatMap { id in rows.first { $0.id == id } })
    }

    var body: some View {
        let shownColumns = shownColumns
        ScrollViewReader { proxy in
            List {
                header
                    .listRowInsets(MacPage.header)
                    .listRowSeparator(.hidden)
                    .selectionDisabled()

                if let onSort {
                    MacColumnTitles(
                        columns: shownColumns, sort: sort, hasArrows: onToggleExpansion != nil, onSort: onSort
                    )
                    .listRowInsets(MacPage.row)
                    .alignmentGuide(.listRowSeparatorLeading) { $0[.leading] }
                    .alignmentGuide(.listRowSeparatorTrailing) { $0[.trailing] }
                    .selectionDisabled()
                }

                ForEach(rows.enumerated(), id: \.element.id) { index, row in
                    HStack(spacing: 0) { rowView(row, columns: shownColumns) }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .listRowSeparator(row.isSelectable ? .automatic : .hidden)
                        .listRowInsets(MacPage.row)
                        .alignmentGuide(.listRowSeparatorLeading) { $0[.leading] }
                        .alignmentGuide(.listRowSeparatorTrailing) { $0[.trailing] }
                        .selectionDisabled(!row.isSelectable)
                        .onAppear { onRowAppear?(index) }
                        .listRowBackground(MacSelectionFill(selected: selected, id: row.id))
                        .modifier(MacSelectedTrait(selected: selected, id: row.id))
                }
            }
            .listStyle(.plain)
            .onGeometryChange(for: CGFloat.self) { proxy in
                (proxy.size.width / Self.widthStep).rounded(.down) * Self.widthStep
            } action: { width = $0 }
            .scrollContentBackground(.hidden)
            .focusable()
            .focused($listFocused)
            .focusEffectDisabled()
            .onKeyPress(.upArrow) { moveSelection(by: -1, proxy) }
            .onKeyPress(.downArrow) { moveSelection(by: 1, proxy) }
            .onKeyPress(.return) { playSelection() ? .handled : .ignored }
            .onKeyPress(.rightArrow) { setSelectionExpanded(true) }
            .onKeyPress(.leftArrow) { setSelectionExpanded(false) }
            .onKeyPress(.space) {
                guard PlayerViewModel.shared.currentTrack != nil else {
                    return playSelection() ? .handled : .ignored
                }
                PlayerViewModel.shared.togglePlay()
                return .handled
            }
        }
    }

    private func moveSelection(by step: Int, _ proxy: ScrollViewProxy) -> KeyPress.Result {
        var index = rows.firstIndex { $0.id == selected.id } ?? (step > 0 ? -1 : rows.count)
        repeat { index += step } while rows.indices.contains(index) && !rows[index].isSelectable
        guard rows.indices.contains(index) else { return .handled }
        select(rows[index].id)
        proxy.scrollTo(rows[index].id)
        return .handled
    }

    @ViewBuilder
    private func rowView(_ row: MacListRow, columns: [MacSongColumn]) -> some View {
        switch row {
        case .header(let text, _):
            Text(text)
                .font(.caption.weight(.bold))
                .textCase(.uppercase)
                .foregroundStyle(.secondary)
                .padding(.top, 10)

        case .eraHeader(let era, let songCount):
            MacEraHeaderRow(era: era, songCount: songCount)

        case .song(let song, let version, let eraName, let eraArt, let ordinal):
            MacSongRow(
                song: song, version: version,
                artistName: artistName, artistSlug: artistSlug, sourceUrl: sourceUrl,
                eraName: eraName, eraArt: eraArt,
                showVersionBadge: rowsAreVersions,
                columns: columns, arrow: arrow(for: song, eraName: eraName, ordinal: ordinal),
                selection: selected, rowID: row.id,
                onPlay: { onPlay($0, row) },
                onShowDescription: onShowDescription
            )
            .onTapGesture {
                if click(row) { return }
                guard song.hasMultipleVersions, let onToggleExpansion else { return }
                onToggleExpansion(eraName, ordinal)
            }

        case .version(let version, let song, let eraName, let eraArt, _, _):
            MacSongRow(
                song: song, version: version,
                artistName: artistName, artistSlug: artistSlug, sourceUrl: sourceUrl,
                eraName: eraName, eraArt: eraArt,
                showVersionBadge: true, indented: true,
                columns: columns, arrow: MacRowArrow.State.none, selection: selected, rowID: row.id,
                onPlay: { onPlay($0, row) },
                onShowDescription: onShowDescription
            )
            .onTapGesture { _ = click(row) }

        case .groupHeading(let group):
            SearchGroupHeading(group: group) { onChoose(group) }
                .padding(.top, 6)

        case .match(let match, _, let eraArt):
            matchRow(match.item, eraArt: eraArt, in: row, columns: columns)
                .onTapGesture { _ = click(row) }
        }
    }

    @ViewBuilder
    private func matchRow(
        _ item: SearchGroup.Item, eraArt: String?, in row: MacListRow, columns: [MacSongColumn]
    ) -> some View {
        switch item {
        case .song(let result):
            MacSongRow(
                song: result.song, version: result.version,
                artistName: artistName, artistSlug: artistSlug, sourceUrl: sourceUrl,
                eraName: result.era.name, eraArt: result.era.artUrl,
                showVersionBadge: true,
                columns: columns, selection: selected, rowID: row.id,
                onPlay: { onPlay($0, row) },
                onShowDescription: onShowDescription
            )
        case .entry(let entry):
            MiscEntryRowView(
                entry: entry,
                artistName: artistName, artistSlug: artistSlug, sourceUrl: sourceUrl, eraArt: eraArt,
                onPlay: { onPlay($0, row) },
                onShowDescription: onShowDescription, onSelectLink: onOpenLink
            )
            .contentShape(Rectangle())
        }
    }

    private func arrow(for song: Song, eraName: String, ordinal: Int) -> MacRowArrow.State? {
        guard onToggleExpansion != nil else { return nil }
        guard song.hasMultipleVersions else { return MacRowArrow.State.none }
        return isOpen(eraName, ordinal) ? .open : .closed
    }

    private func click(_ row: MacListRow) -> Bool {
        select(row.id)
        listFocused = true
        guard MacClick.isDouble else { return false }
        if let version = row.playableVersion { onPlay(version, row) }
        return true
    }

    private func setSelectionExpanded(_ expand: Bool) -> KeyPress.Result {
        guard let onToggleExpansion, let selection,
              let index = rows.firstIndex(where: { $0.id == selection }) else { return .ignored }
        switch rows[index] {
        case .song(let song, _, let eraName, _, let ordinal) where song.hasMultipleVersions:
            guard expand != isOpen(eraName, ordinal) else { return .ignored }
            onToggleExpansion(eraName, ordinal)
            return .handled
        case .version(_, _, let eraName, _, _, let ordinal) where !expand:
            if let parent = rows[..<index].lastIndex(where: { if case .song = $0 { true } else { false } }) {
                select(rows[parent].id)
            }
            onToggleExpansion(eraName, ordinal)
            return .handled
        default:
            return .ignored
        }
    }

    @discardableResult
    private func playSelection() -> Bool {
        guard let selection, let row = rows.first(where: { $0.id == selection }) else { return false }
        guard let version = row.playableVersion else { return false }
        onPlay(version, row)
        return true
    }
}

@Observable
final class MacListSelection {
    var id: MacListRow.ID?
}

private struct MacSelectionFill: View {
    let selected: MacListSelection
    let id: MacListRow.ID
    @Environment(\.colorScheme) private var colorScheme

    var body: some View {
        if selected.id == id {
            RoundedRectangle(cornerRadius: 6)
                .fill(Color.lsSelection(colorScheme))
                .padding(.horizontal, Metrics.pageMargin / 2)
        }
    }
}

private struct MacSelectedTrait: ViewModifier {
    let selected: MacListSelection
    let id: MacListRow.ID

    func body(content: Content) -> some View {
        content.accessibilityAddTraits(selected.id == id ? .isSelected : [])
    }
}

private struct MacEraHeaderRow: View {
    let era: Era
    let songCount: Int

    var body: some View {
        HStack(spacing: 12) {
            Group {
                if let art = era.artUrl, let url = APIClient.shared.imageProxyURL(for: art, width: 480) {
                    MacEraCover(url: url, cacheKey: art, onColorExtracted: { _ in })
                } else {
                    ArtworkPlaceholder(cornerRadius: 0)
                }
            }
            .frame(width: 44, height: 44)
            .clipShape(RoundedRectangle(cornerRadius: 6))
            .accessibilityHidden(true)

            VStack(alignment: .leading, spacing: 2) {
                Text(era.name)
                    .font(.title3.weight(.semibold))
                    .lineLimit(1)
                Text(Format.count(songCount, "song"))
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .padding(.top, 14)
        .padding(.bottom, 4)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }
}

extension MacListRow {
    var isSelectable: Bool {
        switch self {
        case .header, .eraHeader, .groupHeading: false
        case .song, .version, .match: true
        }
    }

    var eraName: String? {
        switch self {
        case .header, .eraHeader, .groupHeading: nil
        case .song(_, _, let eraName, _, _), .version(_, _, let eraName, _, _, _): eraName
        case .match(let row, _, _): row.item.eraName
        }
    }

    var playableVersion: SongVersion? {
        let version: SongVersion? = switch self {
        case .header, .eraHeader, .groupHeading: nil
        case .song(let song, let version, _, _, _): version ?? song.bestPlayableVersion
        case .version(let version, _, _, _, _, _): version
        case .match(let row, _, _): row.item.version
        }
        return version.flatMap { $0.isStreamable ? $0 : nil }
    }

    func payload(artistName: String, artistSlug: String) -> SongDetailPayload? {
        switch self {
        case .header, .eraHeader, .groupHeading:
            nil
        case .match(let row, _, let eraArt):
            switch row.item {
            case .song(let result):
                SongDetailPayload(
                    song: result.song, version: result.version,
                    artistName: artistName, artistSlug: artistSlug,
                    eraName: result.era.name, eraArt: result.era.artUrl
                )
            case .entry(let entry):
                SongDetailPayload(
                    song: nil, version: entry.asSongVersion,
                    artistName: artistName, artistSlug: artistSlug,
                    eraName: entry.eraName, eraArt: eraArt, entry: entry
                )
            }
        case .song(let song, let version, let eraName, let eraArt, _):
            (version ?? song.bestPlayableVersion ?? song.versions.first).map {
                SongDetailPayload(
                    song: song, version: $0,
                    artistName: artistName, artistSlug: artistSlug,
                    eraName: eraName, eraArt: eraArt
                )
            }
        case .version(let version, let song, let eraName, let eraArt, _, _):
            SongDetailPayload(
                song: song, version: version,
                artistName: artistName, artistSlug: artistSlug,
                eraName: eraName, eraArt: eraArt
            )
        }
    }
}
#endif
