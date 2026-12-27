#if os(macOS)
import SwiftUI

enum MacSelection: Hashable {
    case browse
    case favourites
    case tracker(slug: String)
}

struct LoadedTracker {
    let artist: Artist
    let viewModel: ArtistViewModel
}

@MainActor
@Observable
final class MacUIState {
    static let shared = MacUIState()

    enum InspectorTab: String, CaseIterable, Identifiable {
        case details, era, playing
        var id: String { rawValue }
        var title: String {
            switch self {
            case .details: "Details"
            case .era: "Era"
            case .playing: "Playing"
            }
        }
    }

    var selection: MacSelection? = .browse {
        didSet { if selection != oldValue { pageChanged(to: selection) } }
    }

    var showInspector = false
    var isWindowOpen = true
    var inspectorTab: InspectorTab = .details

    var selectedEra: String?

    var selectedSong: SongDetailPayload?

    var refreshToken = 0

    var pastedURL: String?

    var focusSearchToken = 0

    private(set) var openingURLs: [String] = []
    var browseChoice: MacBrowseChoice?

    private(set) var trackers: [String: LoadedTracker] = [:]
    private var order: [String] = []
    private static let limit = ProcessInfo.processInfo.physicalMemory >= 16 << 30 ? 8 : 3

    init() {}

    // MARK: - Panel

    var isPanelVisible: Bool { isWindowOpen && showInspector }

    func isShowing(_ tab: InspectorTab) -> Bool { isPanelVisible && inspectorTab == tab }

    func show(_ tab: InspectorTab) {
        inspectorTab = tab
        showInspector = true
    }

    func toggle(_ tab: InspectorTab) {
        if isShowing(tab) { showInspector = false } else { show(tab) }
    }

    func togglePanel(hasTrack: Bool) {
        if isPanelVisible {
            showInspector = false
        } else {
            show(inspectorTab == .details && selectedSong == nil && hasTrack ? .playing : inspectorTab)
        }
    }

    func inspect(_ payload: SongDetailPayload) {
        selectedSong = payload
        show(.details)
    }

    func mark(_ payload: SongDetailPayload?) {
        if let payload, let selectedSong, payload.showsSameSong(as: selectedSong) { return }
        selectedSong = payload
    }

    func marks(_ entryID: String) -> Bool { selectedSong?.entry?.id == entryID }

    func pageChanged(to selection: MacSelection?) {
        selectedSong = nil
        selectedEra = nil
        if selection == .browse || selection == nil, inspectorTab != .playing { showInspector = false }
    }

    func detailsTracker(playing slug: String) -> ArtistViewModel? {
        if let own = selectedSong?.artistSlug { return trackers[own]?.viewModel }
        return (selectedSlug.flatMap { trackers[$0] } ?? trackers[slug])?.viewModel
    }

    // MARK: - Trackers

    func open(_ choice: MacBrowseChoice, _ load: () async -> String?) async {
        browseChoice = choice
        guard !openingURLs.contains(choice.url) else { return }
        openingURLs.append(choice.url)
        let slug = await load()
        openingURLs.removeAll { $0 == choice.url }
        guard let slug, browseChoice?.url == choice.url else { return }
        browseChoice = nil
        selection = .tracker(slug: slug)
    }

    var selectedSlug: String? {
        if case .tracker(let slug) = selection { return slug }
        return nil
    }

    func tracker(_ slug: String) -> LoadedTracker? { trackers[slug] }

    func touch(_ slug: String) {
        guard order.contains(slug), order.last != slug else { return }
        order.removeAll { $0 == slug }
        order.append(slug)
    }

    func store(_ loaded: LoadedTracker) {
        let slug = loaded.artist.slug
        order.removeAll { $0 == slug }
        order.append(slug)
        trackers[slug] = loaded
        let playing = PlayerViewModel.shared.artistSlug
        while order.count > Self.limit {
            guard let victim = order.first(where: { $0 != playing }) else { break }
            order.removeAll { $0 == victim }
            trackers.removeValue(forKey: victim)
        }
    }

    func remove(_ entry: RecentTrackersManager.RecentTracker, from recents: RecentTrackersManager) {
        if selectedSlug == entry.slug { selection = .browse }
        forget(slug: entry.slug)
        recents.remove(entry)
    }

    func forget(slug: String) {
        order.removeAll { $0 == slug }
        trackers.removeValue(forKey: slug)
    }
}
#endif
