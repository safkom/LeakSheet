import Foundation
import Testing

@testable import LeakSheet

struct WireContractTests {
    private final class BundleToken {}

    private func contractArtist() throws -> Artist {
        let url = try #require(Bundle(for: BundleToken.self).url(forResource: "contract", withExtension: "json"))
        return try JSONDecoder().decode(Artist.self, from: Data(contentsOf: url))
    }

    @Test func `section notes and groups decode`() throws {
        let sections = try #require(try contractArtist().eras.first?.sections)
        #expect(sections.map(\.name) == ["Early Takes", "Late Takes"])
        #expect(sections.map(\.group) == ["Deluxe Sessions", "Deluxe Sessions"])
        #expect(sections.map(\.notes) == ["(02/02/2002) (Sessions begin)", "(03/03/2003) (Sessions end)"])
    }

    @Test func `a renamed song decodes as one evolution`() throws {
        let songs = try contractArtist().eras.flatMap(\.allSongs)
        #expect(songs.map(\.baseName) == ["First Song", "Second Song", "Renamed Song"])
        #expect(songs.map(\.evolution) == [0, 2, 0])
        #expect(songs.map(\.evolutionOrder) == [[0], [0], [1]])
    }

    @Test func `version credits, rating, sources and links decode`() throws {
        let era = try #require(try contractArtist().eras.first)
        let version = try #require(era.sections?.first?.songs.first?.versions.first)
        #expect(version.rating == 4)
        #expect(version.producers == "Maker")
        #expect(version.creditedArtists == "Guest Performer")
        #expect(version.sources == [SourceRef(label: "Proof", url: "https://example.org/proof")])
        #expect(version.links == ["https://pillows.su/f/aaa"])
    }

    @Test func `content tabs decode with their sections`() throws {
        let tab = try #require(try contractArtist().tabs?.first)
        #expect(tab.kind == "stems")
        #expect(tab.entries.map(\.section) == ["Instrumentals", "Instrumentals"])
        #expect(tab.entries.first?.links == ["https://pillows.su/f/ccc"])
        #expect(tab.entries.map(\.evolution) == [nil, 2])
    }

    @Test func `era stats decode, and an era without a stats block gives nil`() throws {
        let stats = try #require(try contractArtist().eras.first?.stats)
        #expect(stats.ogFiles == 2)
        #expect(stats.full == 2)
        #expect(stats.total == 4)
        #expect(stats.statedTotal == 0)
        #expect(stats.releaseTypes == [:])

        let url = try #require(Bundle(for: BundleToken.self).url(forResource: "contract_edge", withExtension: "json"))
        let edge = try JSONDecoder().decode(Artist.self, from: Data(contentsOf: url))
        #expect(edge.eras.first?.stats == nil)
    }

    @Test func `title art decodes, and an era without one gives nil`() throws {
        let era = try #require(try contractArtist().eras.first)
        #expect(era.titleArtUrl?.hasPrefix("leaksheet:art/v2/") == true)

        let url = try #require(Bundle(for: BundleToken.self).url(forResource: "contract_edge", withExtension: "json"))
        let edge = try JSONDecoder().decode(Artist.self, from: Data(contentsOf: url))
        #expect(edge.eras.first?.titleArtUrl == nil)
    }
}
