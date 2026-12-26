#if os(macOS)
import SwiftUI

struct MacEraHeader: View {
    let name: String
    let era: Era?
    let counts: String?
    let onInfo: () -> Void
    let onPlay: (() -> Void)?

    private static let readableNameWidth: CGFloat = 180

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 14) {
                    cover
                    titles.frame(idealWidth: Self.readableNameWidth, maxWidth: .infinity, alignment: .leading)
                    buttons
                }
                HStack(spacing: 14) {
                    cover
                    VStack(alignment: .leading, spacing: 8) {
                        titles
                        buttons
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            if let description = era?.description, !description.isEmpty {
                Text(description)
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private var cover: some View {
        Group {
            if let artUrl = era?.artUrl, let url = APIClient.shared.imageProxyURL(for: artUrl, width: 240) {
                CachedImage(url: url, maxPixelSize: 240) { ArtworkPlaceholder(cornerRadius: 0) }
            } else {
                ArtworkPlaceholder(cornerRadius: 0)
            }
        }
        .frame(width: 72, height: 72)
        .clipShape(RoundedRectangle(cornerRadius: 8))
    }

    private var titles: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(name)
                .font(.title2.weight(.semibold))
                .lineLimit(2)
            if let alts = era?.altNames, !alts.isEmpty {
                Text(alts.joined(separator: " · "))
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            if let counts {
                Text(counts)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
    }

    private var buttons: some View {
        HStack(spacing: 14) {
            Button(action: onInfo) {
                Image(systemName: "info.circle")
            }
            .buttonStyle(.borderless)
            .accessibilityLabel("\(name) info")
            .help("About this era")

            if let onPlay {
                Button(action: onPlay) {
                    Label("Play", systemImage: "play.fill")
                }
                .buttonStyle(.borderedProminent)
                .help("Play this era")
            }
        }
        .fixedSize()
    }
}
#endif
