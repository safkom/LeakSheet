import SwiftUI

struct EraTimelineList: View {
    let events: [TimelineEvent]

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            ForEach(events) { event in
                HStack(alignment: .top, spacing: 10) {
                    Circle()
                        .fill(Color.lsAccent.opacity(0.7))
                        .frame(width: 6, height: 6)
                        .padding(.top, 6)
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 2) {
                        if Self.hasDate(event.date) {
                            Text(event.date)
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.secondary)
                        }
                        if Self.hasEvent(event.event) {
                            Text(event.event)
                                .font(.subheadline)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .accessibilityElement(children: .combine)
            }
        }
    }

    static func hasEvent(_ event: String) -> Bool {
        !event.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    static func hasDate(_ date: String) -> Bool {
        !date.trimmingCharacters(in: CharacterSet.whitespaces.union(CharacterSet(charactersIn: "?"))).isEmpty
    }
}
