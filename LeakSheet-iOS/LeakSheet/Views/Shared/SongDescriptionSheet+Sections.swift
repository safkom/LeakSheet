import SwiftUI

extension SongDescriptionSheet {
    // MARK: - Credits section

    @ViewBuilder
    var creditsSection: some View {
        let credits: [(String, String)] = [
            ("feat.", active.version.featuring),
            ("prod.", active.version.producers),
            ("with", active.version.collaboration),
            ("ref.", active.version.refs),
            ("eng.", active.version.engineer),
            ("artist", active.version.creditedArtists)
        ].compactMap { label, val in
            guard let value = val, !value.isEmpty else { return nil }
            return (label, value)
        }

        if !credits.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                ForEach(credits, id: \.0) { label, value in
                    HStack(alignment: .top, spacing: 8) {
                        Text(label)
                            .font(.caption.weight(.medium))
                            .foregroundStyle(.secondary)
                            .frame(width: 44, alignment: .leading)
                            .padding(.vertical, 4)
                        FlowLayout(spacing: 6) {
                            if let role = Self.creditRole(label) {
                                ForEach(Array(CreditNames.split(value).enumerated()), id: \.offset) { _, name in
                                    creditName(name, role: role)
                                }
                            } else {
                                plainCredit(value)
                            }
                        }
                    }
                    .accessibilityElement(children: .contain)
                }
            }
        }
    }

    private func plainCredit(_ text: String) -> some View {
        Text(text)
            .font(.caption.weight(.medium))
            .foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 8)
            .padding(.vertical, 4)
            .background(Color.lsCard)
            .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
    }

    private static func creditRole(_ label: String) -> ArtistViewModel.CreditRole? {
        switch label {
        case "feat.", "with": return .feature
        case "prod.": return .producer
        default: return nil
        }
    }

    @ViewBuilder
    private func creditName(_ name: String, role: ArtistViewModel.CreditRole) -> some View {
        let key = CreditNames.key(name)
        if let viewModel = artistVM, CreditProfile.hasPage(
            key: key,
            role: role,
            artist: viewModel.artist,
            index: viewModel.creditIndex
        ) {
            CreditNameLink(
                ref: CreditRef(key: key, role: role), text: name,
                spokenLabel: "\(name), open page", pushes: presentation != .inspector,
                onOpen: { creditSheet = $0 }
            )
        } else {
            plainCredit(name)
        }
    }

    // MARK: - Dates

    var dates: some View {
        InfoGrid(items: [
            ("Duration", active.version.trackLength),
            ("File Date", active.version.fileDate),
            ("Leak Date", active.version.leakDate),
            ("Preview Date", active.version.previewDate),
            ("Recording", active.version.dateOfRecording)
        ])
    }

    // MARK: - Helpers

    func ratingPill(_ rating: Int) -> some View {
        HStack(spacing: 2) {
            ForEach(1...5, id: \.self) { star in
                Image(systemName: star <= rating ? "star.fill" : "star")
                    .font(.caption2)
                    .foregroundStyle(star <= rating ? Color.lsStar : Color.secondary)
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 5)
        .background(Color.lsCard)
        .clipShape(Capsule())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Fan rating \(rating) of 5 stars")
    }

    func toggleFavourite() {
        if let song = active.song, let slug = payload.artistSlug {
            favourites.toggle(
                song: song,
                artistSlug: slug,
                artistName: payload.artistName,
                sourceUrl: nil,
                eraName: active.eraName,
                eraArt: active.eraArt
            )
        } else {
            let slug = payload.artistSlug ?? payload.artistName.slugified
            favourites.toggleFromVersion(
                version: active.version,
                artistSlug: slug,
                artistName: payload.artistName,
                sourceUrl: nil,
                eraName: active.eraName,
                eraArt: active.eraArt
            )
        }
    }
}
