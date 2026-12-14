import SwiftUI

struct BadgeRowView: View {
    let version: SongVersion
    var trailing: String? = nil

    var body: some View {
        DedupedBadgePills(quality: version.quality, availability: version.availableLength, trailing: trailing)
    }
}
