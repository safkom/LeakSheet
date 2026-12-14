import Foundation

nonisolated enum MiscLinkKind: Sendable, Equatable {
    case stream
    case image
    case video
    case embed
    case archive
    case link

    var systemImage: String {
        switch self {
        case .stream: return "play.circle"
        case .image: return "photo"
        case .video: return "film"
        case .embed: return "play.rectangle"
        case .archive: return "archivebox"
        case .link: return "arrow.up.right.square"
        }
    }
}

nonisolated struct MiscLink: Identifiable, Sendable, Equatable {
    let url: String
    let kind: MiscLinkKind
    let label: String

    var id: String { url }
}

nonisolated enum MiscLinkClassifier {
    private static let imageExtensions: Set<String> = ["jpg", "jpeg", "png", "gif", "webp", "bmp", "heic"]
    private static let archiveExtensions: Set<String> = ["zip", "rar", "7z", "tar", "gz"]
    private static let videoExtensions: Set<String> = ["mp4", "mov", "m4v", "webm", "mkv", "avi"]

    private static let embedHosts: Set<String> = [
        "youtube.com", "m.youtube.com", "youtu.be", "vimeo.com",
        "soundcloud.com", "m.soundcloud.com", "on.soundcloud.com"
    ]
    private static let archiveHosts: Set<String> = [
        "mega.nz", "mediafire.com", "drive.google.com"
    ]
    private static let imageHosts: Set<String> = [
        "i.imgur.com", "i.ibb.co", "i.postimg.cc"
    ]

    static func classify(_ urlString: String) -> MiscLinkKind {
        guard let url = URL(string: urlString), let host = normalizedHost(url) else { return .link }
        let ext = url.pathExtension.lowercased()

        if videoExtensions.contains(ext) { return .video }
        if StreamResolver.isStreamableURL(urlString) { return .stream }
        if archiveExtensions.contains(ext) || archiveHosts.contains(host) { return .archive }
        if embedHosts.contains(host) { return .embed }
        if imageExtensions.contains(ext) || imageHosts.contains(host) { return .image }
        return .link
    }

    static func label(for urlString: String) -> String {
        guard let url = URL(string: urlString), let host = normalizedHost(url) else { return "Link" }
        return hostLabels[host] ?? host
    }

    private static let hostLabels: [String: String] = [
        "youtube.com": "YouTube", "m.youtube.com": "YouTube", "youtu.be": "YouTube",
        "vimeo.com": "Vimeo",
        "soundcloud.com": "SoundCloud", "m.soundcloud.com": "SoundCloud", "on.soundcloud.com": "SoundCloud",
        "drive.google.com": "Google Drive",
        "mega.nz": "Mega",
        "mediafire.com": "MediaFire",
        "archive.org": "Archive", "web.archive.org": "Archive",
        "instagram.com": "Instagram",
        "twitter.com": "Twitter/X", "x.com": "Twitter/X"
    ]

    static func thumbnailURL(for urlString: String, kind: MiscLinkKind) -> String? {
        switch kind {
        case .image:
            return urlString
        case .embed:
            guard let id = youTubeVideoID(from: urlString) else { return nil }
            return "https://img.youtube.com/vi/\(id)/hqdefault.jpg"
        case .stream, .video, .archive, .link:
            return nil
        }
    }

    static func embedURL(for urlString: String) -> URL? {
        guard let url = URL(string: urlString), let host = normalizedHost(url) else { return nil }
        if let id = youTubeVideoID(from: urlString) {
            return URL(string: "https://www.youtube.com/embed/\(id)?playsinline=1")
        }
        if host == "vimeo.com" {
            if let id = URLComponents(string: urlString)?.path.split(separator: "/").first,
               id.allSatisfy(\.isNumber) {
                return URL(string: "https://player.vimeo.com/video/\(id)")
            }
            return nil
        }
        if host == "soundcloud.com" || host == "m.soundcloud.com" || host == "on.soundcloud.com" {
            guard let encoded = urlString.addingPercentEncoding(withAllowedCharacters: .alphanumerics) else {
                return nil
            }
            return URL(string: "https://w.soundcloud.com/player/?url=\(encoded)&auto_play=false")
        }
        return nil
    }

    private static func normalizedHost(_ url: URL) -> String? {
        guard let scheme = url.scheme?.lowercased(), scheme == "http" || scheme == "https",
              var host = url.host?.lowercased() else { return nil }
        if host.hasPrefix("www.") { host.removeFirst(4) }
        return host
    }

    private static func youTubeVideoID(from urlString: String) -> String? {
        guard let id = rawYouTubeVideoID(from: urlString),
              (6...20).contains(id.utf8.count),
              id.utf8.allSatisfy({ $0 < 128 && (Character(UnicodeScalar($0)).isLetter
                  || Character(UnicodeScalar($0)).isNumber || $0 == UInt8(ascii: "_") || $0 == UInt8(ascii: "-")) })
        else { return nil }
        return id
    }

    private static func rawYouTubeVideoID(from urlString: String) -> String? {
        guard let components = URLComponents(string: urlString),
              let host = normalizedHost(URL(string: urlString) ?? URL(fileURLWithPath: "/"))
        else { return nil }
        if host == "youtu.be" {
            return components.path.split(separator: "/").first.map(String.init)
        }
        if host == "youtube.com" || host == "m.youtube.com" {
            if let videoID = components.queryItems?.first(where: { $0.name == "v" })?.value { return videoID }
            let parts = components.path.split(separator: "/")
            if parts.count >= 2, ["embed", "shorts"].contains(parts[0]) {
                return String(parts[1])
            }
        }
        return nil
    }
}
