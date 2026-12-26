import Foundation
import Testing
@testable import LeakSheet

struct ArtistPhotoTests {
    private func photo(_ name: String) -> ArtistPhoto {
        ArtistPhoto(
            url: "https://upload.wikimedia.org/\(name).jpg", page: "https://commons.wikimedia.org/wiki/File:\(name).jpg",
            author: "Ann Example", license: "CC BY 4.0", licenseUrl: "https://creativecommons.org/licenses/by/4.0"
        )
    }

    private func listed(_ name: String, url: String, photo: ArtistPhoto? = nil) -> DiscoveryArtist {
        DiscoveryArtist(name: name, url: url, credit: nil, best: nil, upToDate: nil, workingLinks: nil, photo: photo)
    }

    private func recent(
        _ name: String, url: String, photo: ArtistPhoto? = nil, artUrl: String? = "https://covers.example/first.jpg"
    ) -> RecentTrackersManager.RecentTracker {
        RecentTrackersManager.RecentTracker(
            name: name, slug: name.slugified, sourceUrl: url, totalSongs: 1, artUrl: artUrl,
            availableCount: 0, snippetCount: 0, photo: photo
        )
    }

    @Test func `the tracker list decodes with a photo and from a server that has none`() throws {
        let json = #"""
        [{"name":"Nova Quill","url":"https://a.example/","credit":null,"best":true,"up_to_date":true,"working_links":null,
          "photo":{"url":"https://upload.wikimedia.org/a.jpg","page":"https://commons.wikimedia.org/wiki/File:A.jpg",
                   "author":"Ann Example","license":"Public domain","license_url":null}},
         {"name":"Ember Vale","url":"https://b.example/","photo":null},
         {"name":"Old Server","url":"https://c.example/"}]
        """#
        let artists = try JSONDecoder().decode([DiscoveryArtist].self, from: Data(json.utf8))
        #expect(artists[0].photo?.author == "Ann Example")
        #expect(artists[0].photo?.licenseUrl == nil)
        #expect(artists[1].photo == nil)
        #expect(artists[2].photo == nil)
    }

    @Test func `recents saved by an older version still load and new ones keep their photo`() throws {
        let old = #"[{"name":"A","slug":"a","sourceUrl":"https://a.example/","totalSongs":1,"availableCount":0,"snippetCount":0}]"#
        #expect(RecentTrackersManager.decodeEntries(Data(old.utf8)).first?.photo == nil)
        let saved = try JSONEncoder().encode([recent("Nova Quill", url: "https://a.example/", photo: photo("nova"))])
        #expect(RecentTrackersManager.decodeEntries(saved).first?.photo == photo("nova"))
    }

    @Test func `the photo comes before the era cover`() {
        #expect(recent("A", url: "u", photo: photo("a")).imageUrl == "https://upload.wikimedia.org/a.jpg")
        #expect(recent("A", url: "u").imageUrl == "https://covers.example/first.jpg")
        #expect(recent("A", url: "u", artUrl: nil).imageUrl == nil)
    }

    @Test func `a tracker is matched by its link before its name`() {
        let list = [
            listed("Nova Quill", url: "https://other.example/", photo: photo("name")),
            listed("NQ [Alt]", url: "https://docs.google.com/spreadsheets/d/AAA/edit?usp=sharing", photo: photo("link"))
        ]
        let byLink = recent("Nova Quill", url: "https://docs.google.com/spreadsheets/d/AAA/htmlview")
        let byName = recent("nova quill", url: "https://copy.example/")
        #expect(RecentTrackersManager.withPhotos([byLink, byName], from: list).map(\.photo) == [photo("link"), photo("name")])
    }

    @Test func `the list can take a wrong photo away and an unlisted tracker keeps its own`() {
        let wrong = recent("Nova Quill", url: "https://a.example/", photo: photo("wrong"))
        let unlisted = recent("Ember Vale", url: "https://b.example/", photo: photo("ember"))
        let result = RecentTrackersManager.withPhotos([wrong, unlisted], from: [listed("Nova Quill", url: "https://a.example/")])
        #expect(result.map(\.photo) == [nil, photo("ember")])
        #expect(RecentTrackersManager.withPhotos([wrong], from: []).map(\.photo) == [photo("wrong")])
    }

    @Test func `opening a tracker again keeps the photo it had`() {
        let known = recent("Nova Quill", url: "https://a.example/", photo: photo("nova"))
        let reopened = recent("Nova Quill", url: "https://a.example/")
        for keepPosition in [true, false] {
            let result = RecentTrackersManager.upserted(reopened, into: [known], keepPosition: keepPosition)
            #expect(result.map(\.photo) == [photo("nova")])
        }
    }

    @Test func `the credits name each photo once with every artist it shows`() {
        let shared = photo("quill")
        let credits = PhotoCreditsView.credits(from: [
            listed("Zed Marlow", url: "https://1.example/", photo: photo("zed")),
            listed("Nova Quill [Alt #2]", url: "https://2.example/", photo: shared),
            listed("Nova Quill", url: "https://3.example/", photo: shared),
            listed("Quill / Ember", url: "https://4.example/", photo: shared),
            listed("Nobody", url: "https://5.example/")
        ])
        #expect(credits.map(\.names) == [["Nova Quill", "Quill / Ember"], ["Zed Marlow"]])
        #expect(credits.first?.photo == shared)
    }

    @Test func `the photo of a recent tracker that left the list keeps its credit`() {
        let list = [listed("Nova Quill", url: "https://a.example/", photo: photo("nova"))]
        let recents = [
            recent("Nova Quill [Alt]", url: "https://a.example/", photo: photo("nova")),
            recent("Ember Vale", url: "https://gone.example/", photo: photo("ember")),
            recent("Tin Harbor", url: "https://t.example/")
        ]
        let credits = PhotoCreditsView.credits(from: list, recents: recents)
        #expect(credits.map(\.names) == [["Ember Vale"], ["Nova Quill"]])
        #expect(credits.first?.photo == photo("ember"))
    }
}
