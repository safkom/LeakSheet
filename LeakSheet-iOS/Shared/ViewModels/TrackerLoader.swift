import SwiftUI

@MainActor
@Observable
final class TrackerLoader {
    var url: String = "" {
        didSet { if url != oldValue, error != nil { error = nil } }
    }
    private(set) var loading = false
    private(set) var loadingURL: String?
    private(set) var loadPhase: APIClient.LoadPhase? {
        didSet { LoadActivity.shared.report(loadPhase) }
    }
    private(set) var error: String? {
        didSet {
            guard let error, !error.isEmpty, error != oldValue else { return }
            AccessibilityNotification.Announcement(error).post()
        }
    }
    private(set) var staleNotice: String?

    func load(
        _ urlString: String,
        artistName: String? = nil,
        forceRefresh: Bool = false,
        waitForInFlight: Bool = false,
        recents: RecentTrackersManager
    ) async -> Artist? {
        let trimmed = urlString.trimmingCharacters(in: .whitespacesAndNewlines)
        Task { await HostHealthStore.shared.refresh() }
        guard !trimmed.isEmpty else { return nil }
        let resolvedName = artistName ?? recents.savedName(forSourceUrl: trimmed)
        while waitForInFlight && loading && !Task.isCancelled { try? await Task.sleep(for: .milliseconds(50)) }
        guard !loading, !Task.isCancelled else { return nil }
        withAnimation { error = nil }
        staleNotice = nil
        loading = true
        loadingURL = urlString
        loadPhase = nil
        LoadActivity.shared.begin(name: resolvedName ?? URL(string: trimmed)?.host() ?? "tracker")
        defer {
            loading = false
            loadPhase = nil
            LoadActivity.shared.end(success: error == nil)
        }

        var cachedEtag: String?
        if !forceRefresh {
            loadPhase = .readingCache
            cachedEtag = await CacheService.shared.getCachedEtag(for: trimmed)
        }

        let request = LoadRequest(url: trimmed, artistName: resolvedName, recents: recents)
        do {
            return try await fetchFresh(request, forceRefresh: forceRefresh, cachedEtag: cachedEtag)
        } catch is CancellationError {
            return nil
        } catch let urlError as URLError where urlError.code == .cancelled {
            return nil
        } catch {
            switch await recovery(for: error, request) {
            case .done(let artist):
                return artist
            case .failed(let message, let cause):
                withAnimation { self.error = message }
                if let cause {
                    Telemetry.report(
                        "Tracker load failed: \(cause)", category: "TrackerLoader", attributes: ["tracker": trimmed]
                    )
                }
                return nil
            }
        }
    }

    private struct LoadRequest {
        let url: String
        let artistName: String?
        let recents: RecentTrackersManager
    }

    private enum Recovery {
        case done(Artist?)
        case failed(String, cause: Error?)
    }

    private func fetchFresh(_ request: LoadRequest, forceRefresh: Bool, cachedEtag: String?) async throws -> Artist {
        let result = try await APIClient.shared.parseSheet(
            url: request.url,
            artistName: request.artistName,
            forceRefresh: forceRefresh,
            cachedEtag: cachedEtag,
            onProgress: { @Sendable phase in
                Self.publish(phase, to: self)
            }
        )
        if let etag = result.etag {
            await CacheService.shared.cacheTracker(url: request.url, data: result.rawData, etag: etag)
        }
        request.recents.saveTracker(artist: result.artist)
        FavouritesManager.shared.noteTracker(slug: result.artist.slug, sourceUrl: result.artist.sourceUrl)
        let resolver = SongResolver(artist: result.artist)
        FavouritesManager.shared.noteSongs(resolver, of: result.artist)
        ListeningHistory.shared.noteSongs(resolver, of: result.artist)
        return result.artist
    }

    private func recovery(for error: Error, _ request: LoadRequest) async -> Recovery {
        if let apiError = error as? APIError {
            return await recovery(for: apiError, request)
        }
        if let decodingError = error as? DecodingError {
            Telemetry.report(
                "Tracker payload did not decode: \(decodingError)",
                category: "TrackerLoader", attributes: ["tracker": request.url]
            )
            if let cached = await cachedFallback(
                request.url,
                artistName: request.artistName,
                recents: request.recents
            ) {
                staleNotice = "Couldn't read the latest data — showing the last saved copy."
                return .done(cached)
            }
            return .failed("This tracker's data couldn't be read. The app may need an update.", cause: nil)
        }
        if let cached = await offlineFallback(request.url, artistName: request.artistName, recents: request.recents) {
            return .done(cached)
        }
        if let urlError = error as? URLError, urlError.code == .timedOut {
            return .failed("This tracker is taking a while to load. Please try again.", cause: urlError)
        }
        return .failed(error.localizedDescription, cause: error)
    }

    private func recovery(for apiError: APIError, _ request: LoadRequest) async -> Recovery {
        switch apiError {
        case .notModified:
            await CacheService.shared.touch(url: request.url)
            return .done(await replayFromCache(request.url, artistName: request.artistName, recents: request.recents))
        case .httpError(let status, let msg):
            if Self.servesCachedCopy(onStatus: status),
               let cached = await offlineFallback(
                   request.url,
                   artistName: request.artistName,
                   recents: request.recents
               ) {
                return .done(cached)
            }
            return .failed(Self.friendlyLoadError(status: status, fallback: msg), cause: apiError)
        case .invalidURL:
            return .failed("Invalid URL", cause: apiError)
        }
    }

    private func offlineFallback(
        _ trimmed: String,
        artistName: String?,
        recents: RecentTrackersManager
    ) async -> Artist? {
        guard let cached = await cachedFallback(trimmed, artistName: artistName, recents: recents) else {
            return nil
        }
        staleNotice = "Couldn't reach the server — showing the last saved copy."
        return cached
    }

    private func cachedFallback(
        _ trimmed: String,
        artistName: String?,
        recents: RecentTrackersManager
    ) async -> Artist? {
        guard let cachedArtist = await CacheService.shared.getCachedArtist(for: trimmed),
              artistName == nil || artistName == cachedArtist.name else { return nil }
        recents.saveTracker(artist: cachedArtist)
        FavouritesManager.shared.noteTracker(slug: cachedArtist.slug, sourceUrl: cachedArtist.sourceUrl)
        let resolver = SongResolver(artist: cachedArtist)
        FavouritesManager.shared.noteSongs(resolver, of: cachedArtist)
        ListeningHistory.shared.noteSongs(resolver, of: cachedArtist)
        return cachedArtist
    }

    func preparing<T>(_ body: () async -> T) async -> T {
        loading = true
        loadPhase = .preparing
        defer {
            loading = false
            loadPhase = nil
        }
        return await body()
    }

    private nonisolated static func publish(_ phase: APIClient.LoadPhase, to loader: TrackerLoader) {
        Task { @MainActor in loader.apply(phase) }
    }

    private func apply(_ phase: APIClient.LoadPhase) {
        guard Self.rank(phase) >= Self.rank(loadPhase) else { return }
        if case .downloading(let newBytes, _) = phase,
           case .downloading(let shownBytes, _) = loadPhase,
           newBytes < shownBytes {
            return
        }
        loadPhase = phase
    }

    static func rank(_ phase: APIClient.LoadPhase?) -> Int {
        switch phase {
        case nil: return -1
        case .readingCache: return 0
        case .connecting: return 1
        case .server: return 2
        case .downloading: return 3
        case .preparing: return 4
        }
    }

    private func replayFromCache(
        _ trimmed: String,
        artistName: String?,
        recents: RecentTrackersManager
    ) async -> Artist? {
        loadPhase = .preparing
        if let cachedArtist = await cachedFallback(trimmed, artistName: artistName, recents: recents) {
            return cachedArtist
        }
        await CacheService.shared.removeTracker(for: trimmed)
        do {
            let result = try await APIClient.shared.parseSheet(url: trimmed, artistName: artistName)
            if let etag = result.etag {
                await CacheService.shared.cacheTracker(url: trimmed, data: result.rawData, etag: etag)
            }
            recents.saveTracker(artist: result.artist)
            FavouritesManager.shared.noteTracker(slug: result.artist.slug, sourceUrl: result.artist.sourceUrl)
            let resolver = SongResolver(artist: result.artist)
            FavouritesManager.shared.noteSongs(resolver, of: result.artist)
            ListeningHistory.shared.noteSongs(resolver, of: result.artist)
            return result.artist
        } catch is CancellationError {
            return nil
        } catch let urlError as URLError where urlError.code == .cancelled {
            return nil
        } catch {
            Telemetry.report(
                "Tracker refresh failed: \(error)", category: "TrackerLoader", attributes: ["tracker": trimmed]
            )
            withAnimation { self.error = "Failed to load tracker" }
            return nil
        }
    }

    nonisolated static func servesCachedCopy(onStatus status: Int) -> Bool {
        status >= 500 || status == 0
    }

    nonisolated static func friendlyLoadError(status: Int, fallback: String) -> String {
        if status == 502 || status == 503, fallback != APIClient.bareStatusMessage(status) {
            return fallback
        }
        if status == 400, fallback.contains("host not allowed") {
            return "That link isn't a supported tracker. "
                + "Paste a Google Sheets tracker link, or pick one from Explore Trackers."
        }
        switch status {
        case 502, 503, 504, 524:
            return "This tracker is large and the server timed out. Please try again."
        case 500:
            return "The server couldn't parse this tracker. Please try again."
        case 404:
            return "Tracker not found. Check the link and try again."
        default:
            return fallback
        }
    }
}
