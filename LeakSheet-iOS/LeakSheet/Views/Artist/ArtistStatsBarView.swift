import SwiftUI

struct ArtistStatsBarView: View {
    let stats: ArtistViewModel.Stats
    var unit: String = "tracks"
    var onTap: (() -> Void)? = nil

    var body: some View {
        Button { onTap?() } label: {
            HStack(spacing: 6) {
                FlowLayout(spacing: 12) {
                    if unit != "tracks" {
                        StatText(value: stats.total, label: unit, color: .primary)
                    }
                    StatText(value: stats.available, label: "available", color: .badgeCD)
                    StatText(value: stats.snippets, label: "snippets", color: .badgeSnippet)
                    StatText(value: stats.fullHQ, label: "full HQ", color: .badgeFull)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                if onTap != nil {
                    Image(systemName: "chevron.right")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(.tertiary)
                }
            }
            .padding(.horizontal, 16)
            .frame(minHeight: Metrics.hitTarget)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .allowsHitTesting(onTap != nil)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(
            "\(stats.total) \(unit), \(stats.available) available, \(stats.snippets) snippets, \(stats.fullHQ) full HQ"
        )
        .accessibilityHint(onTap == nil ? "" : "Shows the full stats breakdown")
        .accessibilityAddTraits(onTap == nil ? [] : .isButton)
    }
}

private struct StatText: View {
    let value: Int
    let label: String
    let color: Color

    var body: some View {
        Text("\(Text(value.formatted()).foregroundStyle(color).fontWeight(.semibold).monospacedDigit()) \(label)")
            .font(.footnote)
            .foregroundStyle(.secondary)
            .fixedSize()
    }
}
