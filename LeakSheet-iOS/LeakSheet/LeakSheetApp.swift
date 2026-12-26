import SwiftUI
import AVFoundation
import OSLog

@main
struct LeakSheetApp: App {
    @Environment(\.scenePhase) private var scenePhase
    @AppStorage(AppAppearance.storageKey) private var appearance: AppAppearance = .platformDefault
    #if os(macOS)
    @NSApplicationDelegateAdaptor private var appDelegate: MacAppDelegate
    #endif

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
            LeakSheetCommands()
        }
        .onChange(of: scenePhase) { _, newPhase in
            if newPhase == .active { AudioEngine.shared.handleForegrounding() }
            if newPhase == .background {
                AudioEngine.shared.handleBackgrounding()
                Task { await SpotlightIndexer.refresh() }
            }
        }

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

#if os(macOS)
final class MacAppDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        guard !NSApp.windows.contains(where: \.isVisible) else { return }
        _ = NSApp.delegate?.applicationOpenUntitledFile?(NSApp)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
}
#endif
