import SwiftUI

struct SectionsMenu<MenuLabel: View>: View {
    let viewModel: ArtistViewModel
    @ViewBuilder let label: () -> MenuLabel

    var body: some View {
        Menu {
            ForEach(viewModel.sections) { item in
                Toggle(isOn: isOpen(item)) {
                    Label(item.name, systemImage: item.icon)
                    Text(item.countLabel)
                }
            }
        } label: {
            label()
        }
        .accessibilityLabel("Sections")
        .accessibilityValue(viewModel.currentSectionName)
    }

    private func isOpen(_ item: ArtistViewModel.SectionItem) -> Binding<Bool> {
        Binding(
            get: { viewModel.currentSection == item.section },
            set: { _ in viewModel.choose(item.section) }
        )
    }
}

// MARK: - Control line

struct TrackerControlLine: View {
    let viewModel: ArtistViewModel
    let onShowEras: () -> Void

    private var state: FilterState { viewModel.content.state }

    var body: some View {
        HStack(spacing: 0) {
            leading
                .frame(maxWidth: .infinity, alignment: .leading)
            FilterMenu(viewModel: viewModel)
                .padding(.trailing, 12)
        }
    }

    @ViewBuilder
    private var leading: some View {
        if state.query.isEmpty {
            if state.tabKey == nil {
                SongFilterBar(viewModel: viewModel, onShowEras: onShowEras)
            } else {
                backButton("Unreleased") { viewModel.choose(.unreleased) }
            }
        } else if state.narrowed == nil {
            countText(viewModel.shownTabName == nil
                      ? Format.count(viewModel.shownCount, "result") : viewModel.shownCountLabel)
                .padding(.leading, 16)
        } else {
            HStack(spacing: 0) {
                backButton("All results") { viewModel.showAllResults() }
                countText(viewModel.shownCountLabel)
            }
        }
    }

    private func countText(_ text: String) -> some View {
        Text(text)
            .font(.subheadline)
            .foregroundStyle(.secondary)
            .lineLimit(1)
    }

    private func backButton(_ title: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 4) {
                Image(systemName: "chevron.left")
                Text(title)
            }
            .font(.subheadline.weight(.medium))
            .foregroundStyle(Color.lsAccent)
            .padding(.horizontal, 16)
            .frame(minHeight: Metrics.hitTarget)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}
