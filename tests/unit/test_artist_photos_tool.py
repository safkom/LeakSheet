import json

import httpx
import pytest

from leaksheet.models import TrackerEntry
from tests.tools import artist_photos, weekly_check

PAGES = {
    "Nova Quill": {"description": "American rapper", "pageimage": "Nova.jpg"},
    "Ember Vale": {"description": "Topics referred to by the same term", "pageprops": {"disambiguation": ""}, "pageimage": "Map.png"},
    "Ember Vale (singer)": {"description": "British singer", "pageimage": "Ember.jpg"},
    "Foxglove": {"description": "Species of plant", "pageimage": "Plant.jpg"},
    "Otter": {"description": "Group of semiaquatic mammals", "pageimage": "Otter.jpg"},
    "Old Hall": {"description": "Folk duo", "pageimage": "Hall.jpg"},
    "Unsigned": {"description": "Record producer", "pageimage": "Unsigned.jpg"},
    "Faceless": {"description": "Rock band"},
    "Penned": {"description": "Rapper", "pageimage": "Penned_signature.png"},
    "Inked": {"description": "Rapper", "pageimage": "Inked sig.svg"},
    "Imprint": {"description": "Record label", "pageimage": "Imprint_Logo.webp"},
}
FILES = {
    "Nova.jpg": ("CC BY-SA 4.0", '<a href="https://x.example">Ann\n Example</a>', "http://creativecommons.org/licenses/by-sa/4.0"),
    "Ember.jpg": ("CC BY 2.0", '<span style="display: none;">Unknown author</span>Bo &amp; Co', "https://creativecommons.org/licenses/by/2.0"),
    "Hall.jpg": ("Public domain", "", None),
    "Otter.jpg": ("CC0", "Cy", None),
    "Penned_signature.png": ("Public domain", "Penned", None),
    "Inked sig.svg": ("Public domain", "Inked", None),
    "Imprint_Logo.webp": ("Public domain", "Imprint", None),
    "Unsigned.jpg": ("CC BY 3.0", " ", "https://creativecommons.org/licenses/by/3.0"),
}


class Wikimedia:
    def __init__(self, status=200):
        self.status, self.asked = status, []
        self.client = httpx.Client(transport=httpx.MockTransport(self.answer))

    def answer(self, request):
        titles = request.url.params["titles"].split("|")
        self.asked += titles
        if self.status != 200:
            return httpx.Response(self.status)
        pages = self.articles(titles) if request.url.host == "en.wikipedia.org" else self.files(titles)
        return httpx.Response(200, json={"query": {
            "normalized": [{"from": "nova quill", "to": "Nova Quill"}], "pages": pages,
        }})

    @staticmethod
    def articles(titles):
        titles = ["Nova Quill" if t == "nova quill" else t for t in titles]
        return [{"title": t, **PAGES[t]} if t in PAGES else {"title": t, "missing": True} for t in titles]

    @staticmethod
    def files(titles):
        pages = []
        for title in titles:
            name = title.removeprefix("File:")
            licence, author, link = FILES[name]
            meta = {"LicenseShortName": {"value": licence}, "Artist": {"value": author}}
            if link:
                meta["LicenseUrl"] = {"value": link}
            pages.append({"title": title, "imageinfo": [{
                "thumburl": f"https://thumb.wikimedia.org/{name}/330px?utm_source=x",
                "descriptionurl": f"https://commons.wikimedia.org/wiki/File:{name}",
                "extmetadata": meta,
            }]})
        return pages


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(artist_photos, "PAUSE_S", 0)


@pytest.fixture
def photo_list(tmp_path, monkeypatch):
    path = tmp_path / "photos.json"
    path.write_text("{}")
    monkeypatch.setattr(artist_photos, "PHOTO_LIST", path)
    return path


def _feed(monkeypatch, *names):
    async def entries():
        return [TrackerEntry(name=n, url=f"https://t.example/{i}") for i, n in enumerate(names)]
    monkeypatch.setattr(artist_photos, "fetch_artistgrid_entries", entries)
    monkeypatch.setattr(artist_photos, "SEED_TRACKERS", [])


def test_titles_try_the_name_then_its_first_artist_then_title_case():
    assert artist_photos.titles("NOVA QUILL / Ember Vale [Alt]")[::5] == [
        "NOVA QUILL / Ember Vale", "NOVA QUILL", "Nova Quill",
    ]
    assert artist_photos.titles("Nova Quill") == [
        "Nova Quill", "Nova Quill (rapper)", "Nova Quill (musician)", "Nova Quill (singer)", "Nova Quill (band)",
    ]


def test_only_a_credited_photo_of_a_musician_is_taken():
    web = Wikimedia()
    found = artist_photos.look_up(web.client, ["nova quill", "Ember Vale", "Foxglove", "Otter", "Old Hall / Other", "Unsigned", "Faceless", "Nobody"])
    assert found["nova quill"] == {
        "url": "https://thumb.wikimedia.org/Nova.jpg/330px",
        "page": "https://commons.wikimedia.org/wiki/File:Nova.jpg",
        "author": "Ann Example",
        "license": "CC BY-SA 4.0",
        "license_url": "https://creativecommons.org/licenses/by-sa/4.0",
    }
    assert found["Ember Vale"]["author"] == "Bo & Co"
    assert found["Old Hall / Other"]["license"] == "Public domain"
    assert found["Old Hall / Other"]["license_url"] is None
    assert [n for n, photo in found.items() if photo is None] == ["Foxglove", "Otter", "Unsigned", "Faceless", "Nobody"]


def test_a_signature_or_a_logo_is_not_a_photo():
    found = artist_photos.look_up(Wikimedia().client, ["Penned", "Inked", "Imprint"])
    assert found == {"Penned": None, "Inked": None, "Imprint": None}


def test_a_checked_name_is_never_looked_up_again(photo_list, monkeypatch):
    photo_list.write_text(json.dumps({"nova quill": None}))
    _feed(monkeypatch, "Nova Quill", "Nova Quill [Alt]", "Ember Vale")
    web = Wikimedia()
    monkeypatch.setattr(artist_photos, "wikimedia_client", lambda: web.client)
    assert artist_photos.main([]) == 0
    listed = json.loads(photo_list.read_text())
    assert list(listed) == ["ember vale", "nova quill"]
    assert listed["nova quill"] is None and listed["ember vale"]["author"] == "Bo & Co"
    assert not any("Nova" in title for title in web.asked)


def test_a_refused_request_writes_nothing(photo_list, monkeypatch):
    _feed(monkeypatch, "Nova Quill")
    monkeypatch.setattr(artist_photos, "wikimedia_client", lambda: Wikimedia(status=500).client)
    with pytest.raises(httpx.HTTPStatusError):
        artist_photos.main([])
    assert photo_list.read_text() == "{}"


def test_a_busy_answer_is_tried_again_after_the_time_it_names(monkeypatch):
    waits = []
    monkeypatch.setattr(artist_photos.time, "sleep", waits.append)
    web = Wikimedia()
    answers = iter([httpx.Response(429, headers={"Retry-After": "7"})])
    client = httpx.Client(transport=httpx.MockTransport(lambda request: next(answers, None) or web.answer(request)))
    assert artist_photos.look_up(client, ["Nova Quill"])["Nova Quill"]["author"] == "Ann Example"
    assert 7 in waits


def test_a_service_that_stays_busy_is_an_error(monkeypatch):
    monkeypatch.setattr(artist_photos.time, "sleep", lambda seconds: None)
    with pytest.raises(httpx.HTTPStatusError):
        artist_photos.look_up(Wikimedia(status=429).client, ["Nova Quill"])


def test_the_check_names_new_trackers_without_asking_wikimedia(photo_list, monkeypatch, capsys):
    monkeypatch.setattr(artist_photos, "wikimedia_client", lambda: pytest.fail("no lookup in a check"))
    _feed(monkeypatch, "Nova Quill")
    assert artist_photos.main(["--check"]) == artist_photos.OUTDATED
    assert "Nova Quill" in capsys.readouterr().out
    photo_list.write_text('{"nova quill": null}')
    assert artist_photos.main(["--check"]) == 0


def test_the_weekly_message_asks_for_an_update_and_does_not_call_it_a_failure(monkeypatch, tmp_path):
    codes = {"accuracy": 0, "photos": artist_photos.OUTDATED}
    assert "photos" in weekly_check.CHECKS
    assert artist_photos.OUTDATED not in set(pytest.ExitCode)
    assert weekly_check.summary(codes) == "Needs an update: photos. Good: accuracy"
    monkeypatch.setattr(weekly_check, "LOG", tmp_path / "check.log")
    monkeypatch.setattr(weekly_check, "notify", lambda text: None)
    monkeypatch.setattr(weekly_check, "run", lambda checks, log: codes)
    assert weekly_check.main([]) == 0
