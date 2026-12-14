import CoreGraphics
import SwiftUI

actor EraColorExtractor {
    static let shared = EraColorExtractor()

    private var cache: [String: [Double]]
    private static let cacheKey = "leaksheet_era_rgb_v3"
    private var insertionOrder: [String] = []
    private var flushTask: Task<Void, Never>?

    private init() {
        UserDefaults.standard.removeObject(forKey: "leaksheet_era_rgb_v2")
        cache = UserDefaults.standard.dictionary(forKey: Self.cacheKey) as? [String: [Double]] ?? [:]
        insertionOrder = Array(cache.keys)
    }

    // MARK: - Public API

    func extractColor(fromImage image: CGImage, cacheKey: String) async -> Color? {
        if let cached = cache[cacheKey] {
            return color(from: cached)
        }
        guard let rgb = await Self.dominantRGBOffActor(from: image) else { return nil }
        cache(rgb, forKey: cacheKey)
        return Color(red: rgb.red, green: rgb.green, blue: rgb.blue)
    }

    func extractColor(from url: URL, cacheKey: String) async -> Color? {
        if let cached = cache[cacheKey] {
            return color(from: cached)
        }
        guard let image = await ImageCache.shared.loadImage(from: url, maxPixelSize: 128) else { return nil }
        guard let rgb = await Self.dominantRGBOffActor(from: image) else { return nil }
        cache(rgb, forKey: cacheKey)
        return Color(red: rgb.red, green: rgb.green, blue: rgb.blue)
    }

    nonisolated static func cachedColors() -> [String: Color] {
        let raw = UserDefaults.standard.dictionary(forKey: cacheKey) as? [String: [Double]] ?? [:]
        return raw.compactMapValues { rgb in
            guard rgb.count == 3 else { return nil }
            return Color(red: rgb[0], green: rgb[1], blue: rgb[2])
        }
    }

    nonisolated private static func dominantRGBOffActor(from image: CGImage) async -> RGB? {
        await Task.detached(priority: .userInitiated) {
            Self.dominantRGB(from: image)
        }.value
    }

    // MARK: - Dominant RGB extraction (ColorThief-style median cut approximation)

    struct RGB: Sendable { let red, green, blue: Double }

    private nonisolated static func samplePixels(
        _ pixels: UnsafeMutablePointer<UInt8>,
        width: Int,
        height: Int
    ) -> [Pixel] {
        var samples: [Pixel] = []
        samples.reserveCapacity((width / 2 + 1) * (height / 2 + 1))
        for yPos in Swift.stride(from: 0, to: height, by: 2) {
            for xPos in Swift.stride(from: 0, to: width, by: 2) {
                let offset = (yPos * width + xPos) * 4
                let red = Int(pixels[offset]), green = Int(pixels[offset + 1]), blue = Int(pixels[offset + 2])
                let transparent = Int(pixels[offset + 3]) < 125
                let white = red > 250 && green > 250 && blue > 250
                if !transparent && !white { samples.append(Pixel(red: red, green: green, blue: blue)) }
            }
        }
        return samples
    }

    nonisolated static func dominantRGB(from cgImage: CGImage) -> RGB? {
        let sampleW = min(cgImage.width, 100)
        let sampleH = min(cgImage.height, 100)

        guard let context = CGContext(
            data: nil,
            width: sampleW,
            height: sampleH,
            bitsPerComponent: 8,
            bytesPerRow: sampleW * 4,
            space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
        ) else { return nil }

        context.draw(cgImage, in: CGRect(x: 0, y: 0, width: sampleW, height: sampleH))
        guard let data = context.data else { return nil }
        let pixels = data.bindMemory(to: UInt8.self, capacity: sampleW * sampleH * 4)
        let samples = samplePixels(pixels, width: sampleW, height: sampleH)
        guard !samples.isEmpty else { return nil }

        var boxes: [ArraySlice<Pixel>] = [samples[...]]
        for _ in 0..<3 {
            var next: [ArraySlice<Pixel>] = []
            for box in boxes {
                if box.count < 2 { next.append(box); continue }
                next.append(contentsOf: Self.medianSplit(box))
            }
            boxes = next
        }

        guard let best = boxes.max(by: { $0.count < $1.count }), !best.isEmpty else { return nil }

        var rSum = 0, gSum = 0, bSum = 0
        for pixel in best { rSum += pixel.red; gSum += pixel.green; bSum += pixel.blue }
        let count = Double(best.count)
        return RGB(red: Double(rSum) / count / 255.0, green: Double(gSum) / count / 255.0,
                   blue: Double(bSum) / count / 255.0)
    }

    private struct Pixel: Sendable { let red, green, blue: Int }

    nonisolated private static func medianSplit(_ box: ArraySlice<Pixel>) -> [ArraySlice<Pixel>] {
        var minR = 255, maxR = 0, minG = 255, maxG = 0, minB = 255, maxB = 0
        for pixel in box {
            minR = min(minR, pixel.red); maxR = max(maxR, pixel.red)
            minG = min(minG, pixel.green); maxG = max(maxG, pixel.green)
            minB = min(minB, pixel.blue); maxB = max(maxB, pixel.blue)
        }
        let rangeR = maxR - minR, rangeG = maxG - minG, rangeB = maxB - minB

        var sorted = Array(box)
        if rangeR >= rangeG && rangeR >= rangeB {
            sorted.sort { $0.red < $1.red }
        } else if rangeG >= rangeB {
            sorted.sort { $0.green < $1.green }
        } else {
            sorted.sort { $0.blue < $1.blue }
        }
        let mid = sorted.count / 2
        return [sorted[..<mid], sorted[mid...]]
    }

    // MARK: - Cache helpers

    private func color(from cached: [Double]) -> Color? {
        guard cached.count == 3 else { return nil }
        return Color(red: cached[0], green: cached[1], blue: cached[2])
    }

    private func cache(_ rgb: RGB, forKey key: String) {
        if cache[key] == nil { insertionOrder.append(key) }
        cache[key] = [rgb.red, rgb.green, rgb.blue]
        Self.evict(cache: &cache, insertionOrder: &insertionOrder)
        scheduleFlush()
    }

    static let cacheLimit = 200

    nonisolated static func evict(
        cache: inout [String: [Double]], insertionOrder: inout [String]
    ) {
        guard cache.count > cacheLimit else { return }
        let excess = min(cache.count - cacheLimit, insertionOrder.count)
        for key in insertionOrder.prefix(excess) { cache.removeValue(forKey: key) }
        insertionOrder.removeFirst(excess)
    }

    private func scheduleFlush() {
        flushTask?.cancel()
        flushTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(2))
            guard !Task.isCancelled else { return }
            await self?.flushCache()
        }
    }

    private func flushCache() {
        UserDefaults.standard.set(cache, forKey: Self.cacheKey)
    }

    func flush() {
        guard flushTask != nil else { return }
        flushTask?.cancel()
        flushTask = nil
        flushCache()
    }
}
