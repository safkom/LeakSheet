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
        case details, era, queue
        var id: String { rawValue }
        var title: String {
            switch self {
            case .details: "Details"
            case .era: "Era"
            case .queue: "Queue"
            }
        }
    }

    var selection: MacSelection? = .browse

    var showInspector = false
    var inspectorTab: InspectorTab = .details

    var selectedEra: String?

    var selectedSong: SongDetailPayload?

    var refreshToken = 0

    var pastedURL: String?

    var focusSearchToken = 0

    private(set) var trackers: [String: LoadedTracker] = [:]
    private var order: [String] = []
    private static let limit = ProcessInfo.processInfo.physicalMemory >= 16 << 30 ? 8 : 3

    private init() {}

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

    func forget(slug: String) {
        order.removeAll { $0 == slug }
        trackers.removeValue(forKey: slug)
    }
}
#endif
