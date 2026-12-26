#if os(iOS)
import AVKit
import SwiftUI

struct NowPlayingView: View {
    @Environment(PlayerViewModel.self) var player
    @Environment(FavouritesManager.self) var favourites
    @Environment(ArtistViewModel.self) var artistVM: ArtistViewModel?
    @Environment(\.dismiss) var dismiss

    @Environment(\.colorScheme) var colorScheme
    @Environment(\.dynamicTypeSize) var dynamicTypeSize

    @State var accentColor: Color?
    @State var showQueue = false
    @State var showDescription: DescriptionSheet.Payload?
    @State var showFullScreenVideo = false

    var readableAccent: Color? {
        guard let accent = accentColor else { return nil }
        let backdrop = accent.blended(with: .lsBackground, fraction: 0.7, in: colorScheme)
        return accent.ensureReadable(against: backdrop, in: colorScheme)
    }

    var body: some View {
        NavigationStack {
            content
                .toolbarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button {
                            dismiss()
                        } label: {
                            Image(systemName: "chevron.down")
                                .font(.headline)
                        }
                        .accessibilityLabel("Close now playing")
                    }
                    ToolbarItem(placement: .primaryAction) {
                        AirPlayButton()
                            .frame(width: Metrics.hitTarget, height: Metrics.hitTarget)
                            .accessibilityLabel("AirPlay")
                    }
                    overflowMenu
                }
                .sheet(isPresented: $showQueue) {
                    QueueSheet()
                        .environment(PlayerViewModel.shared)
                }
        }
    }

    @ViewBuilder
    private var content: some View {
        if dynamicTypeSize.isAccessibilitySize {
            ScrollView { controls }
        } else {
            controls
        }
    }

    private var controls: some View {
            VStack(spacing: 24) {
                Spacer()

                artworkView
                    .shadow(color: (accentColor ?? .black).opacity(0.4), radius: 20, y: 10)

                PlayingTrackInfo()
                    .padding(.horizontal, 24)
                progressBar
                transportControls
                secondaryControls

                Spacer()
            }
            .background(
                ZStack {
                    Color.lsBackground
                    if let accent = accentColor {
                        LinearGradient(
                            colors: [
                                accent.opacity(0.85),
                                accent.opacity(0.45),
                                Color.lsBackground
                            ],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                        .ignoresSafeArea()
                    }
                }
                .ignoresSafeArea()
            )
            .sheet(item: $showDescription) { payload in
                SongDescriptionSheet(payload: payload)
                    .environment(FavouritesManager.shared)
                    .environment(PlayerViewModel.shared)
                    .environment(artistVM)
            }
            .task(id: player.artUrl) {
                guard !player.artUrl.isEmpty,
                      let url = APIClient.shared.imageProxyURL(for: player.artUrl, width: 128) else {
                    accentColor = nil
                    return
                }
                accentColor = await EraColorExtractor.shared.extractColor(from: url, cacheKey: player.artUrl)
            }
    }
}

struct ArtworkSquare: ViewModifier {
    func body(content: Content) -> some View {
        Color.clear
            .aspectRatio(1, contentMode: .fit)
            .overlay { content }
            .clipShape(RoundedRectangle(cornerRadius: 16))
            .frame(maxWidth: 340)
            .padding(.horizontal, 32)
    }
}

private struct AirPlayButton: UIViewRepresentable {
    func makeUIView(context: Context) -> AVRoutePickerView {
        let view = AVRoutePickerView()
        view.prioritizesVideoDevices = false
        view.tintColor = .label
        return view
    }

    func updateUIView(_ uiView: AVRoutePickerView, context: Context) {}
}
#endif
