import SwiftUI

struct EraCardView: View {
    let era: Era
    let expanded: Bool
    var displayColors: EraDisplayColors?
    var subtitle: String?
    var actions: [EraAction] = []
    var onInfo: (() -> Void)? = nil
    var onTap: () -> Void
    var onColorExtracted: ((Color) -> Void)?

    private let cornerRadius: CGFloat = 16

    @State private var descriptionExpanded = false

    private let descriptionCollapseThreshold = 180
    private let descriptionCollapsedLines = 3

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 4) {
                Button(action: onTap) {
                    HStack(alignment: .center, spacing: 14) {
                        coverArt
                        titleBlock
                        Spacer(minLength: 8)
                        if onInfo == nil {
                            Image(systemName: "chevron.down")
                                .font(.footnote.weight(.semibold))
                                .foregroundStyle(titleColor.opacity(0.6))
                                .rotationEffect(.degrees(expanded ? 180 : 0))
                                .accessibilityHidden(true)
                        }
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel([
                    era.name,
                    era.altNames?.joined(separator: ", "),
                    subtitle
                ].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: ", "))
                .accessibilityValue(expanded ? "Expanded" : "Collapsed")
                .accessibilityActions {
                    ForEach(actions) { action in Button(action.id, action: action.run) }
                }

                if let onInfo {
                    Button(action: onInfo) {
                        Image(systemName: "info.circle")
                            .font(.body)
                            .foregroundStyle(titleColor.opacity(0.75))
                            .frame(width: Metrics.hitTarget, height: Metrics.hitTarget)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("\(era.name) info")
                }
            }

            if expanded, let desc = era.description, !desc.isEmpty {
                descriptionBlock(desc)
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .glassEffect(.regular, in: .rect(cornerRadius: cornerRadius))
        .background {
            cardShape.fill(eraBackground)
        }
        .overlay {
            EraCardBorder(cornerRadius: cornerRadius, expanded: expanded)
                .stroke(borderColor, lineWidth: 1)
        }
        .clipShape(cardShape)
        .rowHoverHighlight()
    }

    @ViewBuilder
    private func descriptionBlock(_ desc: String) -> some View {
        let isLong = desc.count > descriptionCollapseThreshold
        VStack(alignment: .leading, spacing: 6) {
            Text(desc)
                .font(.subheadline)
                .foregroundStyle(bodyColor)
                .lineSpacing(2)
                .fixedSize(horizontal: false, vertical: true)
                .lineLimit(isLong && !descriptionExpanded ? descriptionCollapsedLines : nil)

            if isLong {
                Button {
                    withAnimation(.easeInOut(duration: 0.2)) {
                        descriptionExpanded.toggle()
                    }
                } label: {
                    Text(descriptionExpanded ? "Less" : "More")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(titleColor)
                        .frame(minHeight: Metrics.hitTarget)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(
                    descriptionExpanded ? "Show less of the era description" : "Show the full era description"
                )
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    // MARK: - Pieces

    private var coverArt: some View {
        Group {
            if let artUrl = era.artUrl,
               let url = APIClient.shared.imageProxyURL(for: artUrl, width: 320) {
                CachedImage(url: url, maxPixelSize: 320) { image in
                    if let color = await EraColorExtractor.shared.extractColor(fromImage: image, cacheKey: artUrl) {
                        onColorExtracted?(color)
                    }
                } placeholder: {
                    ArtworkPlaceholder(cornerRadius: 0)
                }
            } else {
                ArtworkPlaceholder(cornerRadius: 0)
            }
        }
        .frame(width: expanded ? 96 : 64, height: expanded ? 96 : 64)
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .shadow(color: .black.opacity(0.35), radius: 8, x: 0, y: 4)
    }

    private var titleBlock: some View {
        VStack(alignment: .leading, spacing: 6) {
            EraTitle(era: era, maxHeight: 44) {
                Text(era.name)
                    .font(.title3.weight(.semibold))
                    .tracking(-0.3)
                    .foregroundStyle(titleColor)
                    .lineLimit(expanded ? 3 : 2)
                    .multilineTextAlignment(.leading)
            }

            if let alts = era.altNames, !alts.isEmpty {
                altNamesLabel(alts, lineLimit: expanded ? nil : 1)
            }

            if let subtitle {
                Text(subtitle)
                    .font(.caption)
                    .foregroundStyle(bodyColor.opacity(0.85))
            }
        }
    }

    private func altNamesLabel(_ alts: [String], lineLimit: Int?) -> some View {
        Text(alts.joined(separator: " · "))
            .font(.caption)
            .foregroundStyle(bodyColor.opacity(0.85))
            .lineLimit(lineLimit)
            .truncationMode(.tail)
            .accessibilityLabel("Also known as \(alts.joined(separator: ", "))")
    }

    // MARK: - Shapes

    private var cardShape: UnevenRoundedRectangle {
        UnevenRoundedRectangle(
            topLeadingRadius: cornerRadius,
            bottomLeadingRadius: expanded ? 0 : cornerRadius,
            bottomTrailingRadius: expanded ? 0 : cornerRadius,
            topTrailingRadius: cornerRadius
        )
    }

    // MARK: - Colors (precomputed in EraDisplayColors — plain reads here)

    private var titleColor: Color {
        displayColors?.title ?? .primary
    }

    private var bodyColor: Color {
        displayColors?.body ?? .primary.opacity(0.78)
    }

    private var borderColor: Color {
        displayColors?.border ?? .primary.opacity(0.18)
    }

    private var eraBackground: some ShapeStyle {
        if let colors = displayColors {
            return AnyShapeStyle(
                LinearGradient(
                    colors: [colors.gradientTop, colors.gradientBottom],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                )
            )
        }
        return AnyShapeStyle(Color.lsCard)
    }
}

// MARK: - Border shape

private struct EraCardBorder: Shape {
    let cornerRadius: CGFloat
    let expanded: Bool

    nonisolated func path(in rect: CGRect) -> Path {
        var path = Path()
        let corner = cornerRadius

        if expanded {
            path.move(to: CGPoint(x: rect.minX, y: rect.maxY))
            path.addLine(to: CGPoint(x: rect.minX, y: rect.minY + corner))
            path.addArc(
                center: CGPoint(x: rect.minX + corner, y: rect.minY + corner),
                radius: corner,
                startAngle: .degrees(180),
                endAngle: .degrees(270),
                clockwise: false
            )
            path.addLine(to: CGPoint(x: rect.maxX - corner, y: rect.minY))
            path.addArc(
                center: CGPoint(x: rect.maxX - corner, y: rect.minY + corner),
                radius: corner,
                startAngle: .degrees(270),
                endAngle: .degrees(0),
                clockwise: false
            )
            path.addLine(to: CGPoint(x: rect.maxX, y: rect.maxY))
        } else {
            path.addRoundedRect(in: rect, cornerSize: CGSize(width: corner, height: corner))
        }

        return path
    }
}
