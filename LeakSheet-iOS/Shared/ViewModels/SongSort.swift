import Foundation

nonisolated struct SongSort: Equatable, Sendable {
    enum Key: CaseIterable, Sendable {
        case title, length, leaked
    }

    var key: Key
    var isReversed = false

    static let newest = SongSort(key: .leaked)

    static func afterClick(on key: Key, showing current: SongSort?) -> SongSort? {
        guard let current, current.key == key else { return SongSort(key: key) }
        return current.isReversed ? nil : SongSort(key: key, isReversed: true)
    }

    func order<Item>(
        of items: [Item], title: (Item) -> String, version: (Item) -> SongVersion?
    ) -> [Int] {
        switch key {
        case .title:
            positions(of: items.map(title)) { $0.localizedStandardCompare($1) }
        case .length:
            positions(of: items.map { version($0)?.listedSeconds }, by: Self.highestFirst)
        case .leaked:
            positions(of: items.map { version($0)?.listedDate?.time }, by: Self.highestFirst)
        }
    }

    private static func highestFirst(_ lhs: Double, _ rhs: Double) -> ComparisonResult {
        lhs == rhs ? .orderedSame : lhs > rhs ? .orderedAscending : .orderedDescending
    }

    private func positions<Value>(
        of values: [Value?], by compare: (Value, Value) -> ComparisonResult
    ) -> [Int] {
        let first: ComparisonResult = isReversed ? .orderedDescending : .orderedAscending
        return values.indices.sorted { lhs, rhs in
            switch (values[lhs], values[rhs]) {
            case let (left?, right?):
                let result = compare(left, right)
                return result == .orderedSame ? lhs < rhs : result == first
            case (nil, nil): return lhs < rhs
            case (_?, nil): return true
            case (nil, _?): return false
            }
        }
    }
}

nonisolated struct ListedDate: Equatable, Sendable {
    enum Kind: Sendable {
        case leaked, file, preview
    }

    let kind: Kind
    let raw: String

    var text: String {
        let date = DisplayValue.line(raw) ?? raw
        return switch kind {
        case .leaked: date
        case .file: "file \(date)"
        case .preview: "preview \(date)"
        }
    }

    var time: TimeInterval? {
        let time = ArtistViewModel.parseLeakDate(raw)
        return time == 0 ? nil : time
    }
}

extension SongVersion {
    nonisolated var listedDate: ListedDate? {
        let dates = [(ListedDate.Kind.leaked, leakDate), (.file, fileDate), (.preview, previewDate)]
            .compactMap { kind, raw in DisplayValue.known(raw).map { ListedDate(kind: kind, raw: $0) } }
        return dates.first { $0.time != nil } ?? dates.first
    }

    nonisolated var listedSeconds: TimeInterval? {
        let seconds = AudioEngine.parseDuration(trackLength)
        return seconds > 0 ? seconds : nil
    }
}
