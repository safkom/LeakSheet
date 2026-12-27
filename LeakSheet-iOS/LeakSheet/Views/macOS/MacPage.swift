#if os(macOS)
import SwiftUI

enum MacPage {
    static let top: CGFloat = 14
    static let rowSide = Metrics.pageMargin - plainListSide
    static let row = EdgeInsets(top: defaultRowGap, leading: rowSide, bottom: defaultRowGap, trailing: rowSide)
    static let header = EdgeInsets(top: top, leading: rowSide, bottom: 0, trailing: rowSide)

    private static let plainListSide: CGFloat = 8
    private static let defaultRowGap: CGFloat = 4
}
#endif
