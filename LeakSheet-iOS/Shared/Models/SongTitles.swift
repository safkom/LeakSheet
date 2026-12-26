import Foundation

nonisolated extension Song {
    var onlyShownVersion: SongVersion? {
        versions.count == 1 && allVersions.count > 1 ? versions.first : nil
    }

    var listedTitle: String { title(standingFor: onlyShownVersion) }

    func title(standingFor version: SongVersion?) -> String {
        version?.name ?? baseName
    }

    func altTitle(standingFor version: SongVersion?, preferring shown: SongVersion? = nil) -> String? {
        let title = title(standingFor: version)
        let sources = version.map { [$0] } ?? (shown.map { [$0] } ?? []) + versions
        return sources.lazy
            .flatMap { $0.altTitles ?? [] }
            .first { !$0.isEmpty && !$0.isSameTitle(as: title) }
    }

    func ownTitle(of version: SongVersion) -> String? {
        let isSame = version.name.isSameTitle(as: baseName) || version.derivedBaseName.isSameTitle(as: baseName)
        return isSame ? nil : version.name
    }
}

nonisolated extension SongVersion {
    var titleWithoutTag: String {
        guard let versionTag, name.hasSuffix(" [\(versionTag)]") else { return name }
        return String(name.dropLast(versionTag.count + 3))
    }
}

nonisolated private extension String {
    func isSameTitle(as other: String) -> Bool {
        caseInsensitiveCompare(other) == .orderedSame
    }
}
