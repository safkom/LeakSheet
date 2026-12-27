import Foundation
import Testing

@testable import LeakSheet

@MainActor
struct BrowseViewModelTests {
    private struct Offline: LocalizedError { var errorDescription: String? { "No connection." } }

    private final class Server {
        var answers: [Result<[DiscoveryArtist], Error>]
        private(set) var requests = 0

        init(_ answers: Result<[DiscoveryArtist], Error>...) { self.answers = answers }

        func answer() throws -> [DiscoveryArtist] {
            requests += 1
            return try answers.removeFirst().get()
        }
    }

    private func listed(_ name: String, best: Bool? = nil) -> DiscoveryArtist {
        DiscoveryArtist(
            name: name, url: "https://x.example/\(name)", credit: nil, best: best, upToDate: nil, workingLinks: nil
        )
    }

    private func model(_ server: Server) -> BrowseViewModel { BrowseViewModel { try server.answer() } }

    @Test func `the list puts best of first, then goes by name`() async {
        let model = model(Server(.success([listed("nova Quill"), listed("Mara Okoro"), listed("Zed Marlow", best: true)])))
        await model.load()
        #expect(model.artists.map(\.name) == ["Zed Marlow", "Mara Okoro", "nova Quill"])
        #expect(!model.loading && model.error == nil)
    }

    @Test(arguments: [("  nova ", ["Nova Quill"]), ("QUILL", ["Nova Quill"]), ("   ", ["Mara Okoro", "Nova Quill"])])
    func `a search ignores case and spaces around it`(query: String, found: [String]) async {
        let model = model(Server(.success([listed("Nova Quill"), listed("Mara Okoro")])))
        await model.load()
        model.searchText = query
        #expect(model.filtered.map(\.name) == found)
        #expect(model.isSearching == (found.count == 1))
    }

    @Test func `the list loads once unless asked again`() async {
        let server = Server(.success([listed("Nova Quill")]), .success([listed("Mara Okoro")]))
        let model = model(server)
        await model.load()
        await model.load()
        #expect(server.requests == 1)
        await model.load(force: true)
        #expect(server.requests == 2 && model.artists.map(\.name) == ["Mara Okoro"])
    }

    @Test func `a list that fails says so, and a retry clears it`() async {
        let model = model(Server(.failure(Offline()), .success([listed("Nova Quill")])))
        await model.load()
        #expect(model.error == "No connection." && !model.loading)
        await model.load()
        #expect(model.error == nil && model.artists.count == 1)
    }

    @Test func `a failed refresh keeps the list`() async {
        let model = model(Server(.success([listed("Nova Quill")]), .failure(Offline())))
        await model.load()
        await model.load(force: true)
        #expect(model.artists.count == 1 && model.error == nil)
    }

    @Test(arguments: [CancellationError(), URLError(.cancelled)] as [any Error])
    func `a cancelled load is no failure`(error: any Error) async {
        let model = model(Server(.failure(error)))
        await model.load()
        #expect(model.error == nil && !model.loading)
    }
}
