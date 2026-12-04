import Foundation

/// A tracker cell as the rows and the detail sheet show it: DECISIONS.md::DisplayValue.swift::known.
nonisolated enum DisplayValue {
    private static let missing: Set<String> = ["n/a", "?:??"]

    /// The trimmed text, or nil for a blank cell or a "not available" marker.
    static func known(_ raw: String?) -> String? {
        guard let text = raw?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty,
              !missing.contains(text.lowercased())
        else { return nil }
        return text
    }

    /// `known`, with line breaks folded so a multi-line "O: … C: …" fits a one-line detail.
    static func line(_ raw: String?) -> String? {
        known(raw)?.split(whereSeparator: \.isNewline)
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty }
            .joined(separator: "; ")
    }
}
