"""LeakSheet — Data models for music tracker parsing."""

from __future__ import annotations

import itertools
import re
import unicodedata
from enum import Enum
from functools import partial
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
    # Stacked emojis ("🏆🥇 Song") all go; the highest-priority badge wins, except that
    # an AI marker is never lost behind another badge: an AI version must not look genuine.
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
    "partial", "partial / cut", "snippet", "snippets",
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
        partial=_match_stat(pairs, ["partial", "partial / cut"]),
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


# A group spans a newline only after ",", "&" or "." — a wrapped credit list: see
# docs/decisions.md::models.py::_CREDIT_GROUP_RE — wrapped credit lists
# Collapses any whitespace run, newlines included, unlike _INNER_SPACE_RE.
_WHITESPACE_RUN_RE = re.compile(r"\s+")

# Must stay linear: line-break spaces are stripped first (parse_song_credits)
# so each char matches one way, and the possessive scan never retries inner openers.
_CREDIT_GROUP_RE = re.compile(r"[\(\[]((?:[,&.]\n|[^)\]\n])*+)([\)\]])?")
# A closed "(X (kw. Y))" becomes "(X; kw. Y)" first. An unclosed outer group never
# matches, so a typo'd closer keeps its old reading.
_NESTED_CREDIT_RE = re.compile(r"\(([^()\n]*)\(([^()\n]*)\)\)")

# field name → the keyword that introduces it. Order is the match order, so no
# entry may be a prefix of a later one.
_CREDIT_FIELDS: list[tuple[str, str]] = [
    # "feat. X", "ft. X", glued "feat.Name", "featuring X". The dot-or-space rule
    # keeps "Feature" and "ftw" out.
    ("featuring", r"(?:feat|ft)(?:\.\s*|\s+)|featuring\s+"),
    # "prod. X", "Prod.by X", "produced by X"; "add. prod." / "co-prod." fold into
    # producers. A dot or space must follow "prod", so "Prodigy" cannot match.
    ("producers",
     r"(?:add(?:itional)?\.?\s+|co-?\s*)?prod(?:uced|uction)?(?:\.\s*|\s+)(?:by\b\s*)?"),
    ("collaboration", r"with\s+|w/\s*"),
    ("refs", r"ref(?:erence)?\.?\s+"),
    ("director", r"dir(?:ected)?\.?(?:\s+by\b)?\s+"),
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
    """Split a credit-group body at each ';' or ',' that a keyword follows.

    Splitting only there keeps "(prod. A, B)" one credit with two producers,
    while "(ref. X; feat. Y & Z)" still yields two credits.
    """
    parts: list[str] = []
    start = 0
    for sep in re.finditer(r"[;,]\s*", body):
        if _CREDIT_PART_RE.match(body, sep.end()):
            parts.append(body[start:sep.start()])
            start = sep.end()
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
_ALIAS_CONTINUATION_RE = re.compile(
    r"^(?:vol|pt|part|no)\.?\s*"
    r"(?:\d+|[ivxlc]+|one|two|three|four|five|six|seven|eight|nine|ten)$",
    re.IGNORECASE,
)


def _split_alt_aliases(text: str) -> list[str]:
    """Split a comma-separated alias list into individual aliases.

    Trackers write alt-name lines like "(Mollyworld, Balaclava Era)" meaning
    two aliases. Returns the parts only when the list looks like genuine
    aliases: every part >=3 chars and not a title continuation like "Vol. 2",
    and at least one part contains a letter — otherwise returns [text]
    unchanged. Keeps "Meet The Woo, Vol. 2" and "10,000 Days" whole while
    splitting numeric-alias lists like "14*29, 1429, Trippie Redd EP".
    """
    if "," not in text:
        return [text]
    parts = [p.strip() for p in text.split(",")]
    if len(parts) < 2:
        return [text]
    for p in parts:
        if len(p) < 3:
            return [text]
        if _ALIAS_CONTINUATION_RE.match(p):
            return [text]
    if not any(c.isalpha() for p in parts for c in p):
        return [text]
    return parts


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
    for part in _split_credit_parts(tail):
        keyword = _CREDIT_PART_RE.match(part)
        value = _WHITESPACE_RUN_RE.sub(" ", part[keyword.end():]).strip(" ,&") if keyword else ""
        if value and keyword and keyword.lastgroup:
            collected.setdefault(keyword.lastgroup, []).append(value)
    return f"({group.group(1)})"


class SongCredits(NamedTuple):
    """Structured result of :func:`parse_song_credits`."""

    title: str
    featuring: str | None
    producers: str | None
    collaboration: str | None
    refs: str | None
    director: str | None
    alt_titles: list[str]


# Fields safe to harvest from an UNBRACKETED line. Not "collaboration": its
# keyword "with" is ambiguous bare ("With Or Without You").
_BARE_CREDIT_FIELDS = frozenset({"featuring", "producers", "refs", "director"})


# An opening bracket the line never closes. Maintainers leave these behind
# constantly — see _harvest_bare_credit.
_UNCLOSED_OPENER_RE = re.compile(r"^[\(\[]\s*")


def _harvest_bare_credit(line: str, collected: dict[str, list[str]]) -> bool:
    """Route a credit line no bracketed group claimed into *collected*.

    Returns True if it was a credit. Handles bare credit lines ("Prod.by X") and
    brackets opened but never closed ("(prod. A, B,"). The keyword must OPEN the
    line; "collaboration" is harvested only after a stripped opener, since a bare
    "with" is ambiguous.
    """
    text = line.strip()
    opener = _UNCLOSED_OPENER_RE.match(text)
    bracketed = bool(opener) and not text.endswith((")", "]"))
    if bracketed:
        text = text[opener.end():]
    keyword = _CREDIT_PART_RE.match(text)
    if keyword is None:
        return False
    if not bracketed and keyword.lastgroup not in _BARE_CREDIT_FIELDS:
        return False
    # An unclosed list often ends mid-separator ("A, B, MIKE DEAN," / "X &").
    # That dangling separator is truncation, not a name.
    value = _WHITESPACE_RUN_RE.sub(" ", text[keyword.end():]).strip().rstrip(")] ,&")
    if value:
        collected.setdefault(keyword.lastgroup, []).append(value)
    # True even with nothing to store: a bare "(prod.by" is still a credit line, and
    # returned as an alt title it could make the row read as a section label.
    return True


_CREDIT_NAME_SPLIT_RE = re.compile(r"[,&]")


def _take_credit_group(collected: dict[str, list[str]], match: "re.Match[str]") -> str:
    """Harvest one bracketed group's credits; return "" if it was one."""
    if match.group(2) is None:
        return match.group(0)
    parts = _split_credit_parts(match.group(1))
    # The keyword must open the group, or "(Some Title, prod. X)" would lose its
    # title half.
    if not parts or _CREDIT_PART_RE.match(parts[0]) is None:
        return match.group(0)
    for part in parts:
        # Always a match: _split_credit_parts only breaks where a keyword follows,
        # and parts[0] was just checked.
        keyword = _CREDIT_PART_RE.match(part)
        # A wrapped list carries the newline into the value.
        value = _WHITESPACE_RUN_RE.sub(" ", part[keyword.end():]).strip() if keyword else ""
        if value and keyword.lastgroup:
            collected.setdefault(keyword.lastgroup, []).append(value)
    return ""


def _flatten_nested_credit(m: "re.Match[str]") -> str:
    outer, inner = m.group(1), m.group(2)
    if _CREDIT_PART_RE.match(outer.strip()) and _CREDIT_PART_RE.match(inner.strip()):
        return f"({outer.rstrip()}; {inner})"
    return m.group(0)


def _joined_credit(values: list[str] | None) -> str | None:
    """One credit field's values joined. "(prod. A) (prod. A, B & C)" must not credit A
    twice: a value that is already one of the names inside another value is dropped."""
    if not values:
        return None
    names = [{n.strip().lower() for n in _CREDIT_NAME_SPLIT_RE.split(v)} for v in values]
    kept = [
        v for i, v in enumerate(values)
        if not any(j != i and len(names[j]) > 1 and v.strip().lower() in names[j] for j in range(len(values)))
    ]
    return ", ".join(dict.fromkeys(kept))


def _credit_alt_titles(lines: list[str], collected: dict[str, list[str]]) -> list[str]:
    alt_titles: list[str] = []
    for line in lines:
        line = _route_alt_line(line.strip(), collected)
        # Empty, or a stray closer left by a doubled bracket ("Kanye West))").
        if not line.strip("()[] "):
            continue
        # Multi-alias paren splitting — see docs/decisions.md::models.py::_ALIAS_LABEL_RE
        if line.startswith("(") and line.endswith(")"):
            alt_titles.extend(_split_alt_aliases(_strip_alias_label(line[1:-1].strip())))
        elif not _harvest_bare_credit(line, collected):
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
    # Linear, and equivalent for everything below: every line is stripped
    # again before it is used, and group values collapse their whitespace.
    raw_name = "\n".join(line.strip() for line in raw_name.split("\n"))
    raw_name = _NESTED_CREDIT_RE.sub(_flatten_nested_credit, raw_name)
    cleaned = _CREDIT_GROUP_RE.sub(partial(_take_credit_group, collected), raw_name)
    # A removed group leaves a double space behind ("Title (feat. A) Remix").
    cleaned = _INNER_SPACE_RE.sub(" ", cleaned)
    # Split by newline: first line = title, rest = alt titles
    lines = [ln.strip() for ln in cleaned.split("\n")]
    alt_titles = _credit_alt_titles(lines[1:], collected)
    return SongCredits(
        title=lines[0].strip(),
        featuring=_joined_credit(collected.get("featuring")),
        producers=_joined_credit(collected.get("producers")),
        collaboration=_joined_credit(collected.get("collaboration")),
        refs=_joined_credit(collected.get("refs")),
        director=_joined_credit(collected.get("director")),
        alt_titles=alt_titles,
    )


# ---------------------------------------------------------------------------
# Timeline parsing
# ---------------------------------------------------------------------------

# Matches a line starting with (date) followed by optional (event) or event text
_TIMELINE_LINE_PATTERN = re.compile(r"^\(([^)]+)\)\s*(.*)", re.MULTILINE)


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


def parse_timeline(text: str) -> list[TimelineEvent]:
    """Parse timeline text into a list of TimelineEvent objects.

    Handles two formats:
      - Ye/Kendrick: (06/08/1977) (Ye is born in Atlanta)
      - Keem/Carti:  (2016) Baby Keem releases "Come Thru" to soundcloud.
    """
    events: list[TimelineEvent] = []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        m = _TIMELINE_LINE_PATTERN.match(line)
        if m:
            date = m.group(1).strip()
            rest = m.group(2).strip()
            event = rest[1:-1].strip() if _one_paren_group(rest) else rest
            if date and event:
                events.append(TimelineEvent(date=date, event=event))
    return events


# ---------------------------------------------------------------------------
# Notes metadata extraction
# ---------------------------------------------------------------------------

# OG Filename lead-in — observed forms: docs/decisions.md::models.py::_OG_LEADIN_PATTERN
_OG_LEADIN_PATTERN = re.compile(
    r"OG Filenames?(?:\s*\([^)]*\))?\s*(?::\s*|-\s+|\s+)",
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
    """(filenames, line indices) of the OG listing starting at line *i*, or None."""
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
