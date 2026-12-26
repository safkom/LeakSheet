import SwiftUI

struct PlayingTrackInfo: View {
    @Environment(PlayerViewModel.self) private var player

    var body: some View {
        VStack(spacing: 4) {
            Text("\(player.currentTrack?.name ?? "Not Playing")\(versionTag)")
                .font(.title3.weight(.semibold))
                .foregroundStyle(.primary)
                .lineLimit(2)
                .multilineTextAlignment(.center)

            Text(player.eraName.isEmpty ? player.artistName : "\(player.artistName) — \(player.eraName)")
                .font(.subheadline)
                .foregroundStyle(.primary.opacity(0.75))
                .lineLimit(1)

            qualityRow

            if !player.error.isEmpty {
                Text(player.error)
                    .font(.caption)
                    .foregroundStyle(Color.lsError)
                    .multilineTextAlignment(.center)
                if player.currentTrack != nil {
                    Button("Try Again") { player.retryCurrent() }
                    .font(.caption.weight(.semibold))
                    .buttonStyle(.glass)
                }
            }
        }
    }

    private var versionTag: Text {
        guard let tag = player.currentTrack?.versionTag else { return Text(verbatim: "") }
        return Text(verbatim: " [\(tag)]").foregroundStyle(.primary.opacity(0.75))
    }

    @ViewBuilder
    private var qualityRow: some View {
        if let track = player.currentTrack {
            HStack(spacing: 4) {
                BadgeRowView(version: track)
                if let format = player.streamFormat?.badge(for: track.id) {
                    Text(format)
                        .font(.caption2.weight(.medium))
                        .foregroundStyle(.primary.opacity(0.75))
                        .lineLimit(1)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 2)
                        .overlay { Capsule().stroke(Color.lsBorder, lineWidth: 1) }
                        .accessibilityLabel("Audio format: \(format)")
                }
            }
        }
    }
}
