import SwiftUI

// MARK: - Sources section

struct SourcesSection: View {
    let version: SongVersion
    let playingLink: String?
    let onPlay: (String) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Sources")
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)
            VStack(spacing: 0) {
                ForEach(Array(version.streamableLinks.enumerated()), id: \.element) { index, link in
                    SourceRow(
                        number: index + 1, link: link,
                        isSelected: version.streamableLink == link,
                        isPlaying: playingLink == link,
                        play: { onPlay(link) }
                    )
                }
            }
            .background(Color.lsCard)
            .clipShape(RoundedRectangle(cornerRadius: 10))
        }
    }
}

private struct SourceRow: View {
    let number: Int
    let link: String
    let isSelected: Bool
    let isPlaying: Bool
    let play: () -> Void

    @State private var summary: String?

    var body: some View {
        Button(action: play) {
            HStack(spacing: 10) {
                Image(systemName: isPlaying ? "speaker.wave.2.fill" : "play.fill")
                    .font(.caption)
                    .foregroundStyle(Color.lsAccent)
                    .frame(width: 20)
                VStack(alignment: .leading, spacing: 2) {
                    Text("Source \(number) · \(Format.shortHost(link))")
                        .font(.subheadline)
                        .foregroundStyle(.primary)
                    if let summary {
                        Text(summary)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                    }
                }
                Spacer(minLength: 0)
                if isSelected {
                    Image(systemName: "checkmark")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(Color.lsAccent)
                }
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .frame(minHeight: Metrics.hitTarget)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Source \(number), \(Format.shortHost(link))")
        .accessibilityValue([summary, isPlaying ? "Now playing" : nil].compactMap { $0 }.joined(separator: ", "))
        .accessibilityHint("Plays this source")
        .task(id: link) {
            guard let meta = try? await APIClient.shared.fetchMetadata(for: link) else { return }
            summary = Self.summary(of: meta)
        }
    }

    static func summary(of meta: FileMetadata) -> String? {
        let parts = [
            meta.container,
            FileInfoRows.roundedNumeric(meta.bitrate),
            meta.duration.map(FileInfoRows.formatDuration)
        ].compactMap { $0 }.filter { !$0.isEmpty }
        if !parts.isEmpty { return parts.joined(separator: " · ") }
        return meta.filename
    }
}

// MARK: - File Info section

struct FileInfoSection: View {
    let version: SongVersion

    @Environment(PlayerViewModel.self) private var player

    private enum LoadState: Equatable {
        case loading
        case loaded(rows: [FileInfoRows.Row], source: String)
        case unavailable
    }

    @State private var state: LoadState = .loading

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            switch state {
            case .loading:
                HStack(spacing: 8) {
                    Text("File Info")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(.secondary)
                    ProgressView()
                        .controlSize(.mini)
                }
            case .loaded(let rows, let source):
                Text("File Info")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
                LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], alignment: .leading, spacing: 10) {
                    ForEach(rows) { row in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(row.label)
                                .font(.caption2.weight(.medium))
                                .foregroundStyle(.secondary)
                            Text(row.value)
                                .font(.subheadline)
                                .foregroundStyle(.primary)
                        }
                    }
                }
                .padding(12)
                .background(Color.lsCard)
                .clipShape(RoundedRectangle(cornerRadius: 10))
                Text(source)
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            case .unavailable:
                Text("File Info")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
                Text("File info unavailable")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .task(id: version.id) {
            state = .loading
            await load()
        }
        .onChange(of: player.streamFormat) { _, newFormat in
            guard state == .unavailable || state == .loading,
                  let format = newFormat, format.trackKey == version.id else { return }
            let rows = FileInfoRows.rows(from: format)
            if !rows.isEmpty {
                state = .loaded(rows: rows, source: "from player")
            }
        }
    }

    private func load() async {
        guard let link = version.streamableLink else {
            state = .unavailable
            return
        }
        if let meta = try? await APIClient.shared.fetchMetadata(for: link) {
            let rows = FileInfoRows.rows(from: meta)
            if !rows.isEmpty {
                let provider = meta.provider.map { "via \(FileInfoRows.providerName($0))" } ?? "via provider"
                state = .loaded(rows: rows, source: provider)
                return
            }
        }
        if player.currentTrack?.id == version.id, let format = player.streamFormat {
            let rows = FileInfoRows.rows(from: format)
            if !rows.isEmpty {
                state = .loaded(rows: rows, source: "from player")
                return
            }
        }
        if state == .loading {
            state = .unavailable
        }
    }
}

nonisolated enum FileInfoRows {
    struct Row: Equatable, Identifiable {
        let label: String
        let value: String
        var id: String { label }
    }

    static func roundedNumeric(_ value: String?) -> String? {
        guard let value else { return nil }
        let trimmed = value.trimmingCharacters(in: .whitespaces)
        let digits = trimmed.prefix { $0.isNumber || $0 == "." || $0 == "-" }
        guard let number = Double(digits), digits.contains(".") else { return value }
        let unit = trimmed.dropFirst(digits.count).trimmingCharacters(in: .whitespaces)
        let rounded = String(Int(number.rounded()))
        return unit.isEmpty ? rounded : "\(rounded) \(unit)"
    }

    static func rows(from meta: FileMetadata) -> [Row] {
        var rows: [Row] = []
        func add(_ label: String, _ value: String?) {
            if let value, !value.isEmpty { rows.append(Row(label: label, value: value)) }
        }
        add("Container", meta.container)
        if let codec = meta.codec {
            let profile = meta.codecProfile.map { " (\($0))" } ?? ""
            add("Codec", codec + profile)
        }
        add("Bitrate", roundedNumeric(meta.bitrate))
        add("Sample Rate", roundedNumeric(meta.sampleRate))
        add("Bit Depth", meta.bitsPerSample)
        add("Channels", meta.channels.map(String.init))
        add("Lossless", meta.lossless.map { $0 ? "Yes" : "No" })
        add("Duration", meta.duration.map(formatDuration))
        if meta.bitrate == nil {
            add("Est. Bitrate", meta.estimatedBitrate.map { "\($0) kbps" })
        }
        add("Freq. Cutoff", meta.frequencyCutoff.map { String(format: "%.1f kHz", $0) })
        add("Quality Check", meta.qualityMismatch.map { $0 ? "Mismatch" : "OK" })
        add("File Size", meta.fileSize.map {
            ByteCountFormatter.string(fromByteCount: Int64($0), countStyle: .file)
        })
        add("MIME Type", meta.mimeType)
        add("Filename", meta.filename)
        return rows
    }

    static func rows(from format: StreamFormatInfo) -> [Row] {
        var rows: [Row] = []
        if let codec = format.codec {
            rows.append(Row(label: "Codec", value: codec))
        }
        if let bps = format.indicatedBitrateBps {
            rows.append(Row(label: "Bitrate", value: "\(Int((bps / 1000).rounded())) kbps"))
        }
        if let rate = format.sampleRateHz {
            rows.append(Row(label: "Sample Rate", value: "\(Int(rate)) Hz"))
        }
        if let channels = format.channels {
            rows.append(Row(label: "Channels", value: String(channels)))
        }
        return rows
    }

    static func providerName(_ provider: String) -> String {
        switch provider {
        case "pillows": return "pillows.su"
        case "froste": return "froste.lol"
        case "imgur": return "imgur.gg"
        default: return provider
        }
    }

    static func formatDuration(_ raw: String) -> String {
        let trimmed = raw.hasSuffix("s") ? String(raw.dropLast()) : raw
        guard let seconds = Double(trimmed), seconds.isFinite, seconds >= 0 else { return raw }
        return Format.time(seconds)
    }
}

// MARK: - Evidence section

struct EvidenceSection: View {
    let sources: [SourceRef]
    var onOpenLink: (URL) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Evidence")
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)
            ForEach(sources, id: \.url) { source in
                if let url = URL(string: source.url), SafariItem.isWebURL(url) {
                    Button {
                        onOpenLink(url)
                    } label: {
                        HStack(spacing: 6) {
                            Image(systemName: "doc.text.magnifyingglass")
                                .font(.caption2)
                                .accessibilityHidden(true)
                            Text(source.label.isEmpty ? Format.shortHost(source.url) : source.label)
                                .font(.caption)
                                .multilineTextAlignment(.leading)
                            Spacer(minLength: 0)
                            Image(systemName: "arrow.up.right")
                                .font(.caption2)
                                .foregroundStyle(.tertiary)
                                .accessibilityHidden(true)
                        }
                        .foregroundStyle(Color.lsAccent)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 8)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(Color.lsCard)
                        .clipShape(RoundedRectangle(cornerRadius: 8))
                    }
                    .buttonStyle(.plain)
                    if MiscLinkClassifier.classify(source.url) == .image {
                        evidenceImage(url: url)
                    }
                }
            }
        }
    }

    private func evidenceImage(url: URL) -> some View {
        Button {
            onOpenLink(url)
        } label: {
            Color.clear
                .frame(maxWidth: .infinity)
                .frame(height: 200)
                .overlay {
                    if let proxied = APIClient.shared.imageProxyURL(for: url.absoluteString, width: 640) {
                        CachedImage(url: proxied, maxPixelSize: 640) {
                            ArtworkPlaceholder(cornerRadius: 8)
                        }
                    } else {
                        ArtworkPlaceholder(cornerRadius: 8)
                    }
                }
                .clipShape(RoundedRectangle(cornerRadius: 8))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Evidence image")
    }
}
