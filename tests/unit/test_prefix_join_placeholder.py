"""A prefix join into a song a placeholder row opened names it by its real title
(docs/decisions.md::parser.py::_join_prefixed_songs). Invented data."""
import pytest

from leaksheet.models import Era, Section, SongVersion
from leaksheet.parser import _add_version_to_era, _join_prefixed_songs

PLACEHOLDER = {"name": "???", "alt_titles": ["Glass House"], "producers": "Kilo"}
PREFIXED = {"name": "Nova - Glass House", "producers": "Kilo"}


@pytest.mark.parametrize("rows", [(PLACEHOLDER, PREFIXED), (PREFIXED, PLACEHOLDER)])
def test_the_placeholder_song_takes_the_real_title(rows):
    era = Era(name="E", sections=[Section()])
    index: dict = {}
    for kw in rows:
        _add_version_to_era(era, SongVersion(**kw), index)
    _join_prefixed_songs(era)
    songs = era.sections[0].songs
    assert [(s.base_name, s.song_key, len(s.versions)) for s in songs] == [("Glass House", "glass house", 2)]
