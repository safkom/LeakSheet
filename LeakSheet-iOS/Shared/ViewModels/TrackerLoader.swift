import SwiftUI

/// Owns the tracker-loading pipeline: conditional fetch, ETag/304 replay from the
/// local cache, recents bookkeeping, and friendly error mapping. Shared by the iOS
/// landing screen and the macOS sidebar panes so loading behaviour can't diverge.
@MainActor
@Observable
final class TrackerLoader {
    /// Editing the link clears the last load's error, which described the old one.
    var url: String = "" {
        didSet { if url != oldValue, error != nil { error = nil } }
    }
    private(set) var loading = false
    /// The URL of the latest `load`, kept through `preparing`, so a pane can tell its own
    /// progress from another load's.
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
    /// Set when the returned tracker came from the local cache because the server was
    /// unreachable: the content is usable, but a failed refresh must not look successful.
    private(set) var staleNotice: String?

    /// Loads and parses a tracker. Returns the parsed artist, or nil if the load
    /// failed (`error` then carries a user-facing message).
    ///
    /// `forceRefresh` skips the conditional request so the backend re-parses rather
    /// than answering 304. The result is still cached.
    func load(
        _ urlString: String,
        artistName: String? = nil,
        forceRefresh: Bool = false,
        waitForInFlight: Bool = false,
        recents: RecentTrackersManager
    ) async -> Artist? {
        let trimmed = urlString.trimmingCharacters(in: .whitespacesAndNewlines)
        // Rows dim the play button of a host the backend reports down.
        Task { await HostHealthStore.shared.refresh() }
        guard !trimmed.isEmpty else { return nil }
        // A tracker keeps the name it was first opened under, whichever entry point
        // reopens it: see DECISIONS.md::TrackerLoader.swift::sticky-artist-name.
        let resolvedName = artistName ?? recents.savedName(forSourceUrl: trimmed)
        // One load at a time, across every call site: concurrent loads raced into
        // multiple navigation pushes.
        // `waitForInFlight` (Mac sidebar, where a dropped selection leaves the pane spinning)
        // queues behind the running load; the default drops, so a double tap can't push twice.
        while waitForInFlight && loading && !Task.isCancelled { try? await Task.sleep(for: .milliseconds(50)) }
        // A queued open cancelled while it waited must not start once the other load ends.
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

        // Conditional request: send the cached ETag (a sidecar read) so an unchanged
        // tracker comes back as a bodyless 304 and the local copy reopens.
        var cachedEtag: String?
        if !forceRefresh {
            loadPhase = .readingCache
            cachedEtag = await CacheService.shared.getCachedEtag(for: trimmed)
        }

        let request = LoadRequest(url: trimmed, artistName: resolvedName, recents: recents)
        do {
            return try await fetchFresh(request, forceRefresh: forceRefresh, cachedEtag: cachedEtag)
        } catch is CancellationError {
            // The user navigated away: not a failure to recover from, and a fallback would
            // write a recents entry for an abandoned tracker.
            return nil
        } catch let urlError as URLError where urlError.code == .cancelled {
            return nil
        } catch {
            switch await recovery(for: error, request) {
            case .done(let artist):
                return artist
            case .failed(let message, let cause):
                withAnimation { self.error = message }
                // `error` holds only the user-facing message; telemetry gets what went wrong.
                if let cause {
                    Telemetry.report(
                        "Tracker load failed: \(cause)", category: "TrackerLoader", attributes: ["tracker": trimmed]
                    )
                }
                return nil
            }
        }
    }

    /// One load's tracker URL, the name it loads under, and the recents it files into.
    private struct LoadRequest {
        let url: String
        let artistName: String?
        let recents: RecentTrackersManager
    }

    /// What a failed fetch comes to: a result to return (a cached copy, or nil), or a
    /// user-facing message plus the cause to report.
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
                // `publish` serialises phases, so a late .downloading can't follow .preparing.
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
            // The server answered, but with data this build can't read. Not
            // an outage, so don't say "couldn't reach the server". Reported here, before
            // the fallback: a cached copy hides it from the user, not from us.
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
            // The sweep ages by mtime; a 304 proves the copy is current, so it counts as use.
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

    /// `cachedFallback` for the failure paths: same lookup, but it marks the
    /// result stale. The 304 path uses the bare lookup instead — there the
    /// server confirmed the copy is current, so there is nothing to warn about.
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

    /// A previously-cached tracker stays usable when the network is down (hard
    /// failures only; the 304 path has `replayFromCache`). A copy cached under a
    /// different name carries a different slug, so it is not returned.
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

    /// Hold the loading state up while the caller finishes the job: building the view
    /// model and warming the first era covers. Keeps the concurrent-load guard armed.
    func preparing<T>(_ body: () async -> T) async -> T {
        loading = true
        loadPhase = .preparing
        defer {
            loading = false
            loadPhase = nil
        }
        return await body()
    }

    /// Ordered hand-off of a progress phase onto the main actor, so a late
    /// `.downloading` can't land after `.preparing` and rewind the label.
    private nonisolated static func publish(_ phase: APIClient.LoadPhase, to loader: TrackerLoader) {
        Task { @MainActor in loader.apply(phase) }
    }

    /// Monotonic: a phase never moves backwards within one load.
    private func apply(_ phase: APIClient.LoadPhase) {
        guard Self.rank(phase) >= Self.rank(loadPhase) else { return }
        // Rank alone doesn't order two `.downloading` updates — they tie — so
        // a chunk callback landing late could still rewind the byte counter.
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
        // Every server message shares one rank, so a later message replaces an
        // earlier one but can never follow the download.
        case .server: return 2
        case .downloading: return 3
        case .preparing: return 4
        }
    }

    /// 304 path: reopen the local copy, or refetch unconditionally if the ETag matched
    /// but the cached payload is gone. Reports progress through the decode and build.
    private func replayFromCache(
        _ trimmed: String,
        artistName: String?,
        recents: RecentTrackersManager
    ) async -> Artist? {
        loadPhase = .preparing
        // A copy cached under a DIFFERENT name carries a different slug (the favourites
        // key), so drop it and refetch under the resolved name.
        if let cachedArtist = await cachedFallback(trimmed, artistName: artistName, recents: recents) {
            return cachedArtist
        }
        // No usable copy is left to keep. Dropping it makes the next load unconditional
        // instead of a 304 that replays nothing, twice per open.
        await CacheService.shared.removeTracker(for: trimmed)
        do {
            let result = try await APIClient.shared.parseSheet(url: trimmed, artistName: artistName)
            if let etag = result.etag {
                // Overwrites in place; a failed reload keeps the old copy.
                // See DECISIONS.md::TrackerLoader.swift::keep-cache-on-failed-reload.
                await CacheService.shared.cacheTracker(url: trimmed, data: result.rawData, etag: etag)
            }
            recents.saveTracker(artist: result.artist)
            FavouritesManager.shared.noteTracker(slug: result.artist.slug, sourceUrl: result.artist.sourceUrl)
            let resolver = SongResolver(artist: result.artist)
            FavouritesManager.shared.noteSongs(resolver, of: result.artist)
            ListeningHistory.shared.noteSongs(resolver, of: result.artist)
            return result.artist
        } catch is CancellationError {
            // The user navigated away, as in load(): no banner, no telemetry.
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

    /// Maps a backend HTTP failure to a plain, actionable message: a big tracker can
    /// hit the gateway timeout on a cold parse, and "HTTP 504" means nothing to a user.
    ///
    /// A 502/503 carrying the server's own message ("Could not reach the tracker
    /// source.") shows it. `fallback` is `APIClient.bareStatusMessage` otherwise.
    /// 5xx, and 0 (a download the client saw cut off): the server never answered ABOUT this
    /// tracker. A 4xx did (404/410 gone, 403 refused); the cached copy would hide that forever.
    nonisolated static func servesCachedCopy(onStatus status: Int) -> Bool {
        status >= 500 || status == 0
    }

    nonisolated static func friendlyLoadError(status: Int, fallback: String) -> String {
        if status == 502 || status == 503, fallback != APIClient.bareStatusMessage(status) {
            return fallback
        }
        // The server's 400 for an unsupported host names an ops variable.
        if status == 400, fallback.contains("host not allowed") {
            return "That link isn't a supported tracker. "
                + "Paste a Google Sheets tracker link, or pick one from Explore Trackers."
        }
        switch status {
        case 502, 503, 504, 524:  // 524: Cloudflare's origin timeout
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
