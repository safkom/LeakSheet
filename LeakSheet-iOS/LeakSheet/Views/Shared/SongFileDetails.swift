import SwiftUI

struct SongFileDetails: View {
    let version: SongVersion
    let artistName: String
    let playingLink: String?
    let onPickSource: (String) -> Void

    @State private var safariItem: SafariItem?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                streamInfo
                InfoGrid(items: [("Type", version.type), ("Recorded At", version.recordingLocation)])
                textSection("Alt Titles", version.altTitles)
                textSection(
                    version.allOgFilenames.count == 1 ? "OG File" : "OG Files", version.allOgFilenames, monospaced: true
                )
                textSection("Samples", version.samples)
                linkSections
            }
            .padding(20)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Color.lsBackground.ignoresSafeArea())
        .navigationTitle("File Details")
        #if os(iOS)
        .toolbarTitleDisplayMode(.inline)
        #endif
        .webSheet(item: $safariItem)
    }

    @ViewBuilder
    private func textSection(_ title: String, _ lines: [String]?, monospaced: Bool = false) -> some View {
        if let lines, !lines.isEmpty {
            CardSection(title: title) {
                ForEach(lines, id: \.self) { line in
                    Text(line)
                        .font(monospaced ? .subheadline.monospaced() : .subheadline)
                        .foregroundStyle(.primary)
                }
            }
        }
    }

    @ViewBuilder
    private var streamInfo: some View {
        if version.streamableLink != nil {
            FileInfoSection(version: version)
        }

        if version.streaming == true, !artistName.isEmpty {
            AppleMusicSection(artist: artistName, title: version.name)
        }

        if version.streamableLinks.count > 1 {
            SourcesSection(version: version, playingLink: playingLink, onPlay: onPickSource)
        }
    }

    @ViewBuilder
    private var linkSections: some View {
        if let sources = version.sources, !sources.isEmpty {
            EvidenceSection(sources: sources) { url in
                safariItem = SafariItem(url: url)
            }
        }

        let validLinks = (version.links ?? []).compactMap { link in
            URL(string: link).flatMap { SafariItem.isWebURL($0) ? (raw: link, url: $0) : nil }
        }
        if !validLinks.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text("Links")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
                ForEach(validLinks, id: \.raw) { link in
                    Button {
                        safariItem = SafariItem(url: link.url)
                    } label: {
                        HStack(spacing: 6) {
                            Image(systemName: "link")
                                .font(.caption2)
                            Text(Format.shortHost(link.raw))
                                .font(.caption)
                        }
                        .foregroundStyle(Color.lsAccent)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .background(Color.lsAccent.opacity(0.1))
                        .clipShape(Capsule())
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }
}
