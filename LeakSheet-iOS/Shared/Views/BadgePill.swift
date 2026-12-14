import SwiftUI

struct BadgePill: View {
    let text: String
    let variant: BadgeVariant

    var accessibilityPrefix: String? = nil
    var prominent: Bool = false

    var body: some View {
        Text(text.count > 40 ? text.prefix(39) + "…" : text)
            .font(prominent ? .footnote.weight(.semibold) : .caption2.weight(.semibold))
            .foregroundStyle(variant.color)
            .padding(.horizontal, prominent ? 10 : 7)
            .padding(.vertical, prominent ? 5 : 3)
            .background {
                Capsule()
                    .fill(Color.lsBackground)
                    .overlay { Capsule().fill(variant.background) }
            }
            .clipShape(Capsule())
            .fixedSize()
            .accessibilityLabel(accessibilityPrefix.map { "\($0): \(text)" } ?? text)
    }
}

struct DedupedBadgePills: View {
    let quality: String?
    let availability: String?
    var trailing: String? = nil

    var body: some View {
        FlowLayout(spacing: 5) {
            if let primary = BadgeLogic.primaryPill(quality: quality, availability: availability) {
                BadgePill(
                    text: primary.text,
                    variant: primary.isQuality
                        ? qualityVariant(primary.text)
                        : availabilityVariant(primary.text),
                    accessibilityPrefix: primary.isQuality ? "Quality" : "Availability"
                )
            }
            if let avail = BadgeLogic.availabilityPill(quality: quality, availability: availability) {
                BadgePill(
                    text: avail.text,
                    variant: availabilityVariant(avail.text),
                    accessibilityPrefix: "Availability"
                )
            }
            if let trailing {
                Text(trailing)
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .fixedSize()
            }
        }
    }
}

struct ArtworkPlaceholder: View {
    var cornerRadius: CGFloat = 6

    var body: some View {
        RoundedRectangle(cornerRadius: cornerRadius)
            .fill(Color.lsCard)
            .overlay {
                Image(systemName: "music.note")
                    .foregroundStyle(.secondary)
            }
    }
}
