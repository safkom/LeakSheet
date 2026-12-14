import Foundation

nonisolated struct LibraryArtist: Sendable, Equatable {
    let name: String
    let plays: Int
}

nonisolated enum LibraryMatcher {
    static func normalize(_ name: String) -> String {
        let folded = name.folding(options: [.diacriticInsensitive, .caseInsensitive], locale: nil)
        let key = folded.filter { $0.isLetter || $0.isNumber || $0 == " " }
            .split(separator: " ").joined(separator: " ")
        return key.hasPrefix("the ") ? String(key.dropFirst(4)) : key
    }

    static func searchTitle(_ name: String) -> String {
        var out = ""
        var depth = 0
        for char in name {
            switch char {
            case "(", "[": depth += 1
            case ")", "]": depth = max(0, depth - 1)
            default: if depth == 0 { out.append(char) }
            }
        }
        let title = out.trimmingCharacters(in: .whitespaces)
        return title.isEmpty ? name : title
    }

    static func candidates(_ artistName: String) -> [String] {
        let parts = artistName
            .replacingOccurrences(of: " & ", with: ",")
            .replacingOccurrences(of: " feat. ", with: ",")
            .replacingOccurrences(of: " ft. ", with: ",")
            .replacingOccurrences(of: " x ", with: ",")
            .split(separator: ",").map(String.init)
        return ([artistName] + parts).map(normalize).filter { !$0.isEmpty }
    }

    static func recommend(
        library: [LibraryArtist], trackers: [DiscoveryArtist], aliases: [String: [String]] = [:]
    ) -> [DiscoveryArtist] {
        var plays: [String: Int] = [:]
        for artist in library {
            let keys = candidates(artist.name) + (aliases[artist.name] ?? []).map(normalize)
            for key in keys where !key.isEmpty { plays[key, default: 0] += artist.plays }
        }
        let hits = trackers.compactMap { tracker -> (DiscoveryArtist, Int)? in
            plays[normalize(tracker.name)].map { (tracker, $0) }
        }
        return hits.sorted { $0.1 > $1.1 }.map(\.0)
    }

    static func unmatched(library: [LibraryArtist], trackers: [DiscoveryArtist], limit: Int) -> [LibraryArtist] {
        let trackerKeys = Set(trackers.map { normalize($0.name) })
        return library
            .filter { $0.plays > 0 && trackerKeys.isDisjoint(with: candidates($0.name)) }
            .sorted { $0.plays > $1.plays }
            .prefix(limit).map { $0 }
    }
}
