from __future__ import annotations

import json
import re
from pathlib import Path

from leaksheet.models import ArtistPhoto

PHOTO_LIST = Path(__file__).with_name("artist_photos.json")
_BRACKETED = re.compile(r"\[[^\[\]]*\]|\([^()]*\)")


def clean_name(name: str) -> str:
    return " ".join(_BRACKETED.sub(" ", name).split())


def photo_key(name: str) -> str:
    return clean_name(name).casefold()


PHOTOS: dict[str, ArtistPhoto | None] = {
    name: photo and ArtistPhoto(**photo) for name, photo in json.loads(PHOTO_LIST.read_text()).items()
}


def photo_for(name: str) -> ArtistPhoto | None:
    return PHOTOS.get(photo_key(name))
