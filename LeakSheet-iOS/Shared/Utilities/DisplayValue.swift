import Foundation

nonisolated enum DisplayValue {
    private static let missing: Set<String> = ["n/a", "?:??"]

    static func known(_ raw: String?) -> String? {
        guard let text = raw?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty,
              !missing.contains(text.lowercased())
        else { return nil }
        return text
    }

    static func line(_ raw: String?) -> String? {
        known(raw)?.split(whereSeparator: \.isNewline)
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty }
            .joined(separator: "; ")
    }
}
