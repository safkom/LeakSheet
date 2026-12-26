import SwiftUI

struct PendingBrowse: Equatable {
    let url: String
    let name: String?
}

struct LandingView: View {
    @Environment(RecentTrackersManager.self) private var recents

    @State private var loader = TrackerLoader()
    @State private var startsWithRecents = !RecentTrackersManager.shared.trackers.isEmpty
    @State private var position = ScrollPosition(edge: .top)

    var onArtistLoaded: (Artist, String?) async -> Void
    var onBrowseTapped: () -> Void = {}
    @Binding var pendingBrowse: PendingBrowse?

    var body: some View {
        ScrollView {
            VStack(spacing: 32) {
                if startsWithRecents {
                    recentsFirst
                } else {
                    firstVisit
                }

                Spacer(minLength: 100)
            }
        }
        .scrollPosition($position)
        .background(Color.lsBackground)
        .scrollDismissesKeyboard(.interactively)
        .onAppear { startsWithRecents = !recents.trackers.isEmpty }
        .onChange(of: recents.trackers.isEmpty) { _, isEmpty in
            if isEmpty { startsWithRecents = false }
        }
        .task {
            if let listed = try? await APIClient.shared.fetchTrackers() { recents.noteListed(listed) }
        }
        .onChange(of: pendingBrowse) { _, _ in openPending() }
        .onChange(of: loader.loading) { _, loading in
            if loading, startsWithRecents { withAnimation { position.scrollTo(edge: .top) } }
            openPending()
        }
    }

    @ViewBuilder
    private var firstVisit: some View {
        VStack(spacing: 8) {
            title
            Text("Browse unreleased music trackers")
                .font(.subheadline)
                .foregroundStyle(.secondary)
        }
        .padding(.top, 48)
        input(loadPhase: loader.loadPhase)
        exploreButton
        loadError
        RecentPlaysShelfView()
    }

    @ViewBuilder
    private var recentsFirst: some View {
        VStack(spacing: 16) {
            title
            if loader.loading, let phase = loader.loadPhase {
                LoadPhaseRow(phase: phase)
                    .frame(maxWidth: 260)
                    .transition(.opacity)
            }
            loadError
        }
        .padding(.top, 16)
        .animation(.default, value: loader.loading)
        RecentTrackersShelfView(loadingURL: loader.loading ? loader.loadingURL : nil) { entry in
            let alreadyLoading = loader.loading && loader.loadingURL == entry.sourceUrl
            pendingBrowse = alreadyLoading ? nil : PendingBrowse(url: entry.sourceUrl, name: nil)
        }
        RecentPlaysShelfView()
        exploreButton
        input(loadPhase: nil)
    }

    private var title: some View {
        Text("LeakSheet")
            .font(.largeTitle.bold())
            .foregroundStyle(.primary)
    }

    private func input(loadPhase: APIClient.LoadPhase?) -> some View {
        TrackerInputView(url: $loader.url, loading: loader.loading, loadPhase: loadPhase) {
            await handleParse(loader.url)
        }
        .padding(.horizontal, 20)
    }

    private var exploreButton: some View {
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
    }

    @ViewBuilder
    private var loadError: some View {
        if let error = loader.error {
            Text(error)
                .font(.callout)
                .foregroundStyle(Color.lsError)
                .multilineTextAlignment(.center)
                .padding(.horizontal, 20)
                .transition(.opacity.combined(with: .move(edge: .top)))
        }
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
