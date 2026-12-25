import json

import pytest

from leaksheet import artist_photos
from leaksheet.config import image_host_allowed
from leaksheet.models import ArtistPhoto

NO_CREDIT_NEEDED = ("public domain", "cc0")


@pytest.mark.parametrize("name", ["Nova Quill", "  nova   QUILL ", "Nova Quill [Alt]", "Nova Quill [Alt #3]", "Nova Quill (Old)"])
def test_every_spelling_of_a_tracker_name_finds_the_same_photo(name):
    assert artist_photos.photo_key(name) == "nova quill"


def test_a_photo_is_found_by_name_and_a_checked_name_without_one_has_none(monkeypatch):
    photo = ArtistPhoto(url="https://upload.wikimedia.org/a.jpg", page="https://commons.wikimedia.org/a", author="Ann", license="CC BY 4.0")
    monkeypatch.setattr(artist_photos, "PHOTOS", {"nova quill": photo, "ember vale": None})
    assert artist_photos.photo_for("Nova Quill [Alt]") == photo
    assert artist_photos.photo_for("Ember Vale") is None
    assert artist_photos.photo_for("Unlisted") is None


def test_the_list_is_sorted_and_every_name_can_be_found():
    names = list(json.loads(artist_photos.PHOTO_LIST.read_text()))
    assert names == sorted(names)
    assert [n for n in names if artist_photos.photo_key(n) != n] == []


def test_every_photo_can_be_shown_and_credited():
    for name, photo in artist_photos.PHOTOS.items():
        if photo is None:
            continue
        assert photo.url.startswith("https://") and image_host_allowed(photo.url), name
        assert photo.page.startswith("https://commons.wikimedia.org/wiki/File:"), name
        assert photo.license_url is None or photo.license_url.startswith("https://"), name
        assert photo.author or photo.license.lower().startswith(NO_CREDIT_NEEDED), f"{name}: name the author or set it to null"
