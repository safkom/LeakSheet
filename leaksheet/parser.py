
from __future__ import annotations

import csv
import io
import logging
import re
from bisect import bisect_left
from collections import Counter
import unicodedata
from functools import lru_cache, partial
from typing import Callable, Iterable
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote_plus, urljoin, urlparse, urlsplit


from leaksheet.config import COLUMN_ALIASES
from leaksheet.streaming import resolve_stream_url
from leaksheet.models import (
    Artist,
    Badge,
    EMOJI_RUN_RE,
    Era,
    MiscEntry,
    Notice,
    ParseMetadata,
    Section,
    Song,
    SongVersion,
    SourceRef,
    TrackerEntry,
    TrackerStats,
    VERSION_TAG_JOIN,
    VERSION_TAG_PATTERN,
    descriptive_tags,
    _CREDIT_PART_RE,
    _split_alt_aliases,
    extract_badge,
    strip_leading_symbols,
    extract_og_filenames,
    extract_samples,
    strip_og_filename_lines,
    extract_version_tag,
    parse_era_stats,
    parse_highlighted_producers,
    parse_song_credits,
    paren_groups,
    parse_timeline,
    parse_tracker_stats,
    slugify,
    version_sort_key,
)

logger = logging.getLogger(__name__)


_MAX_HEADER_SCAN_ROWS = 11

_MAX_UNMATCHED_ROWS = 50

_TAGGED_HEADING_LOOKAHEAD = 8


_MAX_COLSPAN = 1000


class _TableExtractor(HTMLParser):

    def __init__(self) -> None:
        super().__init__()
        self.in_table = False
        self.in_td = False
        self.in_tr = False
        self.in_a = False
        self.rows: list[list[_Cell]] = []
        self._current_row: list[_Cell] = []
        self._cell_text = ""
        self._cell_links: list[str] = []
        self._cell_images: list[str] = []
        self._cell_link_lines: list[int] = []
        self._colspan = 1
        self._a_href = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "table":
            self.in_table = True
        elif tag == "tr" and self.in_table:
            self.in_tr = True
            self._current_row = []
        elif tag == "td" and self.in_tr:
            self._start_cell(a)
        elif self.in_td:
            self._cell_tag(tag, a)

    def _start_cell(self, a: dict) -> None:
        self.in_td = True
        self._cell_text = ""
        self._cell_links = []
        self._cell_link_lines = []
        self._cell_images = []
        self._colspan = _colspan(a.get("colspan", "1"))

    def _cell_tag(self, tag: str, a: dict) -> None:
        if tag == "a":
            self.in_a = True
            self._a_href = a.get("href", "")
        elif tag == "img":
            src = a.get("src", "")
            if src:
                self._cell_images.append(src)
            self._cell_text += a.get("alt", "") or ""
        elif tag == "br":
            self._cell_text += "\n"

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self.in_a:
            self.in_a = False
            if self._a_href:
                self._cell_links.append(self._a_href)
                self._cell_link_lines.append(self._cell_text.count("\n"))
            self._a_href = ""
        elif tag == "td" and self.in_td:
            self.in_td = False
            cell = _Cell(
                text=self._cell_text.strip(),
                links=list(self._cell_links),
                link_lines=list(self._cell_link_lines),
                images=list(self._cell_images),
            )
            self._current_row.append(cell)
            for _ in range(self._colspan - 1):
                self._current_row.append(_Cell())
            self._colspan = 1
        elif tag == "tr" and self.in_tr:
            self.in_tr = False
            if self._current_row:
                self.rows.append(self._current_row)
        elif tag == "table":
            self.in_table = False

    def handle_data(self, data: str) -> None:
        if self.in_td:
            self._cell_text += data


_ZERO_WIDTH = str.maketrans("", "", "\u200b\u200c\u200e\u200f\u2060\ufeff")


class _Cell:
    __slots__ = ("text", "links", "link_lines", "images", "emptied")

    def __init__(
        self,
        text: str = "",
        links: list[str] | None = None,
        link_lines: list[int] | None = None,
        images: list[str] | None = None,
    ) -> None:
        clean = text.translate(_ZERO_WIDTH)
        self.text = text if clean == text else clean.strip()
        self.emptied = bool(text.strip()) and not self.text
        self.links = links or []
        self.link_lines = link_lines or []
        self.images = images or []

    def __repr__(self) -> str:
        parts = [f"Cell({self.text!r}"]
        if self.links:
            parts.append(f", links={len(self.links)}")
        if self.images:
            parts.append(f", imgs={len(self.images)}")
        return "".join(parts) + ")"


try:
    from lxml import etree
    from lxml import html as _lxml_html
except ImportError:
    _lxml_html = None


class _TdWalk:

    __slots__ = ("parts", "links", "link_lines", "images", "newlines")

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.links: list[str] = []
        self.link_lines: list[int] = []
        self.images: list[str] = []
        self.newlines = 0

    def _text(self, text: str | None) -> None:
        if text:
            self.parts.append(text)
            self.newlines += text.count("\n")

    def _void(self, el, tag: str) -> None:
        if tag == "br":
            self.parts.append("\n")
            self.newlines += 1
        elif tag == "img":
            src = el.get("src")
            if src:
                self.images.append(src)
            self._text(el.get("alt"))

    def walk(self, el) -> None:
        tag = el.tag
        if not isinstance(tag, str):
            return
        self._void(el, tag)
        self._text(el.text)
        for child in el:
            self.walk(child)
            self._text(child.tail)
        href = el.get("href") if tag == "a" else None
        if href:
            self.links.append(href)
            self.link_lines.append(self.newlines)


def _cell_from_td(td) -> _Cell:
    if not len(td):
        return _Cell(text=(td.text or "").strip())
    w = _TdWalk()
    w.walk(td)
    return _Cell(text="".join(w.parts).strip(), links=w.links, link_lines=w.link_lines, images=w.images)


def _colspan(raw: str | None) -> int:
    try:
        return min(int(raw or "1"), _MAX_COLSPAN)
    except (ValueError, TypeError):
        return 1


def _extract_table_lxml(html_content: str) -> list[list[_Cell]]:
    if not html_content.strip():
        return []
    doc = _lxml_html.fromstring(html_content)
    rows: list[list[_Cell]] = []
    for tr in doc.iter("tr"):
        current: list[_Cell] = []
        for td in (td for td in tr if td.tag == "td"):
            current.append(_cell_from_td(td))
            current.extend(_Cell() for _ in range(_colspan(td.get("colspan", "1")) - 1))
        if current:
            rows.append(current)
    return rows


def extract_table(html_content: str) -> list[list[_Cell]]:
    rows: list[list[_Cell]] | None = None
    if _lxml_html is not None:
        try:
            rows = _extract_table_lxml(html_content)
        except (etree.ParserError, ValueError):
            rows = None
    if rows is None:
        parser = _TableExtractor()
        parser.feed(html_content)
        rows = parser.rows
    return rows


_MAX_GRID_CELLS = 2_000_000
_GRID_CONTROL_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


def _grid_text(text: str) -> str:
    return _GRID_CONTROL_RE.sub("\ufffd", text.replace("\r\n", "\n").replace("\r", "\n"))


def _utf16_offsets(text: str) -> list[int]:
    offsets = [0]
    for ch in text:
        offsets.append(offsets[-1] + (2 if ord(ch) > 0xFFFF else 1))
    return offsets


def _line_breaks_before(text: str) -> list[int]:
    counts = [0]
    for i, ch in enumerate(text):
        counts.append(counts[-1] + (ch == "\r" or (ch == "\n" and (i == 0 or text[i - 1] != "\r"))))
    return counts


def _grid_link(uri: str) -> str:
    return "https://www.google.com/url?q=" + quote(uri, safe="")


def _grid_cell(value: dict) -> _Cell:
    raw = value.get("formattedValue") or ""
    if ((value.get("dataValidation") or {}).get("condition") or {}).get("type") == "BOOLEAN":
        raw = ""
    text = _grid_text(raw).strip()
    if hyperlink := value.get("hyperlink"):
        return _Cell(text=text, links=[_grid_link(hyperlink)], link_lines=[_grid_text(raw).count("\n")])
    spans = _grid_link_spans(value, raw)
    if not spans:
        return _Cell(text=text)
    breaks = _line_breaks_before(raw)
    return _Cell(
        text=text,
        links=[_grid_link(uri) for _start, _end, uri in spans],
        link_lines=[breaks[min(end, len(raw))] for _start, end, _uri in spans],
    )


def _grid_link_spans(value: dict, raw: str) -> list[tuple[int, int, str]]:
    runs = value.get("textFormatRuns") or []
    chips = value.get("chipRuns") or []
    link_runs = [(i, uri) for i, run in enumerate(runs)
                 if (uri := ((run.get("format") or {}).get("link") or {}).get("uri"))]
    link_chips = [(chip.get("startIndex", 0), uri) for chip in chips
                  if (uri := ((chip.get("chip") or {}).get("richLinkProperties") or {}).get("uri"))]
    if not link_runs and not link_chips:
        return []
    offsets = _utf16_offsets(raw)

    def index(units: int) -> int:
        return min(bisect_left(offsets, units), len(raw))

    spans: list[tuple[int, int, str]] = []
    for i, uri in link_runs:
        end = index(runs[i + 1].get("startIndex", 0)) if i + 1 < len(runs) else len(raw)
        spans.append((index(runs[i].get("startIndex", 0)), end, uri))
    for units, uri in link_chips:
        start = index(units)
        spans.append((start, start + 1, uri))
    spans.sort()
    return spans


def _grid_hidden(meta: list, i: int) -> bool:
    m = meta[i] if i < len(meta) else {}
    return bool(m.get("hiddenByUser") or m.get("hiddenByFilter"))


def _grid_covered(merges: list, row_meta: list, n_rows: int, n_cols: int) -> set[tuple[int, int]]:
    covered: set[tuple[int, int]] = set()
    for m in merges:
        if _grid_hidden(row_meta, m.get("startRowIndex", 0)):
            continue
        rows = range(m.get("startRowIndex", 0) + 1, min(m.get("endRowIndex", 0), n_rows))
        columns = range(m.get("startColumnIndex", 0), min(m.get("endColumnIndex", 0), n_cols))
        covered.update((r, c) for r in rows for c in columns)
    return covered


def _grid_row(r: int, cols: list[int], covered: set[tuple[int, int]], frozen_cols: int, cell_of) -> list[_Cell]:
    row: list[_Cell] = []
    placed = not frozen_cols
    for c in cols:
        if not placed and c >= frozen_cols:
            row.append(_Cell())
            placed = True
        if (r, c) not in covered:
            row.append(cell_of(c))
    if not placed:
        row.append(_Cell())
    return row


def _grid_parts(sheet: dict) -> tuple[dict, list, list, list]:
    grid = (sheet.get("properties") or {}).get("gridProperties") or {}
    data = (sheet.get("data") or [{}])[0]
    return grid, data.get("rowData") or [], data.get("rowMetadata") or [], data.get("columnMetadata") or []


def _grid_cell_of(values: list):
    return lambda c: _grid_cell(values[c]) if c < len(values) else _Cell()


def extract_grid(sheet: dict) -> list[list[_Cell]]:
    grid, row_data, row_meta, col_meta = _grid_parts(sheet)
    n_rows = max(grid.get("rowCount", 0), len(row_data))
    n_cols = grid.get("columnCount", 0)
    if max(n_rows, 1) * n_cols > _MAX_GRID_CELLS:
        raise ValueError(f"grid of {n_rows} x {n_cols} cells is too large")
    place = partial(
        _grid_row,
        cols=[c for c in range(n_cols) if not _grid_hidden(col_meta, c)],
        covered=_grid_covered(sheet.get("merges") or [], row_meta, n_rows, n_cols),
        frozen_cols=grid.get("frozenColumnCount", 0),
    )
    frozen = grid.get("frozenRowCount", 0)
    rows: list[list[_Cell]] = []
    for r in range(n_rows):
        if frozen and r == frozen:
            if bar := place(-1, cell_of=_grid_cell_of([])):
                rows.append(bar)
        if _grid_hidden(row_meta, r):
            continue
        row = place(r, cell_of=_grid_cell_of((row_data[r].get("values") or []) if r < len(row_data) else []))
        if row:
            rows.append(row)
    return rows


def _match_column_alias(key: str) -> str | None:
    canonical = COLUMN_ALIASES.get(key)
    if canonical:
        return canonical
    for alias, canon in COLUMN_ALIASES.items():
        if len(alias) <= 2 or not key.startswith(alias):
            continue
        if key[len(alias)] == " ":
            continue
        return canon
    return None


def _header_cell_column(text: str) -> str | None:
    for part in dict.fromkeys([text, *text.split("\n")]):
        canonical = _header_text_column(part)
        if canonical:
            return canonical
    return None


def _header_text_column(text: str) -> str | None:
    whole = _header_key(text)
    if whole in COLUMN_ALIASES:
        return COLUMN_ALIASES[whole]
    return _match_column_alias(_header_key(text.partition("(")[0]))


def _header_key(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower().rstrip(":").strip()


def detect_columns(header_row: list[_Cell]) -> dict[str, int]:
    col_map: dict[str, int] = {}
    for idx, cell in enumerate(header_row):
        canonical = _header_cell_column(cell.text)
        if canonical and canonical not in col_map:
            col_map[canonical] = idx
    if "name" not in col_map:
        col_map |= _infer_name_column(header_row, col_map)
    return col_map


_NAME_WORD_RE = re.compile(r"\b(title|name)\b", re.IGNORECASE)


def _infer_name_column(
    header_row: list[_Cell], col_map: dict[str, int]
) -> dict[str, int]:
    taken = set(col_map.values())
    for idx, cell in enumerate(header_row):
        if idx in taken:
            continue
        if _NAME_WORD_RE.search(cell.text):
            return {"name": idx}
    return {}


def _header_label(cell: _Cell) -> str:
    first_line = cell.text.strip().split("\n")[0].strip()
    paren = first_line.find("(")
    if paren > 0:
        first_line = first_line[:paren].strip()
    return first_line[:60]


def detect_dropped_columns(
    header_row: list[_Cell], col_map: dict[str, int]
) -> tuple[list[str], list[str]]:
    mapped = set(col_map.values())
    unknown: list[str] = []
    duplicate: list[str] = []
    for idx, cell in enumerate(header_row):
        if idx in mapped:
            continue
        label = _header_label(cell)
        if not label:
            continue
        key = re.sub(r"\s+", " ", label.strip().lower()).rstrip(":").strip()
        (duplicate if _match_column_alias(key) else unknown).append(label)
    return unknown, duplicate


_ALERT_KEYWORDS = re.compile(
    r"not working|shut down|shutdown|expired|broken|taken down|"
    r"dmca|copyright|removed|reuploaded?|reupload|unavailable|"
    r"\bno eta\b|in.progress.of",
    re.IGNORECASE,
)
_ALERT_PAIRS = [
    (re.compile(r"\bdown\b", re.IGNORECASE), re.compile(r"fix|working|progress|eta", re.IGNORECASE)),
    (re.compile(r"fix|working on", re.IGNORECASE), re.compile(r"asap|soon|eta", re.IGNORECASE)),
]


def _is_alert_line(line: str) -> bool:
    if _ALERT_KEYWORDS.search(line):
        return True
    for head, tail in _ALERT_PAIRS:
        m = head.search(line)
        if m and tail.search(line, m.end()):
            return True
    return False


def _line_links(cell: _Cell) -> dict[int, str]:
    out: dict[int, str] = {}
    for link_idx, line_num in enumerate(cell.link_lines):
        if link_idx < len(cell.links):
            cleaned = _clean_link(cell.links[link_idx])
            if cleaned:
                out[line_num] = cleaned
    return out


def _is_column_label(line: str) -> bool:
    norm = re.sub(r'\s+', ' ', line.lower())
    p = norm.find("(")
    return bool(_match_column_alias(norm[:p].strip() if p > 0 else norm))


class _NoticeCollector:

    def __init__(self) -> None:
        self.notices: list[Notice] = []
        self._seen: set[str] = set()

    def add(self, text: str, link: str | None = None) -> None:
        text = text.strip()
        if text.startswith("(") and text.endswith(")"):
            text = text[1:-1].strip()
        if len(text) < 10 or text.lower() in self._seen:
            return
        self._seen.add(text.lower())
        kind = "alert" if any(_is_alert_line(line) for line in text.split("\n")) else "info"
        self.notices.append(Notice(text=text, link=link, kind=kind))


def _extract_header_notices(
    header_row: list[_Cell],
    pre_header_rows: list[list[_Cell]],
    artist_name: str,
) -> list[Notice]:
    collector = _NoticeCollector()
    for cell in header_row:
        links = _line_links(cell)
        for line_idx, line in enumerate(cell.text.strip().split("\n")):
            stripped = line.strip()
            if stripped and not _is_column_label(stripped) and not _is_header_contact_line(stripped):
                collector.add(stripped, links.get(line_idx))
    artist_lower = artist_name.lower() if artist_name else ""
    for cell in (c for row in pre_header_rows for c in row):
        _add_pre_header_notices(collector, cell, artist_lower)
    return collector.notices


def _add_pre_header_notices(collector: _NoticeCollector, cell: _Cell, artist_lower: str) -> None:
    text = cell.text.strip()
    if not text or text.lower() == artist_lower or ("tracker" in text.lower() and len(text) < 40):
        return
    links = _line_links(cell)
    for line_idx, line in enumerate(text.split("\n")):
        collector.add(line.strip(), links.get(line_idx))


# See docs/decisions.md::parser.py::ERA_STATS_PATTERN
ERA_STATS_PATTERN = re.compile(
    r"(?<!\d)\d++\s++"
    r"("
    r"OG File|Total Full|Full|Tagged|Partial|Snippet|Stem|Unavailable"
    r"|Edited"
    r"|of Leaks|of Snippets|of Partials|of Recordings|of Unavailable|of Full"
    r"|Leaks?|Snippets?|Partials?"
    r"|Streaming|Off-Streaming|Off Streaming|On Streaming|On-Streaming"
    r"|tracks?|songs?"
    r"|Released|Deleted|Losts?|Privated"
    r"|Confirmed|Rumou?red"
    r")\b",
    re.IGNORECASE,
)

# See docs/decisions.md::parser.py::_DISCOGRAPHY_STATS_PATTERN
_DISCOGRAPHY_STATS_PATTERN = re.compile(
    r"(?<!\d)\d++\s++"
    r"("
    r"Album Tracks?|Mixtape Tracks?|EP Tracks?|OST Tracks?|TV Tracks?"
    r"|Bonus Tracks?|Compilation Tracks?|Loose Tracks?|Reference Tracks?"
    r"|Promo Singles?|Singles?|Albums?"
    r"|Featuring|Features?|Feats?"
    r"|Produsctions?|Productions?"
    r"|Remix(?:es)?|Instrumentals?|Acapellas?|Loosies|Loosie"
    r"|Intros?|Interludes?|Outros?|Skits?"
    r"|Demos?|Throwaways?|Sessions?|Original Versions?|Originals?"
    r"|Not Avai?la?ble|Removed|Alt\.? Mix"
    r"|Music Video Snippets?|Music Videos?"
    r"|Total(?!\s+Links)|Others?"
    r")\b",
    re.IGNORECASE,
)

_STAT_PAIR_RE = re.compile(r"(?<!\d)\d++\s++[A-Za-z]")  # NOSONAR(S8786)
_MIN_DISCOGRAPHY_PAIRS = 2


def era_stats_match(text: str) -> bool:
    if ERA_STATS_PATTERN.search(text):
        return True
    return (
        bool(_DISCOGRAPHY_STATS_PATTERN.search(text))
        and len(_STAT_PAIR_RE.findall(text)) >= _MIN_DISCOGRAPHY_PAIRS
    )

_SPREADSHEET_ERROR_RE = re.compile(
    r"^#(REF|N/A|VALUE|DIV/0|NAME|NULL|NUM|ERROR|GETTING_DATA)[!?]?$",
    re.IGNORECASE,
)


def _is_spreadsheet_error(text: str) -> bool:
    return bool(_SPREADSHEET_ERROR_RE.match(text.strip()))


_STAT_ONLY_LINE_RE = re.compile(r"^\d+\s+[A-Za-z][A-Za-z0-9()/&.\-' ]*$")
_MIN_STAT_ONLY_LINES = 2


def _is_stats_only_cell(text: str) -> bool:
    lines = [l for l in (EMOJI_RUN_RE.sub("", ln).strip() for ln in text.split("\n")) if l]
    if len(lines) < _MIN_STAT_ONLY_LINES:
        return False
    return all(_STAT_ONLY_LINE_RE.match(l) for l in lines)


SECTION_SEPARATORS = {
    "surfaced", "unsurfaced", "unavailable",
    "og files for released songs & alternate versions",
    "og files for released songs",
    "unknown collaborations",
    "features", "collaborations", "collaboration", "featured",
    "collaborations & features", "loosies", "guest verses",
    "guest features",
    "throwaways", "throwaway",
    "demos", "demo",
    "snippets", "snippet",
    "snippets/unavailable",
    "production", "productions",
    "project", "projects",
    "fake", "fakes",
    "other media", "other",
    "instrumentals", "instrumental",
    "remixes", "remix",
    "stems", "stem bounces",
    "interludes", "interlude",
    "skits", "skit",
    "leaks", "leaked",
    "unreleased", "released",
    "pre-release", "pre release",
    "live performances", "live",
    "recordings",
    "full", "partial",
    "og files",
    "og files for released songs + alternate mixes",
    "alternate mixes",
}

_NAME_FOOTER_KEYWORDS: frozenset[str] = frozenset({
    "carti tracker hub",
})


_NUMERIC_STAT_RE = re.compile(r"^\d+\s")


def _names_an_era(cell: _Cell) -> bool:
    text = cell.text.strip()
    if not text:
        return False
    if cell.images:
        return True
    if _is_stats_only_cell(text):
        return False
    first_line = text.split("\n")[0].strip()
    return not _NUMERIC_STAT_RE.match(first_line) or (
        not ERA_STATS_PATTERN.search(first_line) and not first_line.replace(" ", "").isdigit()
    )


def _is_era_header(row: list[_Cell]) -> bool:
    if not row:
        return False
    text = row[0].text
    if era_stats_match(text):
        return any(_names_an_era(c) for c in row)
    if not _is_spreadsheet_error(text):
        return False
    for c in row[1:]:
        first_line = c.text.split("\n")[0].strip()
        if c.images or (first_line and not re.match(r"^\d+\s", first_line)):
            return True
    return False


_DATE_PREFIX_RE = re.compile(
    r"^\d{1,2}[./]\d{1,2}[./]\d{2,4}"
    r"|^\d{4}-\d{1,2}-\d{1,2}"
)

_UNFINISHED_RE = re.compile(r"\[?unfinished\]?", re.IGNORECASE)
_COVER_RE = re.compile(r"\bcover\b", re.IGNORECASE)

_PUNCT_STRIP_RE = re.compile(r"[,.:;!?'\"]+")
_VARIATION_SELECTOR_RE = re.compile("[\ufe00-\ufe0f]")
_INTRA_HYPHEN_RE = re.compile(r"(?<=\w)-(?=\w)")
_WHITESPACE_COLLAPSE_RE = re.compile(r"\s+")
_TYPOGRAPHIC_FOLD = str.maketrans(
    {"’": "'", "‘": "'", "‚": "'", "‛": "'", "“": '"', "”": '"',
     "–": "-", "—": "-", "‐": "-", "‑": "-", "−": "-"}
)

_HANDLE_RE = re.compile(r"@\w+")
_CHANGELOG_SLASH_RE = re.compile(r"^\d{1,2}/\d{1,2}\s*[-\u2013]")


_NON_ERA_LABELS = frozenset({
    "links", "link", "changelog", "changelogs", "notes",
    "tracker guidelines", "guidelines", "discord", "credits",
    "editors", "current editors", "update notes", "resources",
    "template", "template:", "about", "info", "key", "legend",
    "recent additions", "what's new", "what's new?",
    "types", "type", "owner", "general information", "release date",
    "updates", "mega folder", "performance tracks",
    "progress reports", "rules", "highlighted",
    "current editor", "editor comments",
    "features", "collaborations", "collaboration", "featured",
    "collaborations & features", "loosies", "guest verses",
    "guest features",
})
_NON_ERA_PREFIXES = (
    "collaboration with",
    "skip to ",
    "*",
    "added ", "removed ", "updated ", "renamed ", "started ", "finished ",
)
_NON_ERA_SUBSTRINGS = (
    "tracker",
    "click to view", "click here",
    "discord.gg/", "discord.com/", "http://", "https://", ".gg/",  # NOSONAR(S5332)
    "playlist", "spotify",
    "sent all", "onlyfiles",
)
_CONTACT_TLDS = (".icu", ".su", ".gg", ".com", ".net", ".org", ".io")


_SOCIAL_WORDS = frozenset({
    "social", "socials", "twitter", "instagram", "discord", "telegram", "tiktok", "youtube", "reddit", "x",
})
_INVITE_HOSTS = frozenset({"discord.gg", "discord.com", "t.me"})
_CONTACT_SPLIT_RE = re.compile(r"[\s+|,&()]+")


def _is_contact_host(token: str) -> bool:
    host, _, path = re.sub(r"^https?://", "", token).partition("/")
    tld = "." + host.rsplit(".", 1)[-1] if "." in host else ""
    return tld in _CONTACT_TLDS and (not path or host in _INVITE_HOSTS)


def _is_header_contact_line(line: str) -> bool:
    tokens = [t for t in _CONTACT_SPLIT_RE.split(line.lower()) if t]
    hosts = [t for t in tokens if t not in _SOCIAL_WORDS]
    return bool(hosts) and all(_is_contact_host(t) for t in hosts)


def _is_contact_line(line: str) -> bool:
    if _HANDLE_RE.search(line) and len(line.split()) <= 4:
        return True
    lower = line.lower()
    return bool(re.search(r"\.\w{2,4}\b", lower)) and any(tld in lower for tld in _CONTACT_TLDS)


def _is_non_era_label(name: str) -> bool:
    words = name.split()
    lower = name.lower()
    return (
        len(words) > 10 or len(name) > 80
        or name.endswith(":")
        or lower in _NON_ERA_LABELS
        or lower.startswith(_NON_ERA_PREFIXES)
        or any(tok in lower for tok in _NON_ERA_SUBSTRINGS)
        or bool(_DATE_PREFIX_RE.match(name))
        or (name.isdigit() and len(name) <= 3)
        or (bool(_HANDLE_RE.search(name)) and len(words) <= 3)
        or bool(_CHANGELOG_SLASH_RE.match(name))
        or name.count("!") >= 2
        or bool(ERA_STATS_PATTERN.match(name))
    )


def _looks_like_era_name(text: str) -> bool:
    lines = [l for l in text.split("\n") if l.strip()]
    if len(lines) >= 3:
        return False
    first_line = lines[0].strip() if lines else text.strip()
    if not first_line or _is_spreadsheet_error(first_line) or _is_contact_line(first_line):
        return False
    paren_idx = first_line.find("(")
    if paren_idx > 0:
        first_line = first_line[:paren_idx].strip()
    return not _is_non_era_label(first_line) and bool(first_line.split())


def _is_section_separator(row: list[_Cell]) -> bool:
    non_empty = [c for c in row if c.text.strip()]
    if len(non_empty) <= 2:
        for cell in non_empty:
            cell_lower = cell.text.strip().lower()
            if cell_lower in SECTION_SEPARATORS:
                return True
            if cell_lower.startswith("collaboration with"):
                return True
            parts = cell_lower.split("/")
            if len(parts) >= 2 and all(p.strip() in SECTION_SEPARATORS for p in parts):
                return True
    return False


def _carries_song_data(version: "SongVersion") -> bool:
    return bool(
        version.links or version.quality or version.track_length or version.file_date
        or version.leak_date or version.available_length
        or version.featuring or version.producers or version.collaboration
    )


def _is_section_label_version(
    version: "SongVersion", row: list[_Cell], era_col: int
) -> bool:
    if _carries_song_data(version):
        return False
    if version.notes and len(version.notes.strip()) > 20:
        return False
    non_era_filled = sum(
        1 for i, c in enumerate(row)
        if i != era_col and c.text.strip()
    )
    return non_era_filled <= 1


def _is_dynamic_section_label(row: list[_Cell], col_map: dict[str, int]) -> str | None:
    non_empty = [(i, c) for i, c in enumerate(row) if c.text.strip()]
    if not (1 <= len(non_empty) <= 2):
        return None
    text_cell = max(non_empty, key=lambda x: len(x[1].text.strip()))
    label = text_cell[1].text.strip()
    if "\n" in label:
        first, *rest = (ln.strip() for ln in label.split("\n"))
        if not all(re.match(r"^\(?note\b[:\s]", ln, re.IGNORECASE) for ln in rest if ln):
            return None
        label = first
    if len(label) > 60:
        return None
    if any(c.links for _, c in non_empty):
        return None
    if text_cell[0] in _data_columns(col_map):
        return None
    return label


def _data_columns(col_map: dict[str, int]) -> set[int]:
    return {col_map.get(k) for k in ("quality", "track_length", "available_length", "links")} - {None}


def _is_range_cell(text: str) -> bool:
    lines = [ln for ln in text.split("\n") if ln.strip()]
    return bool(lines) and len(parse_timeline(text)) == len(lines)


def _sub_era_heading(row: list[_Cell], col_map: dict[str, int]) -> tuple[list[str], str] | None:
    non_empty = [(i, c) for i, c in enumerate(row) if c.text.strip()]
    if len(non_empty) != 2 or any(c.links for _, c in non_empty):
        return None
    ranges = [ic for ic in non_empty if _is_range_cell(ic[1].text)]
    if len(ranges) != 1:
        return None
    label_idx, label_cell = next(ic for ic in non_empty if ic is not ranges[0])
    lines = [ln.strip() for ln in label_cell.text.split("\n") if ln.strip()]
    if len(lines) != 2 or any(len(ln) > 60 for ln in lines) or label_idx in _data_columns(col_map):
        return None
    if _is_parenthesised(lines[1]):
        return None
    return lines, ranges[0][1].text.strip()


def _is_empty_row(row: list[_Cell]) -> bool:
    return all(not c.text.strip() for c in row)


def _is_collab_stub_match(stub_name: str, other_name: str) -> bool:
    if not stub_name.lower().startswith("collaboration with "):
        return False
    if not other_name.lower().rstrip().endswith("collab"):
        return False
    return True


def _era_names_are_related(name_a: str, name_b: str) -> bool:
    key_a = _era_match_key(name_a)
    key_b = _era_match_key(name_b)
    if not key_a or not key_b:
        return False
    if key_a == key_b:
        return True
    if key_a.startswith(key_b + " ") or key_b.startswith(key_a + " "):
        return True
    words_a = key_a.split()
    words_b = key_b.split()
    first_a = words_a[0] if words_a else ""
    first_b = words_b[0] if words_b else ""
    return bool(first_a and first_b and first_a == first_b and len(first_a) > 3)


def _transfer_era_metadata(source: Era, target: Era) -> None:
    if source.description and not target.description:
        target.description = source.description
    if source.art_url and not target.art_url:
        target.art_url = source.art_url
    if source.timeline and not target.timeline:
        target.timeline = source.timeline
    if source.stats_raw and not target.stats_raw:
        target.stats_raw = source.stats_raw
        target.stats = source.stats
    target._credit_names.extend(c for c in source._credit_names if c not in target._credit_names)
    for alt in source.alt_names:
        if alt not in target.alt_names:
            target.alt_names.append(alt)
    source_tag, target_tag = _era_tag_key(source.name), _era_tag_key(target.name)
    if source_tag and target_tag and source_tag != target_tag:
        return
    if source.name and len(source.name) > len(target.name):
        target.name = source.name


def _era_song_count(era: Era) -> int:
    return sum(len(s.songs) for s in era.sections)


def _merge_stubs_forward(eras: list[Era]) -> list[Era]:
    result: list[Era] = []
    for i, era in enumerate(eras):
        nxt = eras[i + 1] if i + 1 < len(eras) else None
        if (
            nxt is not None and _era_song_count(era) == 0 and _era_song_count(nxt) > 0
            and (_era_names_are_related(era.name, nxt.name) or _is_collab_stub_match(era.name, nxt.name))
        ):
            _transfer_era_metadata(era, nxt)
            continue
        result.append(era)
    return result


def _merge_tagged_stubs(eras: list[Era]) -> list[Era]:
    merged_away: set[int] = set()
    with_songs: dict[str, Era] = {}
    for era in eras:
        if _era_song_count(era) > 0:
            with_songs.setdefault(_era_match_key(era.name), era)
    for empty_era in [e for e in eras if _era_song_count(e) == 0]:
        base_key = _era_match_key(empty_era.name)
        target = with_songs.get(base_key) if base_key else None
        if target is not None:
            _transfer_era_metadata(empty_era, target)
            merged_away.add(id(empty_era))
    return [e for e in eras if id(e) not in merged_away]


def _merge_empty_stub_eras(eras: list[Era]) -> list[Era]:
    if not eras:
        return eras
    return _merge_tagged_stubs(_merge_stubs_forward(eras))


def _consolidate_group_labels(era: Era, fed: frozenset[int] = frozenset()) -> None:
    sections = era.sections
    if len(sections) <= 1:
        return

    current_group: str | None = None
    group_notes: str | None = None
    label: Section | None = None
    result: list[Section] = []

    for sec in sections:
        sec_name_lower = sec.name.lower().strip()

        if not sec.name and not sec.songs:
            continue

        if sec.name and not sec.songs:
            if sec_name_lower not in SECTION_SEPARATORS and id(sec) not in fed:
                if label is not None and group_notes:
                    result.append(label)
                current_group, group_notes, label = sec.name, sec.notes, sec
                continue
            else:
                continue

        sec.group = current_group
        if group_notes:
            sec.notes = f"{group_notes}\n{sec.notes}" if sec.notes else group_notes
            group_notes = None
        result.append(sec)

    if label is not None and group_notes:
        result.append(label)
    era.sections = result


_FOOTER_KEYWORDS = {
    "total links", "total link", "total full",
    "changelogs", "changelog",
    "tracker guidelines", "unreleased guidelines",
    "current tracker editors", "editor comments",
    "current editors",
    "progress reports",
    "want to contribute",
    "update notes", "spreadsheet data",
    "guide & information", "link & invites",
    "whole spreadsheet data",
    "availability summary",
    "other trackers",
    "trackerhub",
    "file hosting",
}


_FOOTER_KEYWORDS_RE = re.compile(
    "|".join(re.escape(k) for k in sorted(_FOOTER_KEYWORDS, key=len, reverse=True))
)


_FOOTER_LINE_LEAD_RE = re.compile(r"^[\W\d_]+")


def _is_tracker_footer(row: list[_Cell]) -> bool:
    for cell in row:
        for line in cell.text.lower().split("\n"):
            if _FOOTER_KEYWORDS_RE.match(_FOOTER_LINE_LEAD_RE.sub("", line, count=1)):
                return True
    return False


def _normalize_unicode(text: str) -> str:
    if text.isascii():
        return text
    decomposed = unicodedata.normalize("NFKD", text)
    out: list[str] = []
    latin = False
    for c in decomposed:
        if unicodedata.combining(c):
            if not latin:
                out.append(c)
            continue
        latin = unicodedata.name(c, "").startswith("LATIN")
        out.append(c)
    return "".join(out)


def _era_match_key(full_era_name: str, *, keep_discriminators: bool = False) -> str:
    key = full_era_name
    if not keep_discriminators:
        paren_idx = key.find("(")
        if paren_idx > 0:
            key = key[:paren_idx]
        elif paren_idx == 0:
            close = key.find(")")
            if close > 0:
                key = key[1:close]
    key = key.strip()
    if not keep_discriminators:
        key = VERSION_TAG_PATTERN.sub("", key).strip()
    key = key.rstrip("*").strip()
    key = _normalize_unicode(key).translate(_TYPOGRAPHIC_FOLD)
    key = key.lower()
    key = _PUNCT_STRIP_RE.sub(" ", key)
    key = _WHITESPACE_COLLAPSE_RE.sub(" ", key).strip()
    return key


def _era_tag_key(era_name: str) -> str:
    first = era_name.split("\n")[0]
    tags = VERSION_TAG_PATTERN.findall(first)
    key = _era_match_key(first) if tags else ""
    return " ".join([key, *(f"[{t.lower()}]" for t in tags)]) if key else ""


def _strip_version_tags(text: str) -> str:
    return VERSION_TAG_PATTERN.sub(lambda m: m.group(0) if descriptive_tags(m.group(1)) else "", text)


def _identity_name(base_name: str, *tags: str | None) -> str:
    found = descriptive_tags(VERSION_TAG_JOIN.join(t for t in tags if t))
    return " ".join([base_name.strip(), *(f"[{t}]" for t in found)])


def _song_match_key(name: str) -> str:
    tagless = _strip_version_tags(name)
    if not strip_leading_symbols(tagless).strip():
        return _WHITESPACE_COLLAPSE_RE.sub(" ", _VARIATION_SELECTOR_RE.sub("", tagless)).strip()
    bare = strip_leading_symbols(name)
    key = _normalize_unicode(bare).translate(_TYPOGRAPHIC_FOLD)
    key = _strip_version_tags(key)
    key = key.lower()
    key = _PUNCT_STRIP_RE.sub(" ", key)
    key = _INTRA_HYPHEN_RE.sub(" ", key)
    key = _WHITESPACE_COLLAPSE_RE.sub(" ", key).strip()
    return key


def _best_word_overlap(key_words: set[str], era_by_key: dict[str, Era]) -> Era | None:
    best_match: Era | None = None
    best_score = 0.0
    for era_key, era in era_by_key.items():
        era_words = _significant_words(era_key)
        overlap = len(key_words & era_words)
        score = overlap / min(len(key_words), len(era_words)) if era_words else 0
        if score > best_score and overlap >= 2:
            best_score, best_match = score, era
    return best_match if best_score >= 0.5 else None


_CREDIT_PREFIX_RE = re.compile(
    r"^(?:collaboration with|album by|exec(?:utive|\.)?\s*prod(?:uced|\.)?(?:\s+by)?|prod(?:uced by|\.)|feat(?:uring|\.)?)\s+"
)


def _fuzzy_era_match(key: str, era_by_key: dict[str, Era]) -> Era | None:
    key_words = _significant_words(key)
    if not key_words:
        return None
    best = _best_word_overlap(key_words, era_by_key)
    if best is not None:
        return best
    key_clean = key.replace(" ", "")
    if len(key_clean) < 3:
        return None
    return next((era for era_key, era in era_by_key.items() if _acronym(era_key) == key_clean), None)


@lru_cache(maxsize=8192)
def _significant_words(era_key: str) -> frozenset[str]:
    return frozenset(w for w in _CREDIT_PREFIX_RE.sub("", era_key).split() if len(w) > 2)


@lru_cache(maxsize=8192)
def _acronym(era_key: str) -> str:
    words = era_key.split()
    if len(words) < 3:
        return ""
    return "".join(w[0] for w in words if w)


_REDIRECT_Q_RE = re.compile(r"(?:^|&)q=([^&]+)")
_NESTED_Q_RE = re.compile(r"(?:^|&)q(?:=|%3d)([^&]+)", re.I)
_MAX_WRAPPER_DEPTH = 4
_HTTP_RE = re.compile(r"https?://[^\s/]", re.I | re.A)


def _clean_link(url: str) -> str:
    url = url.strip()
    for depth in range(_MAX_WRAPPER_DEPTH):
        if "google.com/url" not in url or (depth and not _GOOGLE_WRAPPER_RE.match(url)):
            break
        query = url.partition("#")[0].partition("?")[2]
        m = (_NESTED_Q_RE if depth else _REDIRECT_Q_RE).search(query)
        if not m:
            break
        url = unquote_plus(m.group(1)).strip()
    # See docs/decisions.md::parser.py::_clean_link
    return url if _HTTP_RE.match(url) else ""


_URL_START_RE = re.compile(r"https?://", re.I | re.A)
_ENCODED_WS = frozenset({"%20", "%09", "%0a", "%0d"})
_PAYLOAD_PREV = frozenset("/=?#:&@%+")
_ENCODED_PAYLOAD_PREV = frozenset({"%3d", "%2f", "%3f", "%26", "%3a", "%23"})
_GOOGLE_WRAPPER_RE = re.compile(r"https?://(?:www\.)?google\.com/url", re.I)


def _netloc(url: str) -> str:
    parts = url.split("/", 3)
    return parts[2].lower() if len(parts) > 2 else ""


def _url_split_start(text: str, i: int) -> int:
    j = i
    while True:
        if j and text[j - 1].isspace():
            j -= 1
        elif j >= 3 and text[j - 3 : j].lower() in _ENCODED_WS:
            j -= 3
        else:
            return j


def _is_url_split(text: str, i: int, j: int, start: int, wrappers_only: bool) -> bool:
    if wrappers_only and not (_GOOGLE_WRAPPER_RE.match(text, i) or any(c.isspace() for c in text[j:i])):
        return False
    if j != i:
        return True
    if text[i - 3 : i].lower() in _ENCODED_PAYLOAD_PREV:
        return False
    prev = text[i - 1]
    return prev not in _PAYLOAD_PREV or (prev == "/" and _netloc(text[start:i]) == _netloc(text[i : i + 300]))


def _split_urls(text: str, wrappers_only: bool = False) -> list[str]:
    text = text.strip()
    pieces: list[str] = []
    glued: list[bool] = []
    start = 0
    for m in _URL_START_RE.finditer(text, 1):
        i = m.start()
        j = _url_split_start(text, i)
        if not _is_url_split(text, i, j, start, wrappers_only):
            continue
        if j > start:
            pieces.append(text[start:j].rstrip(" ,;|"))
            glued.append(j == i)
        start = i
    pieces.append(text[start:])
    kept = [
        p for k, p in enumerate(pieces)
        if not (k < len(glued) and glued[k] and pieces[k + 1].startswith(p))
    ]
    return list(dict.fromkeys(p for p in kept if p))


def _split_links(url: str) -> list[str]:
    links = [link for part in _split_urls(url, wrappers_only=True) for link in _split_urls(_clean_link(part))]
    return list(dict.fromkeys(links))


def _extract_links_from_cell(cell: _Cell) -> list[str]:
    return [link for raw in cell.links for link in _split_links(raw)]


_TEXT_URL_RE = re.compile(r"https?://[^\s<>\"|]+", re.I | re.A)
_URL_TAIL = ".,;:!?)]}'\"…"
_MIN_ID_LEN = 8
_MAX_ID_LEN = 128
_HEX32_RE = re.compile(r"[0-9a-f]{32}", re.I)
_YT_HOSTS = frozenset({"youtube.com", "m.youtube.com", "music.youtube.com"})
_YT_PATH_ID = frozenset({"shorts", "embed", "live", "v"})
_STRICT_ID_RE = re.compile(
    r"https?://(?:www\.)?(?:(?:pillows\.su|pillowcase\.su|plwcse\.top)/f/[0-9a-f]{32}"
    r"|(?:temp\.)?imgur\.gg/f/[a-z0-9]{7,8}|pixeldrain\.com/(?:u|api/file)/[a-z0-9]{8}"
    r"|music\.froste\.lol/song/[0-9a-f]{32}|krakenfiles\.com/view/[a-z0-9]{6,16}/file\.html)",
    re.I | re.A,
)
_STRICT_HOST_RE = re.compile(
    r"https?://(?:www\.)?(?:(?:pillows\.su|pillowcase\.su|plwcse\.top|(?:temp\.)?imgur\.gg)/f/"
    r"|pixeldrain\.com/(?:u|api/file)/|music\.froste\.lol/song/|krakenfiles\.com/view/)",
    re.I | re.A,
)
_ID_FAMILIES = frozenset({"play", "f32", "yt", "ytch", "spotify"})


def _link_key(url: str) -> tuple[str, str, str, str]:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().removeprefix("www.")
    host = "x.com" if host in {"twitter.com", "mobile.twitter.com"} else host
    segs = [x for x in parts.path.split("/") if x]
    if host == "i.imgur.gg" and segs:
        uid = segs[0].partition("-")[0].partition(".")[0]
        return "play", "", uid, f"https://imgur.gg/api/file/{uid}"
    if host == "pixeldrain.com" and len(segs) >= 2 and segs[0] in {"u", "api"} and (segs[0] == "u" or segs[1] == "file"):
        uid = segs[1] if segs[0] == "u" else (segs[2] if len(segs) > 2 else "")
        return "play", "", uid, f"https://pixeldrain.com/api/file/{uid}"
    if len(segs) >= 2 and segs[0] == "f" and len(segs[1]) <= 34 and _HEX32_RE.match(segs[1]):
        uid = segs[1][:32].lower()
        return "f32", "", uid, f"f32:{uid}"
    stream = resolve_stream_url(url)
    if stream:
        tail = stream.split("/")
        uid = tail[-2] if tail[-1] == "file.html" else tail[-1].rpartition("=")[2]
        return "play", "", uid, stream
    yt = ""
    if host == "youtu.be" and segs:
        yt = segs[0]
    elif host in _YT_HOSTS:
        yt = (parse_qs(parts.query).get("v") or [""])[0] if segs[:1] == ["watch"] else (
            segs[1] if len(segs) > 1 and segs[0] in _YT_PATH_ID else "")
    if yt:
        return "yt", "", yt, f"yt:{yt}"
    if host in _YT_HOSTS and len(segs) >= 2 and segs[0] == "channel":
        return "ytch", "", segs[1], f"ytch:{segs[1]}"
    if host == "soundcloud.com":
        return "sc", "", "", f"sc:{parts.path.lower().rstrip('/')}"
    if host == "open.spotify.com":
        segs = [x for x in segs if not x.startswith("intl-")]
        if len(segs) >= 2:
            return "spotify", segs[0], segs[1], f"spotify:{segs[0]}/{segs[1]}"
    query = "" if host == "x.com" else parts.query
    return "url", host, "", f"{host}{parts.path.rstrip('/')}?{query}"


def _within_two_edits(a: str, b: str) -> bool:
    if abs(len(a) - len(b)) > 2:
        return False
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) > 2:
            return False
        prev = cur
    return prev[-1] <= 2


# See docs/decisions.md::parser.py::_text_links
_MAX_FUZZY_PER_CELL = 1000


class _KeptKeys:

    def __init__(self, kept: Iterable[tuple[str, ...]]) -> None:
        self._canons: set[str] = set()
        self._ids: dict[tuple[str, str], list[str]] = {}
        self._fuzzy_left = _MAX_FUZZY_PER_CELL
        for family, scope, uid, canon in kept:
            self._canons.add(canon)
            if family in _ID_FAMILIES:
                self._ids.setdefault((family, scope), []).append(uid)

    def holds(self, key: tuple[str, ...]) -> bool:
        family, scope, uid, canon = key
        if canon in self._canons:
            return True
        if family not in _ID_FAMILIES or not _MIN_ID_LEN <= len(uid) <= _MAX_ID_LEN:
            return False
        for o_id in self._ids.get((family, scope), ()):
            if min(len(uid), len(o_id)) < _MIN_ID_LEN or max(len(uid), len(o_id)) > _MAX_ID_LEN:
                continue
            if o_id.startswith(uid):
                return True
            if self._fuzzy_left > 0 and abs(len(uid) - len(o_id)) <= 2:
                self._fuzzy_left -= 1
                if _within_two_edits(uid, o_id):
                    return True
        return False


def _is_kept_copy(key: tuple[str, ...], kept: Iterable[tuple[str, ...]]) -> bool:
    return _KeptKeys(kept).holds(key)


def _typed_url(raw: str) -> str:
    url = raw.rstrip(_URL_TAIL)
    if _STRICT_HOST_RE.match(url):
        m = _STRICT_ID_RE.match(url)
        return m.group() if m else ""
    return url


def _text_links(cell: _Cell, kept: Iterable[str]) -> list[tuple[str, int]]:
    held = _KeptKeys(_link_key(u) for u in kept)
    seen: set[str] = set()
    found: list[tuple[str, int]] = []
    for line_num, line in enumerate(cell.text.split("\n")):
        for m in _TEXT_URL_RE.finditer(line):
            for url in _split_links(_typed_url(m.group())):
                key = _link_key(url)
                if key[3] not in seen and not held.holds(key):
                    seen.add(key[3])
                    found.append((url, line_num))
    return found


def _cell_links(cell: _Cell, held: Iterable[str] = ()) -> list[str]:
    hrefs = _extract_links_from_cell(cell)
    return hrefs + [url for url, _ in _text_links(cell, [*hrefs, *held])]


def _set_part_keys(parts: Iterable[str], era: Era, target: dict[str, Era]) -> None:
    for part in parts:
        part_key = _era_match_key(part)
        if part_key:
            target.setdefault(part_key, era)


def _era_alias_parts(alt: str) -> list[str]:
    parts = _split_alt_aliases(alt)
    return parts if all(len(p) >= 3 for p in parts) else [alt]


def _register_era_keys(
    era: Era,
    era_name: str,
    era_by_key: dict[str, Era],
    fallback_keys: dict[str, Era] | None = None,
) -> None:
    primary = _era_match_key(era_name)
    if primary:
        era_by_key.setdefault(primary, era)
    full = _normalize_unicode(era_name).lower().strip()
    if full and full != primary:
        era_by_key.setdefault(full, era)
    target = fallback_keys if fallback_keys is not None else era_by_key
    for alt in era.alt_names:
        _set_part_keys([alt], era, era_by_key)
        parts = _era_alias_parts(alt)
        if len(parts) > 1:
            _set_part_keys(parts, era, target)
    _set_part_keys(era._credit_names, era, era_by_key)
    if " / " in era_name:
        _set_part_keys(era_name.split(" / "), era, target)


def _has_song_data(v: SongVersion) -> bool:
    return bool(
        v.links or v.quality or v.track_length
        or v.available_length or v.leak_date or v.file_date
    )


_BARE_VERSION_RE = re.compile(r"\sV\d+$", re.IGNORECASE)


def _exact_name_key(name: str) -> str:
    folded = _PUNCT_STRIP_RE.sub("", _normalize_unicode(name.split("\n")[0]).lower().translate(_TYPOGRAPHIC_FOLD))
    return _WHITESPACE_COLLAPSE_RE.sub(" ", folded).strip()


def _era_own_keys(era: Era) -> set[str]:
    keys = {_era_match_key(era.name), _normalize_unicode(era.name).lower().strip(), _era_tag_key(era.name)}
    for alt in era.alt_names:
        keys.add(_era_match_key(alt))
        keys.update(_era_match_key(part) for part in _era_alias_parts(alt))
    for credit in era._credit_names:
        keys.update((_era_match_key(credit), _normalize_unicode(credit).lower().strip()))
    if " / " in era.name:
        for part in era.name.split(" / "):
            keys.update((_era_match_key(part), _era_tag_key(part)))
    keys.discard("")
    return keys


def _get_cell_text(row: list[_Cell], idx: int) -> str:
    if 0 <= idx < len(row):
        return row[idx].text.strip()
    return ""


def _get_cell(row: list[_Cell], idx: int) -> _Cell:
    if 0 <= idx < len(row):
        return row[idx]
    return _Cell()


def _detect_header_row(rows: list[list[_Cell]]) -> tuple[int, dict[str, int]]:
    col_map = detect_columns(rows[0])
    if len(col_map) >= 2:
        return 0, col_map
    for try_idx in range(1, min(_MAX_HEADER_SCAN_ROWS, len(rows))):
        candidate_map = detect_columns(rows[try_idx])
        if len(candidate_map) >= 2:
            return try_idx, candidate_map
    return 0, col_map


def _first_row_image(row: list[_Cell], prefer_idx: int | None = None) -> str | None:
    if prefer_idx is not None:
        cell = _get_cell(row, prefer_idx)
        if cell.images:
            return cell.images[0]
    for idx, cell in enumerate(row):
        if idx == prefer_idx:
            continue
        if cell.images:
            return cell.images[0]
    return None


def _era_header_extras(row: list[_Cell], art_url: str | None, notes_col: int) -> tuple[str | None, list[str], str | None]:
    highlighted_producers: list[str] = []
    desc_candidates: list[str] = []
    for cell in row[notes_col + 1:]:
        if cell.images and not art_url:
            art_url = cell.images[0]
        text = cell.text.strip()
        if text and "Highlighted" in text and "Producer" in text:
            highlighted_producers = parse_highlighted_producers(text)
        elif text:
            desc_candidates.append(text)
    return art_url, highlighted_producers, max(desc_candidates, key=len) if desc_candidates else None


def _is_parenthesised(text: str) -> bool:
    return text.startswith("(") and text.endswith(")")


_ERA_CREDIT_LINE_RE = re.compile(r"^(?:[℗©]|exec(?:utive|\.)?\s*prod|prod\.|feat\.|collaboration with\b|album by\b)", re.IGNORECASE)
_ERA_WITH_LINE_RE = re.compile(r"^with\s", re.IGNORECASE)


def _header_line_groups(line: str) -> list[tuple[str, bool]]:
    groups = paren_groups(line, ",;")
    parenthesised = groups is not None
    if groups is None:
        groups = [line[1:-1].strip() if _is_parenthesised(line) else line]
    return [
        (g, bool(_ERA_CREDIT_LINE_RE.match(g) or (parenthesised and _ERA_WITH_LINE_RE.match(g))))
        for g in groups if g
    ]


def _header_lines(era_name_full: str, credits: bool) -> list[str]:
    lines = era_name_full.split("\n")[1:] if era_name_full else []
    return [g for line in lines for g, is_credit in _header_line_groups(line.strip()) if is_credit is credits]


def _era_header_names(era_name_full: str) -> tuple[str, list[str], bool]:
    name_lines = era_name_full.split("\n") if era_name_full else [""]
    era_name = name_lines[0].strip()
    alt_names = _header_lines(era_name_full, credits=False)
    if era_name and not _is_parenthesised(era_name):
        return era_name, alt_names, False
    inner = era_name[1:-1].strip() if era_name else ""
    if inner and inner not in alt_names:
        alt_names.insert(0, inner)
    return "", alt_names, True


def _era_header_credits(era_name_full: str) -> list[str]:
    return _header_lines(era_name_full, credits=True)


def _parse_era_header_row(
    row: list[_Cell], col_map: dict[str, int]
) -> tuple[Era, bool]:
    era_name_col = col_map.get("name", 1)
    notes_col = col_map.get("notes", 2)
    timeline_raw = _get_cell_text(row, notes_col)
    era_stats_raw = _get_cell_text(row, 0)

    name_cell = _get_cell(row, era_name_col)
    name_text = name_cell.text.strip()
    name_art = name_cell.images[0] if name_cell.images and name_text and not _is_parenthesised(name_text) else None
    art_url, highlighted_producers, era_desc = _era_header_extras(row, name_art, notes_col)
    era_name, alt_names, needs_backfill = _era_header_names(_get_cell_text(row, era_name_col))

    era = Era(
        name=era_name,
        alt_names=alt_names,
        description=era_desc or None,
        timeline=parse_timeline(timeline_raw) if timeline_raw else [],
        stats_raw=era_stats_raw or None,
        stats=parse_era_stats(era_stats_raw) if era_stats_raw else None,
        art_url=art_url,
        highlighted_producers=highlighted_producers,
        sections=[Section()],
    )
    era._credit_names = _era_header_credits(_get_cell_text(row, era_name_col))
    return era, needs_backfill


_ARTWORK_COLUMN_SIGNS = frozenset({
    "art type", "project type", "designer", "cover art", "image type",
    "cover type", "photo type", "use", "used", "used?", "made by", "image",
})
_MIN_ARTWORK_SIGNS = 2

_INTERVIEW_COLUMN_SIGNS = frozenset({
    "interview title", "interview type", "interviewer", "interviewers",
    "interviewer(s)",
})
_MUSICOLOGY_COLUMN_SIGNS = frozenset({"bpm", "key", "time signature"})
_MIN_MUSICOLOGY_SIGNS = 2

_GLOSSARY_COLUMNS = frozenset({"available_length", "quality"})


def is_song_tab(header_row: list[_Cell], col_map: dict[str, int]) -> bool:
    labels = {
        " ".join(c.text.split()).strip().lower().rstrip(":").strip('"')
        for c in header_row
    }
    if len(labels & _ARTWORK_COLUMN_SIGNS) >= _MIN_ARTWORK_SIGNS:
        return False
    if labels & _INTERVIEW_COLUMN_SIGNS:
        return False
    if len(labels & _MUSICOLOGY_COLUMN_SIGNS) >= _MIN_MUSICOLOGY_SIGNS:
        return False
    return not (col_map and set(col_map) <= _GLOSSARY_COLUMNS)


def _resolve_art_url(url: str, source_url: str) -> str:
    return urljoin(source_url, url) if url.startswith("//") or not urlparse(url).netloc else url


def _absolutize_era_art(eras: list[Era], source_url: str) -> None:
    for era in eras:
        if era.art_url:
            era.art_url = _resolve_art_url(era.art_url, source_url)


class _TagIndex:

    def __init__(self) -> None:
        self.latest: dict[str, Era] = {}
        self.upto = 0
        self.unnamed: list[Era] = []

    def find(self, tag_key: str, eras: list[Era], own_keys: Callable[[Era], set[str]]) -> Era | None:
        pending, self.unnamed = self.unnamed + eras[self.upto:], []
        self.upto = len(eras)
        for era in pending:
            keys = own_keys(era)
            if not keys:
                self.unnamed.append(era)
            for key in keys:
                self.latest[key] = era
        return self.latest.get(tag_key)


def _cached_own_keys(own_keys_cache: dict[int, set[str]]):
    def own_keys(era: Era) -> set[str]:
        own = own_keys_cache.get(id(era))
        if own is None:
            own = _era_own_keys(era)
            if own:
                own_keys_cache[id(era)] = own
        return own
    return own_keys


def _keyed_era(norm: str, stripped: str, era_by_key: dict[str, Era], era_by_key_fallback: dict[str, Era]) -> Era | None:
    for keys in (era_by_key, era_by_key_fallback):
        for key in (norm, stripped):
            era = keys.get(key)
            if era is not None:
                return era
    return None


def _fuzzy_row_era(
    norm: str, stripped: str, current_era: Era | None,
    era_by_key: dict[str, Era], era_by_key_fallback: dict[str, Era],
) -> tuple[Era | None, bool, bool]:
    cur_key = _era_match_key(current_era.name) if current_era is not None and current_era.name else ""
    if cur_key and _fuzzy_era_match(norm, {cur_key: current_era}):
        era_by_key_fallback.setdefault(stripped, current_era)
        logger.debug("Positional fuzzy match: %r → current era %r", norm, current_era.name)
        return current_era, True, False
    era = _fuzzy_era_match(norm, era_by_key)
    if era is not None:
        logger.debug("Fuzzy era match: %r → %r", norm, era.name)
    return era, era is not None, False


def _resolve_row_era(
    row_era: str,
    current_era: Era | None,
    eras: list[Era],
    era_by_key: dict[str, Era],
    era_by_key_fallback: dict[str, Era],
    own_keys_cache: dict[int, set[str]],
    tag_index: _TagIndex,
) -> tuple[Era | None, bool, bool]:
    own_keys = _cached_own_keys(own_keys_cache)
    norm = _normalize_unicode(row_era).lower()
    stripped = _era_match_key(row_era)
    tag_key = _era_tag_key(row_era)
    own = own_keys(current_era) if current_era is not None else set()
    if norm in own or tag_key in own:
        return current_era, False, False
    tagged = tag_index.find(tag_key, eras, own_keys) if tag_key else None
    if tagged is not None:
        return tagged, False, stripped in own
    if stripped in own:
        return current_era, False, False
    keyed = _keyed_era(norm, stripped, era_by_key, era_by_key_fallback)
    if keyed is not None:
        return keyed, False, False
    return _fuzzy_row_era(norm, stripped, current_era, era_by_key, era_by_key_fallback)


def _first_era_value_below(rows: list[list[_Cell]], row_idx: int, era_col: int) -> str | None:
    for row in rows[row_idx + 1 : row_idx + 1 + _TAGGED_HEADING_LOOKAHEAD]:
        if _is_empty_row(row) or _is_section_separator(row):
            continue
        if _is_era_header(row):
            return None
        row_era = _get_cell_text(row, era_col)
        if row_era:
            return row_era
        if sum(1 for c in row if c.text.strip()) > 3:
            return None
    return None


def _lookahead_era_tag(rows: list[list[_Cell]], row_idx: int, era_col: int) -> str | None:
    row_era = _first_era_value_below(rows, row_idx, era_col)
    return _era_tag_key(row_era) if row_era else None


def _heads_tagged_era(
    label: str,
    rows: list[list[_Cell]],
    row_idx: int,
    col_map: dict[str, int],
    current_era: Era,
    declared_keys: set[str],
) -> bool:
    tag_key = _era_tag_key(label)
    if not tag_key:
        return False
    own = _era_own_keys(current_era)
    if tag_key in own or tag_key in declared_keys:
        return False
    if not _era_tag_key(current_era.name) and _era_match_key(label) in own:
        return False
    return _lookahead_era_tag(rows, row_idx, col_map.get("era", 0)) == tag_key


def _stats_less_era(row: list[_Cell], name: str, col_map: dict[str, int]) -> Era:
    timeline_raw = _get_cell_text(row, col_map.get("notes", 2)) or _get_cell_text(
        row, col_map.get("name", 1)
    )
    return Era(
        name=name,
        timeline=parse_timeline(timeline_raw) if timeline_raw else [],
        art_url=_first_row_image(row),
        sections=[Section()],
    )


def _sample_unmatched(sample: list[str], row_idx: int, row: list[_Cell]) -> None:
    if len(sample) < _MAX_UNMATCHED_ROWS:
        row_text = " | ".join(c.text.strip() for c in row if c.text.strip())[:200]
        if row_text:
            sample.append(f"Row {row_idx}: {row_text}")


class _SheetWalk:

    def __init__(self, rows: list[list[_Cell]], header_row_idx: int, col_map: dict[str, int], notices: list[Notice]):
        self.rows = rows
        self.header_row_idx = header_row_idx
        self.col_map = col_map
        self.notices = notices
        self.flat_era_mode = not any(_is_era_header(r) for r in rows[header_row_idx + 1:])
        era_idx = col_map.get("era", 0)
        self.era_value_counts = Counter(
            _get_cell_text(r, era_idx).split("\n")[0].strip() for r in rows[header_row_idx + 1:]
        )
        self.eras: list[Era] = []
        self.current_era: Era | None = None
        self.era_by_key: dict[str, Era] = {}
        self.era_by_key_fallback: dict[str, Era] = {}
        self.needs_name_backfill: set[int] = set()
        self.era_own_keys_cache: dict[int, set[str]] = {}
        self.tag_index = _TagIndex()
        self.declared_keys: set[str] = set()
        self.declared_upto = 0
        self.song_index: dict[tuple[int, str], Song] = {}
        self.label_names: dict[str, str] = {}
        self.header_eras: set[int] = set()
        self.fed_sections: set[int] = set()
        self.in_footer = False
        self.song_rows = 0
        self.skipped_rows = 0
        self.unmatched_rows: list[str] = []
        self.unmatched_total = 0
        self.footer_rows = 0
        self.fuzzy_matched_rows = 0

    def _add(self, era: Era, version: SongVersion) -> None:
        _add_version_to_era(era, version, self.song_index)
        self.song_rows += 1
        last = era.sections[-1]
        if last.name and not last.songs:
            self.fed_sections.add(id(last))

    def _open_era(self, era: Era, key_text: str, primary: dict[str, Era] | None = None) -> None:
        self.eras.append(era)
        _register_era_keys(era, key_text, self.era_by_key if primary is None else primary, self.era_by_key_fallback)
        self.current_era = era

    def _unmatched(self, row_idx: int, row: list[_Cell]) -> None:
        self.skipped_rows += 1
        self.unmatched_total += 1
        _sample_unmatched(self.unmatched_rows, row_idx, row)

    def walk(self) -> None:
        for row_idx, row in enumerate(self.rows):
            if row_idx <= self.header_row_idx or _is_empty_row(row):
                continue
            self._row(row_idx, row)

    def _row(self, row_idx: int, row: list[_Cell]) -> None:
        if self.current_era is None and (self._meta_banner(row) or self._banner_footer(row)):
            return
        if self._era_header(row) or self._section_separator(row) or self._footer(row):
            return
        era_col = self.col_map.get("era", 0)
        row_era = _get_cell_text(row, era_col)
        if row_era:
            if not self._backfill_era_name(row, row_era):
                self._era_column_row(row_idx, row, row_era, era_col)
            return
        name_val = _get_cell_text(row, self.col_map.get("name", 1))
        if name_val and self._name_column_row(row_idx, row, name_val):
            return
        if not name_val and self._section_or_spill(row):
            return
        if self._positional_song(row):
            return
        self._unmatched(row_idx, row)

    def _banner_footer(self, row: list[_Cell]) -> bool:
        if not _is_tracker_footer(row):
            return False
        name_cell = row[self.col_map.get("name", 1)] if len(row) > self.col_map.get("name", 1) else None
        if _is_era_header(row) and not (name_cell is not None and _is_tracker_footer([name_cell])):
            return False
        cells = [c for c in row if c.text.strip() and not (era_stats_match(c.text) or c.text.strip().isdigit())]
        seen = {n.text.lower() for n in self.notices}
        for c in cells:
            text = c.text.strip()
            if text.lower() not in seen:
                self.notices.append(Notice(text=text, link=(_clean_link(c.links[0]) or None) if c.links else None, kind="info"))
        return True

    def _meta_banner(self, row: list[_Cell]) -> bool:
        filled = [c for c in row if c.text.strip()]
        if len(filled) != 1:
            return False
        cell = filled[0]
        if not (cell.links or re.search(r"last updated|hover over|how to use", cell.text, re.IGNORECASE)):
            return False
        text = cell.text.strip().strip("|").strip()
        if text.lower() not in {n.text.lower() for n in self.notices}:
            self.notices.append(Notice(text=text, link=(_clean_link(cell.links[0]) or None) if cell.links else None, kind="info"))
        return True

    def _era_header(self, row: list[_Cell]) -> bool:
        if not _is_era_header(row):
            return False
        self.in_footer = False
        era, needs_backfill = _parse_era_header_row(row, self.col_map)
        self._open_era(era, era.name)
        self.header_eras.add(id(era))
        if needs_backfill:
            self.needs_name_backfill.add(id(era))
        return True

    def _section_separator(self, row: list[_Cell]) -> bool:
        if not _is_section_separator(row):
            return False
        if self.current_era is not None:
            non_empty = [c for c in row if c.text.strip()]
            label = non_empty[0].text.strip() if non_empty else ""
            if label:
                self.current_era.sections.append(Section(name=label))
        return True

    def _footer(self, row: list[_Cell]) -> bool:
        name_col_text = _get_cell_text(row, self.col_map.get("name", 1)).strip().lower()
        if name_col_text in _NAME_FOOTER_KEYWORDS or _is_tracker_footer(row):
            self.in_footer = True
        if self.in_footer:
            self.footer_rows += 1
        return self.in_footer

    def _backfill_era_name(self, row: list[_Cell], row_era: str) -> bool:
        era = self.current_era
        if era is None or id(era) not in self.needs_name_backfill:
            return False
        era.name = row_era
        _register_era_keys(era, row_era, self.era_by_key, self.era_by_key_fallback)
        self.needs_name_backfill.discard(id(era))
        version = _parse_song_row(row, self.col_map)
        if version:
            self._add(era, version)
        return True

    def _era_column_row(self, row_idx: int, row: list[_Cell], row_era: str, era_col: int) -> None:
        matched_era, fuzzy, sibling = _resolve_row_era(
            row_era, self.current_era, self.eras, self.era_by_key, self.era_by_key_fallback,
            self.era_own_keys_cache, self.tag_index,
        )
        self.fuzzy_matched_rows += fuzzy
        if matched_era is not None:
            if not sibling:
                self.current_era = matched_era
            version = _parse_song_row(row, self.col_map)
            if version and (_is_section_label_version(version, row, era_col) or self._is_known_label(version, row, era_col)):
                matched_era.sections.append(Section(name=version.name, notes=version.notes))
            elif version:
                self._add(matched_era, version)
        elif self.current_era is not None:
            self._unknown_era_under_current(row, row_era, self.current_era)
        else:
            self._unknown_era_first(row_idx, row, row_era)

    def _is_known_label(self, version: SongVersion, row: list[_Cell], era_col: int) -> bool:
        name = version.name.strip().lower()
        if name not in self.label_names or _carries_song_data(version):
            return False
        notes = self.label_names[name]
        filled = sum(1 for i, c in enumerate(row) if i != era_col and c.text.strip())
        return filled == 1 + bool(notes) and " ".join((version.notes or "").split()) == " ".join(notes.split())

    def _era_like(self, row_era: str) -> bool:
        return _looks_like_era_name(row_era) or (row_era.isdigit() and self.era_value_counts[row_era] > 1)

    def _unknown_era_under_current(self, row: list[_Cell], row_era: str, current: Era) -> None:
        current_key = _era_match_key(current.name) if current.name else ""
        version = _parse_song_row(row, self.col_map)
        if current_key and _era_match_key(row_era) == current_key:
            if version:
                self._add(current, version)
            elif sum(1 for c in row if c.text.strip()) <= 3:
                current.sections.append(Section(name=row_era))
        elif version and self._era_like(row_era):
            self._plausible_new_era(row_era, version, current)
        elif version:
            self._add(current, version)
        elif sum(1 for c in row if c.text.strip()) <= 2 or not _looks_like_era_name(row_era):
            current.sections.append(Section(name=row_era))
        else:
            self._open_era(_stats_less_era(row, row_era, self.col_map), row_era)

    def _plausible_new_era(self, row_era: str, version: SongVersion, current: Era) -> None:
        stripped = row_era.strip()
        if _has_song_data(version) and not self.flat_era_mode:
            self._add(current, version)
            self.era_by_key_fallback.setdefault(_era_match_key(row_era), current)
        elif len(stripped) <= 1 and self.era_value_counts[stripped] <= 1 and not self.flat_era_mode:
            current.sections.append(Section(name=version.name, notes=version.notes))
        else:
            self._open_era(Era(name=row_era, sections=[Section()]), row_era)
            self._add(self.current_era, version)

    def _unknown_era_first(self, row_idx: int, row: list[_Cell], row_era: str) -> None:
        if not self._era_like(row_era):
            self._unmatched(row_idx, row)
            return
        version = _parse_song_row(row, self.col_map)
        if version:
            self._open_era(Era(name=row_era, sections=[Section()]), row_era)
            self._add(self.current_era, version)
        else:
            self._open_era(_stats_less_era(row, row_era, self.col_map), row_era)

    def _name_column_row(self, row_idx: int, row: list[_Cell], name_val: str) -> bool:
        if sum(1 for c in row if c.text.strip()) > 3:
            return False
        name_first_line = name_val.split("\n")[0].strip()
        has_multiline_name = "\n" in name_val
        heads_tagged = (
            self.current_era is not None and not has_multiline_name
            and self._heads_tagged(name_first_line, row_idx)
        )
        opens_era = has_multiline_name and _looks_like_era_name(name_first_line)
        if opens_era and self._sub_heading_of_current(name_first_line, row_idx):
            opens_era = False
        if heads_tagged or opens_era:
            self._stats_less_header(row, name_val, name_first_line, heads_tagged)
        elif self.current_era is not None:
            notes = _get_cell_text(row, self.col_map["notes"]).strip() if "notes" in self.col_map else ""
            self.current_era.sections.append(Section(name=name_first_line, notes=notes or None))
            self.label_names.setdefault(name_first_line.lower(), notes)
            _register_era_keys(self.current_era, name_first_line, self.era_by_key_fallback)
        else:
            self._open_era(Era(name=name_first_line, sections=[Section()]), name_val)
        return True

    def _sub_heading_of_current(self, heading: str, row_idx: int) -> bool:
        era = self.current_era
        if era is None or id(era) not in self.header_eras or not _era_song_count(era) or _era_tag_key(heading) or _BARE_VERSION_RE.search(heading):
            return False
        below = _first_era_value_below(self.rows, row_idx, self.col_map.get("era", 0))
        if not below:
            return False
        value = _exact_name_key(below)
        return value != _exact_name_key(heading) and value in {
            _exact_name_key(n) for n in (era.name, *era.alt_names)
        }

    def _heads_tagged(self, name_first_line: str, row_idx: int) -> bool:
        for era in self.eras[self.declared_upto:]:
            self.declared_keys |= _era_own_keys(era)
        self.declared_upto = len(self.eras)
        return _heads_tagged_era(
            name_first_line, self.rows, row_idx, self.col_map, self.current_era, self.declared_keys
        )

    def _stats_less_header(self, row: list[_Cell], name_val: str, name_first_line: str, heads_tagged: bool) -> None:
        name_col_idx = self.col_map.get("name", 1)
        desc_text = _get_cell_text(row, self.col_map.get("notes", 2))
        new_era = Era(
            name=name_first_line,
            art_url=_first_row_image(row, prefer_idx=name_col_idx),
            description=desc_text or None,
            sections=[Section()],
        )
        self._open_era(new_era, name_val, self.era_by_key_fallback if heads_tagged else None)
        self.header_eras.add(id(new_era))

    def _section_or_spill(self, row: list[_Cell]) -> bool:
        era = self.current_era
        if era is None:
            return False
        filled = [c.text.strip() for c in row if c.text.strip()]
        if len(filled) == 1 and filled[0].startswith("("):
            spill_events = parse_timeline(filled[0])
            if spill_events:
                era.timeline = list(era.timeline or []) + spill_events
                return True
        heading = None if self.flat_era_mode else _sub_era_heading(row, self.col_map)
        if heading:
            (sub_era, section), sub_era_range = heading
            era.sections.append(Section(name=sub_era))
            era.sections.append(Section(name=section, notes=sub_era_range))
            return True
        dyn_label = _is_dynamic_section_label(row, self.col_map)
        if dyn_label:
            era.sections.append(Section(name=dyn_label))
            return True
        return False

    def _positional_song(self, row: list[_Cell]) -> bool:
        if self.current_era is None:
            return False
        version = _parse_song_row(row, self.col_map)
        if version and (version.name or _has_song_data(version)):
            self._add(self.current_era, version)
            return True
        return False

    def metadata(self) -> ParseMetadata:
        total_rows = len(self.rows) - 1 - self.header_row_idx
        unknown_columns, duplicate_columns = detect_dropped_columns(self.rows[self.header_row_idx], self.col_map)
        return ParseMetadata(
            total_rows=total_rows,
            song_rows=self.song_rows,
            skipped_rows=self.skipped_rows,
            unmatched_rows=self.unmatched_rows,
            unmatched_rows_total=self.unmatched_total,
            footer_rows=self.footer_rows,
            other_rows=max(0, total_rows - self.song_rows - self.skipped_rows - self.footer_rows),
            fuzzy_matched_rows=self.fuzzy_matched_rows,
            dropped_columns=unknown_columns,
            duplicate_columns=duplicate_columns,
        )


def parse_sheet(
    html_content: str, artist_name: str, source_url: str | None = None
) -> Artist:
    rows = extract_table(html_content)
    if not rows:
        return Artist(
            name=artist_name,
            slug=slugify(artist_name),
            eras=[],
            parse_metadata=ParseMetadata(),
        )

    header_row_idx, col_map = _detect_header_row(rows)

    if not is_song_tab(rows[header_row_idx], col_map):
        return Artist(
            name=artist_name,
            slug=slugify(artist_name),
            eras=[],
            parse_metadata=ParseMetadata(
                total_rows=len(rows) - header_row_idx - 1,
                other_rows=len(rows) - header_row_idx - 1,
                dropped_columns=detect_dropped_columns(rows[header_row_idx], col_map)[0],
            ),
        )

    pre_header_rows = rows[:header_row_idx] if header_row_idx > 0 else []
    notices = _extract_header_notices(rows[header_row_idx], pre_header_rows, artist_name)

    walk = _SheetWalk(rows, header_row_idx, col_map, notices)
    walk.walk()

    tracker_stats = _find_global_stats(rows)

    eras = _merge_empty_stub_eras(walk.eras)

    if source_url:
        _absolutize_era_art(eras, source_url)

    fed = frozenset(walk.fed_sections)
    for era in eras:
        _consolidate_group_labels(era, fed)
        _join_prefixed_songs(era)
        _join_aliased_songs(era)
        _sort_era_versions(era)
    _reconcile_title_misreads(eras)

    metadata = walk.metadata()
    logger.debug(
        "Parsed %r: %d eras, %d song rows, %d skipped, %d fuzzy-matched era rows",
        artist_name, len(eras), walk.song_rows, walk.skipped_rows, walk.fuzzy_matched_rows,
    )
    if walk.unmatched_rows:
        logger.debug(
            "Parser found %d unmatched rows in %r (showing first %d): %s",
            len(walk.unmatched_rows), artist_name, min(5, len(walk.unmatched_rows)),
            " | ".join(walk.unmatched_rows[:5]),
        )

    return Artist(
        name=artist_name,
        slug=slugify(artist_name),
        eras=_disambiguate_era_names(eras),
        tracker_stats=tracker_stats,
        parse_metadata=metadata,
        notices=notices,
    )


def _title_index(songs: list[Song]) -> tuple[set[str], dict[str, set[str]]]:
    titles: set[str] = set()
    family_names: dict[str, set[str]] = {}
    for song in songs:
        title_key = _song_match_key(song.base_name)
        titles.add(title_key)
        names = family_names.setdefault(song.song_key or title_key, set())
        names.add(title_key)
        for version in song.versions:
            names.update(_song_match_key(alt) for alt in version.alt_titles)
    titles.discard("")
    return titles, family_names


def _undo_alias_collab(version: SongVersion, names: set[str]) -> None:
    parts = [p.strip() for p in (version.collaboration or "").split(", ") if p.strip()]
    if not parts or _song_match_key(f"With {parts[0]}") not in names:
        return
    if not all(_song_match_key(p) in names or _song_match_key(f"With {p}") in names for p in parts[1:]):
        return
    restored = [f"With {parts[0]}", *parts[1:]]
    version.alt_titles = version.alt_titles + [alt for alt in restored if alt not in version.alt_titles]
    version.collaboration = None


def _reconcile_title_misreads(eras: list[Era]) -> None:
    songs = [song for era in eras for section in era.sections for song in section.songs]
    titles, family_names = _title_index(songs)
    titles |= {_song_match_key(n) for era in eras for n in (era.name, *(era.alt_names or []))}
    titles.discard("")
    for song in songs:
        names = family_names.get(song.song_key or _song_match_key(song.base_name), set())
        names.discard("")
        for version in song.versions:
            if len(version.alt_titles) > 1:
                version.alt_titles = _rejoin_split_aliases(version.alt_titles, titles)
            if version.collaboration:
                _undo_alias_collab(version, names)


def _rejoin_split_aliases(alts: list[str], titles: set[str]) -> list[str]:
    out: list[str] = []
    i = 0
    while i < len(alts):
        for j in range(len(alts), i + 1, -1):
            joined = ", ".join(alts[i:j])
            if _song_match_key(joined) in titles:
                out.append(joined)
                i = j
                break
        else:
            out.append(alts[i])
            i += 1
    return out


_ERA_DESC_SUBJECT_RE = re.compile(
    r"^['\"‘“]?([^,\n]{1,48}?)['\"’”]?\s{1,4}(?:is|was)\s{1,4}(?:the|an|a)\s"
    r"[^.\n]{0,40}?\b(?:album|EP|LP|mixtape|record|working title|compilation|project)\b",
    re.IGNORECASE,
)
_ERA_RELEASE_EVENT_RE = re.compile(
    r"^['\"‘“]?(.{1,60}?)['\"’”]?\s{1,4}(?:officially\s{1,4})?"
    r"(?:is\s{1,4}(?:officially\s{1,4})?released|releases)[.!]?$",
    re.IGNORECASE,
)
_PRONOUN_LEADS = frozenset({"this", "that", "these", "those", "it", "he", "she", "they"})
_DETERMINER_LEADS = frozenset({"the", "a", "an", "his", "her", "their", "its", "my", "our"})
_NAME_QUOTES = " '\"‘’“”"


def _plausible_era_name(name: str) -> bool:
    words = name.split()
    if not words or words[0].lower() in _PRONOUN_LEADS:
        return False
    if name.strip().lower() in _PLACEHOLDER_BASE_NAMES:
        return False
    return words[0].lower() not in _DETERMINER_LEADS or (len(words) > 1 and not words[1][:1].islower())


def _derived_era_name(era: Era) -> str | None:
    m = _ERA_DESC_SUBJECT_RE.match((era.description or "").strip())
    if m and _plausible_era_name(name := m.group(1).strip(_NAME_QUOTES)):
        return name
    for event in reversed(era.timeline or []):
        m = _ERA_RELEASE_EVENT_RE.match(event.event.strip())
        if m and _plausible_era_name(name := m.group(1).strip(_NAME_QUOTES)):
            return name
    return None


def _derived_era_names(eras: list[Era]) -> list[str | None]:
    real = {_era_match_key(e.name) for e in eras if (e.name or "").strip()}
    derived = [None if (e.name or "").strip() else _derived_era_name(e) for e in eras]
    last = {_era_match_key(d): i for i, d in enumerate(derived) if d}
    return [
        d if d and _era_match_key(d) not in real and last[_era_match_key(d)] == i else None
        for i, d in enumerate(derived)
    ]


def _disambiguate_era_names(eras: list[Era]) -> list[Era]:
    taken: set[str] = set()
    out: list[Era] = []
    derived = _derived_era_names(eras)
    for i, era in enumerate(eras, start=1):
        base = (era.name or "").strip() or derived[i - 1] or f"Untitled Era {i}"
        name, n = base, 1
        while name in taken:
            n += 1
            name = f"{base} ({n})"
        taken.add(name)
        out.append(era.model_copy(update={"name": name}) if name != era.name else era)
    return out


_GLOBAL_STAT_GROUPS = (
    ("links", ("Total Link", "Missing Links")),
    ("quality", ("Lossless", "CD Quality")),
    ("availability", ("Total Full", "OG Files", "OG File")),
    ("highlights", ("Best Of", "Special", "Grails")),
)


def _global_stats_of_row(row: list[_Cell]) -> TrackerStats | None:
    texts = dict.fromkeys(("links", "quality", "availability", "highlights"), "")
    for cell in row:
        for group, labels in _GLOBAL_STAT_GROUPS:
            if any(label in cell.text for label in labels):
                texts[group] = cell.text
    stats = parse_tracker_stats(texts["links"], texts["quality"], texts["availability"], texts["highlights"])
    parsed = sum(1 for v in stats.model_dump().values() if v)
    if parsed < 2 or (parsed < 4 and _is_era_header(row)):
        return None
    return stats


def _find_global_stats(rows: list[list[_Cell]]) -> TrackerStats | None:
    for row in reversed(rows):
        if any("Total Link" in c.text or "Total Full" in c.text for c in row):
            stats = _global_stats_of_row(row)
            if stats is not None:
                return stats
    return None


_COMPOUND_QUALITY_PATTERN = re.compile(r"-\s*(~?)(HQ|LQ|CDQ)\b")
_STAR_CHARS = "⭐★"
_STAR_RUN_CHARS = "⭐★☆"
_COMPOUND_QUALITY_NAMES = {
    "HQ": "High Quality", "LQ": "Low Quality", "CDQ": "CD Quality",
}

_VARIATION_SELECTORS = str.maketrans("", "", "️︎")


def _trailing_star_rating(text: str) -> tuple[str, int | None]:
    run_start = len(text)
    while run_start and (text[run_start - 1].isspace() or text[run_start - 1] in _STAR_RUN_CHARS):
        run_start -= 1
    first = next((i for i in range(run_start, len(text)) if text[i] in _STAR_CHARS), None)
    if first is None:
        return text, None
    stars = sum(1 for c in text[first:] if c in _STAR_CHARS)
    return text[:first].rstrip(), min(stars, 5)


def _split_compound_availability(text: str) -> tuple[str, str | None, int | None]:
    text = text.translate(_VARIATION_SELECTORS)
    text, rating = _trailing_star_rating(text)

    quality = None
    qm = _COMPOUND_QUALITY_PATTERN.search(text)
    if qm:
        quality = _COMPOUND_QUALITY_NAMES[qm.group(2)]
        start = qm.start()
        while start and text[start - 1].isspace():
            start -= 1
        text = (text[:start] + text[qm.end():])
        text = re.sub(r"\(\s*\)", "", text)
        text = re.sub(r"[ \t]+", " ", text.replace("\n", " ")).strip()

    return text, quality, rating


def _opt_col(row: list[_Cell], col_map: dict[str, int], key: str) -> str | None:
    return _get_cell_text(row, col_map.get(key, -1)) or None


def _song_title(after_badge: str, title: str, alt_titles: list[str]) -> tuple[str, str | None, list[str]] | None:
    tags: list[str] = []
    kept: list[str] = []
    for alt in alt_titles:
        line_tag, rest = extract_version_tag(alt)
        if line_tag and not rest:
            tags.append(line_tag)
        elif _UNFINISHED_RE.fullmatch(alt.strip()):
            tags.append("Unfinished")
        else:
            kept.append(alt)
    alt_titles = kept
    title_tag, title = extract_version_tag(title)
    if not title:
        raw_line = next((ln.strip() for ln in after_badge.split("\n") if ln.strip()), "")
        title = alt_titles.pop(0) if alt_titles else raw_line
        if not title:
            return None
    all_tags = list(dict.fromkeys(
        "Unfinished" if t.lower() == "unfinished" else t
        for tag in (title_tag, *tags) if tag for t in tag.split(VERSION_TAG_JOIN)
    ))
    return title, VERSION_TAG_JOIN.join(all_tags) or None, alt_titles


def _song_notes(row: list[_Cell], col_map: dict[str, int], notes_cell: _Cell) -> tuple[str | None, list[str], list]:
    notes_text = notes_cell.text.strip() if notes_cell.text else None
    og_filenames = extract_og_filenames(notes_text) if notes_text else []
    samples = extract_samples(notes_text) if notes_text else []
    if og_filenames and notes_text:
        notes_text = strip_og_filename_lines(notes_text) or None
    og_col_text = _get_cell_text(row, col_map.get("og_filename_col", -1))
    if og_col_text:
        col_names = [ln.strip() for ln in og_col_text.split("\n") if ln.strip()]
        og_filenames = col_names + [n for n in og_filenames if n not in col_names]
    return notes_text, og_filenames, samples


def _song_sources(row: list[_Cell], sources_idx: int | None, has_link_column: bool) -> tuple[list[SourceRef], list[str]]:
    sources: list[SourceRef] = []
    listen: list[str] = []
    if sources_idx is None:
        return sources, listen
    src_cell = _get_cell(row, sources_idx)
    src_lines = src_cell.text.split("\n")
    for link_idx, link in enumerate(src_cell.links):
        line_num = src_cell.link_lines[link_idx] if link_idx < len(src_cell.link_lines) else -1
        label = src_lines[line_num].strip() if 0 <= line_num < len(src_lines) else ""
        for cleaned in _split_links(link):
            _route_source(cleaned, label, has_link_column, sources, listen)
    for url, line_num in _text_links(src_cell, _extract_links_from_cell(src_cell)):
        _route_source(url, src_lines[line_num].strip(), has_link_column, sources, listen)
    return sources, listen


def _route_source(url: str, label: str, has_link_column: bool, sources: list[SourceRef], listen: list[str]) -> None:
    if not has_link_column and resolve_stream_url(url):
        listen.append(url)
    else:
        sources.append(SourceRef(label=label, url=url))


def _song_availability(row: list[_Cell], col_map: dict[str, int]) -> tuple[str, str, bool | None, int | None]:
    avail_text = _get_cell_text(row, col_map.get("available_length", -1))
    quality_text = _get_cell_text(row, col_map.get("quality", -1))
    streaming_text = _get_cell_text(row, col_map.get("streaming", -1)).strip().lower()
    rating = None
    if avail_text and "quality" not in col_map:
        avail_text, split_quality, rating = _split_compound_availability(avail_text)
        quality_text = split_quality or ""
    return avail_text, quality_text, {"yes": True, "no": False}.get(streaming_text), rating


def _song_links(row: list[_Cell], col_map: dict[str, int], notes_cell: _Cell, source_listen: list[str]) -> list[str]:
    cells = {key: _get_cell(row, col_map[key]) for key in ("links", "alt_links") if key in col_map}
    held = [u for cell in (*cells.values(), notes_cell) for u in _extract_links_from_cell(cell)] + source_listen

    def column_links(key: str) -> list[str]:
        return _cell_links(cells[key], held) if key in cells else []

    return list(dict.fromkeys(
        column_links("links") + column_links("alt_links") + source_listen + _extract_links_from_cell(notes_cell)
    ))


def _move_unplayable_to_sources(links: list[str], sources: list[SourceRef]) -> list[str]:
    known = {s.url for s in sources}
    playable = {u: _playable_no_audio(u) for u in links}
    sources += [SourceRef(url=u) for u in links if u not in known and not playable[u]]
    return [u for u in links if playable[u]]


_LINK_COLUMNS = ("name", "notes", "links", "alt_links", "sources")


def _add_stray_sources(row: list[_Cell], col_map: dict[str, int], sources: list[SourceRef]) -> None:
    claimed = {col_map.get(key) for key in _LINK_COLUMNS}
    known = {s.url for s in sources}
    for idx, cell in enumerate(row):
        if idx in claimed:
            continue
        lines = cell.text.split("\n")
        for link_idx, raw in enumerate(cell.links):
            line_num = cell.link_lines[link_idx] if link_idx < len(cell.link_lines) else -1
            label = lines[line_num].strip() if 0 <= line_num < len(lines) else ""
            for url in _split_links(raw):
                if url not in known:
                    known.add(url)
                    sources.append(SourceRef(label=label, url=url))


def _parse_song_row(row: list[_Cell], col_map: dict[str, int]) -> SongVersion | None:
    raw_name = _get_cell_text(row, col_map.get("name", 1))
    unnamed = not raw_name and _get_cell(row, col_map.get("name", 1)).emptied
    if not raw_name and not unnamed:
        return None
    raw_name = raw_name or "???"

    badge, after_badge = extract_badge(raw_name)
    song_credits = parse_song_credits(after_badge)
    named = _song_title(after_badge, song_credits.title, song_credits.alt_titles)
    if named is None:
        return None
    title, version_tag, alt_titles = named

    notes_cell = _get_cell(row, col_map.get("notes", 2))
    notes_text, og_filenames, samples = _song_notes(row, col_map, notes_cell)

    producers = song_credits.producers or _opt_col(row, col_map, "producers_col")

    sources, source_listen = _song_sources(row, col_map.get("sources"), "links" in col_map)
    merged_links = _song_links(row, col_map, notes_cell, source_listen)
    avail_text, quality_text, streaming, rating = _song_availability(row, col_map)
    if _has_no_audio(avail_text, quality_text):
        merged_links = _move_unplayable_to_sources(merged_links, sources)
        _add_stray_sources(row, col_map, sources)

    version = SongVersion(
        name=title,
        version_tag=version_tag,
        badge=badge,
        featuring=song_credits.featuring,
        producers=producers,
        credited_artists=_opt_col(row, col_map, "credited_artists"),
        engineer=song_credits.engineer or _opt_col(row, col_map, "engineer"),
        collaboration=song_credits.collaboration,
        refs=song_credits.refs,
        director=song_credits.director,
        alt_titles=alt_titles,
        notes=notes_text,
        og_filename=og_filenames[0] if og_filenames else None,
        og_filenames=og_filenames,
        samples=samples,
        sources=sources,
        track_length=_opt_col(row, col_map, "track_length"),
        file_date=_opt_col(row, col_map, "file_date"),
        leak_date=_opt_col(row, col_map, "leak_date"),
        available_length=avail_text or None,
        quality=quality_text or None,
        streaming=streaming,
        rating=rating,
        links=merged_links,
        date_of_recording=_opt_col(row, col_map, "date_of_recording"),
        recording_location=_opt_col(row, col_map, "recording_location"),
        preview_date=_opt_col(row, col_map, "preview_date"),
        type=_opt_col(row, col_map, "type"),
    )
    return version if _has_song_data(version) or not unnamed else None


_NO_AUDIO_AVAILABILITY = frozenset({"rumored", "rumoured", "confirmed"})


def _has_no_audio(avail_text: str, quality_text: str) -> bool:
    return (
        avail_text.strip().lower() in _NO_AUDIO_AVAILABILITY
        or quality_text.strip().lower() == "not available"
    )


_IMAGE_EXT_RE = re.compile(r"\.(?:png|jpe?g|gif|webp|heic|bmp)(?:$|[?#])", re.I)


def _playable_no_audio(url: str) -> bool:
    stream = resolve_stream_url(url)
    return bool(stream) and not stream.startswith("https://imgur.gg/") and not _IMAGE_EXT_RE.search(url)


_PLACEHOLDER_BASE_NAMES = frozenset(
    {"???", "??", "?", "unknown", "untitled", "tba", "n/a", "multiple unknown"}
)
_UNKNOWN_LABEL_RE = re.compile(r"unknown\s+\[[^\]]+\]", re.IGNORECASE)


def _is_placeholder_name(name: str) -> bool:
    named = strip_leading_symbols(name).strip()
    if named.endswith(" -"):
        return True
    core = named.rpartition(" - ")[2].strip().rstrip("*").strip()
    if core.startswith("[") and core.endswith("]"):
        core = core[1:-1].strip()
    return (
        core.lower() in _PLACEHOLDER_BASE_NAMES
        or (bool(core) and not core.strip("?"))
        or bool(_UNKNOWN_LABEL_RE.fullmatch(core))
    )


def _sort_era_versions(era: Era) -> None:
    for section in era.sections:
        for song in section.songs:
            if len(song.versions) < 2:
                continue
            song.versions = [
                v
                for _, v in sorted(
                    enumerate(song.versions),
                    key=lambda pair: version_sort_key(pair[1].version_tag, pair[0]),
                )
            ]


_ENGINEER_ALT_RE = re.compile(r"eng(?:ineer)?\b\.?\s", re.IGNORECASE)


def _grouping_alts(version: SongVersion) -> list[str]:
    return [
        a for alt in version.alt_titles or []
        if (a := alt.strip()) and len(_song_match_key(a)) >= 3
        and not _CREDIT_PART_RE.match(a) and not _ENGINEER_ALT_RE.match(a) and not _is_placeholder_name(a)
    ]


def _add_placeholder_version(
    era: Era, version: SongVersion, base_key: str, song_index: dict[tuple[int, str], Song]
) -> None:
    alts = _grouping_alts(version)
    if not alts:
        era.sections[-1].songs.append(Song(base_name=base_key, versions=[version]))
        return
    real_keys = [(id(era), _song_match_key(a)) for a in alts]
    alt_keys = [(id(era), f"alt::{a.lower()}") for a in alts]
    song = next((song_index[k] for k in (*real_keys, *alt_keys) if k in song_index), None)
    if song is None:
        song = Song(base_name=base_key, song_key=real_keys[0][1], versions=[version])
        era.sections[-1].songs.append(song)
    else:
        song.versions.append(version)
    for k in (*real_keys, *alt_keys):
        song_index.setdefault(k, song)


def _producer_names(song: Song) -> set[str]:
    return {
        n.strip().lower()
        for v in song.versions for n in re.split(r"[,&;]", v.producers or "") if n.strip()
    }


_PREFIX_SEP_RE = re.compile(r"\s[-\u2010-\u2015]\s")


def _join_prefixed_songs(era: Era) -> None:
    songs = [s for sec in era.sections for s in sec.songs]
    by_key = {s.song_key: s for s in songs if s.song_key}
    for song in songs:
        head, sep, tail = song.song_key.partition(" - ")
        twin = by_key.get(tail) if sep and head else None
        if twin is None or twin is song or not twin.versions or not song.versions:
            continue
        if _producer_names(song) & _producer_names(twin):
            twin.versions.extend(song.versions)
            song.versions = []
            if _is_placeholder_name(twin.base_name):
                twin.base_name = _PREFIX_SEP_RE.split(song.base_name.strip(), maxsplit=1)[-1]
    for sec in era.sections:
        sec.songs = [s for s in sec.songs if s.versions]


_PAREN_ALIAS_RE = re.compile(r"\(([^()]+)\)\Z")
_VARIANT_WORD_RE = re.compile(r"\b(?:remix|bootleg|mix|edit|version|live|cover|flip|rework)\b", re.IGNORECASE)


def _unprefixed(key: str) -> str:
    return key.partition(" - ")[2] or key


def _join_aliased_songs(era: Era) -> None:
    songs = [s for sec in era.sections for s in sec.songs]
    by_key = {s.song_key: s for s in songs if s.song_key}
    by_alias = {_song_match_key(a): s for s in songs for v in s.versions for a in _grouping_alts(v)}
    found: dict[int, list[tuple[Song, Song, str, str]]] = {}
    for song in songs:
        base = song.base_name.strip()
        m = _PAREN_ALIAS_RE.search(base)
        alias_key = _song_match_key(m.group(1)) if m else ""
        target = by_key.get(alias_key) or by_alias.get(alias_key)
        if not m or not alias_key or target is None or target is song or not song.versions or not target.versions:
            continue
        if extract_version_tag(f"[{m.group(1).strip()}]")[0] or _VARIANT_WORD_RE.search(m.group(1)):
            continue
        head = base[:m.start()].strip()
        names = {target.song_key, *(_song_match_key(a) for v in target.versions for a in _grouping_alts(v))}
        names |= {_unprefixed(n) for n in names}
        if head and not _is_placeholder_name(head) and _unprefixed(_song_match_key(head)) not in names:
            continue
        found.setdefault(id(target), []).append((song, target, head, m.group(1).strip()))
    for group in found.values():
        heads = {_unprefixed(_song_match_key(head)) for _, _, head, _ in group}
        if len(heads) > 1:
            continue
        for song, target, head, alias in group:
            for v in song.versions:
                v.name = head or alias
                if head and alias not in v.alt_titles:
                    v.alt_titles.append(alias)
            target.versions.extend(song.versions)
            song.versions = []
    for sec in era.sections:
        sec.songs = [s for s in sec.songs if s.versions]


def _add_version_to_era(
    era: Era,
    version: SongVersion,
    song_index: dict[tuple[int, str], Song],
) -> None:
    if not era.sections:
        era.sections.append(Section())
    name_tag, base_name = extract_version_tag(version.name)
    base_key = base_name.strip()
    if _is_placeholder_name(base_key):
        _add_placeholder_version(era, version, base_key, song_index)
        return
    base_key = _identity_name(base_key, version.version_tag, name_tag)
    song_key = _song_match_key(base_key)
    key = (id(era), song_key or base_key)
    song = song_index.get(key)
    if song is not None:
        song.versions.append(version)
        if _is_placeholder_name(song.base_name):
            song.base_name = base_key
        return
    song = Song(base_name=base_key, song_key=song_key, versions=[version])
    era.sections[-1].songs.append(song)
    song_index[key] = song


_BADGE_BY_TAB_KIND = {
    "best_of": Badge.BEST,
    "worst_of": Badge.WORST,
    "special": Badge.SPECIAL,
    "grails": Badge.GRAIL,
    "wanted": Badge.WANTED,
}

_BADGE_BY_SECTION_LABEL = {
    "grails": Badge.GRAIL,
    "grail": Badge.GRAIL,
    "wanted": Badge.WANTED,
    "best of": Badge.BEST,
    "worst of": Badge.WORST,
    "special": Badge.SPECIAL,
    "notable": Badge.SPECIAL,
}


def _badge_for_entry(entry: MiscEntry, tab_default: Badge) -> Badge:
    badge, _ = extract_badge(entry.name)
    if badge is not None:
        return badge
    labelled = _BADGE_BY_SECTION_LABEL.get(entry.section.strip().lower())
    if labelled is not None:
        return labelled
    return tab_default


def _tag_parts(tag: str | None) -> frozenset[str]:
    return frozenset(p.strip().lower() for p in (tag or "").split(VERSION_TAG_JOIN) if p.strip())


def _version_key(version: SongVersion) -> str:
    name_tag, base = extract_version_tag(version.name)
    return _song_match_key(_identity_name(base, version.version_tag, name_tag))


def _badge_target(song: Song, entry_tag: str | None, entry_key: str = "") -> SongVersion:
    pool = [v for v in song.versions if entry_key and _version_key(v) == entry_key] or song.versions
    wanted = _tag_parts(entry_tag)
    if wanted:
        exact = next((v for v in pool if _tag_parts(v.version_tag) == wanted), None)
        found = exact or next((v for v in pool if wanted <= _tag_parts(v.version_tag)), None)
        if found is not None:
            return found
    return pool[0]


def _badge_song_index(artist: Artist) -> tuple[dict[tuple[str, str], Song], dict[str, list[Song]]]:
    by_era_and_name: dict[tuple[str, str], Song] = {}
    by_name: dict[str, list[Song]] = {}
    for era in artist.eras:
        era_key = _era_match_key(era.name)
        for song in (song for section in era.sections for song in section.songs):
            _, song_name = extract_badge(song.base_name)
            song_key = _song_match_key(song_name)
            if _is_placeholder_name(song_name) or not song_key:
                continue
            for key in dict.fromkeys([song_key, *(_version_key(v) for v in song.versions)]):
                if key:
                    by_era_and_name.setdefault((era_key, key), song)
                    by_name.setdefault(key, []).append(song)
    return by_era_and_name, by_name


def _badge_entry_target(
    entry: MiscEntry, by_era_and_name: dict[tuple[str, str], Song], by_name: dict[str, list[Song]]
) -> tuple[Song, str | None, str] | None:
    _, entry_name = extract_badge(entry.name)
    entry_tag, base_name = extract_version_tag(entry_name)
    song_key = _song_match_key(_identity_name(base_name, entry_tag))
    if not song_key:
        return None
    song = by_era_and_name.get((_era_match_key(entry.era_name), song_key))
    candidates = by_name.get(song_key, [])
    if song is None and len(candidates) == 1:
        song = candidates[0]
    if song is None or not song.versions or any(v.badge is not None for v in song.versions):
        return None
    return song, entry_tag, song_key


def apply_badge_tabs(
    artist: Artist, tabs: list[tuple[str, list[MiscEntry]]]
) -> int:
    if not any(_BADGE_BY_TAB_KIND.get(kind) for kind, _ in tabs):
        return 0
    by_era_and_name, by_name = _badge_song_index(artist)
    applied = 0
    for kind, entries in tabs:
        tab_default = _BADGE_BY_TAB_KIND.get(kind)
        for entry in entries if tab_default is not None else ():
            target = _badge_entry_target(entry, by_era_and_name, by_name)
            if target is not None:
                song, entry_tag, entry_key = target
                _badge_target(song, entry_tag, entry_key).badge = _badge_for_entry(entry, tab_default)
                applied += 1
    return applied


_MISC_COLUMN_ALIASES = {
    "era": "era",
    "rel. era": "era",
    "rec. era": "era",
    "name": "name",
    "title": "name",
    "notes": "notes",
    "length": "length",
    "media length": "length",
    "track length": "length",
    "full length": "length",
    "image / length": "length",
    "date": "date",
    "release date": "date",
    "leak date": "date",
    "type": "entry_type",
    "available": "available",
    "available length": "available",
    "currently available": "available",
    "quality": "quality",
    "streaming": "streaming",
    "links": "links",
    "link(s)": "links",
    "link": "links",
    "sources": "links",
    "main links": "links",
    "main link": "links",
    "streaming links": "links",
    "streaming link": "links",
    "download links": "links",
    "download link": "links",
    "alternate links": "alt_links",
    "alternate link": "alt_links",
    "alt links": "alt_links",
    "alt link": "alt_links",
    "alt. links": "alt_links",
    "alt. link": "alt_links",
    "mirror links": "alt_links",
    "mirror link": "alt_links",
    "availability": "available",
    "availablity": "available",
    "availablitity": "available",
    "available?": "available",
    "available type": "available",
    "released / unreleased": "available",
    "surface date": "date",
    "surfaced date": "date",
    "release / leak date": "date",
    "release/leak date": "date",
    "streaming?": "streaming",
    "on streaming?": "streaming",
    "lenght": "length",
    "track lenght": "length",
}

BADGE_SECTION_LABELS = frozenset({
    "grails", "grail", "wanted", "best of", "worst of", "special", "notable",
})

_MISC_ERA_STATS_RE = re.compile(
    r"(?<!\d)\d+\s+(?:Released|Unreleased|BTS|On\s+Streaming|Full|Snippet)", re.IGNORECASE  # NOSONAR(S8786)
)

# See docs/decisions.md::parser.py::_STATS_LIKE_ERA_RE
_STATS_LIKE_ERA_RE = re.compile(r"^\s*\d+\s+\S")


def _misc_header_key(text: str) -> str:
    key = text.strip()
    paren = key.find("(")
    if paren > 0:
        key = key[:paren]
    return re.sub(r"\s+", " ", key.strip().lower()).rstrip(":").strip()


_MAX_DATE_LEN = 40


def _looks_like_date(text: str | None) -> bool:
    if not text:
        return False
    stripped = text.strip()
    return len(stripped) <= _MAX_DATE_LEN and any(c.isdigit() for c in stripped)


def _looks_like_section_label(text: str) -> bool:
    return len(text) <= 40 and not text.startswith(("<", "-", "*")) and not text.endswith((".", ":"))


def _misc_header(rows: list[list[_Cell]]) -> tuple[int, dict[str, int]]:
    for idx, row in enumerate(rows[: _MAX_HEADER_SCAN_ROWS]):
        candidate: dict[str, int] = {}
        for c_idx, cell in enumerate(row):
            canonical = _MISC_COLUMN_ALIASES.get(_misc_header_key(cell.text))
            if canonical in ("links", "alt_links"):
                canonical = "links" if "links" not in candidate else f"alt_links.{c_idx}"
            if canonical and canonical not in candidate:
                candidate[canonical] = c_idx
        if "name" in candidate and ("era" in candidate or "links" in candidate or "date" in candidate):
            return idx, candidate
    return -1, {}


def _misc_cell_text(row: list[_Cell], col_map: dict[str, int], field: str) -> str:
    idx = col_map.get(field, -1)
    if idx < 0 or idx >= len(row):
        return ""
    return row[idx].text.strip()


def _misc_known_eras(
    rows: list[list[_Cell]], header_idx: int, col_map: dict[str, int], artist_eras: Iterable[str]
) -> set[str]:
    known: set[str] = {k for k in map(_era_match_key, artist_eras) if k}
    era_col = col_map.get("era", -1)
    if era_col < 0:
        return known
    for row in rows[header_idx + 1:]:
        if era_col < len(row):
            key = _era_match_key(row[era_col].text.split("\n")[0].strip())
            if key:
                known.add(key)
    return known


def _misc_links(row: list[_Cell], col_map: dict[str, int]) -> list[str]:
    out: list[str] = []
    for field, idx in sorted(col_map.items(), key=lambda kv: kv[1]):
        if field.startswith(("links", "alt_links")) and idx < len(row):
            out += [u for u in _cell_links(row[idx]) if u not in out]
    return out


def _misc_optional(field: str, val: str) -> str | None:
    if field == "date" and not _looks_like_date(val):
        return None
    if field == "length" and not (_looks_like_date(val) or (val and len(val) <= 5)):
        return None
    return val or None


_MAX_AVAILABLE_LEN = 60
_BANNER_AVAILABLE_RE = re.compile(r"^\(\s*(?:\d|[a-z]{3,9}\.?\s+\d)", re.IGNORECASE)
_AVAILABILITY_WORD_RE = re.compile(
    r"\b(?:full|snippets?|og|partial|unavailable|available|confirmed|rumou?red|n/?a|released|"
    r"unreleased|leaked|self-bounce|yes|no|lq|hq|cdq|tagged|preview|stream\w*)\b", re.IGNORECASE
)


def _is_availability(val: str, has_other_data: bool) -> bool:
    if len(val) > _MAX_AVAILABLE_LEN or val.startswith("http") or _BANNER_AVAILABLE_RE.match(val):
        return False
    return has_other_data or bool(_AVAILABILITY_WORD_RE.search(val))


class _MiscWalk:

    def __init__(self, kind: str, col_map: dict[str, int], known_eras: set[str], era_art: dict[str, str] | None = None):
        self.kind = kind
        self.era_art = era_art
        self.col_map = col_map
        self.known_eras = known_eras
        self.is_badge_tab = kind in _BADGE_BY_TAB_KIND
        self.entries: list[MiscEntry] = []
        self.current_era = ""
        self.current_section = ""

    def _text(self, row: list[_Cell], field: str) -> str:
        return _misc_cell_text(row, self.col_map, field)

    def _header_era(self, row: list[_Cell], era: str) -> None:
        self._set_era(era)
        if self.era_art is not None and era and not self.era_art.get(era):
            self.era_art[era] = next((url for cell in row for url in cell.images), "")

    def _set_era(self, era: str) -> None:
        if era != self.current_era and not self.is_badge_tab:
            self.current_section = ""
        self.current_era = era

    def row(self, row: list[_Cell]) -> None:
        if all(not c.text.strip() for c in row) or self._badge_separator(row):
            return
        era_text = self._text(row, "era")
        name = self._text(row, "name")
        if era_text and _MISC_ERA_STATS_RE.search(era_text):
            if name:
                self._header_era(row, name.split("\n")[0].strip())
            return
        if name:
            self._named_row(row, era_text, name)

    def _badge_separator(self, row: list[_Cell]) -> bool:
        if not self.is_badge_tab:
            return False
        lone = [c.text.strip() for c in row if c.text.strip()]
        if len(lone) != 1:
            return False
        _, label = extract_badge(lone[0])
        if label.lower() not in BADGE_SECTION_LABELS:
            return False
        self.current_section = label
        return True

    def _named_row(self, row: list[_Cell], era_text: str, name: str) -> None:
        first_line = name.split("\n")[0].strip()
        name_key = _era_match_key(first_line)
        era_key = _era_match_key(era_text.split("\n")[0].strip()) if era_text else ""
        if era_text:
            self._set_era(era_text.split("\n")[0].strip())
        entry = self._entry(row, first_line)
        has_track_data = any((
            entry.date, entry.length,
            entry.available, entry.quality, entry.links,
        )) or entry.streaming is not None
        stats_era = bool(_STATS_LIKE_ERA_RE.match(era_text))
        if (
            name_key and name_key in self.known_eras and name_key != era_key
            and (stats_era or (not era_text and not has_track_data))
        ):
            self._header_era(row, first_line)
            return
        if not has_track_data and (
            (not entry.notes and not entry.entry_type) or first_line.lower() in SECTION_SEPARATORS
        ):
            if not self.is_badge_tab and _looks_like_section_label(first_line):
                self.current_section = first_line
            return
        self.entries.append(entry)

    def _entry(self, row: list[_Cell], first_line: str) -> MiscEntry:
        def opt(field: str) -> str | None:
            return _misc_optional(field, self._text(row, field))

        date, length, quality = opt("date"), opt("length"), opt("quality")
        streaming = {"yes": True, "no": False}.get(self._text(row, "streaming").lower())
        links = _misc_links(row, self.col_map)
        notes, available = opt("notes"), opt("available")
        other_data = bool(date or length or quality or links or streaming is not None)
        if available and not _is_availability(available, other_data):
            notes = (notes or available) if other_data else notes
            available = None
        return MiscEntry(
            era_name=self.current_era,
            row_index=len(self.entries),
            section=self.current_section,
            name=first_line,
            notes=notes,
            entry_type=opt("entry_type"),
            date=date,
            length=length,
            available=available,
            quality=quality,
            streaming=streaming,
            links=links,
            source_tab=self.kind,
        )


def parse_misc_tab(
    html: str | list[list[_Cell]], kind: str, artist_eras: Iterable[str] = (),
    era_art: dict[str, str] | None = None,
) -> list[MiscEntry]:
    rows = extract_table(html) if isinstance(html, str) else html
    if not rows:
        return []
    header_idx, col_map = _misc_header(rows)
    if header_idx < 0:
        return []
    walk = _MiscWalk(kind, col_map, _misc_known_eras(rows, header_idx, col_map, artist_eras), era_art)
    for row in rows[header_idx + 1:]:
        walk.row(row)
    return walk.entries


_ART_ERA_HEADERS = frozenset({"era", "album", "project", "era/project"})
_ART_TYPE_HEADERS = ("project type", "type", "image type", "category", "art type")


class ArtMap(dict):

    __slots__ = ("synthetic",)

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.synthetic: set[str] = set()


def _art_header_columns(row: list[_Cell]) -> tuple[int | None, int | None]:
    era_idx = type_idx = None
    type_rank = len(_ART_TYPE_HEADERS)
    for c_idx, cell in enumerate(row):
        key = re.sub(r"\s+", " ", cell.text.strip().lower()).rstrip(":").strip()
        if era_idx is None and key in _ART_ERA_HEADERS:
            era_idx = c_idx
        rank = _ART_TYPE_HEADERS.index(key) if key in _ART_TYPE_HEADERS else type_rank
        if rank < type_rank:
            type_rank, type_idx = rank, c_idx
    return era_idx, type_idx


def _art_tab_columns(rows: list[list[_Cell]]) -> tuple[int | None, int | None, int]:
    for idx, row in enumerate(rows[:5]):
        if any(cell.images for cell in row):
            break
        era_idx, type_idx = _art_header_columns(row)
        if era_idx is not None or type_idx is not None:
            return era_idx, type_idx, idx + 1
    start = 1 if rows and not any(cell.images for cell in rows[0]) else 0
    return None, None, start


class _ArtCollector:

    def __init__(self, era_idx: int | None, type_idx: int | None):
        self.era_idx = era_idx
        self.type_idx = type_idx
        self.era_info: dict[str, dict[str, str | None]] = {}
        self.base_keys: dict[str, str] = {}
        self.last_era_name = ""

    def _era_name(self, row: list[_Cell]) -> str:
        if self.era_idx is not None:
            return _get_cell_text(row, self.era_idx).strip() or self.last_era_name
        return next((cell.text.strip() for cell in row if cell.text.strip()), "")

    def add(self, row: list[_Cell]) -> None:
        img_url = next((cell.images[0] for cell in row if cell.images), None)
        era_name = self._era_name(row) if img_url else ""
        if not era_name:
            return
        self.last_era_name = era_name
        key = _era_match_key(era_name, keep_discriminators=True)
        if not key:
            return
        self.base_keys.setdefault(_era_match_key(era_name), key)
        info = self.era_info.setdefault(key, {"cover": None, "first": None})
        if info["first"] is None:
            info["first"] = img_url
        if self.type_idx is not None:
            cover_text = _get_cell_text(row, self.type_idx)
        else:
            cover_text = " ".join(c.text.strip() for c in row if c.text.strip())
        if info["cover"] is None and _COVER_RE.search(cover_text):
            info["cover"] = img_url

    def result(self, source_url: str | None) -> "ArtMap":
        result = ArtMap()
        for key, info in self.era_info.items():
            chosen = info["cover"] or info["first"]
            if chosen and source_url:
                chosen = _resolve_art_url(chosen, source_url)
            if chosen:
                result[key] = chosen
        for base, versioned in self.base_keys.items():
            if base not in result and versioned in result:
                result[base] = result[versioned]
                result.synthetic.add(base)
        return result


def parse_art_tab(html: str, source_url: str | None = None) -> dict[str, str]:
    rows = extract_table(html)
    if not rows:
        return {}
    era_idx, type_idx, start = _art_tab_columns(rows)
    collector = _ArtCollector(era_idx, type_idx)
    for row in rows[start:]:
        if row:
            collector.add(row)
    return collector.result(source_url)


def art_tab_candidates(artist: Artist, art_map: dict[str, str]) -> dict[str, str]:
    candidates = {}
    for era in artist.eras:
        url = _era_art_candidate(era, art_map) if era.art_url else None
        if url and url != era.art_url:
            candidates[era.name] = url
    return candidates


def _era_art_candidate(era: Era, art_map: dict[str, str]) -> str | None:
    synthetic = getattr(art_map, "synthetic", frozenset())
    for name in (era.name, *era.alt_names):
        exact = _era_match_key(name, keep_discriminators=True)
        if exact and exact in art_map:
            return art_map[exact]
        stripped = _era_match_key(name)
        if not stripped or stripped not in art_map:
            continue
        if stripped in synthetic and VERSION_TAG_PATTERN.search(name):
            continue
        return art_map[stripped]
    return None


def parse_file(path: Path | str, artist_name: str) -> Artist:
    path = Path(path)
    try:
        html_content = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        html_content = path.read_text(encoding="cp1252", errors="replace")
    return parse_sheet(html_content, artist_name)


def _parse_csv_flag(value: str | None) -> bool | None:
    if value == "1":
        return True
    if value == "0":
        return False
    return None


def parse_artistgrid_csv(csv_text: str) -> list[TrackerEntry]:
    entries: list[TrackerEntry] = []
    for row in csv.DictReader(io.StringIO(csv_text, newline="")):
        name = (row.get("name") or "").strip()
        raw_url = (row.get("url") or "").strip()
        if not name or not raw_url:
            continue
        if re.match(r"https?://", raw_url, re.IGNORECASE):
            url = raw_url
        elif "." in raw_url:
            url = f"https://{raw_url}/"
        else:
            url = f"https://docs.google.com/spreadsheets/d/{raw_url}/edit"
        entries.append(TrackerEntry(
            name=name,
            url=url,
            credit=(row.get("credit") or "").strip() or None,
            best=(row.get("best") or "").strip().lower() == "true",
            up_to_date=_parse_csv_flag(row.get("updated")),
            working_links=_parse_csv_flag(row.get("links_work")),
        ))
    entries.sort(key=lambda e: (not e.best, e.name.lower()))
    return entries
