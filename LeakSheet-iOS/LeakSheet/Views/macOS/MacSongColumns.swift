#if os(macOS)
import SwiftUI

enum MacSongColumn: CaseIterable {
    case quality, credits, era, length, leaked

    static let spacing: CGFloat = 10
    static let arrowWidth: CGFloat = 14
    static let iconWidth: CGFloat = 18
    private static let titleMinWidth: CGFloat = 160
    private static let dropOrder: [MacSongColumn] = [.credits, .era, .quality, .leaked]

    var width: CGFloat {
        switch self {
        case .quality: 160
        case .credits: 190
        case .era: 130
        case .length: 48
        case .leaked: 96
        }
    }

    var title: String {
        switch self {
        case .quality: "Quality"
        case .credits: "Credits"
        case .era: "Era"
        case .length: "Length"
        case .leaked: "Leaked"
        }
    }

    var alignment: Alignment { self == .length ? .trailing : .leading }

    var sortKey: SongSort.Key? {
        switch self {
        case .quality, .credits, .era: nil
        case .length: .length
        case .leaked: .leaked
        }
    }

    static func filled(in versions: some Sequence<SongVersion>, mixesEras: Bool) -> [MacSongColumn] {
        allCases.filter { column in
            column == .era ? mixesEras : versions.contains { column.hasValue(in: $0) }
        }
    }

    static func fitting(_ columns: [MacSongColumn], in width: CGFloat) -> [MacSongColumn] {
        var shown = columns
        for column in dropOrder where widthNeeded(for: shown) > width {
            shown.removeAll { $0 == column }
        }
        return shown
    }

    private static func widthNeeded(for columns: [MacSongColumn]) -> CGFloat {
        let leading = arrowWidth + iconWidth + 2 * spacing
        return leading + titleMinWidth + columns.reduce(0) { $0 + $1.width + spacing }
    }

    private func hasValue(in version: SongVersion) -> Bool {
        switch self {
        case .quality: BadgeLogic.primaryPill(quality: version.quality, availability: version.availableLength) != nil
        case .credits: !version.listedCredits.isEmpty
        case .era: true
        case .length: DisplayValue.known(version.trackLength) != nil
        case .leaked: version.listedDate != nil
        }
    }
}

struct MacColumnTitles: View {
    let columns: [MacSongColumn]
    let sort: SongSort?
    let hasArrows: Bool
    let onSort: (SongSort.Key) -> Void

    var body: some View {
        HStack(spacing: MacSongColumn.spacing) {
            if hasArrows {
                Color.clear.frame(width: MacSongColumn.arrowWidth, height: 1)
            }
            Color.clear.frame(width: MacSongColumn.iconWidth, height: 1)
            button("Title", sorting: .title)
                .frame(maxWidth: .infinity, alignment: .leading)
            ForEach(columns, id: \.self) { column in
                Group {
                    if let key = column.sortKey {
                        button(column.title, sorting: key)
                    } else {
                        Text(column.title)
                    }
                }
                .frame(width: column.width, alignment: column.alignment)
            }
        }
        .font(.caption.weight(.medium))
        .foregroundStyle(.secondary)
        .frame(minHeight: Metrics.hitTarget)
    }

    private func button(_ title: String, sorting key: SongSort.Key) -> some View {
        let shown = sort.flatMap { $0.key == key ? $0 : nil }
        return Button {
            onSort(key)
        } label: {
            HStack(spacing: 2) {
                Text(title)
                if let shown {
                    Image(systemName: shown.pointsUp ? "chevron.up" : "chevron.down")
                        .imageScale(.small)
                }
            }
            .fixedSize()
            .foregroundStyle(shown == nil ? .secondary : .primary)
            .frame(minHeight: Metrics.hitTarget)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help("Sort by \(title.lowercased())")
        .accessibilityLabel("Sort by \(title.lowercased())")
        .accessibilityValue(shown?.spoken ?? "not sorted")
    }
}

extension SongSort {
    var pointsUp: Bool { (key == .title) != isReversed }

    var spoken: String {
        switch key {
        case .title: isReversed ? "Z to A" : "A to Z"
        case .length: isReversed ? "shortest first" : "longest first"
        case .leaked: isReversed ? "oldest first" : "newest first"
        }
    }
}
#endif
