"""LeakSheet — Data models for music tracker parsing."""

from __future__ import annotations

import itertools
import re
import unicodedata
from enum import Enum
from typing import NamedTuple

from pydantic import BaseModel, Field, PrivateAttr, computed_field


# Stat labels that appear in several vocabulary tables.
_OG_FILES = "og files"
_OG_FILE = "og file"
_TOTAL_FULL = "total full"
_STEM_BOUNCE = "stem bounce"
_STEM_BOUNCES = "stem bounces"


class Badge(str, Enum):
    """Song badge / emoji classification."""
    BEST = "best"          # ⭐ ⭐️
    SPECIAL = "special"    # ✨
    WORST = "worst"        # 🗑️
    GRAIL = "grail"        # 🏆
    WANTED = "wanted"      # 🏅 🥇
    AI = "ai"              # 🤖


# Display precedence when one song carries several differently-badged
# versions. Lower wins. Mirrored by `Badge.displayPriority` on iOS.
_BADGE_PRIORITY: dict[Badge, int] = {
    Badge.GRAIL: 0,
    Badge.BEST: 1,
    Badge.SPECIAL: 2,
    Badge.WANTED: 3,
    Badge.WORST: 4,
    Badge.AI: 5,
}

EMOJI_TO_BADGE: dict[str, Badge] = {
    "⭐": Badge.BEST,
    "⭐️": Badge.BEST,
    "💎": Badge.BEST,
    "✨": Badge.SPECIAL,
    "🗑️": Badge.WORST,
    "🗑": Badge.WORST,
    "🏆": Badge.GRAIL,
    "🏅": Badge.WANTED,
    "🥇": Badge.WANTED,
    "🥈": Badge.WANTED,
    "🎖️": Badge.WANTED,  # the trackers' legends rank it as Wanted
    "\U0001f949": Badge.WANTED,  # 🥉 Bronze medal — "Wanted" (Lil Uzi Vert)
    "🤖": Badge.AI,
}

_BADGE_BY_CHAR = {emoji.rstrip("\ufe0f"): badge for emoji, badge in EMOJI_TO_BADGE.items()}
_SYMBOL_EXTRAS = "\ufe0f\u200d"


def _leading_symbol_len(name: str) -> int:
    """Length of the leading run of spaces, emoji and other symbols (with their
    selectors and joiners); a Unicode-category rule, so a new symbol cannot slip past.
    A line break ends the run: the first line alone is the title."""
    for i, ch in enumerate(name):
        if ch == "\n" or not (ch.isspace() or ch in _SYMBOL_EXTRAS or (ord(ch) >= 0x2000 and (
            ch in "‼⁉" or unicodedata.category(ch) in ("So", "Sk")
        ))):
            return i
    return len(name)


def strip_leading_symbols(name: str) -> str:
    """The name without its leading symbol run; empty for a symbol-only title."""
    return name[_leading_symbol_len(name):]


# Several tags on one row are stored joined by this separator; no tag contains a comma.
VERSION_TAG_JOIN = ", "

# Descriptive tags name a different cut (a video, a tour mix, a style), so they stay in the
# song identity: docs/decisions.md::models.py::VERSION_TAG_PATTERN
DESCRIPTIVE_TAGS = (
    "Music Video", "Tour Version", "Tour Mix", "Rehearsal", "Promotional Demo", "Sample Clearance Version",
    "EDM Remix", "Jersey Club", "Rock Style", "Deep Voice", "Freestyle",
)
_DESCRIPTIVE_KEYS = frozenset(t.lower() for t in DESCRIPTIVE_TAGS)


def descriptive_tags(version_tag: str | None) -> list[str]:
    """The descriptive tags of a joined version tag, in a fixed order, each once."""
    found = {t.lower(): t for t in (version_tag or "").split(VERSION_TAG_JOIN) if t.lower() in _DESCRIPTIVE_KEYS}
    return [found[k] for k in sorted(found)]


# Version tags like [V1], [Alt.], [Radio Mix], [MASTER] — form list:
# docs/decisions.md::models.py::VERSION_TAG_PATTERN
VERSION_TAG_PATTERN = re.compile(
    r"\[("
    r"[Vv]\d+\?*(?:-[Vv]?(?:\d+\?*|\?+))?"  # V1, V3?, V1-V3, V2-25, V1-V?, V5-??, V3-V5?
    r"|[Vv]\?+(?:-[Vv]?\d+)?"          # V?, V??, V?-V4
    r"|OG"
    r"|File \d+|Tagged|Pre-Master"
    r"|Alt\.?"                           # Alt, Alt.
    r"|Radio Mix"
    r"|Unfinished"
    # "Master File" before "MASTER" only for readability — the alternation
    # backtracks either way, but the shorter branch reads like it wins.
    r"|Master File"
    r"|MASTER"
    r"|CD VERSION"
    r"|Album"
    r"|Clean"
    r"|Song \d+"                         # Song 1, Song 2
    # Without these families the tag stays in the title, and since versions group on
    # the tag-stripped name, "X [Demo 8]" and "X [Demo 9]" would become two songs.
    # Demo, Demo 1, Demos, Demos 2-5, Demo 3 - Piano, Demo 3 / Piano
    r"|Demos?(?:\s+\d+(?:\s*-\s*\d+)?)?(?:\s*[-/]\s*[^\[\]\s][^\[\]]*)?"
    + "".join(f"|{re.escape(t)}" for t in DESCRIPTIVE_TAGS) +
    r"|OG File"
    r"|Instrumental"
    r"|Rough Mix"
    r"|Final Mix(?:\s+\d+)?"             # Final Mix, Final Mix 2
    r"|Final"
    r"|Remix"
    r"|Mix [A-Z]\b"                      # Mix A, Mix B
    r"|Live"
    r")\]",
    re.IGNORECASE,
)

# Version-tag ordering: rank groups the families, the number orders within one,
# and the sheet index keeps everything else stable.
_VERSION_FAMILY_ORDER: list[tuple[str, "re.Pattern[str]"]] = [
    ("v", re.compile(r"^v\s*(\d+)", re.IGNORECASE)),
    ("demo", re.compile(r"^demo(?:\s+(\d+))?$", re.IGNORECASE)),
    ("song", re.compile(r"^song\s+(\d+)$", re.IGNORECASE)),
    ("mix", re.compile(r"^(?:final\s+mix|rough\s+mix|radio\s+mix|mix)\s*(\d+)?", re.IGNORECASE)),
]
_VERSION_FAMILY_RANK = {name: i for i, (name, _) in enumerate(_VERSION_FAMILY_ORDER)}
# Untagged and unrecognised tags sort after every recognised family, in sheet
# order — inventing an order for them would be worse than leaving them alone.
_VERSION_FAMILY_FALLBACK = len(_VERSION_FAMILY_ORDER)


def version_sort_key(version_tag: str | None, index: int) -> tuple[int, int, int]:
    """Sort key for one version of a song: (family, number, sheet order)."""
    if not version_tag:
        return (_VERSION_FAMILY_FALLBACK, 0, index)
    for tag in version_tag.split(VERSION_TAG_JOIN):
        for name, pattern in _VERSION_FAMILY_ORDER:
            m = pattern.match(tag.strip())
            if m:
                number = int(m.group(1)) if m.lastindex and m.group(1) else 0
                return (_VERSION_FAMILY_RANK[name], number, index)
    return (_VERSION_FAMILY_FALLBACK, 0, index)


class SourceRef(BaseModel):
    """A labeled evidence link from a tracker's Sources column.

    E.g. label='First Mention (Screenshot)', url='https://imgur.com/…' —
    provenance for how a leak/track is known, distinct from listen links.
    """
    label: str = Field("", description="Human label from the source cell line")
    url: str = Field(..., description="Evidence URL")


class SongVersion(BaseModel):
    """A specific version of a song with its metadata."""
    name: str = Field(..., description="Song title (first line only, no credits)")
    version_tag: str | None = Field(None, description="Version identifier, e.g. 'V1', 'V2', 'Alt.'")
    badge: Badge | None = Field(None, description="Emoji badge classification")
    featuring: str | None = Field(None, description="Featured artists, e.g. 'Rhymefest & Kanye West'")
    producers: str | None = Field(None, description="Producers, e.g. 'Kanye West & Andy C.'")
    credited_artists: str | None = Field(
        None,
        description="Performer(s) from a dedicated Artist/Credited Artist column "
        "(collab-style trackers) — the row's performing artist, not a feature",
    )
    collaboration: str | None = Field(None, description="Collaboration artist, e.g. 'Go Getters'")
    refs: str | None = Field(None, description="Reference track by, e.g. 'Keith Lawson'")
    director: str | None = Field(None, description="Director credit on video rows, e.g. 'Dave Meyers'")
    engineer: str | None = Field(None, description="Engineer credit from a dedicated column, e.g. 'MIKE DEAN'")
    alt_titles: list[str] = Field(default_factory=list, description="Alternative song titles")
    notes: str | None = Field(None, description="Description/history text")
    og_filename: str | None = Field(None, description="First original filename (og_filenames holds every one)")
    og_filenames: list[str] = Field(default_factory=list, description="All original filenames from metadata, in order of appearance")
    samples: list[str] = Field(default_factory=list, description="Sampled songs/works, e.g. ['Got Money — Lil Wayne']")
    sources: list[SourceRef] = Field(default_factory=list, description="Labeled evidence links from a Sources column")
    track_length: str | None = Field(None, description="Duration, e.g. '3:14'")
    file_date: str | None = Field(None, description="Date the file was created")
    leak_date: str | None = Field(None, description="Date the version leaked")
    available_length: str | None = Field(None, description="Full/Partial/Snippet/etc.")
    quality: str | None = Field(None, description="CD Quality/High Quality/etc.")
    streaming: bool | None = Field(None, description="Streaming Yes/No (main-tab Streaming column)")
    rating: int | None = Field(None, description="Fan star rating 1-5 (Travis-style ⭐ suffix in the availability cell)")
    links: list[str] = Field(default_factory=list, description="Download/reference URLs")
    # Carti-specific fields
    date_of_recording: str | None = Field(None, description="Date of recording (Carti tracker)")
    recording_location: str | None = Field(None, description="Where it was recorded, e.g. 'Jungle City Studios'")
    preview_date: str | None = Field(
        None,
        description="When a snippet was first previewed. Distinct from "
                    "leak_date: a preview predates, and often never becomes, a leak.",
    )
    type: str | None = Field(None, description="Song type (Carti tracker)")


class Song(BaseModel):
    """A logical song that may have multiple versions."""
    base_name: str = Field(..., description="Song name without version tags or badges")
    song_key: str = Field(
        default="",
        description=(
            "Stable normalized identity key (case/diacritics/punctuation "
            "collapsed) shared by the same song across eras; empty for "
            "unidentified placeholder tracks"
        ),
    )
    versions: list[SongVersion] = Field(default_factory=list)

    @property
    def badge(self) -> Badge | None:
        """Return the song's badge — the most significant one across versions.

        Versions can carry different badges; positive outrank negative
        (_BADGE_PRIORITY, mirrored by iOS `Badge.displayPriority`).
        """
        best: Badge | None = None
        for v in self.versions:
            if v.badge is None:
                continue
            if best is None or _BADGE_PRIORITY[v.badge] < _BADGE_PRIORITY[best]:
                best = v.badge
        return best

    @property
    def primary(self) -> SongVersion | None:
        """Return the first/primary version for convenience."""
        return self.versions[0] if self.versions else None

    def dict(self, **kwargs):
        d = super().model_dump(**kwargs)
        d["badge"] = self.badge.value if self.badge else None
        # Surface primary version metadata at Song level for convenience
        p = self.primary
        if p:
            d["available_length"] = p.available_length
            d["quality"] = p.quality
            d["track_length"] = p.track_length
            d["leak_date"] = p.leak_date
            d["file_date"] = p.file_date
        return d

    def model_dump(self, **kwargs):
        return self.dict(**kwargs)


class EraStats(BaseModel):
    """Parsed statistics from an era header's metadata cell.

    Each tracker era has a stats block like:
        1 OG File(s)
        45 Full
        1 Tagged
        3 Partial
        4 Snippet(s)
        0 Stem Bounce(s)
        70 Unavailable
    """
    og_files: int = Field(0, description="Number of OG files")
    full: int = Field(0, description="Number of full versions ('Full' wording)")
    total_full: int = Field(
        0,
        description="Number of full versions ('Total Full' wording, which "
                    "counts the OG files within it)",
    )
    tagged: int = Field(0, description="Number of tagged versions")
    partial: int = Field(0, description="Number of partial versions")
    snippets: int = Field(0, description="Number of snippets")
    stem_bounces: int = Field(0, description="Number of stem bounces")
    unavailable: int = Field(0, description="Number of unavailable songs")

    # Discography-style counts ("4 Singles / 7 Album Track(s)") don't map onto the
    # leak-status fields; kept verbatim as {label: count} in the sheet's own wording.
    release_types: dict[str, int] = Field(
        default_factory=dict,
        description="Release-type counts from discography-style stat blocks, "
                    "keyed by the sheet's own label (e.g. {'singles': 4})",
    )
    stated_total: int = Field(
        0,
        description="Total the sheet states outright ('18 Total'), as opposed "
                    "to the sum `total` derives from the leak-status fields",
    )

    # computed_field, not a model_dump() override: pydantic-core serialises nested
    # models without calling Python-level overrides, so `total` would be dropped.
    @computed_field
    @property
    def total(self) -> int:
        """Total song count from stats.

        "Total Full" (Carti-style) already contains the OG files, unlike plain
        "Full", so og_files is added only in the latter case. A discography-style
        block states its own total, which wins when present.
        """
        if self.stated_total:
            return self.stated_total
        if self.total_full:
            return (
                self.total_full + self.tagged + self.partial
                + self.snippets + self.stem_bounces + self.unavailable
            )
        return (
            self.og_files + self.full + self.tagged + self.partial
            + self.snippets + self.stem_bounces + self.unavailable
        )


class TrackerStats(BaseModel):
    """Global tracker statistics found at the bottom of each tracker sheet.

    Contains aggregated totals across all eras.
    """
    # Links
    total_links: int = Field(0)
    missing_links: int = Field(0)
    sources_needed: int = Field(0)
    not_available_links: int = Field(0)

    # Quality
    lossless: int = Field(0)
    cd_quality: int = Field(0)
    high_quality: int = Field(0)
    low_quality: int = Field(0)
    recordings: int = Field(0)
    not_available_quality: int = Field(0)

    # Availability
    total_full: int = Field(0)
    og_files: int = Field(0)
    stem_bounces: int = Field(0)
    full: int = Field(0)
    tagged: int = Field(0)
    partial: int = Field(0)
    snippets: int = Field(0)
    unavailable: int = Field(0)

    # Highlighted / badges
    best_of: int = Field(0)
    special: int = Field(0)
    grails: int = Field(0)
    wanted: int = Field(0)
    worst_of: int = Field(0)


class Section(BaseModel):
    """A named sub-section within an era (e.g. 'Early Sessions', 'July 2020')."""
    name: str = Field("", description="Section name, empty for default section")
    group: str | None = Field(None, description="Parent group label (e.g. 'Die Lit 2', 'Kanye West - Donda')")
    notes: str | None = Field(None, description="Text on the label row, usually a sub-era timeline")
    songs: list[Song] = Field(default_factory=list)


class TimelineEvent(BaseModel):
    """A single historical event in an era's timeline."""
    date: str = Field(..., description="Date string, e.g. '06/08/1977', '2016', 'Late 2004'")
    event: str = Field(..., description="Event description")


class Era(BaseModel):
    """An album era / creative period containing songs."""
    name: str = Field(..., description="Era/album name (main title only)")
    alt_names: list[str] = Field(default_factory=list, description="Alternative/working titles for this era")
    description: str | None = Field(None, description="Historical context / notes paragraph")
    timeline: list[TimelineEvent] = Field(default_factory=list, description="Historical timeline events")
    stats_raw: str | None = Field(None, description="Raw stats string, e.g. '3 OG File(s)...'")
    stats: EraStats | None = Field(None, description="Parsed era statistics")
    art_url: str | None = Field(None, description="Cover art image URL for this era")
    title_art_url: str | None = Field(None, description="Wide title logo shown whole in place of the era name")
    highlighted_producers: list[str] = Field(default_factory=list, description="Notable producers for this era")
    sections: list[Section] = Field(default_factory=list)
    # Header credit lines ("Collaboration with X"): no alt name, but a row may name the era by one.
    _credit_names: list[str] = PrivateAttr(default_factory=list)

    @property
    def songs(self) -> list[Song]:
        """Flat list of all songs across all sections."""
        return [s for sec in self.sections for s in sec.songs]

    @property
    def song_count(self) -> int:
        return sum(len(sec.songs) for sec in self.sections)

    @property
    def version_count(self) -> int:
        return sum(len(s.versions) for sec in self.sections for s in sec.songs)

    def dict(self, **kwargs):
        # ``sections`` is rebuilt below; excluding it skips a wasted native serialization.
        kwargs = _with_excluded(kwargs, "sections")
        # Unread fields stay on the wire: see
        # docs/decisions.md::models.py — fields kept on the wire with no client reader
        d = super().model_dump(**kwargs)
        d["sections"] = [
            {"name": sec.name, "group": sec.group, "notes": sec.notes, "songs": [s.dict() for s in sec.songs]}
            for sec in self.sections
        ]
        d["song_count"] = self.song_count
        d["version_count"] = self.version_count
        return d

    def model_dump(self, **kwargs):
        return self.dict(**kwargs)


class ParseMetadata(BaseModel):
    """Metadata about the parsing process for debugging and diagnostics."""
    total_rows: int = Field(0, description="Total non-header rows processed")
    song_rows: int = Field(0, description="Rows successfully parsed as songs")
    skipped_rows: int = Field(0, description="Rows that matched no era and were skipped")
    unmatched_rows: list[str] = Field(default_factory=list, description="First 50 unmatched row summaries")
    unmatched_rows_total: int = Field(0, description="Total unmatched rows encountered (uncapped)")
    footer_rows: int = Field(0, description="Rows detected as footer content")
    other_rows: int = Field(
        0,
        description="Structural rows (era headers, section labels, separators) "
        "that are neither songs, skipped, nor footer. Lets clients verify the "
        "row-accounting identity total == song + skipped + footer + other.",
    )
    fuzzy_matched_rows: int = Field(0, description="Rows matched via fuzzy era matching")
    dropped_columns: list[str] = Field(
        default_factory=list,
        description="Non-empty header cells that matched no known column alias",
    )
    duplicate_columns: list[str] = Field(
        default_factory=list,
        description=(
            "Header cells an alias DOES cover, whose canonical field a "
            "different column already claimed (a sheet with two 'Name' "
            "columns). Their values are dropped too, but no alias work can "
            "change that — kept apart from dropped_columns so the gap list "
            "stays readable"
        ),
    )


class MiscEntry(BaseModel):
    """One entry from a secondary tracker tab (Misc / Music Videos).

    These tabs share the main tracker's era-grouped grammar but carry their
    own column sets and are kept fully separate from the era/song tree.
    """
    era_name: str = Field("", description="Era label from the last era header row")
    row_index: int = Field(
        0,
        description=(
            "Position within this tab, 0-based. Content repeats constantly on "
            "these tabs — a Stems tab lists ten entries called 'Beat 1' — so "
            "identity derived from the content alone collides, and a client "
            "keyed on it silently renders one row where the tab has ten"
        ),
    )
    section: str = Field(
        "",
        description=(
            "Label from the last section separator row, e.g. the 'Grails' / "
            "'Wanted' blocks inside a combined highlight tab"
        ),
    )
    name: str = Field(..., description="Entry title")
    notes: str | None = Field(None, description="Description text")
    entry_type: str | None = Field(None, description="Type column, e.g. 'Released', 'Freestyle', 'Book'")
    date: str | None = Field(None, description="Date / Release Date column")
    length: str | None = Field(None, description="Length / Media Length column")
    available: str | None = Field(None, description="Available column (Misc tab)")
    quality: str | None = Field(None, description="Quality column (Misc tab)")
    streaming: bool | None = Field(None, description="Streaming Yes/No (Music Videos tab)")
    links: list[str] = Field(default_factory=list, description="Entry URLs")
    source_tab: str = Field(
        ...,
        description=(
            "Tab kind the entry came from: 'misc', 'music_videos', "
            "'released', 'best_of', 'worst_of', 'stems', or 'other'"
        ),
    )


class TabSection(BaseModel):
    """One parsed secondary tab, exposed as a switchable content mode.

    ``misc`` / ``music_videos`` entries also remain in the flat
    ``Artist.misc_entries`` list for backward compatibility — clients that
    understand ``tabs`` should prefer it as the uniform surface.
    """
    kind: str = Field(
        ...,
        description=(
            "Tab kind: 'misc' | 'music_videos' | 'released' | 'best_of' | "
            "'worst_of' | 'stems' | 'other'"
        ),
    )
    name: str = Field(..., description="Original tab display name (may include emoji)")
    entries: list[MiscEntry] = Field(default_factory=list)


class TrackerEntry(BaseModel):
    """One row of the ArtistGrid tracker registry — a discoverable artist tracker."""

    name: str
    url: str
    credit: str | None = None
    best: bool = False
    up_to_date: bool | None = None
    working_links: bool | None = None


class Notice(BaseModel):
    """An announcement notice extracted from a tracker header."""
    text: str = Field(..., description="Notice display text")
    link: str | None = Field(None, description="Associated URL (if any)")
    kind: str = Field("info", description="Notice kind: 'alert' for urgent warnings, 'info' for links/general")


class Artist(BaseModel):
    """Top-level artist with all parsed tracker data."""

    # (JSON bytes, ETag) as written to the parse cache, so the API can serve them
    # without re-serializing. model_copy carries it: don't reuse after mutating.
    _wire: tuple[bytes, str] | None = PrivateAttr(default=None)
    # Slot name (an era, or a title era's "<era>\0cover"/"\0art") -> token URL behind each
    # slot key, and the Art-tab image that may upgrade it; read by the cover warm.
    _art_sources: dict[str, str] = PrivateAttr(default_factory=dict)
    _art_candidates: dict[str, str] = PrivateAttr(default_factory=dict)
    # Title-logo era -> a content tab's header image for it, its preferred cover.
    _tab_art: dict[str, str] = PrivateAttr(default_factory=dict)
    name: str = Field(..., description="Artist name")
    slug: str = Field(..., description="URL-safe identifier")
    source_url: str | None = Field(None, description="Original Google Sheets URL")
    eras: list[Era] = Field(default_factory=list)
    tracker_stats: TrackerStats | None = Field(None, description="Global tracker statistics")
    parse_metadata: ParseMetadata | None = Field(None, description="Parsing diagnostics")
    notices: list[Notice] = Field(default_factory=list, description="Announcement notices from tracker header")
    misc_entries: list[MiscEntry] = Field(
        default_factory=list,
        description="Entries from secondary Misc / Music Videos tabs (separate from eras)",
    )
    tabs: list[TabSection] = Field(
        default_factory=list,
        description=(
            "All parsed secondary tabs (misc, music_videos, released, "
            "best_of, worst_of, stems, other) as switchable content modes"
        ),
    )

    @property
    def total_songs(self) -> int:
        return sum(e.song_count for e in self.eras)

    @property
    def total_versions(self) -> int:
        return sum(e.version_count for e in self.eras)

    def dict(self, **kwargs):
        # ``eras`` is rebuilt below; excluding it avoids serializing the subtree twice.
        kwargs = _with_excluded(kwargs, "eras")
        d = super().model_dump(**kwargs)
        d["eras"] = [era.dict() for era in self.eras]
        d["total_songs"] = self.total_songs
        d["total_versions"] = self.total_versions
        return d

    def model_dump(self, **kwargs):
        return self.dict(**kwargs)


def _with_excluded(kwargs: dict, field: str) -> dict:
    """Return kwargs with *field* added to any caller-supplied ``exclude`` set."""
    kwargs = dict(kwargs)
    existing = kwargs.get("exclude")
    if existing is None:
        kwargs["exclude"] = {field}
    elif isinstance(existing, set):
        kwargs["exclude"] = existing | {field}
    elif isinstance(existing, dict):
        kwargs["exclude"] = {**existing, field: True}
    else:  # list/tuple/other iterable
        kwargs["exclude"] = set(existing) | {field}
    return kwargs


def extract_badge(name: str) -> tuple[Badge | None, str]:
    """Extract leading badge emoji from a song name.

    Returns (badge, cleaned_name): the whole leading symbol run goes, badge or not.
    """
    n = _leading_symbol_len(name)
    found = [_BADGE_BY_CHAR[ch] for ch in name[:n] if ch in _BADGE_BY_CHAR]
    rest = name[n:].strip()
    first = name[n:].split("\n", 1)[0]
    if not found and not VERSION_TAG_PATTERN.sub("", first).strip():
        return None, name.strip()  # symbols (and a tag) alone on the first line are the title
    # Stacked emojis ("🏆🥇 Song") all go; the highest-priority badge wins, except the AI marker:
    # docs/decisions.md::models.py::extract_badge — the AI marker wins a stacked badge
    best = min(found, key=_BADGE_PRIORITY.__getitem__, default=None)
    return (Badge.AI if Badge.AI in found else best), rest


def extract_version_tag(name: str) -> tuple[str | None, str]:
    """Extract the version tags from a song name.

    Returns (version_tag, base_name): every tag in sheet order joined by
    VERSION_TAG_JOIN, and the name with the tags removed
    (docs/decisions.md::models.py::VERSION_TAG_PATTERN).
    """
    tags = VERSION_TAG_PATTERN.findall(name)
    if not tags:
        return None, name.strip()
    pieces = (piece.strip() for piece in VERSION_TAG_PATTERN.split(name)[::2])
    return VERSION_TAG_JOIN.join(tags), " ".join(p for p in pieces if p)


def slugify(text: str) -> str:
    """Convert text to a URL-safe slug."""
    text = text.lower().strip()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_]+", "-", text)
    text = re.sub(r"-+", "-", text)
    return text.strip("-")


# ---------------------------------------------------------------------------
# Stats parsing
# ---------------------------------------------------------------------------

# Decorative emoji hung off stat labels ("🔗 616 Total Links"). Shared with the
# parser, which must recognise the same cells to tell era headers from the footer.
EMOJI_RUN_RE = re.compile(
    r"[\U0001f300-\U0001f9ff\u2600-\u27bf\u2b50\ufe0f\u200d]+"  # NOSONAR(S5869)
)

# "N Label" pairs, concatenated ("1 OG File(s)45 Full") or newline-separated,
# optionally emoji-prefixed ("🔗 616 Total Links").
_STAT_LINE_PATTERN = re.compile(
    r"(?<!\d)(\d++)\s++([A-Za-z][A-Za-z /()]*?)(?=\s*+\d|[^A-Za-z /()]|\Z)",  # NOSONAR(S6019)
)


def _extract_stat_pairs(raw: str) -> dict[str, int]:
    """Parse stats text into {lowercase_label: count} dict.

    Handles both formats:
      "1 OG File(s)\\n45 Full\\n1 Tagged..."
      "🔗 616 Total Links\\n❌ 0 Missing Links..."
    """
    cleaned = EMOJI_RUN_RE.sub("", raw)
    cleaned = cleaned.replace("\n", " ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    result: dict[str, int] = {}
    for m in _STAT_LINE_PATTERN.finditer(cleaned):
        count = int(m.group(1))
        label = m.group(2).strip().lower()
        # Normalize: strip "(s)" suffix (e.g. "Snippet(s)" → "snippet"),
        # including truncated variants from unbalanced parens ("(s", "(")
        if label.endswith("(s)"):
            label = label[:-3]
        elif label.endswith("(s"):
            label = label[:-2]
        elif label.endswith("("):
            label = label[:-1]
        label = label.strip()
        result[label] = count
    return result


# Labels consumed by the typed leak-status fields. Anything else is a release-type
# count, kept verbatim in EraStats.release_types so new wording isn't dropped.
_LEAK_STATUS_LABELS = frozenset({
    _OG_FILE, _OG_FILES, "full", _TOTAL_FULL, "tagged",
    "partial", "partials", "partial / cut", "partials / cut", "snippet", "snippets",
    _STEM_BOUNCE, _STEM_BOUNCES, "unavailable", "total",
})


def parse_era_stats(raw: str) -> EraStats:
    """Parse a raw era stats string into an EraStats model."""
    pairs = _extract_stat_pairs(raw)

    return EraStats(
        og_files=pairs.get(_OG_FILE, pairs.get(_OG_FILES, 0)),
        # Kept apart, not aliased — see EraStats.total.
        full=pairs.get("full", 0),
        total_full=pairs.get(_TOTAL_FULL, 0),
        tagged=pairs.get("tagged", 0),
        partial=_match_stat(pairs, ["partial", "partials", "partial / cut", "partials / cut"]),
        snippets=pairs.get("snippet", pairs.get("snippets", 0)),
        stem_bounces=pairs.get(_STEM_BOUNCE, pairs.get(_STEM_BOUNCES, 0)),
        unavailable=pairs.get("unavailable", 0),
        stated_total=pairs.get("total", 0),
        release_types={
            label: count
            for label, count in pairs.items()
            if label not in _LEAK_STATUS_LABELS
        },
    )


def _match_stat(pairs: dict[str, int], keys: list[str]) -> int:
    """Return the first matching stat value from a list of priority keys."""
    for key in keys:
        if key in pairs:
            return pairs[key]
    return 0


def parse_tracker_stats(
    links_text: str,
    quality_text: str,
    availability_text: str,
    highlights_text: str,
) -> TrackerStats:
    """Parse the global stats row into a TrackerStats model.

    Each argument is the raw text from one cell of the global stats row.
    """
    lp = _extract_stat_pairs(links_text) if links_text else {}
    qp = _extract_stat_pairs(quality_text) if quality_text else {}
    ap = _extract_stat_pairs(availability_text) if availability_text else {}
    hp = _extract_stat_pairs(highlights_text) if highlights_text else {}

    return TrackerStats(
        # Links
        total_links=lp.get("total links", lp.get("total link", 0)),
        missing_links=lp.get("missing links", lp.get("missing link", 0)),
        sources_needed=lp.get("sources needed", 0),
        not_available_links=_match_stat(lp, ["not avaliable", "not available"]),

        # Quality
        lossless=qp.get("lossless", 0),
        cd_quality=qp.get("cd quality", 0),
        high_quality=qp.get("high quality", 0),
        low_quality=qp.get("low quality", 0),
        recordings=qp.get("recordings", qp.get("recording", 0)),
        not_available_quality=_match_stat(qp, ["not available", "not avaliable"]),

        # Availability
        total_full=ap.get(_TOTAL_FULL, 0),
        og_files=ap.get(_OG_FILES, ap.get(_OG_FILE, 0)),
        stem_bounces=ap.get(_STEM_BOUNCES, ap.get(_STEM_BOUNCE, 0)),
        full=ap.get("full", 0),
        tagged=ap.get("tagged", 0),
        partial=ap.get("partial", 0),
        snippets=ap.get("snippets", ap.get("snippet", 0)),
        unavailable=_match_stat(ap, ["unavailable"]),

        # Highlighted
        best_of=hp.get("best of", 0),
        special=hp.get("special", 0),
        grails=hp.get("grails", hp.get("grail", 0)),
        wanted=hp.get("wanted", 0),
        worst_of=hp.get("worst of", 0),
    )


# ---------------------------------------------------------------------------
# Song credit parsing
# ---------------------------------------------------------------------------

# Delimiters: see docs/decisions.md::models.py::parse_song_credits — credit delimiters


# Collapses any whitespace run, newlines included, unlike _INNER_SPACE_RE.
_WHITESPACE_RUN_RE = re.compile(r"\s+")

# field name → the keyword that introduces it. Order is the match order, so no
# entry may be a prefix of a later one. See docs/decisions.md::models.py::_CREDIT_FIELDS.
_CREDIT_FIELDS: list[tuple[str, str]] = [
    # "feat. X", "ft. X", glued "feat.Name", "featuring X". The dot-or-space rule
    # keeps "Feature" and "ftw" out. "add./perf./nar./starring" fold in; "add. prod."
    # stays a producer credit and "add. vocals" a title.
    ("featuring",
     r"(?:feat|ft)(?:\.\s*|\s+)|featuring\s+|starring\s+|(?:add|perf|nar)\.(?!\s*(?:prod|vocal))\s*"),
    # "prod. X", "Prod.by X", "produced by X"; "add. prod." / "co-prod." fold into
    # producers. A dot or space must follow "prod", so "Prodigy" cannot match.
    ("producers",
     r"(?:add(?:itional)?\.?\s+|co-?\s*)?prod(?:uced|uction)?(?:\.\s*|\s+)(?:by\b\s*)?"),
    ("collaboration", r"with\.?\s+|w/\s*"),
    ("refs", r"ref(?:erence)?\.?(?:\s+|(?=/\s*(?:feat|ft)\b))"),
    ("director", r"dir(?:ected)?(?:\.\s*|\s+)(?:by\b\s*)?"),
    ("engineer", r"eng(?:ineer(?:ed)?)?(?:\.\s*|\s+by\b\s*)"),
]

# Anchored at the start of a part (after the opener or a ';'/',' separator), which
# keeps this off version tags like "[V1]" and off "(Remix)".
_CREDIT_PART_RE = re.compile(
    "|".join(f"(?P<{field}>{pattern})" for field, pattern in _CREDIT_FIELDS),
    re.IGNORECASE,
)

# Runs of horizontal whitespace left behind where a group was removed.
_INNER_SPACE_RE = re.compile(r"[^\S\n]{2,}")


def _split_credit_parts(body: str) -> list[str]:
    """Split a credit-group body where a keyword starts a new credit.

    ';' and ',' split before any keyword; '&' and '/' only before another field's
    keyword, and not while the part is a bare label ("ref. / feat. X" shares X).
    So "(prod. A, B)" stays one credit with two producers, "(prod. A & Prod. B)" too,
    while "(ref. X; feat. Y & Z)" and "(prod. A & eng. B)" yield two.
    """
    parts: list[str] = []
    start = 0
    head = _CREDIT_PART_RE.match(body, _skip_spaces(body, 0))
    field = head.lastgroup if head else None
    for sep in re.finditer(r"[;,]\s*|\s[&/]\s*", body):
        keyword = _CREDIT_PART_RE.match(body, sep.end())
        if keyword is None:
            continue
        if sep.group()[0] not in ";,":
            own = _CREDIT_PART_RE.match(body, _skip_spaces(body, start))
            if keyword.lastgroup == field or (own and not body[own.end():sep.start()].strip()):
                continue
        parts.append(body[start:sep.start()])
        start = sep.end()
        field = keyword.lastgroup
    parts.append(body[start:])
    return [p.strip() for p in parts if p.strip()]


# Strips the redundant "AKA:" label — see docs/decisions.md::models.py::_ALIAS_LABEL_RE
_ALIAS_LABEL_RE = re.compile(r"^\s*a\.?k\.?a\.?\s*[:\-–]?\s+", re.IGNORECASE)


def _strip_alias_label(text: str) -> str:
    """Drop a redundant "AKA:" lead-in from an alias. Never empties the value."""
    stripped = _ALIAS_LABEL_RE.sub("", text, count=1).strip()
    return stripped or text.strip()


# Title continuations like "Vol. 2" / "Pt. II" / "Part Two" — a comma before
# these is part of one title ("Meet The Woo, Vol. 2"), not an alias separator.
_QUOTE_CLOSER = {'"': '"', "\u201c": "\u201d"}
_ALIAS_CONTINUATION_RE = re.compile(
    r"^(?:vol|pt|part|no)\.?\s*"
    r"(?:\d+|[ivxlc]+|one|two|three|four|five|six|seven|eight|nine|ten)$",
    re.IGNORECASE,
)


def _split_alt_aliases(text: str) -> list[str]:
    """Split a comma-separated alias list into individual aliases.

    Trackers write alt-name lines like "(Mollyworld, Balaclava Era)" meaning two
    aliases. A comma stays inside quotes, between digits ("10,000 Days") and before
    a title continuation ("Meet The Woo, Vol. 2"); a list with no letter at all
    ("1, 2, 3") stays whole. See docs/decisions.md::models.py::_split_alt_aliases.
    """
    parts: list[str] = []
    start = 0
    closer = ""  # the quote that ends the open quoted span; a lone '12"' never opens one
    for i, ch in enumerate(text):
        if closer:
            closer = "" if ch == closer else closer
        elif ch in _QUOTE_CLOSER and text.find(_QUOTE_CLOSER[ch], i + 1) >= 0:
            closer = _QUOTE_CLOSER[ch]
        elif ch == "," and not closer and not (text[i - 1:i].isdigit() and text[i + 1:i + 2].isdigit()):
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    aliases: list[str] = []
    for part in (p.strip() for p in parts):
        if aliases and _ALIAS_CONTINUATION_RE.match(part):
            aliases[-1] += f", {part}"
        elif part:
            aliases.append(part)
    if len(aliases) < 2 or not any(c.isalpha() for a in aliases for c in a):
        return [text]
    return aliases


# "(X) prod. Y": a closed group followed by an unbracketed credit keyword.
_GROUP_THEN_CREDIT_RE = re.compile(r"^\(([^()]*)\)\s*(?=\S)")


_BARE_PROD_WORD_RE = re.compile(r"prod(?:uced|uction)\s+$", re.IGNORECASE)


def _route_alt_line(line: str, collected: dict[str, list[str]]) -> str:
    """Move an unbracketed credit tail off an alt line; return what remains.

    See docs/decisions.md::models.py::_route_alt_line.
    """
    group = _GROUP_THEN_CREDIT_RE.match(line)
    if not group:
        return line
    tail = line[group.end():]
    opener = _CREDIT_PART_RE.match(tail)
    if opener is None or opener.lastgroup not in _BARE_CREDIT_FIELDS:
        return line
    # "Production Of Love" is a title; the keyword needs its dot or "by".
    if _BARE_PROD_WORD_RE.match(opener.group(0)):
        return line
    # The tail's own opener was lost, leaving one closer without a partner.
    if tail.count(")") > tail.count("("):
        tail = tail[: tail.rindex(")")]
    _collect(tail, collected)
    return f"({group.group(1)})"


class SongCredits(NamedTuple):
    """Structured result of :func:`parse_song_credits`."""

    title: str
    featuring: str | None
    producers: str | None
    collaboration: str | None
    refs: str | None
    director: str | None
    engineer: str | None
    alt_titles: list[str]


# Fields safe to harvest from an UNBRACKETED line. Not "collaboration": its
# keyword "with" is ambiguous bare ("With Or Without You").
_BARE_CREDIT_FIELDS = frozenset({"featuring", "producers", "refs", "director", "engineer"})

# A repeated label after a separator inside one list ("A & Prod. B"), per field.
_REPEATED_LABEL_RES = {
    field: re.compile(rf"(?<=[,&/;])(\s*)(?:{pattern})", re.IGNORECASE) for field, pattern in _CREDIT_FIELDS
}


def _trim_separators(value: str) -> str:
    """Strip separators from both ends, but not a '&' or '/' glued to a name ("&Vex", "Vex&")."""
    value = value.strip()
    while True:
        trimmed = value
        if value.startswith(","):
            value = value[1:].lstrip()
        elif value[:1] in ("&", "/") and value[1:2].isspace():
            value = value[1:].lstrip()
        elif value.endswith(","):
            value = value[:-1].rstrip()
        elif value[-1:] in ("&", "/") and value[-2:-1].isspace():
            value = value[:-1].rstrip()
        if value == trimmed:
            return value


def _credit_pairs(part: str) -> list[tuple[str, str]]:
    """(field, value) of one credit part. "ref. / feat. X" gives X to both fields."""
    fields: list[str] = []
    while keyword := _CREDIT_PART_RE.match(part):
        fields.append(keyword.lastgroup)
        part = part[keyword.end():]
        after = part.lstrip()
        if not (after.startswith("/") and _CREDIT_PART_RE.match(after[1:].lstrip())):
            break
        part = after[1:].lstrip()
    value = _trim_separators(_WHITESPACE_RUN_RE.sub(" ", part))
    return [(f, _REPEATED_LABEL_RES[f].sub(r"\1", value)) for f in fields] if value else []


def _collect(text: str, collected: dict[str, list[str]]) -> None:
    for part in _split_credit_parts(text):
        for field, value in _credit_pairs(part):
            collected.setdefault(field, []).append(value)


def _harvest_bare_credit(line: str, collected: dict[str, list[str]]) -> bool:
    """Route a credit line no bracketed group claimed ("Prod.by X") into *collected*.

    Returns True if it was a credit. The keyword must OPEN the line. "collaboration"
    is never harvested bare: a bare "with" is ambiguous.
    """
    text = line.strip()
    keyword = _CREDIT_PART_RE.match(text)
    if keyword is None or keyword.lastgroup not in _BARE_CREDIT_FIELDS:
        return False
    # The line's own opener was lost, leaving a closer without a partner.
    for closer, opener in ((")", "("), ("]", "[")):
        if text.count(closer) > text.count(opener):
            text = text[: text.rindex(closer)]
    _collect(text, collected)
    return True


_CREDIT_NAME_SPLIT_RE = re.compile(r"[,&]")
_OPENERS = "(["
_CLOSERS = ")]"
# Further lines a credit group may wrap over.
_MAX_GROUP_LINES = 10


def _bracket_pairs(text: str) -> dict[int, int]:
    """Opener index → closer index. Either closer ends either opener: hand-typed
    sheets mix "[prod. X)"."""
    stack: list[int] = []
    pairs: dict[int, int] = {}
    for i, ch in enumerate(text):
        if ch in _OPENERS:
            stack.append(i)
        elif ch in _CLOSERS and stack:
            pairs[stack.pop()] = i
    return pairs


def _skip_spaces(text: str, i: int) -> int:
    while i < len(text) and text[i].isspace():
        i += 1
    return i


def _opens_credit(text: str, i: int) -> bool:
    return _CREDIT_PART_RE.match(text, _skip_spaces(text, i + 1)) is not None


def _hoist_nested_credits(body: str) -> str:
    """"feat. A (prod. B)" → "feat. A ; prod. B": a nested credit group is its own part."""
    pairs = _bracket_pairs(body)
    out: list[str] = []
    i = 0
    while i < len(body):
        end = pairs.get(i)
        if end is not None and _opens_credit(body, i):
            out.append("; " + body[i + 1:end])
            i = end + 1
        else:
            out.append(body[i])
            i += 1
    return "".join(out)


def _scan_credit_groups(line: str, collected: dict[str, list[str]]) -> str:
    """Harvest every credit group of one line and return the line without them.

    See docs/decisions.md::models.py::_scan_credit_groups. A group runs to its matching closer, so "(prod. A (JPN), B)" is one group; an
    unclosed one runs to the end of the line; a doubled opener ("((prod. X)") loses
    the outer one. A group that does not open with a keyword is kept whole.
    """
    pairs = _bracket_pairs(line)
    out: list[str] = []
    skip: set[int] = set()
    i = 0
    while i < len(line):
        ch = line[i]
        if i in skip or ch not in _OPENERS:
            if i not in skip:
                out.append(ch)
            i += 1
            continue
        end = pairs.get(i)
        inner = _skip_spaces(line, i + 1)
        if _opens_credit(line, i):
            _collect(_hoist_nested_credits(line[i + 1:] if end is None else line[i + 1:end]), collected)
            i = len(line) if end is None else end + 1
        elif inner < len(line) and line[inner] in _OPENERS and _opens_credit(line, inner):
            if end is not None:
                skip.add(end)
            i += 1
        elif end is not None:
            out.append(line[i:end + 1])
            i = end + 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _logical_lines(raw_name: str) -> list[str]:
    """Stripped physical lines, joined where a credit group or a " -" title wraps."""
    lines = [ln.strip() for ln in raw_name.split("\n")]
    out: list[str] = []
    i = 0
    while i < len(lines):
        cur = lines[i]
        i += 1
        while i < len(lines) and (take := 1 if cur.endswith(" -") else _lines_to_close(cur, lines, i)):
            cur = " ".join([cur, *lines[i:i + take]])
            i += take
        out.append(cur)
    return out


def _lines_to_close(cur: str, lines: list[str], i: int) -> int:
    """How many of lines[i:] close the first credit group *cur* leaves open; 0 if none do."""
    pairs = _bracket_pairs(cur)
    pos = next((k for k, ch in enumerate(cur) if ch in _OPENERS and k not in pairs and _opens_credit(cur, k)), None)
    if pos is None:
        return 0
    for take in range(1, min(_MAX_GROUP_LINES, len(lines) - i) + 1):
        if pos in _bracket_pairs(" ".join([cur, *lines[i:i + take]])):
            return take
    return 0


def _joined_credit(values: list[str] | None) -> str | None:
    """One credit field's values joined. "(prod. A) (prod. A, B & C)" must not credit A
    twice: a value that is already one of the names inside another value is dropped."""
    if not values:
        return None
    # name -> indices of the multi-name values holding it: one dict lookup per value.
    names = [{n.strip().lower() for n in _CREDIT_NAME_SPLIT_RE.split(v)} for v in values]
    holders: dict[str, set[int]] = {}
    for j, ns in enumerate(names):
        if len(ns) > 1:
            for n in ns:
                holders.setdefault(n, set()).add(j)
    kept = [v for i, v in enumerate(values) if not holders.get(v.strip().lower(), set()) - {i}]
    return ", ".join(dict.fromkeys(kept))


def _credit_alt_titles(lines: list[str], collected: dict[str, list[str]]) -> list[str]:
    alt_titles: list[str] = []
    for n, raw in enumerate(lines, 1):
        line = _INNER_SPACE_RE.sub(" ", _scan_credit_groups(raw, collected)).strip()
        line = _route_alt_line(line, collected)
        # Empty, or a stray closer left by a doubled bracket ("Kanye West))").
        if not line.strip("()[] "):
            continue
        # Multi-alias paren splitting — see docs/decisions.md::models.py::_ALIAS_LABEL_RE
        if line.startswith("(") and line.endswith(")"):
            alt_titles.extend(_split_alt_aliases(_strip_alias_label(line[1:-1].strip())))
        elif _harvest_bare_credit(line, collected):
            continue
        elif n == len(lines) and line.startswith("(") and 0 not in _bracket_pairs(line):
            # An alias list whose closer was never typed.
            alt_titles.extend(_split_alt_aliases(_strip_alias_label(line[1:].strip())))
        else:
            alt_titles.append(_strip_alias_label(line))
    return alt_titles


def parse_song_credits(raw_name: str) -> SongCredits:
    """Parse a raw multi-line song name into title + structured credits.

    Raw names look like:
        10 in a Benz
        (with Go Getters) (feat. Rhymefest) (prod. Kanye West & Andy C.)
        (On 10 in a Benz)

    Credits in bracket form ("[prod. Allen Ritter]") parse identically —
    anything left over becomes an alt title.
    """
    collected: dict[str, list[str]] = {}
    lines = _logical_lines(raw_name)
    title = _INNER_SPACE_RE.sub(" ", _scan_credit_groups(lines[0], collected)).strip()
    alt_titles = _credit_alt_titles(lines[1:], collected)
    return SongCredits(
        title=title,
        featuring=_joined_credit(collected.get("featuring")),
        producers=_joined_credit(collected.get("producers")),
        collaboration=_joined_credit(collected.get("collaboration")),
        refs=_joined_credit(collected.get("refs")),
        director=_joined_credit(collected.get("director")),
        engineer=_joined_credit(collected.get("engineer")),
        alt_titles=alt_titles,
    )


# ---------------------------------------------------------------------------
# Timeline parsing
# ---------------------------------------------------------------------------

# Matches a line starting with (date) followed by optional (event) or event text
_TIMELINE_LINE_PATTERN = re.compile(r"^\(([^)]+)\)\s*(.*)", re.MULTILINE)
_MIN_GROUPED_PAIR = 4
_ONGOING = "ongoing"


def _one_paren_group(text: str) -> bool:
    """True when the opening paren closes at the very end: "(a (b) c)", not "(a) and (b)"."""
    if not (text.startswith("(") and text.endswith(")")):
        return False
    depth = 0
    for i, ch in enumerate(text):
        depth += (ch == "(") - (ch == ")")
        if depth == 0:
            return i == len(text) - 1
    return False


# Open-ended and grouped events: docs/decisions.md::models.py::parse_timeline
def paren_groups(text: str, separators: str = "") -> list[str] | None:
    """Inner texts of the parenthesised groups that make up all of *text*, else None.

    Only whitespace and *separators* may sit between groups: "(a) (b (c))" -> ["a", "b (c)"];
    "(a) and (b)" and unbalanced text -> None.
    """
    groups: list[str] = []
    depth, start = 0, 0
    for i, ch in enumerate(text):
        if depth == 0:
            if ch == "(":
                depth, start = 1, i + 1
            elif not (ch.isspace() or ch in separators):
                return None
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                groups.append(text[start:i].strip())
    return groups if groups and depth == 0 else None


def _timeline_events(line: str, *, last: bool) -> list[TimelineEvent]:
    groups = paren_groups(line)
    # shortcut: an even run of 4+ groups pairs up as (date) (event); an odd run keeps the old reading.
    if groups and len(groups) >= _MIN_GROUPED_PAIR and len(groups) % 2 == 0:
        return [
            TimelineEvent(date=date, event=event)
            for date, event in zip(groups[::2], groups[1::2], strict=True) if date and event
        ]
    m = _TIMELINE_LINE_PATTERN.match(line)
    if not m:
        return []
    date = m.group(1).strip()
    rest = m.group(2).strip()
    event = rest[1:-1].strip() if _one_paren_group(rest) else rest
    if date and event:
        return [TimelineEvent(date=date, event=event)]
    # A closing "(Ongoing)" says the last event is still running.
    if last and not rest and date.lower() == _ONGOING:
        return [TimelineEvent(date=date, event="")]
    return []


def parse_timeline(text: str) -> list[TimelineEvent]:
    """Parse timeline text into a list of TimelineEvent objects.

    Handles two formats:
      - Ye/Kendrick: (06/08/1977) (Ye is born in Atlanta)
      - Keem/Carti:  (2016) Baby Keem releases "Come Thru" to soundcloud.
    """
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    return [ev for i, line in enumerate(lines) for ev in _timeline_events(line, last=i == len(lines) - 1)]


# ---------------------------------------------------------------------------
# Notes metadata extraction
# ---------------------------------------------------------------------------

# OG Filename lead-in — observed forms: docs/decisions.md::models.py::_OG_LEADIN_PATTERN
_OG_LEADIN_PATTERN = re.compile(
    r"(?:(?P<qualifier>Rumou?red|Potential|Partial)\s+)?"
    r"OG Filenames?(?:\s*(?:\([^)]*\)|\[[^\]]*\]|\*|#\d+|\d+(?=\s*(?::|-\s))))*\s*(?::\s*|-\s+|\s+)",
    re.IGNORECASE,
)

_OG_QUOTED_NAME_PATTERN = re.compile(r'\s*"([^"\n]+)"')

# Samples lead-in: everything from the keyword to the end of the line is one
# enumeration of sampled works ('Samples "A" by X and "B" by Y, "C" by Z.').
_SAMPLES_LEADIN_PATTERN = re.compile(r"\bSamples\b(?!\s+(?:from|of)\b)", re.IGNORECASE)

# Quoted title within a samples enumeration (quotes normalized to straight ").
_SAMPLE_TITLE_PATTERN = re.compile(r'"([^"\n]+)"')

# Pattern 2: "Samples Rufus & Chaka Khan's 'Ain't Nobody'". The closing single
# quote must sit on a word boundary so apostrophes inside the title survive.
# "Samples" + artist (<=60) + 's + a title (<=80), with room to spare.
_POSSESSIVE_MAX_CHARS = 300
_SAMPLE_POSSESSIVE_PATTERN = re.compile(
    r"Samples\s+([^\"'\n]+?)'s\s+'(.+?)'(?=[\s,.;)!?]|$)",  # NOSONAR(S8786)
    re.IGNORECASE,
)

# Artist capture after "by", up to the next sample/separator.
_SAMPLE_ARTIST_PATTERN = re.compile(r"^\s*by\s+(.+)$", re.IGNORECASE | re.DOTALL)  # NOSONAR(S8786)

_SMART_QUOTES = {
    "\u201c": '"', "\u201d": '"',   # “ ”
    "\u2018": "'", "\u2019": "'",   # ‘ ’
}


def _normalize_quotes(text: str) -> str:
    for smart, straight in _SMART_QUOTES.items():
        text = text.replace(smart, straight)
    return text


def _clean_og_name(name: str) -> str:
    return name.strip().rstrip("&").strip()


def _is_og_listing(match: "re.Match[str]", rest: str) -> bool:
    """True when an OG lead-in actually introduces a filename.

    An explicit ':' or '-' separator always does. After a bare space, prose
    ("OG Filenames are unknown…") starts with a lowercase word; a filename doesn't.
    """
    if not rest:
        return False
    if match.group(0).rstrip().endswith((":", "-")):
        return True
    return not rest[0].islower()


def _og_block(lines: list[str], i: int) -> tuple[list[str], list[int]] | None:
    """(filenames, line indices) of the OG listing starting at line *i*, or None.

    A Rumored/Potential/Partial lead-in stays on every name as a "Rumored: " prefix.
    """
    stripped = lines[i].strip()
    m = _OG_LEADIN_PATTERN.match(stripped)
    rest = stripped[m.end():].strip() if m else ""
    if not m or not _is_og_listing(m, rest):
        return None
    # A quoted filename bounds the capture; otherwise take the line rest
    # (_is_og_listing guarantees a non-empty rest).
    quoted = _OG_QUOTED_NAME_PATTERN.match(rest)
    names = [quoted.group(1) if quoted else rest]
    indices = [i]
    # '&' continuation: the next line holds another filename — unless it
    # is itself a labelled OG line, which the outer loop handles.
    while names[-1].rstrip().endswith("&") and i + 1 < len(lines):
        nxt = lines[i + 1].strip()
        if _OG_LEADIN_PATTERN.match(nxt):
            break
        i += 1
        indices.append(i)
        if nxt:
            names.append(nxt)
    if qualifier := m.group("qualifier"):
        label = "Rumored" if qualifier.lower().startswith("rumo") else qualifier.capitalize()
        names = [f"{label}: {n}" for n in map(_clean_og_name, names) if n]
    return names, indices


def _walk_og_lines(notes: str):
    """Yield (line_index, is_og, names) per line.

    A line whose stripped text starts with an OG lead-in is an OG line; a
    trailing '&' continues the filename list on the following line(s), which
    are also flagged as OG lines so stripping can drop the whole block.
    """
    lines = notes.split("\n")
    i = 0
    while i < len(lines):
        block = _og_block(lines, i)
        if block is None:
            yield i, False, []
            i += 1
            continue
        names, indices = block
        yield indices[0], True, [n for n in (_clean_og_name(x) for x in names) if n]
        for extra in indices[1:]:
            yield extra, True, []
        i = indices[-1] + 1


def extract_og_filenames(notes: str) -> list[str]:
    """Extract every OG Filename from notes text, in order of appearance.

    Handles the singular and plural labels, parenthetical qualifiers,
    '&'-continued multi-line lists, and quoted filenames embedded in prose.
    """
    names: list[str] = []
    for _, _is_og, line_names in _walk_og_lines(notes):
        names.extend(line_names)
    # Quoted filenames mentioned mid-sentence ("… the file included it's
    # OG Filename: "X.mp3" …") — extract the quoted token only.
    for m in _OG_LEADIN_PATTERN.finditer(notes):
        line_start = notes.rfind("\n", 0, m.start()) + 1
        if notes[line_start:m.start()].strip():  # lead-in is mid-line
            quoted = _OG_QUOTED_NAME_PATTERN.match(notes, m.end())
            if quoted:
                names.append(_clean_og_name(quoted.group(1)))
    return names


def strip_og_filename_lines(notes: str) -> str:
    """Remove standalone 'OG Filename…' lines (and their '&' continuation
    lines) from notes.

    The filenames live in a structured field, so leaving them would show them
    twice. Prose sentences that merely mention an OG filename are left intact.
    """
    lines = notes.split("\n")
    og_indices = {i for i, is_og, _ in _walk_og_lines(notes) if is_og}
    kept = [line for i, line in enumerate(lines) if i not in og_indices]
    return "\n".join(kept).strip()


def _clean_sample_artist(artist: str) -> str | None:
    """Trim enumeration/sentence noise from a captured artist string."""
    # Stop at a sentence boundary: a period after a 3+ letter word ('Chaka Khan. Leaked
    # in…'), so 'Dr.' and initials like 'J.' survive. Commas/semicolons always end it.
    artist = re.split(r"(?<=\w\w\w)\.\s", artist)[0]
    artist = re.split(r"[,;]", artist)[0]
    # Drop trailing separators and dangling conjunctions left by slicing at
    # the next quoted title ('Mobb Deep and ' → 'Mobb Deep').
    artist = artist.strip().rstrip(",;.").strip()
    artist = _ARTIST_TRAILING_AND_RE.sub("", artist)
    # Trailing sentence-noise heuristic — see docs/decisions.md::models.py::artist-cleanup
    for noise in _ARTIST_NOISE_RES:
        artist = noise.sub("", artist).strip()
    artist = artist.rstrip(",;.").strip()
    # An implausibly long "artist" means the capture ran into prose.
    if len(artist) > 60:
        return None
    return artist or None


# Each starts with (?<!\s) so a long whitespace run is scanned once, from its
# first character, instead of once from every character in it.
_ARTIST_TRAILING_AND_RE = re.compile(r"(?<!\s)\s+and$", re.IGNORECASE)  # NOSONAR(S8786)
# DOTALL: a `.+$` that stops at a newline rescans the line from every start.
_ARTIST_NOISE_RES = [
    re.compile(r"(?<!\s)\s+and\s+.+$", re.IGNORECASE | re.DOTALL),  # NOSONAR(S8786)
    re.compile(r"(?<!\s)\s+vs\.?\s*.*$", re.IGNORECASE | re.DOTALL),
    re.compile(r"(?<!\s)\s+feat\.?(\s+.+)?$", re.IGNORECASE | re.DOTALL),  # NOSONAR(S8786)
    # Prose continuation ('CyHi from his 2014 mixtape …') is commentary.
    re.compile(r"(?<!\s)\s+from\s+(?:his|her|their|the)\b.*$", re.IGNORECASE | re.DOTALL),
]


def _format_sample(song: str, artist: str | None) -> str:
    return f"{song} \u2014 {artist}" if artist else song


def _sample_title_fits(segment: str, prev_end: int, title_match: "re.Match[str]", first: bool) -> bool:
    """The lead-in and each further title must sit close to the previous one; quoted
    phrases later in a sentence are quotations, not sample titles."""
    gap = segment[prev_end:title_match.start()]
    if first:
        ok = len(gap) <= 50
    else:
        ok = len(gap) <= 60 and bool(re.search(r"(?:,|;|\band\b|&)\s*$", gap, re.IGNORECASE))
    return ok and len(title_match.group(1).strip()) <= 80


def _quoted_samples(segment: str, titles) -> list[str]:
    """One enumeration of quoted titles ('"A" by X and "B" by Y'), read lazily with one
    title of lookahead: materialising every later title would make a line of many
    "Samples" quadratic."""
    results: list[str] = []
    title_match = next(titles, None)
    prev_end = 0
    while title_match and _sample_title_fits(segment, prev_end, title_match, not results):
        # The text up to the next title holds the optional "by Artist" clause; slicing
        # there keeps one sample's artist from swallowing the next sample.
        following = next(titles, None)
        tail = segment[title_match.end():following.start() if following else len(segment)]
        artist_match = _SAMPLE_ARTIST_PATTERN.match(tail.strip())
        artist = _clean_sample_artist(artist_match.group(1)) if artist_match else None
        results.append(_format_sample(title_match.group(1).strip(), artist))
        prev_end = title_match.end()
        title_match = following
    return results


def extract_samples(notes: str) -> list[str]:
    """Extract sampled works from notes text.

    Handles multiple samples per enumeration ('Samples "A" by X and "B" by Y,
    "C" by Z.') and smart quotes. Returns clean strings without quote
    characters, e.g. ['Got Money — Lil Wayne'].
    """
    text = _normalize_quotes(notes)
    results: list[str] = []
    for lead in _SAMPLES_LEADIN_PATTERN.finditer(text):
        # One enumeration runs to the end of the line.
        end = text.find("\n", lead.end())
        end = end if end != -1 else len(text)
        segment = text[lead.end():end]
        titles = _SAMPLE_TITLE_PATTERN.finditer(segment)
        first = next(titles, None)
        if first:
            results.extend(_quoted_samples(segment, itertools.chain([first], titles)))
            continue
        # Pattern 2: Samples Artist's 'Song'. Anchored at this lead and length-bounded
        # (a title may itself say "Samples"), so a line of many leads isn't rescanned.
        stop = min(end, lead.start() + _POSSESSIVE_MAX_CHARS)
        possessive = _SAMPLE_POSSESSIVE_PATTERN.match(text[lead.start():stop])
        if possessive:
            results.append(_format_sample(possessive.group(2).strip(), possessive.group(1).strip() or None))
    return results


def parse_highlighted_producers(text: str) -> list[str]:
    """Parse 'Highlighted Producers' cell text into a list of producer names.

    Input format: "Highlighted Producers:\\n- Kanye West\\n- No I.D.\\n- ???"
    Returns: ["Kanye West", "No I.D."] (filters out "???")
    """
    producers: list[str] = []
    for line in text.split("\n"):
        line = line.strip()
        if line.startswith("- "):
            name = line[2:].strip()
            if name and name != "???" and name != "N/A":
                producers.append(name)
    return producers
