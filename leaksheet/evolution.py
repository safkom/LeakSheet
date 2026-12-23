from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Iterable, Iterator

from leaksheet.models import Artist, Song
from leaksheet.parser import is_placeholder_name, song_match_key

MAX_VERSION_NUMBER = 999
MAX_SONGS_PER_TITLE = 100

_NUMBER_RE = re.compile(r"V(\d{1,3})(?!\d)(?:\s?-\s?V?(\d{1,3})(?!\d))?")
_KIND_RE = re.compile(r"\b(remix|live|acapella|a cappella|instrumental|mashup|freestyle|cover)\b", re.IGNORECASE)
_NOT_THE_SAME_SONG_RE = re.compile(
    r"\b(?:not|un)[- ]?related\b[^.\n]{0,80}\bsame\b[^.\n]{0,20}\b(?:name|title)\b", re.IGNORECASE
)
_UNKNOWN_TITLE_RE = re.compile(r"\W{0,3}unknown\b", re.IGNORECASE)
_COLLABORATION_RE = re.compile(r"\sx\s", re.IGNORECASE)


@dataclass(eq=False)
class _Entry:
    song: Song
    era: int
    position: int
    numbers: frozenset[int]
    titles: set[str]
    alt_titles: set[str]
    kinds: frozenset[str]
    disowned: bool
    group: _Group = field(init=False)

    def __post_init__(self) -> None:
        self.group = _Group([self], set(self.numbers))


@dataclass(eq=False)
class _Group:
    members: list[_Entry]
    numbers: set[int]

    def accepts(self, other: _Group) -> bool:
        return self is not other and self.numbers.isdisjoint(other.numbers) and not self._disowns(other)

    def _disowns(self, other: _Group) -> bool:
        return any(
            (mine.disowned or theirs.disowned) and not mine.titles.isdisjoint(theirs.titles)
            for mine in self.members
            for theirs in other.members
        )

    def continues_or_fills(self, other: _Group) -> bool:
        small, big = sorted((self, other), key=lambda g: len(g.numbers))
        return max(small.numbers) <= max(big.numbers) + 1

    def absorb(self, other: _Group) -> None:
        self.members += other.members
        self.numbers |= other.numbers
        for entry in other.members:
            entry.group = self


def link_evolutions(artist: Artist) -> None:
    entries = list(_entries(artist))
    by_title: dict[str, list[_Entry]] = defaultdict(list)
    for entry in entries:
        for title in entry.titles:
            by_title[title].append(entry)
    _join_by_number(entries, by_title)
    _join_unnumbered(entries)
    shared = [e for e in entries if len(e.group.members) > 1 or any(len(by_title[t]) > 1 for t in e.titles)]
    evolutions = list(dict.fromkeys(e.group for e in shared))

    for era in artist.eras:
        for song in era.songs:
            song.evolution, song.evolution_order = None, []
    for number, group in enumerate(evolutions):
        place = 0
        for entry in sorted(group.members, key=lambda e: e.position):
            entry.song.evolution = number
            entry.song.evolution_order = list(range(place, place + len(entry.song.versions)))
            place += len(entry.song.versions)


def _entries(artist: Artist) -> Iterator[_Entry]:
    songs = ((era_index, song) for era_index, era in enumerate(artist.eras) for song in era.songs)
    for position, (era_index, song) in enumerate(songs):
        name = song.base_name
        if is_placeholder_name(name) or _UNKNOWN_TITLE_RE.match(name):
            continue
        titles = _keys([name, *(v.name for v in song.versions)])
        alts = [*(a for v in song.versions for a in v.alt_titles), *_collaboration_sides(name)]
        yield _Entry(
            song=song,
            era=era_index,
            position=position,
            numbers=frozenset(n for v in song.versions for n in _numbers(v.version_tag)),
            titles=titles | {t.partition(" - ")[2] for t in titles if " - " in t},
            alt_titles=_keys(a for a in alts if len(a) > 2),
            kinds=frozenset(k.lower() for k in _KIND_RE.findall(name)),
            disowned=any(_NOT_THE_SAME_SONG_RE.search(v.notes or "") for v in song.versions),
        )


def _keys(names: Iterable[str]) -> set[str]:
    return {song_match_key(n) for n in names if not is_placeholder_name(n)} - {""}


def _collaboration_sides(name: str) -> list[str]:
    sides = _COLLABORATION_RE.split(name)
    return sides if len(sides) > 1 else []


def _numbers(tag: str | None) -> Iterator[int]:
    for start, end in _NUMBER_RE.findall(tag or ""):
        yield from range(int(start), max(int(start), int(end or 0)) + 1)


def _join_by_number(entries: list[_Entry], by_title: dict[str, list[_Entry]]) -> None:
    one_sided, two_sided = [], []
    for low, high, mutual in _candidates(entries, by_title):
        gap = abs(max(low.numbers) - min(high.numbers))
        link = (low.era > high.era, gap, *sorted((low.position, high.position)), low, high)
        (two_sided if mutual else one_sided).append(link)
    for link in sorted(two_sided, key=lambda x: x[:4]):
        a, b = link[-2].group, link[-1].group
        if a.accepts(b):
            a.absorb(b)
    for link in sorted(one_sided, key=lambda x: x[:4]):
        a, b = link[-2].group, link[-1].group
        if a.accepts(b) and a.continues_or_fills(b):
            a.absorb(b)


def _candidates(
    entries: list[_Entry], by_title: dict[str, list[_Entry]]
) -> Iterator[tuple[_Entry, _Entry, bool]]:
    seen: set[tuple[int, int]] = set()
    for entry in entries:
        for title in entry.titles | entry.alt_titles:
            others = by_title.get(title, [])
            if not entry.numbers or len(others) > MAX_SONGS_PER_TITLE:
                continue
            for other in others:
                pair = (min(entry.position, other.position), max(entry.position, other.position))
                if pair in seen or not other.numbers or entry.kinds != other.kinds:
                    continue
                seen.add(pair)
                if entry.numbers.isdisjoint(other.numbers):
                    low, high = sorted((entry, other), key=lambda e: min(e.numbers))
                    yield low, high, _both_name_each_other(entry, other)


def _both_name_each_other(a: _Entry, b: _Entry) -> bool:
    if not a.titles.isdisjoint(b.titles):
        return True
    return not a.alt_titles.isdisjoint(b.titles) and not b.alt_titles.isdisjoint(a.titles)


def _join_unnumbered(entries: list[_Entry]) -> None:
    by_name: dict[str, list[_Entry]] = defaultdict(list)
    for entry in entries:
        by_name[song_match_key(entry.song.base_name)].append(entry)
    for same_name in by_name.values():
        numbered = list(dict.fromkeys(e.group for e in same_name if e.numbers))
        unnumbered = [e for e in same_name if not e.numbers]
        if len(numbered) > 1 or len(same_name) > MAX_SONGS_PER_TITLE or not unnumbered:
            continue
        target = numbered[0] if numbered else unnumbered[0].group
        for entry in unnumbered:
            if target.accepts(entry.group):
                target.absorb(entry.group)
