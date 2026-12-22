import SwiftUI

// MARK: - Era row (flattened list)

struct EraRowView: View {
    let row: EraRow
    let displayColors: EraDisplayColors?
    let artistName: String
    let artistSlug: String
    let sourceUrl: String?
    let onCardTap: (String) -> Void
    let onColorExtracted: (String, Color) -> Void
    let onSongTap: (Song, String, String?, Int) -> Void
    let onPlayVersion: (SongVersion, String) -> Void
    let onShowDescription: (DescriptionSheet.Payload) -> Void
    var onShowEraInfo: ((String) -> Void)? = nil
    @Environment(PlayerViewModel.self) private var player

    var body: some View {
        VStack(spacing: 0) {
            switch row {
            case .card(let filtered, let expanded):
                let showInfo = onShowEraInfo.map { show in { show(filtered.era.name) } }
                let actions = EraAction.all(for: filtered, artistName: artistName, artistSlug: artistSlug,
                                            player: player, onInfo: showInfo)
                EraCardView(
                    era: filtered.era,
                    expanded: expanded,
                    displayColors: displayColors,
                    subtitle: Format.count(filtered.allSongs.count, "song"),
                    actions: actions,
                    onInfo: showInfo,
                    onTap: { onCardTap(filtered.era.name) },
                    onColorExtracted: { color in onColorExtracted(filtered.era.name, color) }
                )
                .contextMenu { EraContextMenu(actions: actions) }
                .padding(.horizontal, 16)

            case .divider:
                Rectangle()
                    .fill(displayColors?.dominant ?? Color.lsAccent)
                    .frame(height: 2)
                    .padding(.horizontal, 16)

            case .groupHeader(let text, _, _):
                panel(isLast: false) {
                    Text(text)
                        .font(.footnote.weight(.bold))
                        .foregroundStyle(.secondary)
                        .textCase(.uppercase)
                        .padding(.top, 14)
                        .padding(.horizontal, 12)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }

            case .sectionHeader(let name, _, let group, _, let notes):
                panel(isLast: false) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(name)
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(displayColors?.readableHeader ?? .secondary)
                            .textCase(.uppercase)
                            .tracking(0.5)
                            .padding(.horizontal, 12)
                            .frame(maxWidth: .infinity, alignment: .leading)

                        if let notes, !notes.isEmpty {
                            SectionNotesView(notes: notes)
                                .padding(.horizontal, 12)
                        }

                        Rectangle()
                            .fill((displayColors?.dominant ?? Color.lsBorder).opacity(0.3))
                            .frame(height: 1)
                            .padding(.horizontal, 12)
                    }
                    .padding(.top, group == nil ? 14 : 6)
                }

            case .song(let song, let eraName, let eraArt, let expanded, _, let isLast, let ordinal):
                panel(isLast: isLast) {
                    SongRowView(
                        song: song,
                        version: song.bestPlayableVersion ?? song.versions.first,
                        artistName: artistName,
                        artistSlug: artistSlug,
                        sourceUrl: sourceUrl,
                        eraName: eraName,
                        eraArt: eraArt,
                        isExpanded: expanded,
                        onPlay: { onPlayVersion($0, eraName) },
                        onShowDescription: onShowDescription
                    )
                    .contentShape(Rectangle())
                    .accessibilityAddTraits(.isButton)
                    .onTapGesture {
                        onSongTap(song, eraName, eraArt, ordinal)
                    }
                }

            case .version(let version, let index, let song, let eraName, let eraArt, let isLast, _):
                panel(isLast: isLast) {
                    VersionRowView(
                        version: version,
                        versionIndex: index,
                        song: song,
                        artistName: artistName,
                        artistSlug: artistSlug,
                        sourceUrl: sourceUrl,
                        eraName: eraName,
                        eraArt: eraArt,
                        onPlay: { onPlayVersion($0, eraName) },
                        onShowDescription: onShowDescription
                    )
                    .transition(.opacity.combined(with: .move(edge: .top)))
                }

            case .eraGap:
                Color.clear.frame(height: 12)
            }
        }
    }

    private func panel<Content: View>(isLast: Bool, @ViewBuilder content: () -> Content) -> some View {
        content().songPanel(displayColors, isLast: isLast)
    }
}

extension EraRow {
    var eraName: String {
        switch self {
        case .card(let filtered, _): return filtered.era.name
        case .divider(let era), .eraGap(let era): return era
        case .groupHeader(_, let era, _): return era
        case .sectionHeader(_, let era, _, _, _): return era
        case .song(_, let era, _, _, _, _, _): return era
        case .version(_, _, _, let era, _, _, _): return era
        }
    }
}

// MARK: - Notice banner

struct NoticesView: View {
    let notices: [Notice]
    var onOpenLink: (URL) -> Void

    var body: some View {
        let banners = notices.filter { $0.isAlert || $0.webURL == nil }
        let links = notices.filter { !$0.isAlert && $0.webURL != nil }
        VStack(spacing: 4) {
            ForEach(banners) { notice in
                NoticeBannerView(notice: notice, onOpenLink: onOpenLink)
                    .padding(.horizontal, 16)
            }
            if !links.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) {
                        ForEach(links) { notice in
                            Button {
                                if let url = notice.webURL { onOpenLink(url) }
                            } label: {
                                Label(notice.text, systemImage: "arrow.up.right")
                                    .labelStyle(TrailingIconLabelStyle())
                                    .font(.caption.weight(.medium))
                                    .lineLimit(1)
                                    .padding(.horizontal, 12)
                                    .frame(minHeight: Metrics.hitTarget)
                                    .background(Capsule().fill(Color.lsCard))
                            }
                            .buttonStyle(.plain)
                            .accessibilityHint("Opens in the browser")
                        }
                    }
                    .padding(.horizontal, 16)
                }
            }
        }
        .padding(.vertical, 2)
    }
}

private struct TrailingIconLabelStyle: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 4) {
            configuration.title
            configuration.icon.font(.caption2).foregroundStyle(.secondary)
        }
    }
}

extension Notice {
    var webURL: URL? {
        link.flatMap(URL.init(string:)).flatMap { SafariItem.isWebURL($0) ? $0 : nil }
    }
}

struct NoticeBannerView: View {
    let notice: Notice
    var onOpenLink: (URL) -> Void

    private var isAlert: Bool { notice.isAlert }
    private var tintColor: Color { isAlert ? .badgeRec : .secondary }
    private var bgColor: Color { isAlert ? Color.badgeRec.opacity(0.12) : Color.lsCard }

    private var url: URL? { notice.webURL }

    var body: some View {
        if let url {
            Button { onOpenLink(url) } label: { content }
                .buttonStyle(.plain)
                .accessibilityLabel(accessibilityText)
                .accessibilityHint("Opens in the browser")
        } else {
            content
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(accessibilityText)
        }
    }

    private var accessibilityText: String { "\(isAlert ? "Alert" : "Notice"): \(notice.text)" }

    private var content: some View {
        HStack(spacing: 8) {
            Image(systemName: isAlert ? "exclamationmark.triangle.fill" : "info.circle.fill")
                .foregroundStyle(tintColor)
                .accessibilityHidden(true)
            Text(notice.text)
                .font(.caption)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.leading)
            Spacer()
            if url != nil {
                Image(systemName: "arrow.up.right")
                    .font(.caption2)
                    .foregroundStyle(tintColor.opacity(0.7))
                    .accessibilityHidden(true)
            }
        }
        .padding(12)
        .background(bgColor)
        .clipShape(RoundedRectangle(cornerRadius: 8))
    }
}

// MARK: - Section notes

struct SectionNotesView: View {
    let notes: String
    @State private var expanded = false

    private var lines: [String] {
        notes.split(separator: "\n").map { line in
            let parts = line.split(separator: ")", maxSplits: 1)
            guard parts.count == 2, line.hasPrefix("(") else { return String(line) }
            let date = parts[0].dropFirst()
            var event = parts[1].trimmingCharacters(in: .whitespaces)
            if event.hasPrefix("("), event.hasSuffix(")") { event = String(event.dropFirst().dropLast()) }
            return event.isEmpty ? String(date) : "\(date) — \(event)"
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(lines.joined(separator: "\n"))
                .font(.caption)
                .foregroundStyle(.secondary)
                .lineLimit(expanded ? nil : 2)
            if lines.count > 2 {
                Button(expanded ? "Less" : "More") { expanded.toggle() }
                    .font(.caption.weight(.semibold))
                    .buttonStyle(.plain)
                    .frame(minHeight: Metrics.hitTarget, alignment: .leading)
            }
        }
    }
}
