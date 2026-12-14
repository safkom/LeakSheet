import Foundation

nonisolated enum CreditNames {
    private static let prefixes = ["prod. by", "prod.", "feat.", "ft."]
    private static let placeholder = "???"

    static func split(_ raw: String?) -> [String] {
        guard let raw, !raw.isEmpty else { return [] }
        var parts = raw.split(whereSeparator: { ",&+/;".contains($0) }).map(String.init)
        parts = parts.flatMap { splitOn($0, separator: " x ") }
        return parts.compactMap { part in
            let name = stripPrefixes(part)
            return name.isEmpty || name == placeholder ? nil : name
        }
    }

    static func key(_ name: String) -> String {
        Song.nameKey(name)
    }

    private static func splitOn(_ text: String, separator: String) -> [String] {
        var out: [String] = []
        var rest = Substring(text)
        while let range = rest.range(of: separator, options: .caseInsensitive) {
            out.append(String(rest[..<range.lowerBound]))
            rest = rest[range.upperBound...]
        }
        out.append(String(rest))
        return out
    }

    private static func stripPrefixes(_ part: String) -> String {
        var name = part.trimmingCharacters(in: .whitespacesAndNewlines)
        var stripped = true
        while stripped {
            stripped = false
            for prefix in prefixes {
                if let range = name.range(of: prefix, options: [.anchored, .caseInsensitive]) {
                    name = String(name[range.upperBound...]).trimmingCharacters(in: .whitespacesAndNewlines)
                    stripped = true
                }
            }
        }
        return name
    }
}
