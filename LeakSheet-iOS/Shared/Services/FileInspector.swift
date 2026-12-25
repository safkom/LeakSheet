import Foundation

nonisolated enum FileVerdict: Equatable, Sendable {
    case audio
    case video
    case unplayable(String)

    var problem: String? {
        if case .unplayable(let problem) = self { return problem }
        return nil
    }

    init(_ metadata: FileMetadata) {
        switch metadata.mediaKind {
        case "video": self = .video
        case "not_media": self = .unplayable(Self.notAudio(metadata.mimeType))
        default: self = .audio
        }
    }

    static let deleted = FileVerdict.unplayable("This file was deleted from its host")

    private static func notAudio(_ mime: String?) -> String {
        let kind = ["zip", "7z", "rar", "pdf"].first { mime?.contains($0) == true }
        return kind.map { "This is a \($0) file, not audio" } ?? "This file is not audio"
    }
}

final class FileInspector {
    static let shared = FileInspector(fetch: askAPI)

    private static func askAPI(_ link: String) async throws -> FileMetadata? {
        try await APIClient.shared.fetchMetadata(for: link)
    }

    private let fetch: (String) async throws -> FileMetadata?
    private var verdicts: [String: FileVerdict] = [:]
    private var inFlight: [String: Task<FileVerdict?, Never>] = [:]

    init(fetch: @escaping (String) async throws -> FileMetadata?) {
        self.fetch = fetch
    }

    func known(_ link: String) -> FileVerdict? { verdicts[link] }

    func forget(_ link: String) { verdicts[link] = nil }

    func verdict(for link: String) async -> FileVerdict? {
        if let known = verdicts[link] { return known }
        if let running = inFlight[link] { return await running.value }
        let task = Task {
            let verdict = await ask(link)
            verdicts[link] = verdict
            inFlight[link] = nil
            return verdict
        }
        inFlight[link] = task
        return await task.value
    }

    private func ask(_ link: String) async -> FileVerdict? {
        do {
            return try await fetch(link).map(FileVerdict.init)
        } catch APIError.httpError(status: 410, message: _) {
            return .deleted
        } catch {
            return nil
        }
    }
}
