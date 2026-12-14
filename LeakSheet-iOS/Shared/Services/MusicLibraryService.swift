import Foundation
#if !os(tvOS)
import MusicKit
#endif

enum MusicLibraryService {
    enum Access { case unknown, granted, denied }

    static var access: Access {
        #if os(tvOS)
        .denied
        #else
        switch MusicAuthorization.currentStatus {
        case .authorized: .granted
        case .notDetermined: .unknown
        default: .denied
        }
        #endif
    }

    static func requestAccess() async -> Bool {
        #if os(tvOS)
        false
        #else
        await MusicAuthorization.request() == .authorized
        #endif
    }

    private static var libraryRead: Task<[LibraryArtist], Never>?

    static func libraryArtists(
        load: @escaping @Sendable () async -> [LibraryArtist] = readLibrary
    ) async -> [LibraryArtist] {
        if let libraryRead { return await libraryRead.value }
        let read = Task { await load() }
        libraryRead = read
        let artists = await read.value
        if artists.isEmpty, libraryRead == read { libraryRead = nil }
        return artists
    }

    static func forgetLibrary() { libraryRead = nil }

    @concurrent
    private nonisolated static func readLibrary() async -> [LibraryArtist] {
        #if os(tvOS)
        []
        #else
        guard MusicAuthorization.currentStatus == .authorized else { return [] }
        guard let songs = try? await MusicLibraryRequest<MusicKit.Song>().response().items else { return [] }
        var plays: [String: Int] = [:]
        for song in songs { plays[song.artistName, default: 0] += song.playCount ?? 0 }
        return plays.map { LibraryArtist(name: $0.key, plays: $0.value) }
        #endif
    }
}
