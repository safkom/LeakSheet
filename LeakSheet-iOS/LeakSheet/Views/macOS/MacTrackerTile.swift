#if os(macOS)
import SwiftUI

struct MacTrackerTile: View {
    let artist: DiscoveryArtist
    let isOpening: Bool
    let onOpen: () -> Void

    @State private var hovering = false

    private static let cornerRadius: CGFloat = 10

    static func warnings(of artist: DiscoveryArtist) -> [String] {
        [artist.upToDate == false ? "outdated" : nil, artist.workingLinks == false ? "dead links" : nil]
            .compactMap { $0 }
    }

    static func spoken(_ artist: DiscoveryArtist) -> String {
        ([artist.name, credit(of: artist), artist.best == true ? "best of" : nil].compactMap { $0 }
            + warnings(of: artist)).joined(separator: ", ")
    }

    private static func credit(of artist: DiscoveryArtist) -> String? {
        artist.credit.flatMap { $0.isEmpty ? nil : "by \($0)" }
    }

    var body: some View {
        Button(action: onOpen) {
            VStack(alignment: .leading, spacing: 6) {
                photo
                text
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .animation(.easeOut(duration: 0.12), value: hovering)
        .onHover { hovering = $0 }
        .help([artist.name, Self.credit(of: artist)].compactMap { $0 }.joined(separator: "\n"))
        .accessibilityElement(children: .ignore)
        .accessibilityAddTraits(.isButton)
        .accessibilityLabel(Self.spoken(artist))
        .accessibilityValue(isOpening ? "Loading" : "")
        .accessibilityAction(.default, onOpen)
    }

    private var photo: some View {
        Color.clear
            .aspectRatio(1, contentMode: .fit)
            .overlay {
                GeometryReader { proxy in
                    ArtistThumbnail(
                        name: artist.name, imageUrl: artist.photo?.url,
                        size: proxy.size.width, cornerRadius: Self.cornerRadius
                    )
                }
            }
            .overlay(alignment: .bottomLeading) {
                MacTrackerWarnings(warnings: Self.warnings(of: artist)).padding(6)
            }
            .overlay {
                if isOpening {
                    Color.black.opacity(0.45)
                    ProgressView().controlSize(.small).environment(\.colorScheme, .dark)
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: Self.cornerRadius))
            .overlay {
                RoundedRectangle(cornerRadius: Self.cornerRadius).stroke(Color.lsBorder, lineWidth: 1)
            }
            .coverLift(hovering)
    }

    private var text: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text(artist.name)
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(.primary)
                    .lineLimit(2)
                    .multilineTextAlignment(.leading)
                if artist.best == true {
                    Image(systemName: "star.fill")
                        .font(.caption2)
                        .foregroundStyle(Color.lsStar)
                }
            }
            if let credit = Self.credit(of: artist) {
                Text(credit)
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct MacTrackerWarnings: View {
    let warnings: [String]

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            ForEach(warnings, id: \.self) { warning in
                Text(warning)
                    .font(.caption2.weight(.medium))
                    .foregroundStyle(warning == "outdated" ? Color.lsWarning : Color.lsError)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(Color.lsCard, in: Capsule())
            }
        }
    }
}

extension View {
    func coverLift(_ hovering: Bool) -> some View {
        shadow(color: .black.opacity(hovering ? 0.45 : 0.25), radius: hovering ? 12 : 6, y: 4)
            .scaleEffect(hovering ? 1.02 : 1)
    }
}
#endif
