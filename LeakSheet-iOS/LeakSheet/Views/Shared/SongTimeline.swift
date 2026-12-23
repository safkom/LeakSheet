import SwiftUI

extension SongDescriptionSheet {
    func timeline(_ page: SongPage) -> some View {
        LazyVStack(alignment: .leading, spacing: 0) {
            if let card = page.card {
                SongTimelineHeading(text: page.cardHeading.map(ContentTabsView.labelText) ?? card.eraName)
                timelineRow(card, on: page, isFirst: true, isLast: true)
                    .padding(.bottom, page.rows.isEmpty ? 0 : 12)
            }
            ForEach(page.rows) { row in
                VStack(alignment: .leading, spacing: 0) {
                    if let heading = row.eraHeading { SongTimelineHeading(text: heading) }
                    timelineRow(
                        row.entry, on: page,
                        isFirst: row.id == page.rows.first?.id, isLast: row.id == page.rows.last?.id
                    )
                }
                .id(row.id)
            }
        }
    }

    private func timelineRow(_ entry: SongPage.Entry, on page: SongPage, isFirst: Bool, isLast: Bool) -> some View {
        SongTimelineRow(
            entry: entry, link: page.version(of: entry).streamableLink, isOpen: entry.id == active.entryID,
            isFirst: isFirst, isLast: isLast,
            isPlaying: player.isNowPlaying(entry.version, inEra: entry.eraName),
            accent: accentColor ?? .lsAccent,
            play: { play(entry) },
            open: {
                Haptics.light()
                withAnimation(reduceMotion ? nil : .snappy(duration: 0.25)) { open(entry) }
            },
            details: { openDetails }
        )
        .contextMenu {
            SongContextMenu(
                version: page.version(of: entry), song: entry.song,
                artistName: payload.artistName, artistSlug: payload.artistSlug ?? payload.artistName.slugified,
                sourceUrl: nil, eraName: entry.eraName, eraArt: entry.eraArt,
                onPlay: { _ in play(entry) }, onShowDescription: { _ in open(entry) }
            )
        }
    }

    private var openDetails: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let notes = DisplayValue.known(active.version.notes) {
                Text(notes)
                    .font(.subheadline)
                    .fixedSize(horizontal: false, vertical: true)
            }
            creditsSection
            statusBadges
            dates
            if active.version.hasFileDetails {
                Button { showsFileDetails = true } label: {
                    HStack {
                        Text("File details, sources and links")
                        Spacer()
                        Image(systemName: "chevron.right")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(.tertiary)
                            .accessibilityHidden(true)
                    }
                    .font(.subheadline.weight(.medium))
                    .padding(12)
                    .background(Color.lsCard, in: RoundedRectangle(cornerRadius: 10))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
        .padding(.top, 4)
    }
}

private struct SongTimelineHeading: View {
    let text: String

    var body: some View {
        if !text.isEmpty {
            Text(text)
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)
                .padding(.top, 10)
                .padding(.bottom, 4)
                .accessibilityAddTraits(.isHeader)
        }
    }
}

private struct SongTimelineRow<Details: View>: View {
    let entry: SongPage.Entry
    let link: String?
    let isOpen: Bool
    let isFirst: Bool
    let isLast: Bool
    let isPlaying: Bool
    let accent: Color
    let play: () -> Void
    let open: () -> Void
    @ViewBuilder let details: Details

    @Environment(PlayerViewModel.self) private var player

    private var version: SongVersion { entry.version }

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            marker
            VStack(alignment: .leading, spacing: 4) {
                summary
                    .padding(.trailing, version.isStreamable ? Metrics.hitTarget + 4 : 0)
                if isOpen { details }
            }
            .overlay(alignment: .topTrailing) {
                if version.isStreamable { playControl }
            }
            .padding(.bottom, 14)
        }
        .background {
            if isPlaying {
                RoundedRectangle(cornerRadius: 8)
                    .fill(Color.lsAccent.opacity(0.08))
                    .padding(.horizontal, -8)
            }
        }
    }

    private var marker: some View {
        ZStack(alignment: .top) {
            VStack(spacing: 0) {
                Rectangle().fill(isFirst ? Color.clear : .lsBorder).frame(width: 2, height: 11)
                Rectangle().fill(isLast ? Color.clear : .lsBorder).frame(width: 2)
            }
            Circle()
                .fill(isOpen ? accent : .lsBackground)
                .strokeBorder(isOpen ? accent : Color.secondary, lineWidth: 1.5)
                .frame(width: 11, height: 11)
                .padding(.top, 6)
        }
        .frame(width: 12)
        .accessibilityHidden(true)
    }

    private var summary: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                if let tag = version.versionTag {
                    Text(tag)
                        .font(.caption.weight(.bold).monospacedDigit())
                        .foregroundStyle(isPlaying ? Color.lsAccent : .secondary)
                        .fixedSize()
                }
                Text(version.titleWithoutTag)
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(titleStyle)
                    .multilineTextAlignment(.leading)
                if let badge = version.badge.flatMap(Badge.init(rawValue:)) {
                    Text(badge.emoji).font(.caption)
                }
            }
            if !isOpen {
                BadgeRowView(
                    version: version,
                    trailing: DisplayValue.line(version.trackLength) ?? (version.isStreamable ? nil : "No audio")
                )
                if let notes = DisplayValue.known(version.notes) {
                    Text(notes)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(3)
                }
            }
        }
        .padding(.top, 3)
        .frame(maxWidth: .infinity, alignment: .leading)
        .contentShape(Rectangle())
        .onTapGesture { if !isOpen { open() } }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(entry.spokenSummary)
        .accessibilityValue(isPlaying ? "Now playing" : "")
        .accessibilityAddTraits(isOpen ? [.isSelected] : [.isButton])
        .accessibilityHint(isOpen ? "" : "Opens this version")
        .accessibilityAction { if !isOpen { open() } }
    }

    private var titleStyle: Color {
        if isPlaying { return .lsAccent }
        return version.isStreamable || isOpen ? .primary : .secondary
    }

    private var playControl: some View {
        SongPlayControl(
            isCurrent: isPlaying, isLoading: player.loading, isPlaying: player.isPlaying,
            canStream: true, title: version.name, link: link, play: play
        )
        .padding(.top, -8)
    }
}
