import SwiftUI
import Testing

@testable import LeakSheet

@Suite("Design token colors")
struct DesignTokensColorTests {
    private let tolerance = 0.002

    private func expectComponents(
        _ color: Color,
        _ expected: (Double, Double, Double),
        _ label: String,
        sourceLocation: SourceLocation = #_sourceLocation
    ) {
        let (r, g, b) = color.rgbComponents()
        #expect(abs(r - expected.0) < tolerance, "\(label) red", sourceLocation: sourceLocation)
        #expect(abs(g - expected.1) < tolerance, "\(label) green", sourceLocation: sourceLocation)
        #expect(abs(b - expected.2) < tolerance, "\(label) blue", sourceLocation: sourceLocation)
    }

    @Test("Hex literals round-trip exactly")
    func hexLiterals() {
        expectComponents(.lsBorder, (0x24 / 255, 0x24 / 255, 0x24 / 255), "lsBorder")
        expectComponents(.lsDim, (0x59 / 255, 0x59 / 255, 0x59 / 255), "lsDim")
        expectComponents(.lsError, (0xF8 / 255, 0x51 / 255, 0x49 / 255), "lsError")
        expectComponents(.lsFavourite, (0xE8 / 255, 0x40 / 255, 0x57 / 255), "lsFavourite")
    }

    @Test("HSB literals resolve to their RGB equivalent")
    func hsbLiterals() {
        expectComponents(.lsPrimary, (0.331, 0.541, 0.96), "lsPrimary")
        expectComponents(.badgeOG, (0.96, 0.672, 0.096), "badgeOG")
        expectComponents(.badgeNA, (0.92, 0.92, 0.92), "badgeNA")
    }

    @Test("Adaptive tokens resolve differently per appearance")
    func adaptiveResolvesPerScheme() {
        for (color, label) in [
            (Color.lsBackground, "lsBackground"),
            (Color.lsCard, "lsCard"),
            (Color.badgeOG, "badgeOG"),
            (Color.lsAccent, "lsAccent")
        ] {
            let dark = color.rgbComponents(in: .dark)
            let light = color.rgbComponents(in: .light)
            #expect(dark != light, "\(label) resolves identically in both appearances")
        }
        #expect(Color.lsBackground.relativeLuminance(in: .dark) < 0.05)
        #expect(Color.lsBackground.relativeLuminance(in: .light) > 0.8)
    }

    @Test("Black and white anchor the luminance scale")
    func luminanceAnchors() {
        #expect(Color.black.relativeLuminance() < 0.001)
        #expect(Color.white.relativeLuminance() > 0.999)
        #expect(abs(Color.white.contrastRatio(against: .black) - 21.0) < 0.01)
    }

    @Test("ensureReadable reaches AA contrast in both appearances", arguments: [ColorScheme.dark, .light])
    func ensureReadable(scheme: ColorScheme) {
        let start = scheme == .dark ? Color(hex: 0x1A1A1A) : Color(hex: 0xF2F2F2)
        let fixed = start.ensureReadable(against: .lsBackground, in: scheme)
        #expect(fixed.contrastRatio(against: .lsBackground, in: scheme) >= 4.5)
    }

    @Test("preferredText picks the higher-contrast candidate")
    func preferredText() {
        #expect(Color.preferredText(on: .black).rgbComponents().red > 0.9)
        #expect(Color.preferredText(on: .white).rgbComponents().red < 0.1)
        let midGrey = Color(hex: 0x868686)
        #expect(Color.preferredText(on: midGrey).rgbComponents().red < 0.1)
        for value in stride(from: 0.0, through: 1.0, by: 0.05) {
            let backdrop = Color(red: value, green: value, blue: value)
            let picked = Color.preferredText(on: backdrop)
            let other: Color = picked.rgbComponents().red > 0.5 ? .black : .white
            #expect(picked.contrastRatio(against: backdrop) >= other.contrastRatio(against: backdrop))
        }
    }

    // MARK: - Palette contrast

    @Test("Badge pills clear AA", arguments: [ColorScheme.dark, .light])
    func badgePillContrast(scheme: ColorScheme) {
        for (color, label) in Self.badgeTones {
            let pill = color.blended(with: .lsBackground, fraction: 0.85, in: scheme)
            expectAA(color, on: pill, label, scheme)
        }
    }

    @Test("Credit tags clear AA", arguments: [ColorScheme.dark, .light])
    func creditTagContrast(scheme: ColorScheme) {
        for (color, label) in Self.creditTones {
            let tag = color.blended(with: .lsBackground, fraction: 0.85, in: scheme)
            expectAA(color, on: tag, label, scheme)
        }
    }

    @Test("Body tones clear AA on the app background", arguments: [ColorScheme.dark, .light])
    func onBackgroundContrast(scheme: ColorScheme) {
        for (color, label) in [
            (Color.lsError, "lsError"), (.lsAccent, "lsAccent"), (
                .lsFavourite,
                "lsFavourite"
            ), (.lsWarning, "lsWarning"),
            (.lsSuccess, "lsSuccess")
        ] {
            expectAA(color, on: .lsBackground, label, scheme)
        }
        #expect(Color.lsStar.contrastRatio(against: .lsBackground, in: scheme) >= 3, "lsStar \(scheme)")
    }

    @Test("Tracker warnings clear AA on their label", arguments: [ColorScheme.dark, .light])
    func trackerWarningContrast(scheme: ColorScheme) {
        expectAA(.lsWarning, on: .lsCard, "outdated", scheme)
        expectAA(.lsError, on: .lsCard, "dead links", scheme)
    }

    private func expectAA(
        _ color: Color, on background: Color, _ label: String, _ scheme: ColorScheme,
        sourceLocation: SourceLocation = #_sourceLocation
    ) {
        let ratio = color.contrastRatio(against: background, in: scheme)
        #expect(
            ratio >= 4.5,
            "\(label) reads at \(String(format: "%.2f", ratio)):1 in \(scheme)",
            sourceLocation: sourceLocation
        )
    }

    private static let badgeTones: [(Color, String)] = [
        (.badgeOG, "badgeOG"), (.badgeLossless, "badgeLossless"), (.badgeHQ, "badgeHQ"),
        (.badgeCD, "badgeCD"), (.badgeLQ, "badgeLQ"), (.badgeNA, "badgeNA"), (.badgeRec, "badgeRec"),
        (.badgeOGFile, "badgeOGFile"), (.badgeFull, "badgeFull"), (.badgeTagged, "badgeTagged"),
        (.badgePartial, "badgePartial"), (.badgeSnippet, "badgeSnippet"),
        (.badgeConfirmed, "badgeConfirmed"), (.badgeBeatOnly, "badgeBeatOnly"),
        (.badgeStem, "badgeStem"), (.badgeUnavailable, "badgeUnavailable"),
        (.badgeRumored, "badgeRumored"), (.badgeConflicting, "badgeConflicting"),
        (.badgeEntryType, "badgeEntryType"),
        (.lsAccent, "lsAccent")
    ]

    private static let creditTones: [(Color, String)] = [
        (CreditType.featuring.color, "credit.featuring"),
        (CreditType.producers.color, "credit.producers"),
        (CreditType.collaboration.color, "credit.collaboration"),
        (CreditType.refs.color, "credit.refs"),
        (CreditType.director.color, "credit.director"),
        (CreditType.creditedArtists.color, "credit.creditedArtists")
    ]
}

@Suite("Era card contrast")
@MainActor
struct EraDisplayColorsContrastTests {
    private static let dominants: [(Color, String)] = [
        (Color(hex: 0x101014), "near-black"),
        (Color(hex: 0xF4F1EC), "near-white"),
        (Color(hex: 0xE02020), "saturated red"),
        (Color(hex: 0x1E3A8A), "deep navy"),
        (Color(hex: 0x7A7A7A), "mid grey"),
        (Color(hex: 0xC9A227), "gold"),
        (Color(hex: 0x2F6B4F), "forest"),
        (Color(hex: 0x000000), "black"),
        (Color(hex: 0xFFFFFF), "white"),
        (Color(hex: 0x1227B7), "royal blue"),
        (Color(hex: 0x7E5797), "purple"),
        (Color(hex: 0x9E3A25), "brick")
    ]

    @Test("Card title clears AA on both gradient stops", arguments: [ColorScheme.dark, .light])
    func titleContrast(scheme: ColorScheme) {
        for (dominant, label) in Self.dominants {
            let colors = EraDisplayColors.derive(from: dominant, in: scheme)
            for (stop, which) in [(colors.gradientTop, "top"), (colors.gradientBottom, "bottom")] {
                let ratio = colors.title.contrastRatio(against: stop, in: scheme)
                #expect(
                    ratio >= 4.5,
                    "\(label) title on \(which) stop: \(String(format: "%.2f", ratio)):1 in \(scheme)"
                )
            }
        }
    }

    @Test("Songs panel lightness does not depend on the cover", arguments: [ColorScheme.dark, .light])
    func panelLightness(scheme: ColorScheme) {
        let card = Color.lsCard.relativeLuminance(in: scheme)
        for (dominant, label) in Self.dominants {
            let panel = EraDisplayColors.derive(from: dominant, in: scheme).panel
            let ratio = panel.relativeLuminance(in: scheme) / card
            #expect(
                abs(ratio - 1) < 0.1,
                "\(label) panel luminance is \(String(format: "%.2f", ratio))x lsCard in \(scheme)"
            )
        }
    }

    @Test("Era header clears AA on the songs panel and on the page", arguments: [ColorScheme.dark, .light])
    func headerContrast(scheme: ColorScheme) {
        for (dominant, label) in Self.dominants {
            let colors = EraDisplayColors.derive(from: dominant, in: scheme)
            for (backdrop, which) in [(colors.panel, "panel"), (Color.lsBackground, "page")] {
                let ratio = colors.readableHeader.contrastRatio(against: backdrop, in: scheme)
                #expect(ratio >= 4.5, "\(label) header on \(which): \(String(format: "%.2f", ratio)):1 in \(scheme)")
            }
        }
    }

    @Test func `a neutral cover gives a neutral panel`() {
        let (r, g, b) = Color.black.tint(lightnessOf: Color(hex: 0x0F0F0F), maxChroma: 0.028).rgbComponents()
        #expect(abs(r - 15 / 255) < 1.5 / 255 && abs(g - r) < 1e-3 && abs(b - r) < 1e-3)
    }
}

#if canImport(UIKit)
@Suite("Adaptive colour isolation")
struct AdaptiveColorIsolationTests {
    @Test func `an adaptive colour resolves off the main actor`() async {
        let color = Color.adaptive(light: .white, dark: .black)
        let (dark, light) = await withCheckedContinuation { continuation in
            DispatchQueue.global(qos: .userInitiated).async {
                let ui = UIColor(color)
                continuation.resume(returning: (
                    ui.resolvedColor(with: UITraitCollection(userInterfaceStyle: .dark)),
                    ui.resolvedColor(with: UITraitCollection(userInterfaceStyle: .light))
                ))
            }
        }
        var darkWhite: CGFloat = 0, lightWhite: CGFloat = 0, alpha: CGFloat = 0
        dark.getWhite(&darkWhite, alpha: &alpha)
        light.getWhite(&lightWhite, alpha: &alpha)
        #expect(darkWhite < 0.1)
        #expect(lightWhite > 0.9)
    }
}
#endif
