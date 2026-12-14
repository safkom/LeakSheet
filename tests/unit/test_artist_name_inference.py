
import pytest

from leaksheet.fetcher import _infer_artist_name


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Ye Tracker - Google Drive", "Ye"),
        ("Baby Keem Music Tracker - Google Drive", "Baby Keem"),
        ("Playboi Carti Tracker [Currently in Use] - Google Drive", "Playboi Carti"),
        ("Updated Lil Uzi Vert Tracker - Google Drive", "Lil Uzi Vert"),
        ("\U0001f525 Moon Tape Tracker - Google Drive", "Moon Tape"),
        ("Travis Scott Tracker 2.0", "Travis Scott"),
        ("Playboi Carti Tracker [Official] - Google Drive", "Playboi Carti"),
        ("Playboi Carti Tracker [Official]", "Playboi Carti"),
        ("Ye Tracker PUBLIC", "Ye"),
        ("Drake Tracker (reup 12.29.25) - Google Drive", "Drake"),
        ("Ye Tracker - Google disk", "Ye"),
        ("Ye Tracker - GOOGLE DRIVE", "Ye"),
    ],
)
def test_infer_artist_name(title: str, expected: str) -> None:
    assert _infer_artist_name(title) == expected
