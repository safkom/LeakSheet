import SwiftUI

struct ArtistThumbnail: View {
    let name: String
    let imageUrl: String?
    let size: CGFloat
    let cornerRadius: CGFloat

    var body: some View {
        let width = size > 42 ? 320 : 128
        Color.lsCard
            .frame(width: size, height: size)
            .overlay(alignment: .top) {
                CachedImage(
                    url: imageUrl.flatMap { APIClient.shared.imageProxyURL(for: $0, width: width) },
                    maxPixelSize: width * 2
                ) {
                    Text(Format.initials(name))
                        .font(.system(size: size * 0.36, weight: .bold))
                        .foregroundStyle(.secondary)
                        .frame(width: size, height: size)
                }
                .allowsHitTesting(false)
            }
            .clipShape(.rect(cornerRadius: cornerRadius))
            .accessibilityHidden(true)
    }
}
