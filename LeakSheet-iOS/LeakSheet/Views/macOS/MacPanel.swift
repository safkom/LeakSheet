#if os(macOS)
import SwiftUI

struct MacPanelButton: View {
    @State private var uiState = MacUIState.shared
    @Environment(PlayerViewModel.self) private var player

    var body: some View {
        let title = uiState.isPanelVisible ? "Hide Panel" : "Show Panel"
        Button(title, systemImage: "sidebar.trailing") {
            uiState.togglePanel(hasTrack: player.currentTrack != nil)
        }
        .help(title)
    }
}

struct MacEntryMark: ViewModifier {
    let entryID: String
    @State private var uiState = MacUIState.shared
    @Environment(\.colorScheme) private var colorScheme

    func body(content: Content) -> some View {
        let isMarked = uiState.marks(entryID)
        content
            .background {
                if isMarked { RoundedRectangle(cornerRadius: 6).fill(Color.lsSelection(colorScheme)) }
            }
            .accessibilityAddTraits(isMarked ? .isSelected : [])
    }
}

enum MacClick {
    static var isDouble: Bool {
        guard let event = NSApp.currentEvent, [.leftMouseDown, .leftMouseUp].contains(event.type) else { return false }
        return event.clickCount == 2
    }
}
#endif
