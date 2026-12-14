import SwiftUI

struct CachedImage<Placeholder: View>: View {
    let url: URL?
    var maxPixelSize: Int = 1280
    var onLoad: ((CGImage) async -> Void)? = nil
    @ViewBuilder var placeholder: () -> Placeholder

    @State private var image: CGImage?

    var body: some View {
        Group {
            if let image {
                Image(decorative: image, scale: 1)
                    .resizable()
                    .aspectRatio(contentMode: .fill)
            } else {
                placeholder()
            }
        }
        .task(id: url) {
            guard let url else {
                image = nil
                return
            }
            if let cached = await ImageCache.shared.cachedImage(for: url, maxPixelSize: maxPixelSize) {
                image = cached
                await onLoad?(cached)
                return
            }
            image = nil
            if let loaded = await ImageCache.shared.loadImage(from: url, maxPixelSize: maxPixelSize) {
                image = loaded
                await onLoad?(loaded)
            } else {
                image = nil
            }
        }
    }
}
