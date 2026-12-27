#if os(macOS)
import SwiftUI

struct MacBrowseChoice: Equatable {
    let url: String
    let name: String?
}

struct MacLoadStrip: View {
    let name: String?
    let phase: APIClient.LoadPhase?
    let error: String?

    init(choice: MacBrowseChoice?, loader: TrackerLoader) {
        error = loader.error(for: choice?.url)
        phase = error == nil && loader.loading ? loader.loadPhase : nil
        name = error != nil || loader.loadingURL == choice?.url ? choice?.name : nil
    }

    var body: some View {
        if error != nil || phase != nil {
            HStack(spacing: 10) {
                if let error {
                    Text([name, error].compactMap { $0 }.joined(separator: ": "))
                        .font(.callout)
                        .foregroundStyle(Color.lsError)
                } else if let phase {
                    if let name {
                        Text(name)
                            .font(.caption.weight(.semibold))
                            .lineLimit(1)
                    }
                    LoadPhaseRow(phase: phase)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, Metrics.pageMargin)
            .padding(.vertical, 8)
            .frame(maxWidth: Metrics.contentMaxWidth)
            .frame(maxWidth: .infinity)
            .background(Color.lsBackground)
            .overlay(alignment: .bottom) { Divider().overlay(Color.lsBorder) }
        }
    }
}
#endif
