import Foundation

nonisolated enum BadgeLogic {
    struct Pill: Equatable {
        let text: String
        let isQuality: Bool
    }

    static let informativeAvailability: Set<String> = [
        "og file", "og files", "full", "tagged", "stem", "stem bounce",
        "stem bounces", "beat only", "partial", "snippet", "confirmed",
        "unavailable"
    ]

    private static func norm(_ text: String?) -> String {
        (text ?? "").trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    }

    private static func trimmed(_ text: String?) -> String {
        (text ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    }

    static func primaryPill(quality: String?, availability: String?) -> Pill? {
        let qual = norm(quality)
        let avail = norm(availability)
        if qual.isEmpty || qual == "not available" || qual == "n/a" {
            guard !avail.isEmpty, avail != "n/a" else { return nil }
            return Pill(text: trimmed(availability), isQuality: false)
        }
        return Pill(text: trimmed(quality), isQuality: true)
    }

    static func availabilityPill(quality: String?, availability: String?) -> Pill? {
        let avail = norm(availability)
        guard !avail.isEmpty, avail != "n/a", avail != "not available" else { return nil }
        let qual = norm(quality)
        guard !qual.isEmpty, qual != "not available", qual != "n/a" else { return nil }
        guard avail != qual, informativeAvailability.contains(avail) else { return nil }
        return Pill(text: trimmed(availability), isQuality: false)
    }
}

// MARK: - Glossary

extension BadgeLogic {
    struct Term: Identifiable, Sendable {
        let name: String
        let detail: String
        var id: String { name }
    }

    struct BadgeTerm: Identifiable, Sendable {
        let badge: Badge
        let detail: String
        var name: String { badge.label }
        var emoji: String { badge.emoji }
        var id: String { badge.rawValue }
    }

    static let qualityGlossary: [Term] = [
        .init(name: "Lossless", detail: "Uncompressed studio quality (FLAC/WAV)."),
        .init(name: "CD Quality", detail: "Lossy but high-fidelity, ~320 kbps."),
        .init(name: "High Quality", detail: "Good lossy quality."),
        .init(name: "Recording", detail: "Captured from a playback, not a source file."),
        .init(name: "Low Quality", detail: "Compressed or degraded audio."),
        .init(name: "Not Available", detail: "No file is circulating.")
    ]

    static let availabilityGlossary: [Term] = [
        .init(name: "OG File", detail: "The original leaked file, untouched."),
        .init(name: "Full", detail: "The complete track is out."),
        .init(name: "Tagged", detail: "Full, but watermarked with producer/DJ tags."),
        .init(name: "Partial", detail: "Only part of the track circulates."),
        .init(name: "Snippet", detail: "A short clip only."),
        .init(name: "Stem Bounce", detail: "Rendered from the individual track stems."),
        .init(name: "Beat Only", detail: "Instrumental / beat, no vocals."),
        .init(name: "Confirmed", detail: "Known to exist, but not circulating."),
        .init(name: "Rumored", detail: "Reported to exist — unverified."),
        .init(name: "Conflicting Sources", detail: "Sources disagree on the details."),
        .init(name: "Unavailable", detail: "Not obtainable.")
    ]

    static let badgeGlossary: [BadgeTerm] = [
        .init(badge: .best, detail: "A standout track."),
        .init(badge: .special, detail: "Notable or highlighted."),
        .init(badge: .grail, detail: "A highly sought-after holy grail."),
        .init(badge: .wanted, detail: "Actively wanted by the community."),
        .init(badge: .worst, detail: "Widely disliked."),
        .init(badge: .aiGenerated, detail: "AI-generated — not an authentic leak.")
    ]
}
