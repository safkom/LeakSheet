import SwiftUI

extension SongDescriptionSheet {
    func header(_ page: SongPage) -> some View {
        HStack(spacing: 14) {
            cover
            VStack(alignment: .leading, spacing: 3) {
                Text(displayName)
                    .font(.title2.weight(.bold))
                    .foregroundStyle(
                        accentColor.map { $0.ensureReadable(against: .lsBackground, in: colorScheme) } ?? Color.primary
                    )
                    .fixedSize(horizontal: false, vertical: true)
                Text(payload.artistName)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                if !page.summary.isEmpty {
                    Text(page.summary)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .onChange(of: active.eraArt) { _, art in
            if art == nil { accentColor = nil }
        }
    }

    @ViewBuilder
    private var cover: some View {
        if let artUrl = active.eraArt, let url = APIClient.shared.imageProxyURL(for: artUrl, width: 240) {
            CachedImage(url: url, maxPixelSize: 240) {
                ArtworkPlaceholder(cornerRadius: 0)
            }
            .frame(width: 72, height: 72)
            .clipShape(RoundedRectangle(cornerRadius: 10))
            .accessibilityHidden(true)
            .task(id: artUrl) {
                accentColor = await EraColorExtractor.shared.extractColor(from: url, cacheKey: artUrl)
            }
        }
    }

    @ViewBuilder
    var statusBadges: some View {
        if active.version.quality != nil || active.version.availableLength != nil
            || active.version.rating != nil {
            FlowLayout(spacing: 6) {
                if let primary = BadgeLogic.primaryPill(
                    quality: active.version.quality,
                    availability: active.version.availableLength
                ) {
                    BadgePill(
                        text: primary.text,
                        variant: primary.isQuality
                            ? qualityVariant(primary.text)
                            : availabilityVariant(primary.text),
                        prominent: true
                    )
                }
                if let avail = BadgeLogic.availabilityPill(
                    quality: active.version.quality,
                    availability: active.version.availableLength
                ) {
                    BadgePill(
                        text: avail.text,
                        variant: availabilityVariant(avail.text),
                        prominent: true
                    )
                }
                if let rating = active.version.rating {
                    ratingPill(rating)
                }
            }
        }
    }

    func bottomBar(_ page: SongPage) -> some View {
        HStack(spacing: 12) {
            if let label = page.playLabel(open: active.entryID) {
                Button {
                    playFromBar(page)
                } label: {
                    ViewThatFits(in: .horizontal) {
                        Label(label, systemImage: "play.fill").font(.headline)
                        Label(label, systemImage: "play.fill").font(.footnote.weight(.semibold))
                        Label(
                            page.single(open: active.entryID) == nil ? "Play evolution" : "Play",
                            systemImage: "play.fill"
                        ).font(.headline)
                    }
                    .lineLimit(1)
                    .padding(.horizontal, 12)
                    .foregroundStyle(Color.preferredText(on: accentColor ?? .lsAccent, in: colorScheme))
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 14)
                    .background(accentColor ?? Color.lsAccent)
                    .clipShape(RoundedRectangle(cornerRadius: 14))
                }
                .buttonStyle(.plain)
                .accessibilityLabel(label)
            }

            favouriteButton

            if presentation == .inspector {
                Menu { overflowItems } label: {
                    Image(systemName: "ellipsis")
                        .font(.headline)
                        .frame(width: 52, height: 52)
                        .background(Color.lsCard)
                        .clipShape(RoundedRectangle(cornerRadius: 14))
                }
                .menuStyle(.borderlessButton)
                .menuIndicator(.hidden)
                .frame(width: 52)
                .accessibilityLabel("More options")
            }
        }
        .padding(.horizontal, 20)
        .padding(.top, 8)
        .padding(.bottom, 12)
    }

    private var favouriteButton: some View {
        Button {
            Haptics.light()
            toggleFavourite()
        } label: {
            let slug = payload.artistSlug ?? payload.artistName.slugified
            let isFav = favourites.isFavouritedByVersion(
                active.version,
                artistSlug: slug,
                eraName: active.eraName
            )
            Image(systemName: isFav ? "heart.fill" : "heart")
                .font(.headline)
                .foregroundStyle(isFav ? Color.lsFavourite : .primary)
                .frame(width: 52, height: 52)
                .background(Color.lsCard)
                .clipShape(RoundedRectangle(cornerRadius: 14))
                .accessibilityLabel(isFav ? "Remove from favourites" : "Add to favourites")
        }
        .buttonStyle(.plain)
    }
}
