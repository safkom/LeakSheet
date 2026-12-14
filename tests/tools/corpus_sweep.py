from __future__ import annotations

import argparse
import collections
import glob
import json
import logging
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from leaksheet.parser import (
    _FOOTER_KEYWORDS_RE,
    era_stats_match,
    extract_table,
    parse_sheet,
)

VERSION_FIELDS = (
    "version_tag", "badge", "featuring", "producers", "credited_artists",
    "notes", "og_filename", "track_length", "file_date", "leak_date",
    "available_length", "quality", "streaming", "rating", "date_of_recording",
    "type", "samples", "sources", "links", "alt_titles",
)

_STATS_LINE_RE = re.compile(r"^\s*(\d+)\s+([A-Za-z][A-Za-z()/ .\-]{1,40})\s*$")

_JUNK_NAME_RES = (
    re.compile(r"^https?://", re.IGNORECASE),
    re.compile(r"^#(REF|N/A|VALUE|DIV/0|NAME|NULL|NUM|ERROR)", re.IGNORECASE),
)

_HEADER_LEAK_VALUES = frozenset({
    "track length", "length of the song", "duration", "track duration",
})
_SHEETS_EPOCH_ZERO = "dec 30, 1899"

_TIME_RE = re.compile(r"^\d{1,3}:[0-5?]\d(:[0-5]\d)?$")
_UNKNOWN_TIME = re.compile(
    r"^(n/?a|\?+:?\?*|-|—|\.|x|tba|tbd|unknown|info needed)$", re.IGNORECASE
)
_DURATION_ANNOTATION = re.compile(r"^[~>< ]+|[*+ ]+$")


def _duration_core(value: str) -> str:
    return _DURATION_ANNOTATION.sub("", value.split("\n")[0].strip())


_STAR_RE = re.compile(r"[⭐★☆️]")


@dataclass
class Totals:
    tabs: int = 0
    tabs_failed: int = 0
    eras: int = 0
    eras_with_art: int = 0
    eras_zero_song: int = 0
    eras_starved: int = 0
    songs: int = 0
    versions: int = 0
    rows: int = 0
    rows_skipped: int = 0
    rows_fuzzy: int = 0
    art_relative: int = 0
    unmatched_stats_headers: int = 0
    tabs_with_unmatched_stats: int = 0
    junk_song_names: int = 0
    bad_track_length: int = 0
    header_rows_as_songs: int = 0
    bad_rating: int = 0
    stars_left_in_availability: int = 0
    era_stats_shortfall: int = 0
    field_hits: collections.Counter = field(default_factory=collections.Counter)
    art_hosts: collections.Counter = field(default_factory=collections.Counter)
    dropped_columns: collections.Counter = field(default_factory=collections.Counter)
    duplicate_columns: collections.Counter = field(default_factory=collections.Counter)
    unmatched_stat_labels: collections.Counter = field(default_factory=collections.Counter)
    detail: dict = field(default_factory=dict)


def _count_unmatched_stats_headers(rows) -> tuple[int, collections.Counter]:
    misses = 0
    labels: collections.Counter = collections.Counter()
    for row in rows:
        if not row:
            continue
        cell = row[0].text.strip()
        if not cell or "\n" not in cell:
            continue
        lines = [ln for ln in cell.split("\n") if ln.strip()]
        matches = [_STATS_LINE_RE.match(ln) for ln in lines]
        hits = sum(1 for m in matches if m)
        if hits < max(2, len(lines) - 1):
            continue
        if era_stats_match(cell):
            continue
        if _FOOTER_KEYWORDS_RE.search(cell.lower()):
            continue
        misses += 1
        for m in matches:
            if m:
                labels[m.group(2).strip()] += 1
    return misses, labels


def sweep_tab(html: str, title: str, t: Totals, url: str = "") -> None:
    rows = extract_table(html)
    artist = parse_sheet(html, title, url or None)
    t.detail[url or title] = {
        "title": title,
        "eras": len(artist.eras),
        "eras_with_art": sum(1 for e in artist.eras if e.art_url),
        "songs": artist.total_songs,
        "leak_dates": sum(1 for e in artist.eras for s in e.sections for so in s.songs
                          for v in so.versions if v.leak_date),
    }

    t.tabs += 1
    misses, labels = _count_unmatched_stats_headers(rows)
    if misses:
        t.tabs_with_unmatched_stats += 1
        t.unmatched_stats_headers += misses
        t.unmatched_stat_labels.update(labels)

    md = artist.parse_metadata
    if md is not None:
        t.rows += md.total_rows
        t.rows_skipped += md.skipped_rows
        t.rows_fuzzy += md.fuzzy_matched_rows
        t.dropped_columns.update(md.dropped_columns)
        t.duplicate_columns.update(md.duplicate_columns)

    for era in artist.eras:
        t.eras += 1
        if era.art_url:
            t.eras_with_art += 1
            host = urlparse(era.art_url).netloc
            t.art_hosts[host or "<relative>"] += 1
            if not host:
                t.art_relative += 1

        era_songs = sum(len(s.songs) for s in era.sections)
        era_versions = sum(len(so.versions) for s in era.sections for so in s.songs)
        claimed = era.stats.total if era.stats else 0
        if not era_songs:
            t.eras_zero_song += 1
            if claimed:
                t.eras_starved += 1
        if claimed and era_versions < claimed:
            t.era_stats_shortfall += claimed - era_versions

        for section in era.sections:
            for song in section.songs:
                t.songs += 1
                if any(r.match(song.base_name) for r in _JUNK_NAME_RES):
                    t.junk_song_names += 1
                for v in song.versions:
                    t.versions += 1
                    for f in VERSION_FIELDS:
                        val = getattr(v, f, None)
                        if val not in (None, "", [], False):
                            t.field_hits[f] += 1
                    if v.track_length:
                        tl = v.track_length.strip()
                        low = tl.lower()
                        if low in _HEADER_LEAK_VALUES or low == _SHEETS_EPOCH_ZERO:
                            t.header_rows_as_songs += 1
                        else:
                            core = _duration_core(tl)
                            if not _TIME_RE.match(core) and not _UNKNOWN_TIME.match(core):
                                t.bad_track_length += 1
                    if v.rating is not None and not 1 <= v.rating <= 5:
                        t.bad_rating += 1
                    if v.available_length and _STAR_RE.search(v.available_length):
                        t.stars_left_in_availability += 1


_SHEET_ID_RE = re.compile(r"/spreadsheets/d/([A-Za-z0-9_-]+)")


def _sheet_id(url: str) -> str:
    m = _SHEET_ID_RE.search(url or "")
    if m:
        return m.group(1)
    return urlparse(url or "").netloc or "<unknown>"


def _load(path: str) -> tuple[str, str, str]:
    meta_path = path.replace(".html", ".meta.json")
    title, url = "?", ""
    if os.path.exists(meta_path):
        try:
            meta = json.load(open(meta_path))
            title, url = meta.get("title", "?"), meta.get("url", "")
        except (OSError, ValueError):
            pass
    return open(path, encoding="utf-8", errors="replace").read(), title, url


def collect(
    corpus: str, limit: int, min_size: int, max_size: int, *, per_sheet: bool = True
) -> Totals:
    t = Totals()
    files = sorted(
        h for h in glob.glob(os.path.join(corpus, "*.html"))
        if min_size < os.path.getsize(h) < max_size
    )

    if per_sheet:
        by_sheet: dict[str, list[str]] = {}
        for path in files:
            try:
                _, _, url = _load(path)
            except OSError:
                t.tabs_failed += 1
                continue
            by_sheet.setdefault(_sheet_id(url), []).append(path)
        keys = sorted(by_sheet)[:limit] if limit else sorted(by_sheet)

        selected = []
        for key in keys:
            best: tuple[tuple[int, int, int], str, str] | None = None
            for path in by_sheet[key]:
                try:
                    html, title, _url = _load(path)
                    artist = parse_sheet(html, title, _url or None)
                except Exception:
                    t.tabs_failed += 1
                    continue
                score = (1 if artist.total_songs else 0, artist.total_songs, len(artist.eras))
                if best is None or score > best[0]:
                    best = (score, html, title, _url)
            if best is not None:
                selected.append((best[1], best[2], best[3]))
    else:
        selected = []
        for path in (files[:limit] if limit else files):
            try:
                html, title, _url = _load(path)
            except OSError:
                t.tabs_failed += 1
                continue
            selected.append((html, title, _url))

    for html, title, url in selected:
        try:
            sweep_tab(html, title, t, url)
        except Exception:
            t.tabs_failed += 1
    return t


def to_metrics(t: Totals) -> dict[str, Any]:
    pct = lambda n, d: round(100.0 * n / d, 2) if d else 0.0  # noqa: E731
    m: dict[str, Any] = {
        "tabs": t.tabs,
        "eras": t.eras,
        "songs": t.songs,
        "versions": t.versions,
        "pct_era_art": pct(t.eras_with_art, t.eras),
        "pct_era_zero_song": pct(t.eras_zero_song, t.eras),
        "defect_eras_starved": t.eras_starved,
        "pct_rows_skipped": pct(t.rows_skipped, t.rows),
        "defect_tabs_failed": t.tabs_failed,
        "defect_unmatched_stats_headers": t.unmatched_stats_headers,
        "defect_tabs_with_unmatched_stats": t.tabs_with_unmatched_stats,
        "defect_art_relative": t.art_relative,
        "defect_junk_song_names": t.junk_song_names,
        "defect_bad_track_length": t.bad_track_length,
        "defect_header_rows_as_songs": t.header_rows_as_songs,
        "defect_bad_rating": t.bad_rating,
        "defect_stars_in_availability": t.stars_left_in_availability,
        "defect_era_stats_shortfall": t.era_stats_shortfall,
    }
    for f in VERSION_FIELDS:
        m[f"pct_field_{f}"] = pct(t.field_hits[f], t.versions)
    return m


_LOWER_IS_BETTER = frozenset({"pct_rows_skipped"})

_INFORMATIONAL = frozenset({"tabs", "eras", "songs", "versions", "pct_era_zero_song"})


def compare(now: dict[str, Any], base: dict[str, Any]) -> int:
    regressions = 0
    print(f"{'metric':40s} {'baseline':>12s} {'now':>12s} {'delta':>12s}")
    print("-" * 80)
    for key in now:
        if key not in base:
            continue
        a, b = base[key], now[key]
        if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
            continue
        delta = round(b - a, 2)
        if key in _INFORMATIONAL:
            worse = False
        elif key.startswith("defect_") or key in _LOWER_IS_BETTER:
            worse = delta > 0
        else:
            worse = delta < 0
        flag = "  REGRESSION" if worse and delta else ""
        if worse and delta:
            regressions += 1
        if delta or flag:
            print(f"{key:40s} {a:>12} {b:>12} {delta:>+12}{flag}")
    print("-" * 80)
    print(f"{regressions} regression(s)")
    return regressions


def report(t: Totals) -> None:
    m = to_metrics(t)
    print(f"corpus: {t.tabs} tabs parsed, {t.tabs_failed} failed")
    print(f"  eras={t.eras} songs={t.songs} versions={t.versions} rows={t.rows}")
    print()
    print("coverage:")
    for k in ("pct_era_art", "pct_era_zero_song", "pct_rows_skipped"):
        print(f"  {k:34s} {m[k]:7.2f}%")
    print()
    print("defects:")
    for k, v in m.items():
        if k.startswith("defect_"):
            print(f"  {k:34s} {v:7d}")
    print()
    print("field coverage:")
    for f in VERSION_FIELDS:
        print(f"  {f:22s} {t.field_hits[f]:8d}  {m[f'pct_field_{f}']:6.2f}%")
    if t.unmatched_stat_labels:
        print()
        print("unrecognised era-stat labels (top 25):")
        for k, v in t.unmatched_stat_labels.most_common(25):
            print(f"  {v:6d}  {k}")
    if t.dropped_columns:
        print()
        print("unmapped columns — alias gaps (top 25):")
        for k, v in t.dropped_columns.most_common(25):
            print(f"  {v:6d}  {k}")
    if t.duplicate_columns:
        print()
        print("duplicate columns — a claimed field's second column (top 15):")
        for k, v in t.duplicate_columns.most_common(15):
            print(f"  {v:6d}  {k}")
    if t.art_hosts:
        print()
        print("art hosts:", dict(t.art_hosts.most_common(8)))


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Aggregate parser-quality sweep over a corpus of captured tracker HTML (never committed).",
        epilog=(
            "  uv run python -m tests.tools.corpus_sweep --report\n"
            "  uv run python -m tests.tools.corpus_sweep --out before.json\n"
            "  uv run python -m tests.tools.corpus_sweep --baseline before.json"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--corpus", default=".cache", help="directory of captured *.html")
    ap.add_argument("--limit", type=int, default=0, help="max tabs (0 = all)")
    ap.add_argument("--min-size", type=int, default=20_000)
    ap.add_argument("--max-size", type=int, default=16_000_000)
    ap.add_argument("--out", help="write metrics JSON here")
    ap.add_argument(
        "--detail",
        help="write per-workbook JSON keyed by tab URL here. "
             "Aggregates hide which tracker moved; diffing two detail files "
             "shows whether a ratio shifted because trackers got worse or "
             "because more eras were discovered.",
    )
    ap.add_argument("--baseline", help="compare against this metrics JSON")
    ap.add_argument("--report", action="store_true", help="print the full report")
    ap.add_argument(
        "--all-tabs", action="store_true",
        help="sweep every cached tab instead of one main tab per workbook "
             "(debugging; ratios are not comparable to the default mode)",
    )
    args = ap.parse_args()

    logging.disable(logging.CRITICAL)

    if not os.path.isdir(args.corpus):
        print(f"corpus not found: {args.corpus}", file=sys.stderr)
        return 2

    t = collect(
        args.corpus, args.limit, args.min_size, args.max_size,
        per_sheet=not args.all_tabs,
    )
    metrics = to_metrics(t)

    if args.report or not (args.out or args.baseline):
        report(t)
    if args.detail:
        with open(args.detail, "w") as fh:
            json.dump(t.detail, fh, indent=2, sort_keys=True)
        print(f"wrote {args.detail}")
    if args.out:
        with open(args.out, "w") as fh:
            json.dump(metrics, fh, indent=2, sort_keys=True)
        print(f"wrote {args.out}")
    if args.baseline:
        with open(args.baseline) as fh:
            base = json.load(fh)
        return 1 if compare(metrics, base) else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
