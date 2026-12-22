import Foundation
import Testing

@testable import LeakSheet

struct SongTitlesTests: FilterPipelineFixture {
    @Test func `a row for one version uses that version's title and alt titles`() {
        let v1 = version("Paper Moon", tag: "V1", altTitles: ["Lantern"])
        let v2 = version("Glass Harbor", tag: "V2")
        let moon = song("Paper Moon", versions: [v1, v2])
        #expect(moon.title(standingFor: v2) == "Glass Harbor")
        #expect(moon.altTitle(standingFor: v2) == nil)
        #expect(moon.altTitle(standingFor: v1) == "Lantern")
    }

    @Test func `a closed song row keeps the song title and may use any version's alt title`() {
        let v1 = version("Paper Moon", tag: "V1", altTitles: ["Lantern"])
        let v2 = version("Paper Moon", tag: "V2", altTitles: ["", "paper moon", "Night Boat"])
        let moon = song("Paper Moon", versions: [v1, v2])
        #expect(moon.title(standingFor: nil) == "Paper Moon")
        #expect(moon.altTitle(standingFor: nil) == "Lantern")
        #expect(moon.altTitle(standingFor: nil, preferring: v2) == "Night Boat")
    }

    @Test func `only a different title is shown next to the tag`() {
        let renamed = version("Glass Harbor", tag: "V2")
        let sameName = version("paper moon", tag: "V3")
        let moon = song("Paper Moon", versions: [renamed, sameName])
        #expect(moon.ownTitle(of: renamed) == "Glass Harbor")
        #expect(moon.ownTitle(of: sameName) == nil)
    }

    @Test func `a descriptive tag in the song name is not a different title`() {
        let take = version("Moon Tape", tag: "Rehearsal")
        #expect(song("Moon Tape [Rehearsal]", versions: [take]).ownTitle(of: take) == nil)
    }

    @Test func `a song that a filter cuts to one version stands for that version`() throws {
        let v1 = version("Paper Moon", tag: "V1", altTitles: ["Lantern"])
        let v2 = version("Glass Harbor", tag: "V2", badge: "best")
        let moon = song("Paper Moon", versions: [v1, v2])
        let starred = try #require(moon.withFilteredVersions { $0.badge == "best" })
        #expect(starred.onlyShownVersion == v2)
        #expect(starred.title(standingFor: starred.onlyShownVersion) == "Glass Harbor")
        #expect(moon.onlyShownVersion == nil)
        #expect(moon.withFilteredVersions { _ in true }?.onlyShownVersion == nil)
        #expect(song("Moon Tape [Rehearsal]", versions: [version("Moon Tape", tag: "Rehearsal")]).onlyShownVersion == nil)
    }
}
