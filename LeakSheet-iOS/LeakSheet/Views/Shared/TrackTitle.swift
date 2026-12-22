import SwiftUI

struct TrackTitle: View {
    let version: SongVersion

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 5) {
            Text(version.name)
                .foregroundStyle(.primary)
                .lineLimit(1)
            if let tag = version.versionTag {
                Text("[\(tag)]")
                    .font(.caption.weight(.bold).monospacedDigit())
                    .foregroundStyle(.secondary)
                    .fixedSize()
            }
        }
    }
}
