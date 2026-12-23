import Foundation

nonisolated enum SectionLabel {
    static func icon(for kind: String) -> String {
        switch kind {
        case "misc": return "film.stack"
        case "music_videos": return "video"
        case "released": return "music.note.list"
        case "stems": return "waveform.path"
        default: return "square.grid.2x2"
        }
    }

    static func text(for name: String) -> String {
        let rest = name.unicodeScalars.drop { scalar in
            scalar.properties.isWhitespace || (scalar.value > 0x7F && (
                scalar.properties.isEmoji || scalar.properties.isEmojiModifier
                    || scalar.value == 0xFE0F || scalar.value == 0x200D || scalar.value == 0x20E3))
        }
        let text = String(rest)
        return text.isEmpty ? name : text
    }
}
