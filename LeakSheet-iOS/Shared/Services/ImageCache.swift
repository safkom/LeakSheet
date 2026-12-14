import CoreGraphics
import Foundation
import ImageIO

actor ImageCache {
    static let shared = ImageCache()

    private let memCache = NSCache<NSString, CGImage>()
    private let session: URLSession
    private let memoryPressure: DispatchSourceMemoryPressure

    private init() {
        memCache.countLimit = 300
        memCache.totalCostLimit = 128 * 1024 * 1024

        let config = URLSessionConfiguration.default
        config.urlCache = URLCache(
            memoryCapacity: 20 * 1024 * 1024,
            diskCapacity: 150 * 1024 * 1024
        )
        config.timeoutIntervalForRequest = 15
        session = URLSession(configuration: config)

        let source = DispatchSource.makeMemoryPressureSource(
            eventMask: [.warning, .critical],
            queue: .main
        )
        memoryPressure = source
        source.setEventHandler { [weak self] in
            Task { [weak self] in await self?.evictAll() }
        }
        source.resume()
    }

    private func evictAll() {
        memCache.removeAllObjects()
    }

    func diskUsageBytes() -> Int64 {
        Int64(session.configuration.urlCache?.currentDiskUsage ?? 0)
    }

    func clearAll() {
        memCache.removeAllObjects()
        session.configuration.urlCache?.removeAllCachedResponses()
    }

    private nonisolated static func cacheKey(_ url: URL, _ maxPixelSize: Int) -> NSString {
        "\(url.absoluteString)#\(maxPixelSize)" as NSString
    }

    func cachedImage(for url: URL, maxPixelSize: Int = 1600) -> CGImage? {
        memCache.object(forKey: Self.cacheKey(url, maxPixelSize))
    }

    func loadImage(from url: URL, maxPixelSize: Int = 1280) async -> CGImage? {
        let key = Self.cacheKey(url, maxPixelSize)
        if let hit = memCache.object(forKey: key) { return hit }

        for attempt in 0...1 {
            guard let (data, response) = try? await session.data(from: url) else { return nil }
            if let http = response as? HTTPURLResponse, Self.isTransient(http.statusCode) {
                guard attempt == 0, !Task.isCancelled else { return nil }
                try? await Task.sleep(for: .seconds(Self.retryDelay(after: http)))
                continue
            }
            guard let image = await Self.downsampledOffActor(data: data, maxPixelSize: maxPixelSize)
            else { return nil }
            memCache.setObject(image, forKey: key, cost: image.width * image.height * 4)
            return image
        }
        return nil
    }

    nonisolated static func isTransient(_ status: Int) -> Bool {
        status == 429 || (500...599).contains(status)
    }

    nonisolated static func retryDelay(after response: HTTPURLResponse) -> Double {
        let header = response.value(forHTTPHeaderField: "Retry-After").flatMap(Double.init) ?? 1
        return min(max(header, 0.5), 3)
    }

    private nonisolated static func downsampledOffActor(
        data: Data, maxPixelSize: Int
    ) async -> CGImage? {
        await Task.detached(priority: .userInitiated) {
            Self.downsampled(data: data, maxPixelSize: maxPixelSize)
        }.value
    }

    private nonisolated static func downsampled(data: Data, maxPixelSize: Int) -> CGImage? {
        let sourceOptions = [kCGImageSourceShouldCache: false] as CFDictionary
        guard let source = CGImageSourceCreateWithData(data as CFData, sourceOptions) else {
            return nil
        }
        let thumbnailOptions = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceShouldCacheImmediately: true,
            kCGImageSourceThumbnailMaxPixelSize: maxPixelSize
        ] as CFDictionary
        return CGImageSourceCreateThumbnailAtIndex(source, 0, thumbnailOptions)
    }
}
