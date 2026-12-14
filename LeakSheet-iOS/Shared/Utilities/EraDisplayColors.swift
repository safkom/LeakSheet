import SwiftUI

nonisolated struct EraDisplayColors: Equatable, Sendable {
    private static func darkDimming(forLuminance luminance: Double) -> Double {
        var scale = 0.55
        while scale > 0.20 && luminance * pow(scale, 2.2) > 0.055 {
            scale -= 0.01
        }
        return scale
    }

    let dominant: Color
    let title: Color
    let body: Color
    let border: Color
    let gradientTop: Color
    let gradientBottom: Color
    let panel: Color
    let readableHeader: Color

    @MainActor
    static func derive(from dominant: Color, in scheme: ColorScheme = .dark) -> EraDisplayColors {
        let (redValue, greenValue, blueValue) = dominant.rgbComponents(in: scheme)
        let topSolid: Color
        let bottomSolid: Color
        if scheme == .dark {
            let scale = Self.darkDimming(forLuminance: dominant.relativeLuminance(in: scheme))
            topSolid = Color(red: redValue * scale, green: greenValue * scale, blue: blueValue * scale)
            let bottomScale = scale * (0.40 / 0.55)
            bottomSolid = Color(
                red: redValue * bottomScale,
                green: greenValue * bottomScale,
                blue: blueValue * bottomScale
            )
        } else {
            topSolid = dominant.blended(with: .white, fraction: 0.68, in: scheme)
            bottomSolid = dominant.blended(with: .white, fraction: 0.82, in: scheme)
        }
        let top = topSolid.opacity(0.95)
        let bottom = bottomSolid.opacity(0.90)

        let effective = topSolid.relativeLuminance(in: scheme) >= bottomSolid.relativeLuminance(in: scheme)
            ? topSolid : bottomSolid
        let title = Color.preferredText(on: effective, in: scheme)
        let panel = dominant.tint(lightnessOf: .lsCard, maxChroma: scheme == .dark ? 0.028 : 0.018, in: scheme)
        return EraDisplayColors(
            dominant: dominant,
            title: title,
            body: title.opacity(0.78),
            border: title.opacity(0.18),
            gradientTop: top,
            gradientBottom: bottom,
            panel: panel,
            readableHeader: dominant.ensureReadable(against: panel, in: scheme)
        )
    }
}
