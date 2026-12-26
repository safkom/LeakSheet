import Foundation
import Testing

@testable import LeakSheet

@Suite("Loading resilience")
struct LoadingResilienceTests {
    // MARK: - Image retry classification

    @Test(arguments: [429, 500, 502, 503, 504, 599])
    func `throttles and server errors are worth retrying`(status: Int) {
        #expect(ImageCache.isTransient(status))
    }

    @Test(arguments: [200, 204, 301, 304, 400, 403, 404, 410, 418])
    func `everything else is final`(status: Int) {
        #expect(!ImageCache.isTransient(status))
    }

    private func response(retryAfter: String?) -> HTTPURLResponse {
        HTTPURLResponse(
            url: URL(string: "https://example.com/image-proxy")!,
            statusCode: 429,
            httpVersion: "HTTP/1.1",
            headerFields: retryAfter.map { ["Retry-After": $0] }
        )!
    }

    @Test func `retry delay defaults to a second when the server is silent`() {
        #expect(ImageCache.retryDelay(after: response(retryAfter: nil)) == 1)
    }

    @Test func `retry delay honours Retry-After`() {
        #expect(ImageCache.retryDelay(after: response(retryAfter: "2")) == 2)
    }

    @Test func `retry delay is clamped at both ends`() {
        #expect(ImageCache.retryDelay(after: response(retryAfter: "60")) == 3)
        #expect(ImageCache.retryDelay(after: response(retryAfter: "0")) == 0.5)
        #expect(ImageCache.retryDelay(after: response(retryAfter: "-5")) == 0.5)
        #expect(ImageCache.retryDelay(after: response(retryAfter: "garbage")) == 1)
    }

    // MARK: - Load phase ordering

    @Test @MainActor func `phases rank in the order they occur`() {
        let ordered: [APIClient.LoadPhase?] = [
            nil,
            .readingCache,
            .connecting,
            .server(message: "Parsing Unreleased (11.8 MB)", done: nil, total: nil),
            .downloading(receivedBytes: 0, expectedBytes: nil),
            .preparing
        ]
        let ranks = ordered.map(TrackerLoader.rank)
        #expect(ranks == ranks.sorted())
        #expect(Set(ranks).count == ranks.count, "each phase needs a distinct rank")
    }

    @Test @MainActor func `progress within a phase does not change its rank`() {
        let early = TrackerLoader.rank(.downloading(receivedBytes: 1, expectedBytes: 100))
        let late = TrackerLoader.rank(.downloading(receivedBytes: 99, expectedBytes: 100))
        #expect(early == late)
    }

    // MARK: - Errors by tracker

    @Test @MainActor func `a failed tracker keeps its error while others load and fail`() {
        let loader = TrackerLoader()
        loader.start("first")
        loader.fail("first failed")
        loader.start("second")
        #expect(loader.error(for: "first") == "first failed")
        #expect(loader.error(for: "second") == nil)
        loader.fail("second failed")
        #expect(loader.error(for: "first") == "first failed")
        #expect(loader.error(for: "second") == "second failed")
        loader.start("first")
        #expect(loader.error(for: "first") == nil, "a retry starts clean")
        #expect(loader.error(for: nil) == nil)
    }

    @Test @MainActor func `editing the link clears the errors`() {
        let loader = TrackerLoader()
        loader.start("first")
        loader.fail("first failed")
        loader.start("second")
        loader.url = "f"
        #expect(loader.error(for: "first") == nil)
    }

    // MARK: - Connecting label escalation

    @Test func `the connecting label escalates with elapsed time`() {
        #expect(LoadPhaseRow.connectingLabel(elapsed: 0) == "Contacting server…")
        #expect(LoadPhaseRow.connectingLabel(elapsed: 1.0) == "Contacting server…")
        #expect(LoadPhaseRow.connectingLabel(elapsed: 2.0) == "Fetching tracker…")
        #expect(LoadPhaseRow.connectingLabel(elapsed: 4.9) == "Fetching tracker…")
        #expect(LoadPhaseRow.connectingLabel(elapsed: 30) == "Parsing a large tracker…")
    }

    @Test func `the label never goes backwards as time passes`() {
        var seen: [String] = []
        for tenths in 0...200 {
            let label = LoadPhaseRow.connectingLabel(elapsed: Double(tenths) / 10)
            if seen.last != label { seen.append(label) }
        }
        #expect(seen == ["Contacting server…", "Fetching tracker…", "Parsing a large tracker…"])
    }

    // MARK: - Load error wording

    @Test(arguments: [502, 503])
    func `a gateway error with the server's own message shows that message`(status: Int) {
        let message = "Could not reach the tracker source."
        #expect(TrackerLoader.friendlyLoadError(status: status, fallback: message) == message)
    }

    @Test func `an unsupported host reads as plain advice, not the server's ops detail`() {
        let detail = "Invalid URL: host not allowed for tracker fetching: hel. "
            + "Add others via LEAKSHEET_EXTRA_SHEET_HOSTS."
        let shown = TrackerLoader.friendlyLoadError(status: 400, fallback: detail)
        #expect(!shown.contains("LEAKSHEET"))
        #expect(shown.contains("Google Sheets"))
    }

    @Test(arguments: [502, 503, 504, 524])
    func `a bare gateway error reads as a timeout`(status: Int) {
        let shown = TrackerLoader.friendlyLoadError(status: status, fallback: APIClient.bareStatusMessage(status))
        #expect(shown.contains("timed out"))
    }

    // MARK: - Cached copy on failure

    @Test(arguments: [(0, true), (500, true), (503, true), (524, true), (400, false), (403, false), (404, false)])
    func `only a failure that says nothing about the tracker serves the cached copy`(status: Int, serves: Bool) {
        #expect(TrackerLoader.servesCachedCopy(onStatus: status) == serves)
    }

    // MARK: - Favourites file

    @Test func `one unreadable favourite does not take the others with it`() throws {
        let good = #"{"key":"a::e::s","artistSlug":"a","artistName":"A","eraName":"E","songBaseName":"S","songVersionCount":1,"addedAt":0}"#
        let data = Data("[\(good),{\"key\":7},\(good)]".utf8)
        let (entries, dropped) = try FavouritesManager.decodeStored(data)
        #expect(entries.count == 2)
        #expect(dropped == 1)
    }

    @Test func `a favourites file that is not a list still fails as a whole`() {
        #expect(throws: (any Error).self) { try FavouritesManager.decodeStored(Data("{}".utf8)) }
    }
}
