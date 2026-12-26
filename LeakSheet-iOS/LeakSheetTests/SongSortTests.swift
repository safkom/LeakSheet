import Foundation
import Testing

@testable import LeakSheet

struct SongSortTests: FilterPipelineFixture {
    private func order(_ sort: SongSort, of versions: [SongVersion]) -> [Int] {
        sort.order(of: versions, title: \.name, version: { $0 })
    }

    private func order(lengths: [String?], reversed: Bool) -> [Int] {
        order(SongSort(key: .length, isReversed: reversed), of: lengths.map { version("Song", length: $0) })
    }

    @Test func `a column goes one way, then the other, then back to the tracker`() {
        let first = SongSort.afterClick(on: .title, showing: nil)
        let second = SongSort.afterClick(on: .title, showing: first)
        #expect(first == SongSort(key: .title))
        #expect(second == SongSort(key: .title, isReversed: true))
        #expect(SongSort.afterClick(on: .title, showing: second) == nil)
        #expect(SongSort.afterClick(on: .length, showing: second) == SongSort(key: .length))
    }

    @Test func `titles sort as a person counts`() {
        let titles = ["Track 10", "Zebra", "álbum", "Track 2"]
        let versions = titles.map { version($0) }
        #expect(order(SongSort(key: .title), of: versions).map { titles[$0] }
            == ["álbum", "Track 2", "Track 10", "Zebra"])
        #expect(order(SongSort(key: .title, isReversed: true), of: versions).map { titles[$0] }
            == ["Zebra", "Track 10", "Track 2", "álbum"])
    }

    @Test(arguments: [(false, [4, 1, 3, 0, 2]), (true, [3, 1, 4, 0, 2])])
    func `the longest comes first and songs without a length last both ways`(reversed: Bool, expected: [Int]) {
        #expect(order(lengths: [nil, "3:12", "?:??", "~2:30", "1:02:00"], reversed: reversed) == expected)
    }

    @Test(arguments: [false, true])
    func `equal songs keep the tracker order both ways`(reversed: Bool) {
        #expect(order(lengths: ["3:12", "3:12", "3:12"], reversed: reversed) == [0, 1, 2])
    }

    @Test(arguments: [(false, [1, 2, 0, 3, 4]), (true, [0, 2, 1, 3, 4])])
    func `the newest comes first and dates nobody can read last both ways`(reversed: Bool, expected: [Int]) {
        let versions = [
            version("A", leakDate: "Jan 5, 2020"), version("B", leakDate: "N/A", fileDate: "Oct 14, 2027"),
            version("C", previewDate: "2024"), version("D", leakDate: "someday"), version("E")
        ]
        #expect(order(SongSort(key: .leaked, isReversed: reversed), of: versions) == expected)
    }

    @Test func `the listed date is the leak, then the file, then the preview`() {
        #expect(version("A", leakDate: "Oct 14, 2027", fileDate: "2020").listedDate?.text == "Oct 14, 2027")
        #expect(version("A", leakDate: "N/A", fileDate: "Oct 14, 2027").listedDate?.text == "file Oct 14, 2027")
        #expect(version("A", previewDate: "2024").listedDate?.text == "preview 2024")
        #expect(version("A", leakDate: "N/A").listedDate == nil)
        #expect(version("A", leakDate: "O: Jan 1, 2020\nC: Feb 2, 2021").listedDate?.text
            == "O: Jan 1, 2020; C: Feb 2, 2021")
    }

    @Test(arguments: ["-", "TBD", "Unleaked", "Date Needed"])
    func `a leak date nobody can read gives way to one that can be read`(placeholder: String) {
        #expect(version("A", leakDate: placeholder, fileDate: "Oct 14, 2027").listedDate?.text == "file Oct 14, 2027")
        #expect(version("A", leakDate: placeholder, fileDate: "?", previewDate: "2024").listedDate?.text
            == "preview 2024")
        #expect(version("A", leakDate: placeholder, fileDate: "?").listedDate?.text == placeholder)
    }
}
