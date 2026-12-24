import Foundation
import Testing

@testable import LeakSheet

@MainActor
struct PlaybackFailureReportTests {
    private let decodeError = NSError(
        domain: "AVFoundationErrorDomain", code: -11828,
        userInfo: [NSUnderlyingErrorKey: NSError(domain: "NSOSStatusErrorDomain", code: -12847)]
    )

    @Test func `the report names the error, the host and the route`() {
        let report = AudioEngine.failureAttributes(
            error: decodeError, httpStatus: 415,
            link: "https://pillows.su/f/abc", streamUrl: "\(APIClient.baseURL)/stream?url=x"
        )
        #expect(report == [
            "host": "pillows.su", "error": "AVFoundationErrorDomain -11828",
            "underlying": "NSOSStatusErrorDomain -12847", "http": "415", "route": "server"
        ])
    }

    @Test func `a direct stream without details says so`() {
        let report = AudioEngine.failureAttributes(
            error: nil, httpStatus: nil, link: nil, streamUrl: "https://pixeldrain.com/api/file/abc"
        )
        #expect(report == ["host": "-", "error": "-", "underlying": "-", "http": "-", "route": "direct"])
    }
}
