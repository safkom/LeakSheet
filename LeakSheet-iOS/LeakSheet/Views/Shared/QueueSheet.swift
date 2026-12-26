import SwiftUI

struct QueueSheet: View {
    @Environment(PlayerViewModel.self) private var player
    @Environment(\.dismiss) private var dismiss

    @State private var confirmingClear = false

    var body: some View {
        NavigationStack {
            Group {
                if player.queue.isEmpty && player.upNext.isEmpty {
                    ContentUnavailableView(
                        "Queue Empty",
                        systemImage: "list.bullet",
                        description: Text("Swipe left on a song to add it to the queue.")
                    )
                } else {
                    QueueList()
                }
            }
            .background(Color.lsBackground)
            .navigationTitle("Queue (\(player.queue.count + player.upNextCount))")
            #if os(iOS)
            .toolbarTitleDisplayMode(.inline)
            #endif
            .toolbar { chrome }
        }
        .confirmsClearingQueue($confirmingClear)
    }

    @ToolbarContentBuilder
    private var chrome: some ToolbarContent {
        if !player.queue.isEmpty {
            ToolbarItem(placement: .destructiveAction) {
                Button("Clear", role: .destructive) { confirmingClear = true }
                    .foregroundStyle(Color.lsError)
            }
        }
        ToolbarItem(placement: .confirmationAction) {
            Button("Done") { dismiss() }
        }
    }
}

private struct ClearQueueConfirmation: ViewModifier {
    @Binding var isPresented: Bool
    @Environment(PlayerViewModel.self) private var player

    func body(content: Content) -> some View {
        content.confirmationDialog(
            "Clear the queue?",
            isPresented: $isPresented,
            titleVisibility: .visible
        ) {
            Button("Clear ^[\(player.queue.count) Track](inflect: true)", role: .destructive) {
                player.clearQueue()
            }
        } message: {
            Text("This can't be undone.")
        }
    }
}

extension View {
    func confirmsClearingQueue(_ isPresented: Binding<Bool>) -> some View {
        modifier(ClearQueueConfirmation(isPresented: isPresented))
    }
}
