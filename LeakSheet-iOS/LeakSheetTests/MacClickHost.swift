#if os(macOS)
import SwiftUI
import Testing

@MainActor
struct MacClickHost {
    private final class ClickableHostingView<Content: View>: NSHostingView<Content> {
        override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    }

    private let window: NSWindow

    init(_ view: some View, size: CGSize, appearance: NSAppearance.Name = .darkAqua) {
        window = NSWindow(
            contentRect: CGRect(origin: CGPoint(x: -4000, y: -4000), size: size),
            styleMask: .borderless, backing: .buffered, defer: false
        )
        window.appearance = NSAppearance(named: appearance)
        window.isReleasedWhenClosed = false
        window.contentView = ClickableHostingView(rootView: view.frame(width: size.width, height: size.height))
        window.orderFrontRegardless()
        window.layoutIfNeeded()
    }

    func center(ofRow row: Int) -> CGPoint? {
        guard let table = window.contentView?.firstDescendant(of: NSTableView.self), row < table.numberOfRows else {
            return nil
        }
        let frame = table.convert(table.rect(ofRow: row), to: nil)
        return CGPoint(x: frame.midX, y: frame.midY)
    }

    func press(at point: CGPoint, clickCount: Int) async throws {
        for type in [NSEvent.EventType.leftMouseDown, .leftMouseUp] {
            guard let event = NSEvent.mouseEvent(
                with: type, location: point, modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime,
                windowNumber: window.windowNumber, context: nil, eventNumber: 0, clickCount: clickCount, pressure: 1
            ) else { return }
            NSApp.postEvent(event, atStart: false)
            try await Task.sleep(for: .milliseconds(20))
        }
    }

    func click(at point: CGPoint, count: Int) async throws {
        for clickCount in 1...count { try await press(at: point, clickCount: clickCount) }
        try await Task.sleep(for: .milliseconds(100))
    }

    func picture() async throws -> MacPicture {
        let view = try #require(window.contentView)
        var last = try MacPicture(of: view)
        var repeats = 0
        for _ in 0..<60 where repeats < 3 {
            try await Task.sleep(for: .milliseconds(50))
            let next = try MacPicture(of: view)
            repeats = next == last && !next.isBlank ? repeats + 1 : 0
            last = next
        }
        return last
    }

    func shows(_ type: (some NSView).Type) -> Bool {
        window.contentView?.firstDescendant(of: type) != nil
    }

    func scrollToEnd() {
        guard let content = window.contentView?.firstDescendant(of: NSScrollView.self)?.documentView else { return }
        content.scroll(CGPoint(x: 0, y: content.isFlipped ? content.bounds.maxY : 0))
    }

    func close() { window.close() }
}
#endif
