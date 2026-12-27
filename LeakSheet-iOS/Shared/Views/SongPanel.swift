import SwiftUI

struct SongPanel: ViewModifier {
    var displayColors: EraDisplayColors?
    var isFirst: Bool
    var isLast: Bool

    func body(content: Content) -> some View {
        content
            .frame(maxWidth: .infinity)
            .background(displayColors?.panel ?? Color.lsCard)
            .clipShape(
                UnevenRoundedRectangle(
                    topLeadingRadius: isFirst ? 16 : 0,
                    bottomLeadingRadius: isLast ? 16 : 0,
                    bottomTrailingRadius: isLast ? 16 : 0,
                    topTrailingRadius: isFirst ? 16 : 0
                )
            )
            .padding(.horizontal, Metrics.pageMargin)
    }
}

extension View {
    func songPanel(_ displayColors: EraDisplayColors?, isFirst: Bool = false, isLast: Bool = false) -> some View {
        modifier(SongPanel(displayColors: displayColors, isFirst: isFirst, isLast: isLast))
    }
}
