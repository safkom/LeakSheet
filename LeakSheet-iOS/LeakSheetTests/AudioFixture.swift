import AVFoundation
import Foundation
import Testing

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
        zips: Set<String> = [], gone: Set<String> = [],
        answerAfter wait: @escaping () async throws -> Void = {},
        savesData: @escaping () -> Bool = { false }
    ) -> AudioEngine {
        AudioEngine(
            inspector: FileInspector { link in
                let name = Self.name(link)
                try await wait()
                if gone.contains(name) { throw APIError.httpError(status: 410, message: "Gone") }
                let fields = zips.contains(name)
                    ? ["media_kind": "not_media", "mime_type": "application/zip"] : ["media_kind": "audio"]
                return try JSONDecoder().decode(FileMetadata.self, from: JSONEncoder().encode(fields))
            },
            playbackURL: { url(Self.name($0)) },
            savesData: savesData
        )
    }

    static func waitUntil(_ limit: Duration = .seconds(30), _ condition: () -> Bool) async -> Bool {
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

    fileprivate func url(_ name: String) -> URL { folder.appending(path: "\(name).wav") }
}

struct AudioReadyTrait: SuiteTrait, TestScoping {
    private static let firstPlay = Task { @MainActor in
        let files = try AudioFixture()
        _ = try files.song("first")
        let player = AVPlayer(url: files.url("first"))
        player.play()
        let started = await AudioFixture.waitUntil(.seconds(120)) { player.timeControlStatus == .playing }
        player.pause()
        try #require(started, "The audio system did not start within 2 minutes")
    }

    func provideScope(
        for test: Test, testCase: Test.Case?, performing function: @concurrent @Sendable () async throws -> Void
    ) async throws {
        try await Self.firstPlay.value
        try await function()
    }
}

extension Trait where Self == AudioReadyTrait {
    static var audioReady: Self { Self() }
}
