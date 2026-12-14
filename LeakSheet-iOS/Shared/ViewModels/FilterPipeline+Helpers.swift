import Foundation

extension ArtistViewModel {
    // MARK: - Stats

    nonisolated struct Stats: Equatable, Sendable {
        let total: Int
        let available: Int
        let snippets: Int
        let confirmed: Int
        let fullHQ: Int
    }

    nonisolated static func computeTabStats(_ entries: [MiscEntry]) -> Stats {
        tally(entries, available: \.available, quality: \.quality, streamable: \.isStreamable)
    }

    nonisolated static func computeEraStats(_ era: Era) -> Stats {
        tally(
            era.allSongs.lazy.flatMap(\.versions),
            available: \.availableLength,
            quality: \.quality,
            streamable: \.isStreamable
        )
    }

    private nonisolated static func tally<S: Sequence>(
        _ items: S,
        available: (S.Element) -> String?,
        quality: (S.Element) -> String?,
        streamable: (S.Element) -> Bool
    ) -> Stats {
        var total = 0, availableCount = 0, snippets = 0, confirmed = 0, fullHQ = 0
        for item in items {
            total += 1
            let availableKey = (available(item) ?? "").lowercased()
            let qualityKey = (quality(item) ?? "").lowercased()
            let isStreamable = streamable(item)
            if isStreamable { availableCount += 1 }
            if availableKey.contains("snippet") { snippets += 1 }
            if availableKey.contains("confirmed") && !availableKey.contains("unconfirmed") && !isStreamable { confirmed += 1 }
            let isFull = availableKey.contains("full") || availableKey.contains("near full")
                || availableKey.contains("og file")
            let isHQ = qualityKey.contains("hq") || qualityKey.contains("high") || qualityKey.contains("cd")
                || qualityKey.contains("lossless") || qualityKey.contains("og")
            if isFull && isHQ { fullHQ += 1 }
        }
        return Stats(
            total: total, available: availableCount, snippets: snippets,
            confirmed: confirmed, fullHQ: fullHQ
        )
    }

    // MARK: - Private helpers

    nonisolated static func isBestOfVersion(_ version: SongVersion) -> Bool {
        version.badge.flatMap { Badge(rawValue: $0) }?.isBestOf ?? false
    }

    nonisolated static func isWorstOfVersion(_ version: SongVersion) -> Bool {
        version.badge.flatMap { Badge(rawValue: $0) } == .worst
    }

    nonisolated static func isGrailOrWantedVersion(_ version: SongVersion) -> Bool {
        guard let badge = version.badge.flatMap({ Badge(rawValue: $0) }) else { return false }
        return badge == .grail || badge == .wanted
    }

    nonisolated struct SongSearchFields: Sendable {
        let baseName: String
        let altTitles: [String]
        let versionNames: [String]

        init(song: Song) {
            baseName = Song.nameKey(song.baseName)
            var alts: [String] = []
            var names: [String] = []
            for version in song.versions {
                if let altList = version.altTitles { alts.append(contentsOf: altList.map(Song.nameKey)) }
                names.append(Song.nameKey(version.name))
            }
            altTitles = alts
            versionNames = names
        }
    }

    nonisolated static func scoreSong(fields: SongSearchFields, query: String) -> Int {
        if fields.baseName == query { return 100 }
        if fields.altTitles.contains(query) { return 90 }
        if fields.baseName.hasPrefix(query) { return 70 }
        if fields.altTitles.contains(where: { $0.hasPrefix(query) }) { return 60 }
        if fields.baseName.contains(query) { return 40 }
        if fields.versionNames.contains(where: { $0.contains(query) }) { return 20 }
        if fields.altTitles.contains(where: { $0.contains(query) }) { return 20 }
        return 0
    }

    nonisolated static func scoreSong(_ song: Song, query: String) -> Int {
        let baseKey = Song.nameKey(song.baseName)
        var alts: [String] = []
        for version in song.versions {
            if let altTitles = version.altTitles {
                alts.append(contentsOf: altTitles.map(Song.nameKey))
            }
        }
        if baseKey == query { return 100 }
        if alts.contains(query) { return 90 }
        if baseKey.hasPrefix(query) { return 70 }
        if alts.contains(where: { $0.hasPrefix(query) }) { return 60 }
        if baseKey.contains(query) { return 40 }
        if song.versions.contains(where: { Song.nameKey($0.name).contains(query) }) { return 20 }
        if alts.contains(where: { $0.contains(query) }) { return 20 }
        return 0
    }

    nonisolated static func isSnippetLike(available: String?, quality: String?) -> Bool {
        let availableKey = (available ?? "").lowercased()
        let qualityKey = (quality ?? "").lowercased()
        return availableKey.contains("snippet") || availableKey.contains("unavailable")
            || qualityKey.contains("not available")
    }

    nonisolated static func shouldFilterForNoSnippets(_ version: SongVersion) -> Bool {
        isSnippetLike(available: version.availableLength, quality: version.quality)
    }

    // MARK: - Date parsing (cached formatters, safe to call from any thread)

    private nonisolated static let _slashFmt: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "MM/dd/yyyy"
        return formatter
    }()

    private nonisolated static let _isoFmt: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd"
        return formatter
    }()

    private nonisolated static let _monthYearFmt: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "MMMM yyyy"
        return formatter
    }()

    private nonisolated static let _yearFmt: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy"
        return formatter
    }()

    private nonisolated static let _abbrevMonthDayFmt: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "MMM d, yyyy"
        return formatter
    }()

    private nonisolated static let _fullMonthDayFmt: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "MMMM d, yyyy"
        return formatter
    }()

    private nonisolated static let _abbrevMonthYearFmt: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "MMM yyyy"
        return formatter
    }()

    private nonisolated static let _dayFirstFmt: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "d MMM yyyy"
        return formatter
    }()

    private nonisolated static let _iso8601Fmt: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd'T'HH:mm:ssXXXXX"
        return formatter
    }()

    private nonisolated static let _shortYearSlashFmt: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "M/d/yy"
        return formatter
    }()

    nonisolated static func normalizedDate(_ raw: String) -> String {
        var text = raw.trimmingCharacters(in: .whitespaces)
        text = text.replacing(/(\d{1,2})(?:st|nd|rd|th)\b/) { String($0.output.1) }
        text = text.replacing(/\b(Sept)\b\.?/.ignoresCase()) { _ in "Sep" }
        text = text.replacing(/\b([A-Za-z]{3})\.(?=\s)/) { String($0.output.1) }
        text = text.replacing(/^([A-Za-z]+) (\d{1,2}) (\d{4})$/) { "\($0.output.1) \($0.output.2), \($0.output.3)" }
        text = text.replacing(/^(\d{1,2}) ([A-Za-z]{4,}) (\d{4})$/) {
            "\($0.output.1) \($0.output.2.prefix(3)) \($0.output.3)"
        }
        return text
    }

    nonisolated static func parseLeakDate(_ raw: String) -> TimeInterval {
        let dateStr = leadingDate(raw)
        if let time = exactDate(dateStr) { return time }
        let normalized = normalizedDate(dateStr)
        if normalized != dateStr, let time = exactDate(normalized) { return time }
        if let match = dateStr.firstMatch(of: /(\d{4})/),
           let date = _yearFmt.date(from: String(match.output.1)) {
            return date.timeIntervalSince1970
        }
        return 0
    }

    nonisolated static func leadingDate(_ raw: String) -> String {
        let lines = raw.split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespaces) }
        let line = lines.first { $0.hasPrefix("O:") } ?? lines.first ?? ""
        var text = line.replacing(/^[OC]:\s*/, with: "")
        text = text.replacing(/^(?:[<>~≈]+|(?i:circa|ca?\.))\s*/, with: "")
        text = text.trimmingCharacters(in: CharacterSet(charactersIn: "?*").union(.whitespaces))
        text = text.replacing(/^([A-Za-z]{3,9}\.?),\s*(\d{4})$/) { "\($0.output.1) \($0.output.2)" }
        return text.replacing(
            /^([A-Za-z]{3,9}\.?\s+\d{1,2})(?:st|nd|rd|th)?\s*(?:[\/&–—-]|and)\s*\d{1,2}(?:st|nd|rd|th)?(,?\s*\d{4})$/
        ) { "\($0.output.1)\($0.output.2)" }
    }

    private nonisolated static func exactDate(_ dateStr: String) -> TimeInterval? {
        if dateStr.wholeMatch(of: /\d{1,2}\/\d{1,2}\/\d{2}/) != nil {
            return _shortYearSlashFmt.date(from: dateStr)?.timeIntervalSince1970
        }
        if let date = _abbrevMonthDayFmt.date(from: dateStr) { return date.timeIntervalSince1970 }
        if let date = _slashFmt.date(from: dateStr) { return date.timeIntervalSince1970 }
        if let date = _isoFmt.date(from: dateStr) { return date.timeIntervalSince1970 }
        if let date = _iso8601Fmt.date(from: dateStr) { return date.timeIntervalSince1970 }
        if let date = _dayFirstFmt.date(from: dateStr) { return date.timeIntervalSince1970 }
        if let date = _fullMonthDayFmt.date(from: dateStr) { return date.timeIntervalSince1970 }
        if let date = _monthYearFmt.date(from: dateStr) { return date.timeIntervalSince1970 }
        if let date = _abbrevMonthYearFmt.date(from: dateStr) { return date.timeIntervalSince1970 }
        return nil
    }
}
