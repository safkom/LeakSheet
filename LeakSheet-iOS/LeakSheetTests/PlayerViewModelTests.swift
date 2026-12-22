import Foundation
import Testing

@testable import LeakSheet

struct PlayerViewModelTests {
    @Test func `formatTime renders minutes and zero-padded seconds`() {
        #expect(Format.time(0) == "0:00")
        #expect(Format.time(59) == "0:59")
        #expect(Format.time(60) == "1:00")
        #expect(Format.time(61.4) == "1:01")
        #expect(Format.time(3599) == "59:59")
    }

    @Test func `formatTime guards non-finite and negative input`() {
        #expect(Format.time(-5) == "0:00")
        #expect(Format.time(.infinity) == "0:00")
        #expect(Format.time(.nan) == "0:00")
    }

    @Test func `counts agree with their noun`() {
        #expect(Format.count(1, "snippet") == "1 snippet")
        #expect(Format.count(0, "song") == "0 songs")
        #expect(Format.count(1204, "song") == "\(1204.formatted()) songs")
    }
}

struct PlayerLabelTests {
    @Test(arguments: [
        ("FLAC", 44_100.0, 900_000.0, "Lossless"), ("ALAC", 48_000, nil, "Lossless"),
        ("PCM", nil, nil, "Lossless"), ("FLAC", 48_001, nil, "Hi-Res Lossless"),
        ("PCM", 96_000, nil, "Hi-Res Lossless"), ("MP3", 44_100, 319_980, "MP3 320"),
        ("AAC", 96_000, 256_341, "AAC 256"), ("Opus", 48_000, nil, "Opus"), (nil, 44_100, 320_000, nil)
    ] as [(String?, Double?, Double?, String?)])
    func `the format badge names the audio format`(
        codec: String?, rate: Double?, bitrate: Double?, badge: String?
    ) {
        let format = StreamFormatInfo(
            codec: codec, sampleRateHz: rate, channels: 2, indicatedBitrateBps: bitrate, trackKey: "a"
        )
        #expect(format.badge(for: "a") == badge)
    }

    @Test func `another track's format gives no badge`() {
        let format = StreamFormatInfo(
            codec: "FLAC", sampleRateHz: 44_100, channels: 2, indicatedBitrateBps: nil, trackKey: "a"
        )
        #expect(format.badge(for: "b") == nil)
        #expect(format.badge(for: nil) == nil)
    }

    @Test func `Copy Link gives the link that plays`() {
        let page = "https://example.com/page"
        let first = "https://pillows.su/f/aaa111"
        let second = "https://pillows.su/f/bbb222"
        let version = SongVersion(name: "Paper Moon", links: [page, first, second])
        #expect(version.shareLink == first)
        #expect(version.playing(second).shareLink == second)
        #expect(SongVersion(name: "Paper Moon", links: [page]).shareLink == page)
        #expect(SongVersion(name: "Paper Moon").shareLink == nil)
    }
}

struct PlaybackQualityDefaultTests {
    private func freshDefaults() -> UserDefaults {
        let name = "OriginalQualityDefaultTests-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: name)!
        defaults.removePersistentDomain(forName: name)
        return defaults
    }

    @Test func `an unset preference plays the original file`() {
        #expect(AudioEngine.prefersOriginalQuality(in: freshDefaults()))
    }

    @Test func `an explicit choice is kept in both directions`() {
        let defaults = freshDefaults()
        defaults.set(false, forKey: AudioEngine.originalQualityKey)
        #expect(!AudioEngine.prefersOriginalQuality(in: defaults))
        defaults.set(true, forKey: AudioEngine.originalQualityKey)
        #expect(AudioEngine.prefersOriginalQuality(in: defaults))
    }
}
