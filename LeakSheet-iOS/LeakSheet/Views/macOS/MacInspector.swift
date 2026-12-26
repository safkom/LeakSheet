#if os(macOS)
import SwiftUI

struct MacInspector: View {
    @State private var uiState = MacUIState.shared
    @Environment(ArtistViewModel.self) private var artistVM: ArtistViewModel?
    @Environment(PlayerViewModel.self) private var player

    var body: some View {
        VStack(spacing: 0) {
            Picker("", selection: $uiState.inspectorTab) {
                ForEach(MacUIState.InspectorTab.allCases) { tab in
                    Text(tab.title).tag(tab)
                }
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .padding(.horizontal, 12)
            .padding(.vertical, 8)

            Divider().overlay(Color.lsBorder)

            Group {
                switch uiState.inspectorTab {
                case .details:
                    if let payload = uiState.selectedSong {
                        SongDescriptionSheet(payload: payload, presentation: .inspector)
                            .environment(uiState.detailsTracker(playing: player.artistSlug))
                            .id(payload.id)
                    } else {
                        ContentUnavailableView(
                            "No Song Selected",
                            systemImage: "info.circle",
                            description: Text("Select a song to see its versions, credits and links.")
                        )
                    }
                case .era:
                    if let artistVM, let eraName = [uiState.selectedEra, artistVM.expandedEra]
                        .compactMap({ $0 })
                        .first(where: { name in artistVM.artist.eras.contains { $0.name == name } }) {
                        EraInfoSheet(eraName: eraName, embedded: true)
                            .environment(artistVM)
                            .id(eraName)
                    } else {
                        ContentUnavailableView(
                            "No Era Selected",
                            systemImage: "info.circle",
                            description: Text("Select an era's info button to see its description, dates and credits.")
                        )
                    }
                case .playing:
                    QueueSheet(embedded: true)
                }
            }
            .frame(maxHeight: .infinity)
        }
        .background(Color.lsBackground)
    }
}
#endif
