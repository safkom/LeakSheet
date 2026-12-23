import SwiftUI

nonisolated enum Format {
    static func time(_ seconds: TimeInterval) -> String {
        guard seconds.isFinite && seconds >= 0 else { return "0:00" }
        let mins = Int(seconds) / 60
        let secs = Int(seconds) % 60
        return "\(mins):\(String(format: "%02d", secs))"
    }

    static func count(_ value: Int, _ singular: String) -> String {
        "\(value.formatted()) \(singular)\(value == 1 ? "" : "s")"
    }

    static func entries(_ value: Int) -> String {
        "\(value.formatted()) \(value == 1 ? "entry" : "entries")"
    }

    static func shortHost(_ urlString: String) -> String {
        guard let url = URL(string: urlString), let host = url.host else { return urlString }
        return host.hasPrefix("www.") ? String(host.dropFirst(4)) : host
    }

    static func initials(_ name: String) -> String {
        name.split(separator: " ")
            .prefix(2)
            .compactMap { $0.first.map { String($0).uppercased() } }
            .joined()
    }
}

extension String {
    var slugified: String {
        lowercased()
            .replacingOccurrences(of: " ", with: "-")
            .filter { $0.isLetter || $0.isNumber || $0 == "-" }
    }
}

enum CreditType: String {
    case featuring, producers, collaboration, refs, director, engineer, creditedArtists

    private static let featuringColor = Color.tone(
        hue: 200 / 360,
        saturation: 0.60,
        brightness: 0.78,
        lightBrightness: 0.46
    )
    private static let producersColor = Color.tone(
        hue: 280 / 360,
        saturation: 0.50,
        brightness: 0.87,
        lightBrightness: 0.46
    )
    private static let collaborationColor = Color.tone(
        hue: 160 / 360,
        saturation: 0.50,
        brightness: 0.72,
        lightBrightness: 0.38
    )
    private static let refsColor = Color.tone(hue: 30 / 360, saturation: 0.60, brightness: 0.78, lightBrightness: 0.44)
    private static let directorColor = Color.tone(
        hue: 250 / 360,
        saturation: 0.45,
        brightness: 0.90,
        lightBrightness: 0.48
    )
    private static let creditedArtistsColor = Color.tone(
        hue: 340 / 360,
        saturation: 0.50,
        brightness: 0.84,
        lightBrightness: 0.46
    )

    var color: Color {
        switch self {
        case .featuring: Self.featuringColor
        case .producers: Self.producersColor
        case .collaboration: Self.collaborationColor
        case .refs: Self.refsColor
        case .director: Self.directorColor
        case .engineer: Self.directorColor
        case .creditedArtists: Self.creditedArtistsColor
        }
    }

    var label: String {
        switch self {
        case .featuring: "feat."
        case .producers: "prod."
        case .collaboration: "with"
        case .refs: "ref."
        case .director: "dir."
        case .engineer: "eng."
        case .creditedArtists: "artist"
        }
    }

    var accessibilityLabel: String {
        switch self {
        case .featuring: "Featuring"
        case .producers: "Produced by"
        case .collaboration: "With"
        case .refs: "Reference by"
        case .director: "Directed by"
        case .engineer: "Engineered by"
        case .creditedArtists: "Artist"
        }
    }
}
