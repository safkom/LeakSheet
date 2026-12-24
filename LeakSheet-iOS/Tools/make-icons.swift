#!/usr/bin/env swift

import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

// MARK: - Palette

struct RGB {
    let r, g, b: CGFloat
    static func hex(_ v: UInt32) -> RGB {
        RGB(
            r: CGFloat((v >> 16) & 0xFF) / 255,
            g: CGFloat((v >> 8) & 0xFF) / 255,
            b: CGFloat(v & 0xFF) / 255
        )
    }
    var gray: RGB {
        let l = 0.2126 * r + 0.7152 * g + 0.0722 * b
        return RGB(r: l, g: l, b: l)
    }
}

enum Variant {
    case light, dark, tinted

    var background: RGB {
        switch self {
        case .light: .hex(0xF2F7F7)
        case .dark: .hex(0x0B1414)
        case .tinted: .hex(0x000000)
        }
    }

    var bodyTop: RGB {
        switch self {
        case .light, .dark: .hex(0x7FE3DC)
        case .tinted: RGB.hex(0x7FE3DC).gray
        }
    }

    var bodyBottom: RGB {
        switch self {
        case .light, .dark: .hex(0x2FB3AE)
        case .tinted: RGB.hex(0x2FB3AE).gray
        }
    }
}

// MARK: - Geometry (defined on a 1024×1024 reference canvas, y-up)

private enum G {
    static let canvas: CGFloat = 1024

    static let center = CGPoint(x: 512, y: 404)
    static let radius: CGFloat = 300
    static let apex = CGPoint(x: 512, y: 916)
}

func dropletPath() -> CGPath {
    let c = G.center, a = G.apex, r = G.radius
    let d = hypot(a.x - c.x, a.y - c.y)
    precondition(d > r, "apex must lie outside the circle")

    let beta = atan2(a.y - c.y, a.x - c.x)
    let gamma = acos(r / d)
    let right = beta - gamma
    let tangent = CGPoint(
        x: c.x + r * cos(right),
        y: c.y + r * sin(right)
    )

    let path = CGMutablePath()
    path.move(to: a)
    path.addLine(to: tangent)
    path.addArc(
        center: c,
        radius: r,
        startAngle: right,
        endAngle: beta + gamma,
        clockwise: true
    )
    path.closeSubpath()
    return path
}

func noteComponents() -> [CGPath] {
    let head = CGMutablePath()
    head.addEllipse(
        in: CGRect(x: -104, y: -76, width: 208, height: 152),
        transform: CGAffineTransform(translationX: 432, y: 330)
            .rotated(by: -20 * .pi / 180)
    )

    let stem = CGMutablePath()
    stem.addRoundedRect(
        in: CGRect(x: 516, y: 330, width: 36, height: 368),
        cornerWidth: 18,
        cornerHeight: 18
    )

    let flag = CGMutablePath()
    flag.move(to: CGPoint(x: 518, y: 698))
    flag.addCurve(
        to: CGPoint(x: 686, y: 452),
        control1: CGPoint(x: 668, y: 662),
        control2: CGPoint(x: 712, y: 556)
    )
    flag.addCurve(
        to: CGPoint(x: 518, y: 566),
        control1: CGPoint(x: 664, y: 528),
        control2: CGPoint(x: 612, y: 556)
    )
    flag.closeSubpath()

    return [head, stem, flag]
}

// MARK: - Drawing

func makeContext(width: Int, height: Int) -> CGContext {
    guard let ctx = CGContext(
        data: nil,
        width: width,
        height: height,
        bitsPerComponent: 8,
        bytesPerRow: 0,
        space: CGColorSpace(name: CGColorSpace.sRGB)!,
        bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
    ) else {
        fatalError("could not create \(width)×\(height) context")
    }
    ctx.interpolationQuality = .high
    ctx.setAllowsAntialiasing(true)
    return ctx
}

func color(_ c: RGB, _ alpha: CGFloat = 1) -> CGColor {
    CGColor(srgbRed: c.r, green: c.g, blue: c.b, alpha: alpha)
}

func fillGradient(_ ctx: CGContext, in rect: CGRect, from top: RGB, to bottom: RGB) {
    let gradient = CGGradient(
        colorsSpace: CGColorSpace(name: CGColorSpace.sRGB)!,
        colors: [color(top), color(bottom)] as CFArray,
        locations: [0, 1]
    )!
    ctx.drawLinearGradient(
        gradient,
        start: CGPoint(x: rect.midX, y: rect.maxY),
        end: CGPoint(x: rect.midX, y: rect.minY),
        options: []
    )
}

func markTransform(size: CGSize, coverage: CGFloat = 1.0) -> CGAffineTransform {
    let s = min(size.width, size.height) / G.canvas * coverage
    return CGAffineTransform(translationX: (size.width - G.canvas * s) / 2,
                             y: (size.height - G.canvas * s) / 2)
        .scaledBy(x: s, y: s)
}

func drawMark(
    _ ctx: CGContext,
    size: CGSize,
    variant: Variant,
    transform: CGAffineTransform
) {
    let droplet = dropletPath().copy(using: [transform])!

    ctx.beginTransparencyLayer(auxiliaryInfo: nil)

    ctx.saveGState()
    ctx.addPath(droplet)
    ctx.clip()
    fillGradient(ctx, in: droplet.boundingBox, from: variant.bodyTop, to: variant.bodyBottom)
    ctx.restoreGState()

    ctx.saveGState()
    ctx.setBlendMode(.destinationOut)
    ctx.setFillColor(CGColor(srgbRed: 0, green: 0, blue: 0, alpha: 1))
    for component in noteComponents() {
        ctx.addPath(component.copy(using: [transform])!)
        ctx.fillPath()
    }
    ctx.restoreGState()

    ctx.endTransparencyLayer()

    drawHighlight(ctx, droplet: droplet, transform: transform)
}

func drawHighlight(_ ctx: CGContext, droplet: CGPath, transform: CGAffineTransform) {
    ctx.saveGState()
    ctx.addPath(droplet)
    ctx.clip()

    let highlight = CGMutablePath()
    let t = CGAffineTransform(translationX: 400, y: 640)
        .rotated(by: -25 * .pi / 180)
        .concatenating(transform)
    highlight.addEllipse(in: CGRect(x: -78, y: -118, width: 156, height: 236), transform: t)

    ctx.addPath(highlight)
    ctx.setFillColor(CGColor(srgbRed: 1, green: 1, blue: 1, alpha: 0.42))
    ctx.fillPath()
    ctx.restoreGState()
}

// MARK: - Whole-icon renderers

func renderSquare(size: Int, variant: Variant) -> CGImage {
    let ctx = makeContext(width: size, height: size)
    let rect = CGRect(x: 0, y: 0, width: size, height: size)

    ctx.setFillColor(color(variant.background))
    ctx.fill(rect)

    drawMark(ctx, size: rect.size, variant: variant, transform: markTransform(size: rect.size))
    return ctx.makeImage()!
}

func renderMac(size: Int, variant: Variant) -> CGImage {
    let ctx = makeContext(width: size, height: size)
    let scale = CGFloat(size) / 1024
    let art = CGRect(x: 100 * scale, y: 100 * scale, width: 824 * scale, height: 824 * scale)
    let radius = 185.4 * scale

    ctx.saveGState()
    ctx.setShadow(
        offset: CGSize(width: 0, height: -10 * scale),
        blur: 20 * scale,
        color: CGColor(srgbRed: 0, green: 0, blue: 0, alpha: 0.25)
    )
    ctx.addPath(CGPath(roundedRect: art, cornerWidth: radius, cornerHeight: radius, transform: nil))
    ctx.setFillColor(color(variant.background))
    ctx.fillPath()
    ctx.restoreGState()

    ctx.saveGState()
    ctx.addPath(CGPath(roundedRect: art, cornerWidth: radius, cornerHeight: radius, transform: nil))
    ctx.clip()
    let inner = markTransform(size: art.size, coverage: 0.92)
        .concatenating(CGAffineTransform(translationX: art.minX, y: art.minY))
    drawMark(ctx, size: art.size, variant: variant, transform: inner)
    ctx.restoreGState()

    return ctx.makeImage()!
}

// MARK: - Output

func write(_ image: CGImage, to path: String) {
    let url = URL(fileURLWithPath: path)
    try! FileManager.default.createDirectory(
        at: url.deletingLastPathComponent(),
        withIntermediateDirectories: true
    )
    guard let dest = CGImageDestinationCreateWithURL(
        url as CFURL, UTType.png.identifier as CFString, 1, nil
    ) else {
        fatalError("could not open \(path) for writing")
    }
    CGImageDestinationAddImage(dest, image, nil)
    guard CGImageDestinationFinalize(dest) else { fatalError("could not write \(path)") }
    print("  \(image.width)×\(image.height)  \(path)")
}

func writeJSON(_ object: Any, to path: String) {
    let url = URL(fileURLWithPath: path)
    try! FileManager.default.createDirectory(
        at: url.deletingLastPathComponent(),
        withIntermediateDirectories: true
    )
    let data = try! JSONSerialization.data(
        withJSONObject: object,
        options: [.prettyPrinted, .sortedKeys]
    )
    try! data.write(to: url)
}

let info: [String: Any] = ["author": "xcode", "version": 1]

// MARK: - iOS + macOS asset catalog

let appIconSet = "LeakSheet/Assets.xcassets/AppIcon.appiconset"
print("iOS + macOS → \(appIconSet)")

for stale in (try? FileManager.default.contentsOfDirectory(atPath: appIconSet)) ?? [] where stale.hasSuffix(".png") {
    try? FileManager.default.removeItem(atPath: "\(appIconSet)/\(stale)")
}

var appIconImages: [[String: Any]] = []

for (variant, name, appearances) in [
    (Variant.light, "AppIcon-light", [] as [[String: String]]),
    (.dark, "AppIcon-dark", [["appearance": "luminosity", "value": "dark"]]),
    (.tinted, "AppIcon-tinted", [["appearance": "luminosity", "value": "tinted"]])
] {
    write(renderSquare(size: 1024, variant: variant), to: "\(appIconSet)/\(name).png")
    var entry: [String: Any] = [
        "filename": "\(name).png",
        "idiom": "universal",
        "platform": "ios",
        "size": "1024x1024"
    ]
    if !appearances.isEmpty { entry["appearances"] = appearances }
    appIconImages.append(entry)
}

for (points, scales) in [(16, [1, 2]), (32, [1, 2]), (128, [1, 2]), (256, [1, 2]), (512, [1, 2])] {
    for scale in scales {
        let px = points * scale
        let name = "AppIcon-mac-\(points)x\(points)@\(scale)x.png"
        write(renderMac(size: px, variant: .light), to: "\(appIconSet)/\(name)")
        appIconImages.append([
            "filename": name,
            "idiom": "mac",
            "scale": "\(scale)x",
            "size": "\(points)x\(points)"
        ])
    }
}

writeJSON(["images": appIconImages, "info": info], to: "\(appIconSet)/Contents.json")

print("done")
