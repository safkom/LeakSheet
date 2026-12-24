import Foundation

nonisolated enum StoredFile {
    enum Reading {
        case missing
        case unreadable
        case data(Data)
    }

    static func read(_ file: URL, name: String) -> Reading {
        do {
            return .data(try Data(contentsOf: file))
        } catch let error as CocoaError where error.code == .fileReadNoSuchFile {
            return .missing
        } catch {
            Telemetry.report("Could not read the saved \(name): \(Telemetry.code(of: error))", category: "Storage")
            return .unreadable
        }
    }

    static func setAside(_ file: URL) {
        try? FileManager.default.moveItem(at: file, to: asideURL(for: file))
    }

    static func asideURL(for file: URL) -> URL {
        let base = file.deletingPathExtension()
        let first = base.appendingPathExtension("unreadable.json")
        guard FileManager.default.fileExists(atPath: first.path) else { return first }
        return base.appendingPathExtension("unreadable-\(Int(Date().timeIntervalSince1970)).json")
    }
}
