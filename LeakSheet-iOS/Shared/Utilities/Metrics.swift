import SwiftUI

nonisolated enum Metrics {
    #if os(macOS)
    static let hitTarget: CGFloat = 24
    static let rowVerticalPadding: CGFloat = 5
    static let chipHeight: CGFloat = 24
    static let contentMaxWidth: CGFloat = 1000
    static let pageMargin: CGFloat = 20
    #else
    static let hitTarget: CGFloat = 44
    static let rowVerticalPadding: CGFloat = 8
    static let chipHeight: CGFloat = 44
    static let contentMaxWidth: CGFloat = .infinity
    static let pageMargin: CGFloat = 16
    #endif
}
