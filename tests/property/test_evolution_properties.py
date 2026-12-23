from __future__ import annotations

from collections import defaultdict

from hypothesis import given
from hypothesis import strategies as st

from leaksheet.evolution import link_evolutions
from leaksheet.models import Artist, Era, Section, Song, SongVersion
from leaksheet.parser import song_match_key

_TITLES = st.sampled_from(["Paper Lantern", "Glass Harbor", "Tin Roof", "Moss x Tin Roof"])
_DATES = st.one_of(st.none(), st.builds("{}/{}/{}".format, st.integers(1, 12), st.integers(1, 28), st.integers(2018, 2022)))
_VERSIONS = st.tuples(
    st.one_of(st.none(), st.integers(1, 6)), st.lists(_TITLES, max_size=2), _DATES, _DATES,
    st.sampled_from([None, None, None, "Not related to the other song of the same name."]),
)
_SONGS = st.tuples(st.integers(0, 3), _TITLES, st.lists(_VERSIONS, min_size=1, max_size=3))
_TRACKERS = st.lists(_SONGS, max_size=12)


def _linked(tracker, order_alts=list) -> list[Song]:
    eras = [Era(name=f"Era {n}", sections=[Section()]) for n in range(4)]
    for era, title, versions in tracker:
        eras[era].sections[0].songs.append(Song(base_name=title, song_key=song_match_key(title), versions=[
            SongVersion(
                name=title, version_tag=number and f"V{number}", alt_titles=order_alts(alts),
                file_date=filed, leak_date=leaked, notes=note,
            )
            for number, alts, filed, leaked, note in versions
        ]))
    artist = Artist(name="A", slug="a", eras=eras)
    link_evolutions(artist)
    return [s for era in artist.eras for s in era.songs]


def _by_evolution(songs: list[Song]) -> list[list[Song]]:
    found = defaultdict(list)
    for song in songs:
        if song.evolution is not None:
            found[song.evolution].append(song)
    return list(found.values())


def _number(version: SongVersion) -> int | None:
    return int(version.version_tag[1:]) if version.version_tag else None


@given(_TRACKERS)
def test_no_number_stands_in_two_songs_of_one_evolution(tracker):
    for songs in _by_evolution(_linked(tracker)):
        numbers = [n for s in songs for n in {_number(v) for v in s.versions} - {None}]
        assert len(numbers) == len(set(numbers))


@given(_TRACKERS)
def test_every_version_has_one_place_and_numbers_ascend(tracker):
    for songs in _by_evolution(_linked(tracker)):
        placed = sorted(
            ((place, _number(v)) for s in songs for v, place in zip(s.versions, s.evolution_order, strict=True)),
        )
        assert [place for place, _ in placed] == list(range(len(placed)))
        numbers = [n for _, n in placed if n is not None]
        assert numbers == sorted(numbers)


@given(_TRACKERS)
def test_the_order_of_alt_titles_changes_nothing(tracker):
    def result(songs):
        return [(s.evolution, s.evolution_order) for s in songs]

    assert result(_linked(tracker)) == result(_linked(tracker, lambda alts: alts[::-1]))
