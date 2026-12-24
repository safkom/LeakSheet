import Foundation
import OSLog
import Sentry

nonisolated enum Telemetry {
    private static let dsn = "https://c19622c356c34b4b9fcdef0b0d22f9d8@glitchtip.safko.eu/2"

    static func start() {
        #if DEBUG
        return
        #else
        SentrySDK.start { options in
            options.dsn = dsn
            options.enableLogs = true
            options.enableAutoSessionTracking = false
            options.tracesSampleRate = 0
            options.sendDefaultPii = false
            options.failedRequestStatusCodes = [HttpStatusCodeRange(min: 520, max: 599)]
        }
        #endif
    }

    static func report(_ message: String, category: String, attributes: [String: Any] = [:]) {
        Logger(subsystem: "si.safko.LeakSheet", category: category).error("\(message, privacy: .public)")
        SentrySDK.logger.error(
            message,
            attributes: attributes.merging(["category": category]) { current, _ in current }
        )
    }

    static func code(of error: any Error) -> String {
        let error = error as NSError
        return "\(error.domain) \(error.code)"
    }
}
