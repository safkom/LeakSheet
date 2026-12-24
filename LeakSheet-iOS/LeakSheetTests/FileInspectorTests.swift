import Foundation
import Testing

@testable import LeakSheet

@MainActor
struct FileInspectorTests {
    private final class Host {
        var answer: Result<FileMetadata?, any Error>
        var requests = 0
        init(_ answer: Result<FileMetadata?, any Error>) { self.answer = answer }

        func fetch(_ link: String) async throws -> FileMetadata? {
            requests += 1
            await Task.yield()
            return try answer.get()
        }
    }

    private let link = "https://pillows.su/f/abc"

    private func metadata(_ kind: String, mime: String? = nil) throws -> FileMetadata {
        var fields = ["media_kind": kind]
        fields["mime_type"] = mime
        return try JSONDecoder().decode(FileMetadata.self, from: JSONEncoder().encode(fields))
    }

    @Test(arguments: [
        ("application/zip", "This is a zip file, not audio"),
        ("application/x-zip-compressed", "This is a zip file, not audio"),
        ("application/x-7z-compressed", "This is a 7z file, not audio"),
        ("application/vnd.rar", "This is a rar file, not audio"),
        ("application/pdf", "This is a pdf file, not audio"),
        ("image/png", "This file is not audio"),
        (nil, "This file is not audio")
    ])
    func `a file that is not media says what it is`(mime: String?, problem: String) async throws {
        let host = Host(.success(try metadata("not_media", mime: mime)))
        let verdict = await FileInspector(fetch: host.fetch).verdict(for: link)
        #expect(verdict?.problem == problem)
    }

    @Test func `a deleted file says so`() async {
        let host = Host(.failure(APIError.httpError(status: 410, message: "Gone")))
        let verdict = await FileInspector(fetch: host.fetch).verdict(for: link)
        #expect(verdict?.problem == "This file was deleted from its host")
    }

    @Test(arguments: [("audio", FileVerdict.audio), ("unknown", .audio), ("video", .video)])
    func `anything else has no problem`(kind: String, expected: FileVerdict) async throws {
        let host = Host(.success(try metadata(kind, mime: "application/zip")))
        let verdict = await FileInspector(fetch: host.fetch).verdict(for: link)
        #expect(verdict == expected)
        #expect(verdict?.problem == nil)
    }

    @Test func `an answer is asked for once and then known`() async throws {
        let host = Host(.success(try metadata("not_media", mime: "application/zip")))
        let inspector = FileInspector(fetch: host.fetch)
        #expect(inspector.known(link) == nil)
        async let first = inspector.verdict(for: link)
        async let second = inspector.verdict(for: link)
        _ = await (first, second)
        _ = await inspector.verdict(for: link)
        #expect(host.requests == 1)
        #expect(inspector.known(link)?.problem == "This is a zip file, not audio")
    }

    @Test func `everyone who waited for an answer finds it known`() async throws {
        for _ in 0..<50 {
            let host = Host(.success(try metadata("not_media")))
            let inspector = FileInspector(fetch: host.fetch)
            let waiters = (0..<4).map { _ in
                Task {
                    _ = await inspector.verdict(for: link)
                    return inspector.known(link) != nil
                }
            }
            for waiter in waiters { #expect(await waiter.value) }
        }
    }

    @Test(arguments: [503, 404, 429])
    func `an API that cannot tell marks nothing and is asked again`(status: Int) async {
        let host = Host(.failure(APIError.httpError(status: status, message: "down")))
        let inspector = FileInspector(fetch: host.fetch)
        #expect(await inspector.verdict(for: link) == nil)
        #expect(inspector.known(link) == nil)
        host.answer = .failure(APIError.httpError(status: 410, message: "Gone"))
        #expect(await inspector.verdict(for: link)?.problem != nil)
        #expect(host.requests == 2)
    }

    @Test func `an answer without file info proves nothing and is asked again`() async throws {
        let host = Host(.success(nil))
        let inspector = FileInspector(fetch: host.fetch)
        #expect(await inspector.verdict(for: link) == nil)
        host.answer = .success(try metadata("not_media"))
        #expect(await inspector.verdict(for: link)?.problem != nil)
    }

    @Test func `a forgotten answer is asked for again`() async throws {
        let host = Host(.failure(APIError.httpError(status: 410, message: "Gone")))
        let inspector = FileInspector(fetch: host.fetch)
        #expect(await inspector.verdict(for: link) == .deleted)
        inspector.forget(link)
        host.answer = .success(try metadata("audio"))
        #expect(await inspector.verdict(for: link) == .audio)
    }
}
