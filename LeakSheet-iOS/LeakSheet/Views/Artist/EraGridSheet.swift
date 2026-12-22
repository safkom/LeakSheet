import SwiftUI

struct EraGridSheet: View {
    let viewModel: ArtistViewModel
    let onPick: (String) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var eras: [FilteredEra]?

    private static let columns = [GridItem(.adaptive(minimum: 104), spacing: 12, alignment: .top)]

    var body: some View {
        NavigationStack {
            Group {
                if let eras {
                    if eras.isEmpty {
                        ContentUnavailableView(
                            "No Matches",
                            systemImage: "line.3.horizontal.decrease.circle",
                            description: Text("No songs match the current filters.")
                        )
                    } else {
                        grid(eras)
                    }
                } else {
                    ProgressView()
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Color.lsBackground)
            .navigationTitle("Eras")
            #if os(iOS)
            .toolbarTitleDisplayMode(.inline)
            #endif
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                }
            }
        }
        .task { eras = await viewModel.eraChoices() }
    }

    private func grid(_ eras: [FilteredEra]) -> some View {
        ScrollView {
            LazyVGrid(columns: Self.columns, spacing: 16) {
                ForEach(eras) { filtered in
                    EraGridTile(era: filtered.era, count: Format.count(filtered.allSongs.count, "song")) {
                        dismiss()
                        onPick(filtered.era.name)
                    }
                }
            }
            .padding(16)
        }
    }
}

private struct EraGridTile: View {
    let era: Era
    let count: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            VStack(alignment: .leading, spacing: 4) {
                Color.clear
                    .aspectRatio(1, contentMode: .fit)
                    .overlay { cover }
                    .clipShape(RoundedRectangle(cornerRadius: 8))
                Text(era.name)
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(.primary)
                    .lineLimit(2)
                    .multilineTextAlignment(.leading)
                Text(count)
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(era.name), \(count)")
        .accessibilityHint("Opens this era")
        .accessibilityAddTraits(.isButton)
    }

    @ViewBuilder
    private var cover: some View {
        if let artUrl = era.artUrl, let url = APIClient.shared.imageProxyURL(for: artUrl, width: 320) {
            CachedImage(url: url, maxPixelSize: 320) {
                ArtworkPlaceholder(cornerRadius: 0)
            }
        } else {
            ArtworkPlaceholder(cornerRadius: 0)
        }
    }
}
