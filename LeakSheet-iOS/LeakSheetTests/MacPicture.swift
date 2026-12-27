#if os(macOS)
import AppKit
import Testing

@MainActor
struct MacPicture: Equatable, @MainActor CustomTestStringConvertible {
    private static let smallestInk = 21

    private let bytes: [UInt8]
    private let columns: Int
    private let rows: Int
    private let scale: CGFloat

    var testDescription: String { "picture of \(columns) × \(rows) pixels" }

    init(of view: NSView) throws {
        let drawn = try #require(view.bitmapImageRepForCachingDisplay(in: view.bounds))
        view.cacheDisplay(in: view.bounds, to: drawn)
        let image = try #require(drawn.cgImage)
        columns = image.width
        rows = image.height
        scale = CGFloat(image.width) / view.bounds.width
        let context = try #require(CGContext(
            data: nil, width: image.width, height: image.height, bitsPerComponent: 8, bytesPerRow: image.width * 4,
            space: CGColorSpace(name: CGColorSpace.sRGB) ?? CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
        ))
        context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        let pixels = try #require(context.data)
        bytes = Array(UnsafeRawBufferPointer(start: pixels, count: image.width * image.height * 4))
    }

    var isBlank: Bool {
        bytes.withUnsafeBytes { bytes in
            guard let start = bytes.baseAddress else { return true }
            return memcmp(start, start + 4, bytes.count - 4) == 0
        }
    }

    func firstInk(in region: CGRect) -> CGPoint? {
        let pixels = pixelRanges(of: region)
        let ground = (4 * columns + 4) * 4
        var left = Int.max
        var top = Int.max
        bytes.withUnsafeBufferPointer { bytes in
            for y in pixels.rows {
                for x in pixels.columns where x < left || top == .max {
                    let at = (y * columns + x) * 4
                    let distance = abs(Int(bytes[at]) - Int(bytes[ground]))
                        + abs(Int(bytes[at + 1]) - Int(bytes[ground + 1]))
                        + abs(Int(bytes[at + 2]) - Int(bytes[ground + 2]))
                    guard distance >= Self.smallestInk else { continue }
                    left = min(left, x)
                    top = min(top, y)
                    break
                }
            }
        }
        return top == .max ? nil : CGPoint(x: CGFloat(left) / scale, y: CGFloat(top) / scale)
    }

    func color(at point: CGPoint) -> (red: UInt8, green: UInt8, blue: UInt8) {
        let at = (Int(point.y * scale) * columns + Int(point.x * scale)) * 4
        return (bytes[at], bytes[at + 1], bytes[at + 2])
    }

    func matches(_ other: MacPicture, in region: CGRect) -> Bool {
        let pixels = pixelRanges(of: region)
        return pixels.rows.allSatisfy { y in
            let row = (y * columns + pixels.columns.lowerBound) * 4..<(y * columns + pixels.columns.upperBound) * 4
            return bytes[row] == other.bytes[row]
        }
    }

    private func pixelRanges(of region: CGRect) -> (columns: Range<Int>, rows: Range<Int>) {
        func range(_ low: CGFloat, _ high: CGFloat, limit: Int) -> Range<Int> {
            let low = min(max(Int(low * scale), 0), limit)
            return low..<max(low, min(Int(high * scale), limit))
        }
        return (range(region.minX, region.maxX, limit: columns), range(region.minY, region.maxY, limit: rows))
    }
}
#endif
