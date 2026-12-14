import SwiftUI

struct ScrubberSlider: View {
    @Environment(PlayerViewModel.self) private var player
    var tint: Color = .lsAccent
    var compact = false

    private static let accessibilityStep: TimeInterval = 15

    var body: some View {
        @Bindable var player = player
        Slider(
            value: $player.scrubPosition,
            in: 0...(player.duration > 0 ? player.duration : 1),
            onEditingChanged: { editing in
                player.seeking = editing
                if !editing {
                    player.seekTo(player.seekValue)
                }
            }
        )
        .tint(tint)
        .sliderThumbVisibility(compact ? .hidden : .automatic)
        .accessibilityLabel("Playback position")
        .accessibilityValue("\(Self.spoken(player.displayTime)) of \(Self.spoken(player.duration))")
        .accessibilityAdjustableAction { direction in
            guard player.duration > 0 else { return }
            let step = direction == .increment ? Self.accessibilityStep : -Self.accessibilityStep
            player.seekTo(min(max(player.currentTime + step, 0), player.duration))
        }
    }

    private static func spoken(_ seconds: TimeInterval) -> String {
        guard seconds.isFinite, seconds > 0 else { return "0 seconds" }
        return Duration.seconds(seconds.rounded())
            .formatted(.units(allowed: [.hours, .minutes, .seconds], width: .wide))
    }
}

struct PlaybackElapsedText: View {
    @Environment(PlayerViewModel.self) private var player

    var body: some View {
        Text(Format.time(player.displayTime))
            .font(.caption2.monospacedDigit())
            .foregroundStyle(.secondary)
            .accessibilityHidden(true)
    }
}
