from __future__ import annotations

import re
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import accumulate
from typing import Iterable, Iterator, NamedTuple

from leaksheet.models import Artist, MiscEntry, Song
from leaksheet.parser import era_match_key, is_placeholder_name, song_match_key

type Date = tuple[int, int, int]

MAX_SONGS_PER_TITLE = 100

_NUMBER_RE = re.compile(r"\bV(\d{1,3})(?!\d)(?:\s?-\s?V?(\d{1,3})(?!\d))?", re.IGNORECASE)
_NUMBERED_DEMO_RE = re.compile(r"\bdemos?\s{1,3}\d", re.IGNORECASE)
_KIND_RE = re.compile(r"\b(remix|live|acapella|a cappella|instrumental|mashup|freestyle|cover)\b", re.IGNORECASE)
_NOT_THE_SAME_SONG_RE = re.compile(
    r"\b(?:not|un)[- ]?related\b[^.\n]{0,80}\bsame\b[^.\n]{0,20}\b(?:name|title)\b", re.IGNORECASE
)
_UNKNOWN_TITLE_RE = re.compile(r"\W{0,3}unknown\b", re.IGNORECASE)
_COLLABORATION_RE = re.compile(r"\sx\s", re.IGNORECASE)
_BRACKETS_RE = re.compile(r"[(\[][^()\[\]]*[)\]]?")
_AI_TAB_RE = re.compile(r"\bAI\b")

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_ISO_DATE_RE = re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)")
_NUMERIC_DATE_RE = re.compile(r"(?<!\d)(\d{1,2})([/-])(\d{1,2})\2(\d{4}|\d{2})(?!\d)")
_CENTURY_PIVOT = 70
_WORDED_DATE_RE = re.compile(
    rf"\b({'|'.join(_MONTHS)})[a-z]{{0,6}}\.?,?\s{{0,3}}(?:(\d{{1,2}})(?:st|nd|rd|th)?,?\s{{1,3}})?(\d{{4}})(?!\d)",
    re.IGNORECASE,
)
_YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")


class _Slot(NamedTuple):
    number: int | None
    era: int
    position: tuple[int, int]
    file_date: Date | None
    leak_date: Date | None
    is_numbered_demo: bool

    def order_in_era(self) -> tuple:
        return self.era, *_dated_first(self.file_date), *_dated_first(self.leak_date), self.position


def _dated_first(date: Date | None) -> tuple[bool, Date]:
    return date is None, date or (0, 0, 0)


def _full_year(digits: str) -> int:
    if len(digits) == 4:
        return int(digits)
    return int(digits) + (2000 if int(digits) < _CENTURY_PIVOT else 1900)


def _checked_date(year: int, month: int, day: int) -> Date:
    return (year, month, day) if 1 <= month <= 12 and 1 <= day <= 31 else (year, 0, 0)


def read_date(text: str | None) -> Date | None:
    text = text or ""
    if iso := _ISO_DATE_RE.search(text):
        return _checked_date(*map(int, iso.groups()))
    if numeric := _NUMERIC_DATE_RE.search(text):
        month, _, day, year = numeric.groups()
        return _checked_date(_full_year(year), int(month), int(day))
    if worded := _WORDED_DATE_RE.search(text):
        name, day, year = worded.groups()
        return int(year), _MONTHS.index(name.lower()) + 1, int(day or 0)
    if year_only := _YEAR_RE.search(text):
        return int(year_only[1]), 0, 0
    return None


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
        big, small = sorted((self.numbers, other.numbers), key=lambda numbers: (-len(numbers), min(numbers)))
        return small.issuperset(range(max(big) + 1, max(small)))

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
        _give_number(group, number)


def _give_number(group: _Group, number: int) -> None:
    places = {slot.position: place for place, slot in enumerate(_in_order(group))}
    for entry in group.members:
        entry.song.evolution = number
        entry.song.evolution_order = [places[entry.position, i] for i in range(len(entry.song.versions))]


def link_tab_entries(artist: Artist) -> None:
    songs = list(_entries(artist))
    first_free = 1 + max((s.song.evolution for s in songs if s.song.evolution is not None), default=-1)
    era_keys = [era_match_key(era.name) for era in artist.eras]
    by_title: dict[str, set[int]] = defaultdict(set)
    eras_of: dict[int, set[str]] = defaultdict(set)
    lone: dict[int, _Entry] = {}
    for song in songs:
        number = song.song.evolution
        if number is None:
            number = first_free + song.position
            lone[number] = song
        for title in song.titles:
            by_title[title].add(number)
        eras_of[number].add(era_keys[song.era])
    by_title_and_era: dict[tuple[str, str], set[int]] = defaultdict(set)
    for title, found in by_title.items():
        for number in found:
            for era in eras_of[number]:
                by_title_and_era[title, era].add(number)

    def number_of(entry: MiscEntry) -> int | None:
        for title, needs_era in _readings(entry.name):
            if found := by_title.get(title):
                if needs_era or len(found) > 1:
                    found = by_title_and_era.get((title, era_match_key(entry.era_name)), set())
                return next(iter(found)) if len(found) == 1 else None
        return None

    numbers = [
        (entry, None if tab.kind == "fakes" or _AI_TAB_RE.search(tab.name) else number_of(entry))
        for tab in artist.tabs for entry in tab.entries
    ]
    has_entries = {number for _, number in numbers}
    for number, song in lone.items():
        if len(song.song.versions) > 1 or number in has_entries:
            _give_number(song.group, number)
    for entry, number in numbers:
        entry.evolution = number


def _readings(name: str) -> Iterator[tuple[str, bool]]:
    written = name.split("\n", 1)[0]
    bare = _BRACKETS_RE.sub(" ", written)
    for title, needs_era in ((written, False), (bare, False), (bare.partition(" - ")[2], True)):
        if key := song_match_key(title):
            yield key, needs_era


def _in_order(group: _Group) -> list[_Slot]:
    slots = sorted(
        (
            _Slot(
                min(_numbers(v.version_tag), default=None), entry.era, (entry.position, i),
                read_date(v.file_date), read_date(v.leak_date),
                bool(_NUMBERED_DEMO_RE.search(v.version_tag or "")),
            )
            for entry in group.members
            for i, v in enumerate(entry.song.versions)
        ),
        key=lambda s: s.position,
    )
    placed = sorted((s for s in slots if s.number is not None), key=lambda s: s.number)
    rest = [s for s in slots if s.number is None]
    if not placed or any(s.file_date for s in placed):
        dated = sorted((s for s in rest if s.file_date), key=lambda s: s.file_date)
        rest = [s for s in rest if not s.file_date]
        placed = _placed_by_file_date(placed, dated)
    return _with_demos_in_song_order(_placed_by_era(placed, sorted(rest, key=_Slot.order_in_era)))


def _with_demos_in_song_order(slots: list[_Slot]) -> list[_Slot]:
    places_by_song = defaultdict(list)
    for place, slot in enumerate(slots):
        if slot.is_numbered_demo and slot.number is None:
            places_by_song[slot.position[0]].append(place)
    ordered = list(slots)
    for places in places_by_song.values():
        demos = sorted((slots[place] for place in places), key=lambda s: s.position)
        for place, demo in zip(places, demos, strict=True):
            ordered[place] = demo
    return ordered


def _placed_by_file_date(placed: list[_Slot], dated: list[_Slot]) -> list[_Slot]:
    latest_so_far = list(accumulate((s.file_date or (0, 0, 0) for s in placed), max))
    after_the_dated = max((i for i, s in enumerate(placed, 1) if s.file_date), default=0)
    return _inserted(placed, [(min(bisect_right(latest_so_far, s.file_date), after_the_dated), s) for s in dated])


def _placed_by_era(placed: list[_Slot], rest: list[_Slot]) -> list[_Slot]:
    end_of_era = {s.era: i for i, s in enumerate(placed, 1)}
    eras = sorted(end_of_era)

    def place(slot: _Slot) -> int:
        earlier = bisect_right(eras, slot.era)
        return end_of_era[eras[earlier - 1]] if earlier else 0

    return _inserted(placed, [(place(s), s) for s in rest])


def _inserted(placed: list[_Slot], additions: list[tuple[int, _Slot]]) -> list[_Slot]:
    added_before = defaultdict(list)
    for index, slot in additions:
        added_before[index].append(slot)
    return [s for i in range(len(placed) + 1) for s in (*added_before[i], *placed[i:i + 1])]


def _entries(artist: Artist) -> Iterator[_Entry]:
    songs = ((era_index, song) for era_index, era in enumerate(artist.eras) for song in era.songs)
    for position, (era_index, song) in enumerate(songs):
        name = song.base_name
        if is_placeholder_name(name) or _UNKNOWN_TITLE_RE.match(name):
            continue
        titles = _keys([name, *(v.name for v in song.versions)])
        titles |= {t.partition(" - ")[2] for t in titles if " - " in t}
        alts = [*(a for v in song.versions for a in v.alt_titles), *_COLLABORATION_RE.split(name)]
        yield _Entry(
            song=song,
            era=era_index,
            position=position,
            numbers=frozenset(n for v in song.versions for n in _numbers(v.version_tag)),
            titles={t for t in titles if not _UNKNOWN_TITLE_RE.match(t)},
            alt_titles=_keys(a for a in alts if len(a) > 2),
            kinds=frozenset(k.lower() for k in _KIND_RE.findall(name)),
            disowned=any(_NOT_THE_SAME_SONG_RE.search(v.notes or "") for v in song.versions),
        )


def _keys(names: Iterable[str]) -> set[str]:
    return {song_match_key(n) for n in names if not is_placeholder_name(n)} - {""}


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
    by_name.pop("", None)
    for same_name in by_name.values():
        numbered = list(dict.fromkeys(e.group for e in same_name if e.numbers))
        unnumbered = [e for e in same_name if not e.numbers]
        if len(numbered) > 1 or len(same_name) > MAX_SONGS_PER_TITLE or not unnumbered:
            continue
        target = numbered[0] if numbered else unnumbered[0].group
        for entry in unnumbered:
            if target.accepts(entry.group):
                target.absorb(entry.group)
