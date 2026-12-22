import SwiftUI

struct SongFilterBar: View {
    let viewModel: ArtistViewModel

    private static let labels: [(filter: SongFilter, text: String)] = [
        (.all, "All"), (.bestOf, "Best Of"), (.recent, "Recent"), (.recentBest, "Recent + Best")
    ]

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 6) {
                ForEach(Self.labels, id: \.filter) { filter, text in
                    SongFilterChip(label: text, isOn: viewModel.songFilter == filter) {
                        viewModel.show(filter)
                        filter.remember()
                    }
                }
            }
            .padding(.horizontal, 16)
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Song filters")
    }
}

private struct SongFilterChip: View {
    let label: String
    let isOn: Bool
    let action: () -> Void

    @Environment(\.colorScheme) private var colorScheme

    var body: some View {
        Button(action: action) {
            Text(label)
                .font(.subheadline.weight(.medium))
                .lineLimit(1)
                .fixedSize()
                .padding(.horizontal, 12)
                .frame(minHeight: 32)
                .foregroundStyle(isOn ? Color.preferredText(on: .lsAccent, in: colorScheme) : Color.secondary)
                .background(isOn ? Color.lsAccent : Color.lsCard, in: Capsule())
                .overlay { Capsule().stroke(Color.lsBorder, lineWidth: isOn ? 0 : 1) }
                .frame(minHeight: Metrics.hitTarget)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(isOn ? [.isSelected] : [])
    }
}
