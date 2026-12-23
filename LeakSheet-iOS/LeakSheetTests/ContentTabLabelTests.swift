import Testing

@testable import LeakSheet

struct ContentTabLabelTests {
    @Test func `leading emoji is dropped`() {
        #expect(SectionLabel.text(for: "📁 Misc") == "Misc")
        #expect(SectionLabel.text(for: "📁Misc") == "Misc")
        #expect(SectionLabel.text(for: "🎥 Music Videos") == "Music Videos")
    }

    @Test func `names without emoji are unchanged`() {
        #expect(SectionLabel.text(for: "Misc") == "Misc")
        #expect(SectionLabel.text(for: "Music Videos") == "Music Videos")
    }

    @Test func `leading digits are kept`() {
        #expect(SectionLabel.text(for: "2024 Leaks") == "2024 Leaks")
    }

    @Test func `inner and trailing emoji are kept`() {
        #expect(SectionLabel.text(for: "Misc 🎥") == "Misc 🎥")
    }

    @Test func `emoji-only name falls back to the original`() {
        #expect(SectionLabel.text(for: "🎥") == "🎥")
    }
}
