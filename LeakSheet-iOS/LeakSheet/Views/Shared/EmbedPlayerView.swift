import SwiftUI
import WebKit

struct EmbedItem: Identifiable {
    let originalURL: URL
    let embedURL: URL
    let title: String

    var id: String { originalURL.absoluteString }
}

extension EmbedItem {
    init?(_ link: MiscLink) {
        guard link.kind == .embed, let url = URL(string: link.url),
              let embedURL = MiscLinkClassifier.embedURL(for: link.url) else { return nil }
        self.init(originalURL: url, embedURL: embedURL, title: link.label)
    }
}

struct EmbedPlayerView: View {
    let item: EmbedItem
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            EmbedWebView(url: item.embedURL)
                .ignoresSafeArea(edges: .bottom)
                .onAppear { AudioEngine.shared.pause() }
                .navigationTitle(item.title)
                #if os(iOS)
                .toolbarTitleDisplayMode(.inline)
                #endif
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("Done") { dismiss() }
                    }
                    ToolbarItem(placement: .primaryAction) {
                        Link(destination: item.originalURL) {
                            Image(systemName: "safari")
                        }
                        .accessibilityLabel("Open in Safari")
                    }
                }
        }
        .macSheetSize(width: 720, height: 405)
    }
}

private func makeEmbedWebView(url: URL) -> WKWebView {
    let config = WKWebViewConfiguration()
    #if os(iOS)
    config.allowsInlineMediaPlayback = true
    #endif
    config.mediaTypesRequiringUserActionForPlayback = []
    let webView = WKWebView(frame: .zero, configuration: config)
    #if os(iOS)
    webView.isOpaque = false
    webView.backgroundColor = .black
    #endif
    webView.load(URLRequest(url: url))
    return webView
}

final class EmbedNavigationPolicy: NSObject, WKNavigationDelegate {
    nonisolated static let playerSites = ["youtube.com", "youtube-nocookie.com", "vimeo.com", "soundcloud.com"]

    nonisolated static func staysInPlayer(_ url: URL) -> Bool {
        guard let host = url.host?.lowercased() else { return url.scheme == "about" }
        return playerSites.contains { host == $0 || host.hasSuffix("." + $0) }
    }

    func webView(
        _ webView: WKWebView, decidePolicyFor action: WKNavigationAction
    ) async -> WKNavigationActionPolicy {
        guard action.targetFrame?.isMainFrame != false, let url = action.request.url else { return .allow }
        if Self.staysInPlayer(url) { return .allow }
        if action.navigationType == .linkActivated, SafariItem.isWebURL(url) {
            #if os(macOS)
            NSWorkspace.shared.open(url)
            #else
            await UIApplication.shared.open(url)
            #endif
        }
        return .cancel
    }
}

#if os(macOS)
private struct EmbedWebView: NSViewRepresentable {
    let url: URL

    func makeCoordinator() -> EmbedNavigationPolicy { EmbedNavigationPolicy() }
    func makeNSView(context: Context) -> WKWebView {
        let webView = makeEmbedWebView(url: url)
        webView.navigationDelegate = context.coordinator
        return webView
    }
    func updateNSView(_ webView: WKWebView, context: Context) {}
}
#else
private struct EmbedWebView: UIViewRepresentable {
    let url: URL

    func makeCoordinator() -> EmbedNavigationPolicy { EmbedNavigationPolicy() }
    func makeUIView(context: Context) -> WKWebView {
        let webView = makeEmbedWebView(url: url)
        webView.navigationDelegate = context.coordinator
        return webView
    }
    func updateUIView(_ webView: WKWebView, context: Context) {}
}
#endif
