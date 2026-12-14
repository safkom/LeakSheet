import Foundation
import Testing

@testable import LeakSheet

struct CacheServiceTests {
    private func makeService() -> (CacheService, URL) {
        let dir = FileManager.default.temporaryDirectory
            .appending(path: "CacheServiceTests-\(UUID().uuidString)")
        return (CacheService(directory: dir, sweepOnInit: false), dir)
    }

    private let artistJSON = Data(#"{"name": "Test", "slug": "test", "eras": []}"#.utf8)

    @Test func `round trip stores raw bytes and etag`() async throws {
        let (service, dir) = makeService()
        defer { try? FileManager.default.removeItem(at: dir) }

        await service.cacheTracker(url: "https://example.com/sheet", data: artistJSON, etag: "abc123")
        let entry = try #require(await service.getCachedTracker(for: "https://example.com/sheet"))
        #expect(entry.data == artistJSON)
        #expect(entry.etag == "abc123")

        let artist = try #require(await service.getCachedArtist(for: "https://example.com/sheet"))
        #expect(artist.slug == "test")
    }

    @Test func `long urls sharing a prefix do not collide`() async throws {
        let (service, dir) = makeService()
        defer { try? FileManager.default.removeItem(at: dir) }

        let base = "https://docs.google.com/spreadsheets/d/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
        let urlA = base + "111/edit"
        let urlB = base + "222/edit"

        await service.cacheTracker(url: urlA, data: Data(#"{"name": "A", "slug": "a", "eras": []}"#.utf8), etag: "a")
        await service.cacheTracker(url: urlB, data: Data(#"{"name": "B", "slug": "b", "eras": []}"#.utf8), etag: "b")

        let a = try #require(await service.getCachedArtist(for: urlA))
        let b = try #require(await service.getCachedArtist(for: urlB))
        #expect(a.slug == "a")
        #expect(b.slug == "b")
    }

    @Test func `version mismatch discards entry`() async throws {
        let (service, dir) = makeService()
        defer { try? FileManager.default.removeItem(at: dir) }

        await service.cacheTracker(url: "https://example.com/x", data: artistJSON, etag: "e")
        let file = await service.cacheFileForTesting(url: "https://example.com/x")
        let meta = await service.metaFileForTesting(url: "https://example.com/x")

        var raw = try #require(try JSONSerialization.jsonObject(with: Data(contentsOf: meta)) as? [String: Any])
        raw["version"] = 2
        try JSONSerialization.data(withJSONObject: raw).write(to: meta)

        #expect(await service.getCachedTracker(for: "https://example.com/x") == nil)
        #expect(!FileManager.default.fileExists(atPath: file.path))
        #expect(!FileManager.default.fileExists(atPath: meta.path))
    }

    @Test func `v1 orphan files are swept on init`() async throws {
        let dir = FileManager.default.temporaryDirectory
            .appending(path: "CacheServiceTests-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }

        let orphan = dir.appending(path: "tracker_aHR0cHM6Ly9leGFtcGxlLmNvbQ==.json")
        try Data("{}".utf8).write(to: orphan)

        let service = CacheService(directory: dir, sweepOnInit: false)
        await service.sweepLegacyEntries()
        #expect(!FileManager.default.fileExists(atPath: orphan.path))
    }

    @Test func `touch keeps an old entry through the age sweep`() async throws {
        let (service, dir) = makeService()
        defer { try? FileManager.default.removeItem(at: dir) }
        let url = "https://example.com/daily"
        await service.cacheTracker(url: url, data: artistJSON, etag: "e")
        let file = await service.cacheFileForTesting(url: url)
        let meta = await service.metaFileForTesting(url: url)
        let old = [FileAttributeKey.modificationDate: Date.now.addingTimeInterval(-40 * 24 * 3600)]
        for f in [file, meta] { try FileManager.default.setAttributes(old, ofItemAtPath: f.path) }

        await service.touch(url: url)
        await service.sweepLegacyEntries()
        #expect(await service.getCachedEtag(for: url) == "e")
    }

    @Test func `cache size reflects stored entries and clears`() async throws {
        let (service, dir) = makeService()
        defer { try? FileManager.default.removeItem(at: dir) }

        #expect(await service.cacheSizeBytes() == 0)
        await service.cacheTracker(url: "https://example.com/y", data: artistJSON, etag: "e")
        #expect(await service.cacheSizeBytes() > 0)
        await service.clearCache()
        #expect(await service.cacheSizeBytes() == 0)
    }

    @Test func `etag lookup`() async throws {
        let (service, dir) = makeService()
        defer { try? FileManager.default.removeItem(at: dir) }

        await service.cacheTracker(url: "https://example.com/z", data: artistJSON, etag: "W/xyz")
        #expect(await service.getCachedEtag(for: "https://example.com/z") == "W/xyz")
        #expect(await service.getCachedEtag(for: "https://example.com/missing") == nil)
    }

    // MARK: - Metadata sidecar

    @Test func `caching writes a sidecar alongside the payload`() async throws {
        let (service, dir) = makeService()
        defer { try? FileManager.default.removeItem(at: dir) }

        let url = "https://example.com/meta"
        await service.cacheTracker(url: url, data: artistJSON, etag: "sidecar-etag")

        let metaPath = await service.metaFileForTesting(url: url)
        #expect(FileManager.default.fileExists(atPath: metaPath.path))
        let size = try #require(try metaPath.resourceValues(forKeys: [.fileSizeKey]).fileSize)
        #expect(size < 512)

        let meta = try #require(await service.getCachedMeta(for: url))
        #expect(meta.etag == "sidecar-etag")
    }

    @Test func `the sidecar is read without touching the payload`() async throws {
        let (service, dir) = makeService()
        defer { try? FileManager.default.removeItem(at: dir) }

        let url = "https://example.com/detached"
        await service.cacheTracker(url: url, data: artistJSON, etag: "e1")
        try Data("not json at all".utf8).write(to: await service.cacheFileForTesting(url: url))

        #expect(await service.getCachedEtag(for: url) == "e1")
    }

    @Test func `an entry with no sidecar is discarded, not trusted`() async throws {
        let (service, dir) = makeService()
        defer { try? FileManager.default.removeItem(at: dir) }

        let url = "https://example.com/legacy"
        await service.cacheTracker(url: url, data: artistJSON, etag: "old")
        try FileManager.default.removeItem(at: await service.metaFileForTesting(url: url))

        #expect(await service.getCachedEtag(for: url) == nil)
        #expect(await service.getCachedTracker(for: url) == nil)
        #expect(!FileManager.default.fileExists(atPath: await service.cacheFileForTesting(url: url).path))
    }

    @Test func `the payload file is the raw response, not a JSON envelope`() async throws {
        let (service, dir) = makeService()
        defer { try? FileManager.default.removeItem(at: dir) }

        await service.cacheTracker(url: "https://example.com/raw", data: artistJSON, etag: "e")
        let onDisk = try Data(contentsOf: await service.cacheFileForTesting(url: "https://example.com/raw"))
        #expect(onDisk == artistJSON)
    }

    @Test func `a sidecar without its payload is not treated as a valid cache`() async throws {
        let (service, dir) = makeService()
        defer { try? FileManager.default.removeItem(at: dir) }

        let url = "https://example.com/orphan-meta"
        await service.cacheTracker(url: url, data: artistJSON, etag: "e")
        try FileManager.default.removeItem(at: await service.cacheFileForTesting(url: url))

        #expect(await service.getCachedMeta(for: url) == nil)
    }

    @Test func `removing an entry removes its sidecar`() async throws {
        let (service, dir) = makeService()
        defer { try? FileManager.default.removeItem(at: dir) }

        let url = "https://example.com/gone"
        await service.cacheTracker(url: url, data: artistJSON, etag: "e")
        await service.removeTracker(for: url)

        #expect(!FileManager.default.fileExists(atPath: await service.metaFileForTesting(url: url).path))
        #expect(await service.getCachedMeta(for: url) == nil)
    }

    @Test func `the legacy sweep spares sidecars`() async throws {
        let (service, dir) = makeService()
        defer { try? FileManager.default.removeItem(at: dir) }

        let url = "https://example.com/swept"
        await service.cacheTracker(url: url, data: artistJSON, etag: "e")
        await service.sweepLegacyEntries()

        #expect(FileManager.default.fileExists(atPath: await service.metaFileForTesting(url: url).path))
        #expect(await service.getCachedEtag(for: url) == "e")
    }

    @Test func `clearing the cache removes sidecars too`() async throws {
        let (service, dir) = makeService()
        defer { try? FileManager.default.removeItem(at: dir) }

        await service.cacheTracker(url: "https://example.com/c1", data: artistJSON, etag: "e")
        await service.clearCache()
        #expect(await service.cacheSizeBytes() == 0)
        #expect(await service.getCachedMeta(for: "https://example.com/c1") == nil)
    }

    @Test func `spellings of one tracker share one entry`() async throws {
        let (service, dir) = makeService()
        defer { try? FileManager.default.removeItem(at: dir) }
        await service.cacheTracker(
            url: "yetracker.net", data: Data(#"{"name": "Ye", "slug": "ye", "eras": []}"#.utf8), etag: "e1"
        )
        #expect(await service.getCachedEtag(for: "https://yetracker.net/") == "e1")
    }

    @Test func `an old entry is still returned, not deleted`() async throws {
        let (service, dir) = makeService()
        defer { try? FileManager.default.removeItem(at: dir) }
        let url = "https://example.com/old"
        await service.cacheTracker(url: url, data: Data(#"{"name": "O", "slug": "o", "eras": []}"#.utf8), etag: "o")
        let meta = await service.metaFileForTesting(url: url)
        let old = #"{"etag":"o","timestamp":0,"version":3}"#
        try Data(old.utf8).write(to: meta)
        #expect(await service.getCachedArtist(for: url)?.slug == "o")
    }

    @Test func `cacheTracker overwrites data and etag for the same url`() async throws {
        let (service, dir) = makeService()
        defer { try? FileManager.default.removeItem(at: dir) }
        let url = "https://example.com/refetch"
        let fresh = Data(#"{"name": "Fresh", "slug": "fresh", "eras": []}"#.utf8)

        await service.cacheTracker(url: url, data: artistJSON, etag: "old")
        await service.cacheTracker(url: url, data: fresh, etag: "new")

        let entry = try #require(await service.getCachedTracker(for: url))
        #expect(entry.data == fresh)
        #expect(entry.etag == "new")
    }
}
