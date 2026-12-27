import SwiftUI

struct BrowseArtistsView: View {
    var onPick: (String, String?) -> Void

    @State private var model = BrowseViewModel()
    @State private var loadingUrl = ""
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            content
                .navigationTitle("Explore Trackers")
                #if os(iOS)
                .toolbarTitleDisplayMode(.inline)
                #endif
                .toolbar {
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Done") { dismiss() }
                    }
                }
        }
    }

    private var content: some View {
            Group {
                if model.loading && model.artists.isEmpty {
                    VStack(spacing: 12) {
                        ProgressView()
                        Text("Loading trackers...")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else if let error = model.error {
                    ContentUnavailableView {
                        Label("Failed to Load", systemImage: "wifi.exclamationmark")
                    } description: {
                        Text(error)
                    } actions: {
                        Button("Retry") { Task { await model.load() } }
                            .buttonStyle(.borderedProminent)
                    }
                } else {
                    List {
                        if model.libraryAccess == .unknown && model.searchText.isEmpty {
                            Button("Find trackers for my music library", systemImage: "music.note.list") {
                                Task { await model.recommendFromLibrary(request: true) }
                            }
                            .listRowBackground(Color.clear)
                        }
                        if model.libraryAccess == .denied && model.searchText.isEmpty {
                            Label("Music access is off, so there are no recommendations from your library.",
                                  systemImage: "music.note.list")
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                                .listRowBackground(Color.clear)
                        }
                        if !model.recommended.isEmpty && model.searchText.isEmpty {
                            SwiftUI.Section("For you") { ForEach(model.recommended, content: row) }
                            SwiftUI.Section("All trackers") { ForEach(model.filtered, content: row) }
                        } else {
                            ForEach(model.filtered, content: row)
                        }
                    }
                    .listStyle(.plain)
                    .scrollContentBackground(.hidden)
                    .refreshable {
                        MusicLibraryService.forgetLibrary()
                        await model.load(force: true)
                    }
                    #if os(iOS)
                    .searchable(
                        text: $model.searchText,
                        placement: .navigationBarDrawer(displayMode: .always),
                        prompt: "Search trackers..."
                    )
                    #endif
                    .overlay {
                        if model.filtered.isEmpty && !model.searchText.isEmpty {
                            ContentUnavailableView.search(text: model.searchText)
                        }
                    }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Color.lsBackground)
            .task { await model.load() }
            .onDisappear { model.cancel() }
            .onAppear { loadingUrl = "" }
    }

    private func rowText(_ artist: DiscoveryArtist) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 6) {
                Text(artist.name)
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(.primary)
                    .lineLimit(1)
                if artist.best == true {
                    Image(systemName: "star.fill")
                        .font(.caption2)
                        .foregroundStyle(Color.lsStar)
                        .accessibilityLabel("Best of")
                }
            }
            HStack(spacing: 6) {
                if let credit = artist.credit, !credit.isEmpty {
                    Text("by \(credit)")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
                if artist.upToDate == false {
                    Text("outdated")
                        .font(.caption2)
                        .foregroundStyle(Color.lsWarning)
                }
                if artist.workingLinks == false {
                    Text("dead links")
                        .font(.caption2)
                        .foregroundStyle(Color.lsError)
                }
            }
        }
    }

    private func row(_ artist: DiscoveryArtist) -> some View {
        Button {
            loadingUrl = artist.url
            onPick(artist.url, artist.name)
        } label: {
            HStack(spacing: 12) {
                ArtistThumbnail(name: artist.name, imageUrl: artist.photo?.url, size: 36, cornerRadius: 8)

                rowText(artist)
                    .alignmentGuide(.listRowSeparatorLeading) { $0[.leading] }

                Spacer()

                if loadingUrl == artist.url {
                    ProgressView()
                        .controlSize(.small)
                } else {
                    Image(systemName: "chevron.right")
                        .font(.caption2)
                        .foregroundStyle(.tertiary)
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .listRowBackground(Color.clear)
    }
}
