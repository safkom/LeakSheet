import Foundation

enum StreamResolver {
    nonisolated enum Target: Equatable, Sendable {
        case pillows(id: String)
        case imgur(id: String)
        case froste(hash: String)
        case kraken
        case pixeldrain(id: String)
        case gdrive
    }

    private nonisolated static func isIDChar(_ char: Character, allowsSeparators: Bool) -> Bool {
        char.isASCII && (char.isLetter || char.isNumber || (allowsSeparators && (char == "_" || char == "-")))
    }

    private nonisolated static func isID(_ text: String, allowsSeparators: Bool = true) -> Bool {
        !text.isEmpty && text.allSatisfy { isIDChar($0, allowsSeparators: allowsSeparators) }
    }

    private nonisolated static func idPrefix(_ text: String, allowsSeparators: Bool = true) -> Substring {
        text.prefix { isIDChar($0, allowsSeparators: allowsSeparators) }
    }

    private nonisolated static func hasLineBreakOrTab(_ text: String) -> Bool {
        text.unicodeScalars.contains { $0 == "\t" || $0 == "\r" || $0 == "\n" }
    }

    private nonisolated static func isHex(_ text: String) -> Bool {
        !text.isEmpty && text.allSatisfy { $0.isASCII && $0.isHexDigit }
    }

    private nonisolated static func hasPlainAuthority(_ link: String) -> Bool {
        guard let sep = link.range(of: "://") else { return false }
        return link[sep.upperBound...].prefix { !"/?#".contains($0) }
            .allSatisfy { $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "." || $0 == "-") }
    }

    private nonisolated static let googleWrapperKeys: Set<String> = [
        "sa", "source", "ust", "usg", "ved"
    ]

    nonisolated static func canonical(_ link: String) -> String {
        guard let marker = link.range(of: "&sa=") else { return link }
        let tail = link[marker.lowerBound...].dropFirst()
        let keys = tail.split(separator: "&").compactMap {
            $0.split(separator: "=", maxSplits: 1).first.map(String.init)
        }
        guard !keys.isEmpty, keys.allSatisfy(googleWrapperKeys.contains) else { return link }
        return String(link[..<marker.lowerBound])
    }

    nonisolated static func target(for rawLink: String) -> Target? {
        let link = canonical(rawLink)
        guard hasPlainAuthority(link), let comps = URLComponents(string: link),
              let scheme = comps.scheme?.lowercased(), scheme == "http" || scheme == "https",
              var host = comps.host?.lowercased()
        else { return nil }
        let hasWWW = host.hasPrefix("www.")
        if hasWWW { host = String(host.dropFirst(4)) }

        let path = comps.percentEncodedPath.split(
            separator: "/",
            omittingEmptySubsequences: false
        ).dropFirst().map(String.init)
        return hostResolvers[host]?(LinkParts(path: path, comps: comps, hasWWW: hasWWW, rawLink: rawLink))
    }

    private nonisolated struct LinkParts: Sendable {
        let path: [String]
        let comps: URLComponents
        let hasWWW: Bool
        let rawLink: String

        func id(after segment: String, allowsSeparators: Bool = true) -> String {
            guard path.count >= 2, path[0].lowercased() == segment else { return "" }
            return String(StreamResolver.idPrefix(path[1], allowsSeparators: allowsSeparators))
        }
    }

    private nonisolated static let hostResolvers: [String: @Sendable (LinkParts) -> Target?] = {
        let pillows: @Sendable (LinkParts) -> Target? = { link in
            let id = link.id(after: "f")
            return id.isEmpty ? nil : .pillows(id: id)
        }
        let imgur: @Sendable (LinkParts) -> Target? = { link in
            let id = link.id(after: "f")
            return id.isEmpty ? nil : .imgur(id: id)
        }
        return [
            "pillows.su": pillows, "pillowcase.su": pillows, "plwcse.top": pillows,
            "imgur.gg": imgur, "temp.imgur.gg": imgur,
            "music.froste.lol": froste,
            "krakenfiles.com": kraken,
            "pixeldrain.com": { link in
                let id = link.id(after: "u", allowsSeparators: false)
                return id.isEmpty ? nil : .pixeldrain(id: id)
            },
            "drive.google.com": gdrive
        ]
    }()

    private nonisolated static func froste(_ link: LinkParts) -> Target? {
        guard !link.hasWWW else { return nil }
        let hash = link.id(after: "song", allowsSeparators: false)
        return isHex(hash) ? .froste(hash: hash) : nil
    }

    private nonisolated static func kraken(_ link: LinkParts) -> Target? {
        let path = link.path
        guard path.count >= 3, path[0].lowercased() == "view",
              isID(path[1]), path[2].lowercased().hasPrefix("file.html") else { return nil }
        return .kraken
    }

    private nonisolated static func gdrive(_ link: LinkParts) -> Target? {
        let path = link.path
        if path.count >= 3, path[0].lowercased() == "file", path[1].lowercased() == "d",
           !idPrefix(path[2]).isEmpty {
            return .gdrive
        }
        guard !hasLineBreakOrTab(link.rawLink),
              ["/open", "/uc"].contains(link.comps.percentEncodedPath.lowercased()),
              let id = link.comps.queryItems?.first(where: { $0.name == "id" && $0.value?.isEmpty == false })?.value
        else { return nil }
        return isID(id) ? .gdrive : nil
    }

    nonisolated static func provider(for link: String) -> String? {
        switch target(for: link) {
        case .pillows: return "pillows"
        case .imgur: return "imgur"
        case .froste: return "froste"
        case .kraken: return "kraken"
        case .pixeldrain: return "pixeldrain"
        case .gdrive: return "gdrive"
        case nil: return nil
        }
    }

    nonisolated static func isStreamableURL(_ url: String) -> Bool {
        target(for: url) != nil
    }

    nonisolated static func streamURL(for originalLink: String) -> URL? {
        let link = canonical(originalLink)
        guard isStreamableURL(link),
              let encoded = link.addingPercentEncoding(withAllowedCharacters: .leakSheetURLValue)
        else { return nil }
        return URL(string: "\(APIClient.baseURL)/stream?url=\(encoded)")
    }

    nonisolated static func originalQualityURL(for originalLink: String) -> URL? {
        switch target(for: canonical(originalLink)) {
        case .pillows(let id):
            return URL(string: "https://api.pillows.su/api/download/\(id)")

        case .froste:
            return streamURL(for: originalLink)

        case .imgur:
            return streamURL(for: originalLink)

        case .kraken:
            return streamURL(for: originalLink)

        case .pixeldrain(let id):
            return URL(string: "https://pixeldrain.com/api/file/\(id)?download")

        case .gdrive:
            return streamURL(for: originalLink)

        case nil:
            return nil
        }
    }
}

extension CharacterSet {
    nonisolated static let leakSheetURLValue = CharacterSet(
        charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
    )
}
