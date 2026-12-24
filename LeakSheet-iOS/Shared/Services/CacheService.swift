import CryptoKit
import Foundation

actor CacheService {
    static let shared = CacheService()

    private let cacheDirectory: URL

    struct CachedEntry: Codable, Sendable {
        let data: Data
        let etag: String
    }

    private static let currentVersion = 3
    private static let maxAge: TimeInterval = 30 * 24 * 3600

    init(directory: URL? = nil, sweepOnInit: Bool = true) {
        cacheDirectory = directory
            ?? URL.cachesDirectory.appending(path: "LeakSheet", directoryHint: .isDirectory)
        try? FileManager.default.createDirectory(at: cacheDirectory, withIntermediateDirectories: true)
        guard sweepOnInit else { return }
        let directoryToSweep = cacheDirectory
        Task.detached(priority: .utility) {
            Self.sweepLegacyFiles(in: directoryToSweep)
        }
    }

    struct CachedMeta: Codable, Sendable {
        let etag: String
        let timestamp: Date
        var version: Int = CacheService.currentVersion
    }

    private func digest(for url: String) -> String {
        let key = TrackerURLNormalizer.normalize(url)
        return SHA256.hash(data: Data(key.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    private func cacheFile(for url: String) -> URL {
        cacheDirectory.appending(path: "tracker_\(digest(for: url)).json")
    }

    private func metaFile(for url: String) -> URL {
        cacheDirectory.appending(path: "tracker_\(digest(for: url))_meta.json")
    }

    func cacheFileForTesting(url: String) -> URL {
        cacheFile(for: url)
    }

    func metaFileForTesting(url: String) -> URL {
        metaFile(for: url)
    }

    func getCachedTracker(for url: String) -> CachedEntry? {
        guard let meta = readMeta(for: url), meta.version == Self.currentVersion else {
            removeTracker(for: url)
            return nil
        }
        guard let data = try? Data(contentsOf: cacheFile(for: url)) else { return nil }
        return CachedEntry(data: data, etag: meta.etag)
    }

    func getCachedArtist(for url: String) -> Artist? {
        guard let entry = getCachedTracker(for: url) else { return nil }
        return Self.decodeArtist(from: entry.data)
    }

    private nonisolated static func decodeArtist(from data: Data) -> Artist? {
        try? JSONDecoder().decode(Artist.self, from: data)
    }

    func getCachedMeta(for url: String) -> CachedMeta? {
        guard let meta = readMeta(for: url),
              meta.version == Self.currentVersion,
              FileManager.default.fileExists(atPath: cacheFile(for: url).path)
        else { return nil }
        return meta
    }

    private func readMeta(for url: String) -> CachedMeta? {
        guard let data = try? Data(contentsOf: metaFile(for: url)) else { return nil }
        return try? JSONDecoder().decode(CachedMeta.self, from: data)
    }

    func getCachedEtag(for url: String) -> String? {
        getCachedMeta(for: url)?.etag
    }

    func cacheTracker(url: String, data: Data, etag: String) {
        let timestamp = Date.now
        do {
            try data.write(to: cacheFile(for: url), options: .atomic)
        } catch {
            Telemetry.report("Could not cache a tracker: \(Telemetry.code(of: error))", category: "Storage")
            return
        }
        writeMeta(CachedMeta(etag: etag, timestamp: timestamp), for: url)
    }

    private func writeMeta(_ meta: CachedMeta, for url: String) {
        guard let data = try? JSONEncoder().encode(meta) else { return }
        try? data.write(to: metaFile(for: url), options: .atomic)
    }

    func touch(url: String) {
        let now = [FileAttributeKey.modificationDate: Date.now]
        try? FileManager.default.setAttributes(now, ofItemAtPath: cacheFile(for: url).path)
        try? FileManager.default.setAttributes(now, ofItemAtPath: metaFile(for: url).path)
    }

    func removeTracker(for url: String) {
        try? FileManager.default.removeItem(at: cacheFile(for: url))
        try? FileManager.default.removeItem(at: metaFile(for: url))
    }

    func clearCache() {
        for file in trackerFiles() {
            try? FileManager.default.removeItem(at: file)
        }
    }

    func cacheSizeBytes() -> Int64 {
        trackerFiles().reduce(0) { total, file in
            let size = (try? file.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
            return total + Int64(size)
        }
    }

    func sweepLegacyEntries() {
        Self.sweepLegacyFiles(in: cacheDirectory)
    }

    private nonisolated static func sweepLegacyFiles(in directory: URL) {
        let files = (try? FileManager.default.contentsOfDirectory(
            at: directory,
            includingPropertiesForKeys: [.contentModificationDateKey]
        )) ?? []
        for file in files where file.lastPathComponent.hasPrefix("tracker_") {
            let modified = (try? file.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate
            if let modified, Date.now.timeIntervalSince(modified) > maxAge {
                try? FileManager.default.removeItem(at: file)
                continue
            }
            var stem = file.deletingPathExtension().lastPathComponent.dropFirst("tracker_".count)
            if stem.hasSuffix("_meta") { stem = stem.dropLast("_meta".count) }
            let isHexKey = stem.count == 64 && stem.allSatisfy { $0.isHexDigit && !$0.isUppercase }
            if !isHexKey {
                try? FileManager.default.removeItem(at: file)
            }
        }
    }

    private func trackerFiles() -> [URL] {
        let files = (try? FileManager.default.contentsOfDirectory(
            at: cacheDirectory,
            includingPropertiesForKeys: [.fileSizeKey]
        )) ?? []
        return files.filter { $0.lastPathComponent.hasPrefix("tracker_") }
    }
}
