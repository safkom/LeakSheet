import SwiftUI

struct PendingBrowse: Equatable {
    let url: String
    let name: String?
}

struct LandingView: View {
    @Environment(RecentTrackersManager.self) private var recents

    @State private var loader = TrackerLoader()

    var onArtistLoaded: (Artist, String?) async -> Void
    var onBrowseTapped: () -> Void = {}
    @Binding var pendingBrowse: PendingBrowse?

    var body: some View {
        ScrollView {
            VStack(spacing: 32) {
                VStack(spacing: 8) {
                    Text("LeakSheet")
                        .font(.largeTitle.bold())
                        .foregroundStyle(.primary)
                    Text("Browse unreleased music trackers")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                }
                .padding(.top, 48)

                TrackerInputView(
                    url: $loader.url,
                    loading: loader.loading,
                    loadPhase: loader.loadPhase
                ) {
                    await handleParse(loader.url)
                }
                .padding(.horizontal, 20)

                Button {
                    onBrowseTapped()
                } label: {
                    Label("Explore Trackers", systemImage: "music.note.list")
                        .font(.subheadline.weight(.medium))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 12)
                        .foregroundStyle(.primary)
                        .glassEffect(.regular.interactive(), in: .rect(cornerRadius: 12))
                }
                .buttonStyle(.plain)
                .padding(.horizontal, 20)

                if let error = loader.error {
                    Text(error)
                        .font(.callout)
                        .foregroundStyle(Color.lsError)
                        .multilineTextAlignment(.center)
                        .padding(.horizontal, 20)
                        .transition(.opacity.combined(with: .move(edge: .top)))
                }

                RecentPlaysShelfView()

                RecentTrackersListView { entry in
                    let alreadyLoading = loader.loading && loader.loadingURL == entry.sourceUrl
                    pendingBrowse = alreadyLoading ? nil : PendingBrowse(url: entry.sourceUrl, name: nil)
                }

                Spacer(minLength: 100)
            }
        }
        .background(Color.lsBackground)
        .scrollDismissesKeyboard(.interactively)
        .onChange(of: pendingBrowse) { _, _ in openPending() }
        .onChange(of: loader.loading) { _, _ in openPending() }
    }

    private func openPending() {
        guard let picked = pendingBrowse, !loader.loading else { return }
        loader.url = picked.url
        pendingBrowse = nil
        Task { await handleParse(picked.url, artistName: picked.name) }
    }

    private func handleParse(_ urlString: String, artistName: String? = nil) async {
        if let artist = await loader.load(urlString, artistName: artistName, recents: recents) {
            let notice = loader.staleNotice
            await loader.preparing { await onArtistLoaded(artist, notice) }
        }
    }
}
