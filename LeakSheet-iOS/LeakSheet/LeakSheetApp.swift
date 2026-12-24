import SwiftUI
import AVFoundation
import OSLog

@main
struct LeakSheetApp: App {
    @Environment(\.scenePhase) private var scenePhase
    @AppStorage(AppAppearance.storageKey) private var appearance: AppAppearance = .platformDefault

    private static let log = Logger(subsystem: "si.safko.LeakSheet", category: "App")

    init() {
        Telemetry.start()
        configureAudioSession()
        Task { await SpotlightIndexer.refresh() }
    }

    var body: some Scene {
        #if os(macOS)
        Window("LeakSheet", id: "main") {
            MacRootView()
                .environment(PlayerViewModel.shared)
                .environment(FavouritesManager.shared)
                .environment(RecentTrackersManager.shared)
                .preferredColorScheme(appearance.colorScheme)
        }
        .defaultSize(width: 1180, height: 800)
        .windowResizability(.contentMinSize)
        .commands {
            SidebarCommands()
            InspectorCommands()
            LeakSheetCommands()
        }
        .onChange(of: scenePhase) { _, newPhase in
            if newPhase == .active { AudioEngine.shared.handleForegrounding() }
            if newPhase == .background {
                AudioEngine.shared.handleBackgrounding()
                Task { await SpotlightIndexer.refresh() }
            }
        }

        Window("Now Playing", id: "now-playing") {
            NowPlayingView()
                .environment(PlayerViewModel.shared)
                .environment(FavouritesManager.shared)
                .environment(MacUIState.shared.trackers[PlayerViewModel.shared.artistSlug]?.viewModel)
                .preferredColorScheme(appearance.colorScheme)
        }
        .defaultSize(width: 460, height: 700)
        .windowResizability(.contentMinSize)
        .keyboardShortcut("0", modifiers: [.command, .shift])

        Settings {
            SettingsView(embedded: true)
                .frame(width: 460, height: 520)
                .preferredColorScheme(appearance.colorScheme)
        }
        #else
        WindowGroup {
            ContentView()
                .preferredColorScheme(appearance.colorScheme)
        }
        .onChange(of: scenePhase) { _, newPhase in
            if newPhase == .active { AudioEngine.shared.handleForegrounding() }
            if newPhase == .background {
                AudioEngine.shared.handleBackgrounding()
                Task { await SpotlightIndexer.refresh() }
            }
        }
        #endif
    }

    private func configureAudioSession() {
        #if os(macOS)
        #else
        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.playback, mode: .default, options: [])
        } catch {
            Self.log.error("Failed to configure audio session: \(error.localizedDescription, privacy: .public)")
        }
        #endif
    }
}
