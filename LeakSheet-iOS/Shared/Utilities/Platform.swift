import SwiftUI

#if canImport(AppKit)
import AppKit
#elseif canImport(UIKit)
import UIKit
#endif

// MARK: - Clipboard

enum Pasteboard {
    static var string: String? {
        #if canImport(AppKit)
        NSPasteboard.general.string(forType: .string)
        #elseif os(iOS)
        UIPasteboard.general.string
        #else
        nil
        #endif
    }

    static func copy(_ value: String) {
        #if canImport(AppKit)
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(value, forType: .string)
        #elseif os(iOS)
        UIPasteboard.general.string = value
        #endif
    }
}

// MARK: - Platform image

nonisolated func platformImage(_ cgImage: CGImage) -> PlatformImage {
    #if canImport(AppKit)
    NSImage(cgImage: cgImage, size: NSSize(width: cgImage.width, height: cgImage.height))
    #else
    UIImage(cgImage: cgImage)
    #endif
}

#if canImport(AppKit)
typealias PlatformImage = NSImage
#else
typealias PlatformImage = UIImage
#endif

// MARK: - View modifiers

extension View {
    func urlFieldTraits() -> some View {
        #if os(macOS)
        self
        #else
        self
            .keyboardType(.URL)
            .textInputAutocapitalization(.never)
            .textContentType(.URL)
        #endif
    }

    @ViewBuilder
    func rowHoverHighlight() -> some View {
        #if os(macOS)
        modifier(RowHoverHighlight())
        #else
        self
        #endif
    }
}

#if os(macOS)
private struct RowHoverHighlight: ViewModifier {
    @State private var hovering = false

    func body(content: Content) -> some View {
        content
            .background(
                RoundedRectangle(cornerRadius: 8)
                    .fill(Color.white.opacity(hovering ? 0.05 : 0))
            )
            .onHover { hovering = $0 }
    }
}
#endif
