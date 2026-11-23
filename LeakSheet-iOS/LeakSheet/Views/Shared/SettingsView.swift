import SwiftUI

/// App settings — streaming quality mode and other preferences.
struct SettingsView: View {
    @AppStorage(AudioEngine.originalQualityKey) private var useOriginalQuality: Bool = true
    @AppStorage(AudioEngine.autoplayNextKey) private var autoplayNext: Bool = true
    @AppStorage(APIClient.baseURLDefaultsKey) private var customServerURL: String = ""
    /// What is being typed. `APIClient.baseURL` reads the stored key live, so binding the
    /// field to it made every half-typed address the server for requests in flight.
    @State private var serverDraft = ""
    @AppStorage(AppAppearance.storageKey) private var appearance: AppAppearance = .platformDefault
    @AppStorage(ListeningHistory.enabledKey) private var recordHistory = true
    @Environment(\.dismiss) private var dismiss

    /// Set when hosted as a sidebar destination rather than presented as a
    /// sheet — the host supplies the navigation chrome, so skip the wrapping
    /// NavigationStack and the Done button.
    var embedded = false

    /// The presenter's colour scheme: `.preferredColorScheme(nil)` on a sheet doesn't
    /// release an override it already applied, so System needs an explicit value.
    var presenterScheme: ColorScheme? = nil

    @State private var cacheSizeBytes: Int64 = 0
    @State private var imageCacheBytes: Int64 = 0
    @State private var clearingCache = false
    @State private var confirmingClearCache = false
    @State private var confirmingClearHistory = false
    /// The server this screen opened with; compared on disappear, not per keystroke.
    @State private var openedBaseURL = ""

    /// Shown so a sideloaded build can be identified.
    private var appVersion: String {
        Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "—"
    }

    /// An invalid draft is dropped: the stored address keeps working.
    private func commitServerDraft() {
        guard !customURLInvalid else { return }
        customServerURL = serverDraft.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private var customURLInvalid: Bool {
        let trimmed = serverDraft.trimmingCharacters(in: .whitespacesAndNewlines)
        return !trimmed.isEmpty && !APIClient.isValidServerURL(trimmed)
    }

    var body: some View {
        if embedded {
            settingsList
        } else {
            NavigationStack { settingsList }
                // This sheet is already on screen when the choice changes, and a presented sheet
                // doesn't pick up the root's new appearance until reopened.
                .preferredColorScheme(appearance.colorScheme ?? presenterScheme)
        }
    }

    private var settingsList: some View {
            List {
                SwiftUI.Section {
                    Picker("Appearance", selection: $appearance) {
                        ForEach(AppAppearance.allCases) { option in
                            Text(option.label).tag(option)
                        }
                    }
                    .pickerStyle(.segmented)
                    .labelsHidden()
                } header: {
                    Text("Appearance")
                }

                SwiftUI.Section {
                    // The stock inline picker: a checkmark row per option, selection announced by
                    // VoiceOver for free.
                    Picker("Playback Quality", selection: $useOriginalQuality) {
                        qualityLabel(
                            title: "Streaming",
                            subtitle: "Uses the provider's streaming API — can use compression on some formats"
                        )
                        .tag(false)
                        qualityLabel(
                            title: "Original",
                            subtitle: "Uses the provider's original file — may use more data for Lossless files"
                        )
                        .tag(true)
                    }
                    .pickerStyle(.inline)
                    .labelsHidden()
                } header: {
                    Text("Playback Quality")
                }

                SwiftUI.Section {
                    Toggle(isOn: $autoplayNext) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Autoplay next")
                                .font(.subheadline.weight(.medium))
                            Text("Continue to the next track when one ends")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                    .tint(Color.lsAccent)
                } header: {
                    Text("Playback")
                }

                SwiftUI.Section {
                    Toggle(isOn: $recordHistory) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Record Plays")
                                .font(.subheadline.weight(.medium))
                            Text("Count songs you listen to on this device")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                    .tint(Color.lsAccent)
                    Button(role: .destructive) {
                        confirmingClearHistory = true
                    } label: {
                        Text("Clear History")
                            .frame(maxWidth: .infinity)
                    }
                    .confirmationDialog(
                        "Clear your listening history?",
                        isPresented: $confirmingClearHistory,
                        titleVisibility: .visible
                    ) {
                        Button("Clear History", role: .destructive) { ListeningHistory.shared.clear() }
                    } message: {
                        Text("""
                            Removes every play count, the Recently Played shelf and the era listening totals. \
                            This cannot be undone.
                            """)
                    }
                } header: {
                    Text("Listening History")
                } footer: {
                    Text("Stored only on this device. Turning off recording keeps what is already saved.")
                }

                SwiftUI.Section {
                    HStack {
                        Text("Cached trackers")
                            .font(.subheadline)
                        Spacer()
                        Text(cacheSizeBytes.formatted(.byteCount(style: .file)))
                            .font(.subheadline.monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                    HStack {
                        Text("Cached images")
                            .font(.subheadline)
                        Spacer()
                        Text(imageCacheBytes.formatted(.byteCount(style: .file)))
                            .font(.subheadline.monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                    Button(role: .destructive) {
                        confirmingClearCache = true
                    } label: {
                        if clearingCache {
                            ProgressView()
                                .frame(maxWidth: .infinity)
                        } else {
                            Text("Clear cache")
                                .frame(maxWidth: .infinity)
                        }
                    }
                    .disabled(clearingCache)
                    .confirmationDialog(
                        "Clear cached trackers and images?",
                        isPresented: $confirmingClearCache,
                        titleVisibility: .visible
                    ) {
                        Button("Clear Cache", role: .destructive, action: clearCache)
                    } message: {
                        Text("""
                            Frees \((cacheSizeBytes + imageCacheBytes).formatted(.byteCount(style: .file))). \
                            Trackers re-download the next time you open them.
                            """)
                    }
                } header: {
                    Text("Storage")
                } footer: {
                    Text("Trackers re-download on next open; images re-fetch as they appear.")
                }

                SwiftUI.Section {
                    TextField(APIClient.defaultBaseURL, text: $serverDraft)
                        .onSubmit(commitServerDraft)
                        .autocorrectionDisabled()
                        .urlFieldTraits()
                        .font(.subheadline.monospaced())
                } header: {
                    Text("Backend Server")
                } footer: {
                    if customURLInvalid {
                        Text("Invalid URL — the default server will be used.")
                            .foregroundStyle(Color.lsWarning)
                    } else {
                        Text("""
                            Leave empty to use the default server. For a local backend, enter its full address — \
                            for example http://192.168.1.20:8000.
                            """)
                    }
                }

                SwiftUI.Section {
                    HStack {
                        Text("Version")
                            .font(.subheadline)
                        Spacer()
                        Text(appVersion)
                            .font(.subheadline.monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                } header: {
                    Text("About")
                }
            }
            .scrollContentBackground(.hidden)
            .background(Color.lsBackground)
            .navigationTitle("Settings")
            #if os(iOS)
            .toolbarTitleDisplayMode(.inline)
            #endif
            .task {
                cacheSizeBytes = await CacheService.shared.cacheSizeBytes()
                imageCacheBytes = await ImageCache.shared.diskUsageBytes()
            }
            .onAppear {
                openedBaseURL = APIClient.baseURL
                serverDraft = customServerURL
            }
            .onDisappear {
                commitServerDraft()
                guard APIClient.baseURL != openedBaseURL else { return }
                // Cached trackers and host health belong to the server they came from.
                Task {
                    await CacheService.shared.clearCache()
                    HostHealthStore.shared.reset()
                }
            }
            .toolbar {
                if !embedded {
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Done") { dismiss() }
                    }
                }
            }
    }

    private func qualityLabel(title: String, subtitle: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title)
                .font(.subheadline.weight(.medium))
            Text(subtitle)
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    private func clearCache() {
        clearingCache = true
        Task {
            await CacheService.shared.clearCache()
            await ImageCache.shared.clearAll()
            cacheSizeBytes = await CacheService.shared.cacheSizeBytes()
            imageCacheBytes = await ImageCache.shared.diskUsageBytes()
            clearingCache = false
        }
    }
}
