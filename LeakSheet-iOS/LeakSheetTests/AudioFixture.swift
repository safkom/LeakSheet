import AVFoundation
import Foundation

@testable import LeakSheet

@MainActor
struct AudioFixture {
    let folder: URL

    init() throws {
        folder = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    }

    func song(_ name: String, seconds: Double = 30) throws -> SongVersion {
        let format = AVAudioFormat(standardFormatWithSampleRate: 8000, channels: 1)
        let frames = AVAudioFrameCount(seconds * 8000)
        guard let format, let silence = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: frames) else {
            throw CocoaError(.featureUnsupported)
        }
        silence.frameLength = frames
        try AVAudioFile(forWriting: url(name), settings: format.settings).write(from: silence)
        return Self.version(name)
    }

    func zip(_ name: String) throws -> SongVersion {
        try Data("PK\u{3}\u{4}invented".utf8).write(to: url(name))
        return Self.version(name)
    }

    func engine(
        zips: Set<String> = [], gone: Set<String> = [], answerAfter delay: Duration = .zero,
        savesData: @escaping () -> Bool = { false }
    ) -> AudioEngine {
        AudioEngine(
            inspector: FileInspector { link in
                let name = Self.name(link)
                try await Task.sleep(for: delay)
                if gone.contains(name) { throw APIError.httpError(status: 410, message: "Gone") }
                let fields = zips.contains(name)
                    ? ["media_kind": "not_media", "mime_type": "application/zip"] : ["media_kind": "audio"]
                return try JSONDecoder().decode(FileMetadata.self, from: JSONEncoder().encode(fields))
            },
            playbackURL: { url(Self.name($0)) },
            savesData: savesData
        )
    }

    static func waitUntil(_ limit: Duration = .seconds(8), _ condition: () -> Bool) async -> Bool {
        let start = ContinuousClock.now
        while !condition() {
            if start.duration(to: .now) > limit { return false }
            try? await Task.sleep(for: .milliseconds(10))
        }
        return true
    }

    static func item(_ version: SongVersion) -> PlaybackListItem {
        PlaybackListItem(version: version, artistName: "Nova Vale", eraName: "First Light", artUrl: "")
    }

    private static func version(_ name: String) -> SongVersion {
        SongVersion(name: name, links: ["https://pillows.su/f/\(name)"])
    }

    private static func name(_ link: String) -> String { String(link.split(separator: "/").last ?? "") }

    private func url(_ name: String) -> URL { folder.appending(path: "\(name).wav") }
}
