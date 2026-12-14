from __future__ import annotations

from tests.quality.invariants import check_row_accounting

from collections import Counter
from dataclasses import dataclass

import re

from leaksheet.models import Artist
from leaksheet.parser import _PLACEHOLDER_BASE_NAMES
from leaksheet.streaming import resolve_stream_url

_PLACEHOLDER_ERA_RE = re.compile(
    r"^(tba|tbd|n/?a|unknown(\s+eras?)?|ongoing|misc(ellaneous)?|other"
    r"|album name \d+|era name( \d+)?|placeholder|template.*)$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Thresholds:

    max_skipped_ratio: float = 0.02
    max_fuzzy_ratio: float = 0.25


DEFAULT = Thresholds()

LIVE = Thresholds(max_skipped_ratio=0.15, max_fuzzy_ratio=0.40)


def iter_songs(artist: Artist):
    for era in artist.eras:
        for song in era.songs:
            yield era, song


def is_streamable(url: str) -> bool:
    return resolve_stream_url(url) is not None


MIN_LINKED_RATIO = 0.05
_MIN_VERSIONS_FOR_LINK_CHECK = 20


def _link_column_violations(artist: Artist) -> list[str]:
    versions = [ver for _, song in iter_songs(artist) for ver in song.versions]
    if len(versions) < _MIN_VERSIONS_FOR_LINK_CHECK:
        return []
    linked = sum(1 for ver in versions if ver.links)
    if linked / len(versions) >= MIN_LINKED_RATIO:
        return []
    return [f"no listen links: {linked}/{len(versions)} versions"]


def health_violations(
    artist: Artist,
    *,
    thresholds: Thresholds = DEFAULT,
    allow_empty_eras: frozenset[str] = frozenset(),
    include_advisory: bool = True,
    lenient_placeholder_eras: bool = False,
) -> list[str]:
    v: list[str] = []
    md = artist.parse_metadata

    if not artist.eras:
        v.append("no eras parsed")
    if artist.total_songs == 0:
        v.append("no songs parsed")
    v.extend(_link_column_violations(artist))
    if md is None:
        v.append("no parse_metadata present")
        return v

    v.extend(check_row_accounting(artist))

    if md.total_rows > 0:
        skip_ratio = md.skipped_rows / md.total_rows
        if skip_ratio > thresholds.max_skipped_ratio:
            v.append(
                f"skipped ratio {skip_ratio:.1%} > {thresholds.max_skipped_ratio:.0%} "
                f"({md.skipped_rows}/{md.total_rows}); e.g. {md.unmatched_rows[:3]}"
            )
    if include_advisory and md.song_rows > 0:
        fuzzy_ratio = md.fuzzy_matched_rows / md.song_rows
        if fuzzy_ratio > thresholds.max_fuzzy_ratio:
            v.append(
                f"fuzzy-match ratio {fuzzy_ratio:.1%} > {thresholds.max_fuzzy_ratio:.0%} "
                f"({md.fuzzy_matched_rows}/{md.song_rows})"
            )

    if include_advisory and md.dropped_columns:
        v.append(f"unmapped header columns dropping data: {md.dropped_columns}")

    def _excused(name: str) -> bool:
        stripped = name.strip()
        if stripped.lower() in allow_empty_eras:
            return True
        return lenient_placeholder_eras and bool(_PLACEHOLDER_ERA_RE.match(stripped))

    starved = [
        e.name for e in artist.eras
        if e.song_count == 0 and e.stats is not None and e.stats.total > 0
        and not _excused(e.name)
    ]
    if starved:
        v.append(f"eras whose stats claim songs but parsed 0: {starved}")

    if include_advisory:
        empty = [
            e.name for e in artist.eras
            if e.song_count == 0 and not e.description and not (e.timeline or [])
            and e.name.strip().lower() not in allow_empty_eras
        ]
        if empty:
            v.append(f"empty eras (recognized header, lost content): {empty}")

        counts = Counter(e.name.strip().lower() for e in artist.eras if e.name.strip())
        dupes = [k for k, c in counts.items() if c > 1]
        if dupes:
            v.append(f"duplicate era names: {dupes}")

    wrongly_grouped = [
        (era.name, song.base_name, len(song.versions))
        for era, song in iter_songs(artist)
        if song.base_name.lower() in _PLACEHOLDER_BASE_NAMES
        and len(song.versions) > 1
        and any(not (ver.alt_titles or []) for ver in song.versions)
    ]
    if wrongly_grouped:
        v.append(f"placeholder songs wrongly grouped: {wrongly_grouped}")

    return v


def assert_healthy(artist: Artist, **kwargs) -> None:
    violations = health_violations(artist, **kwargs)
    assert not violations, (
        f"parse-health violations for {artist.name!r}:\n  - "
        + "\n  - ".join(violations)
    )


def live_violations(artist: Artist, *, allow_empty_eras: frozenset[str] = frozenset()) -> list[str]:
    return health_violations(
        artist,
        thresholds=LIVE,
        allow_empty_eras=allow_empty_eras,
        include_advisory=False,
        lenient_placeholder_eras=True,
    )
