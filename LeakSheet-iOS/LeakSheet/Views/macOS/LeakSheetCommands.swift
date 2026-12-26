#if os(macOS)
import SwiftUI

struct LeakSheetCommands: Commands {
    private static let skipInterval: TimeInterval = 15

    @State private var player = PlayerViewModel.shared
    @State private var uiState = MacUIState.shared
    @Environment(\.openWindow) private var openWindow

    var body: some Commands {
        CommandMenu("Playback") {
            Button(player.isPlaying ? "Pause" : "Play") {
                player.togglePlay()
            }
            .keyboardShortcut("p", modifiers: [.option, .command])
            .disabled(player.currentTrack == nil)

            Divider()

            Button("Next Track") { player.playNext() }
                .keyboardShortcut(.rightArrow, modifiers: [.option, .command])
                .disabled(player.currentTrack == nil)

            Button("Previous Track") { player.playPrevious() }
                .keyboardShortcut(.leftArrow, modifiers: [.option, .command])
                .disabled(player.currentTrack == nil)

            Divider()

            Button("Skip Forward") {
                player.seekTo(min(player.currentTime + Self.skipInterval, player.duration))
            }
            .keyboardShortcut(.rightArrow, modifiers: [.shift, .option, .command])
            .disabled(player.currentTrack == nil || player.duration <= 0)

            Button("Skip Back") {
                player.seekTo(max(player.currentTime - Self.skipInterval, 0))
            }
            .keyboardShortcut(.leftArrow, modifiers: [.shift, .option, .command])
            .disabled(player.currentTrack == nil || player.duration <= 0)
        }

        CommandMenu("Go") {
            Button("Browse") { uiState.selection = .browse; openWindow(id: "main") }
                .keyboardShortcut("1", modifiers: .command)
            Button("Favourites") { uiState.selection = .favourites; openWindow(id: "main") }
                .keyboardShortcut("2", modifiers: .command)
        }

        CommandGroup(replacing: .help) {}

        CommandMenu("Tracker") {
            Button("Refresh Tracker") { uiState.refreshToken += 1 }
                .keyboardShortcut("r", modifiers: .command)
                .disabled(uiState.selectedSlug == nil)

            Button("Paste Tracker URL") {
                guard let pasted = Pasteboard.string?
                    .trimmingCharacters(in: .whitespacesAndNewlines),
                    !pasted.isEmpty
                else { return }
                uiState.pastedURL = pasted
            }
            .keyboardShortcut("v", modifiers: [.shift, .command])
        }

        CommandGroup(replacing: .textEditing) {
            Button("Find") {
                uiState.focusSearchToken += 1
                openWindow(id: "main")
            }
            .keyboardShortcut("f", modifiers: .command)
        }

        CommandGroup(after: .toolbar) {
            Button(uiState.isPanelVisible ? "Hide Panel" : "Show Panel") {
                uiState.togglePanel(hasTrack: player.currentTrack != nil)
                openWindow(id: "main")
            }
            .keyboardShortcut("i", modifiers: [.control, .command])

            Button(uiState.isShowing(.details) ? "Hide Song Details" : "Show Song Details") {
                uiState.toggle(.details)
                openWindow(id: "main")
            }
            .keyboardShortcut("i", modifiers: .command)

            Button(uiState.isShowing(.playing) ? "Hide Now Playing" : "Show Now Playing") {
                uiState.toggle(.playing)
                openWindow(id: "main")
            }
            .keyboardShortcut("0", modifiers: [.shift, .command])
        }
    }
}
#endif
