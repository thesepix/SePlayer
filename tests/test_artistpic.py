"""Künstlerbild und Stil eines Albums von Discogs (nachgebaut), dazu „deine Zahlen“."""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_musicbrainz import FakeMusicBrainz  # noqa: E402

from seplayer import artistpic, plays  # noqa: E402
from seplayer.check import norm  # noqa: E402
from seplayer.missing import Artist, Busy  # noqa: E402

URL = "https://i.discogs.com/a.jpg"


def row(title):
    return {"id": 1, "type": "master", "title": title, "role": "Main", "year": 2000}


class TestDiscogs(unittest.TestCase):
    def setUp(self):
        self.fake = FakeMusicBrainz().start(self)
        self.photos = artistpic.Photos("abc", sleep=lambda _s: None)

    def test_same_name_is_told_apart_by_albums(self):
        self.fake.discogs = [(5, "FFF", [row("Pop")]), (6, "FFF (2)", [row("Rave"), row("Bass")]), (7, "FFFF", [row("Rave")])]
        self.assertEqual(self.photos.find(Artist("fff", "FFF", 0, {"Rave", "Bass"})), "6")
        self.assertEqual(self.photos.find(Artist("fff", "FFF", 0, {"Unbekannt"})), "")
        self.assertEqual(self.photos.find(Artist("ffff", "FFFF", 0, set())), "7")

    def test_main_picture_first_and_only_from_discogs(self):
        self.fake.photos, self.fake.images = {5: [URL, "https://i.discogs.com/b.jpg"]}, {URL: b"bild"}
        self.assertEqual(self.photos.pictures("5")[0], URL)
        self.assertEqual(artistpic.load(URL), b"bild")
        for bad in ("http://i.discogs.com/a.jpg", "https://discogs.com.example.org/a.jpg", "file:///c:/a.jpg"):
            self.assertRaises(Busy, artistpic.load, bad)

    def test_styles(self):
        self.fake.styled = [{"title": "The Band - Disc Two", "style": ["Falsch"]},
                            {"title": "The Band - Disc", "style": ["IDM", "Acid", "IDM"], "genre": ["Electronic"]}]
        self.assertEqual(self.photos.styles("The Band", "Disc"), ["IDM", "Acid"])
        self.assertEqual(self.photos.styles("The Band", "Other"), [])


class TestShelf(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        p = mock.patch.dict(os.environ, SEPLAYER_CONFIG_DIR=self.dir)
        p.start()
        self.addCleanup(p.stop)

    def test_remembers(self):
        shelf = artistpic.Shelf()
        self.assertTrue(shelf.wants("Band"))
        shelf.put("Band", artistpic.AUTO, b"x", id="5", n=1)
        shelf.put("Leer", artistpic.MISSING)
        shelf.put_styles("Band", "Disc", ["IDM"])
        shelf.put_styles("Band", "Nichts", [])
        again = artistpic.Shelf()
        self.assertEqual((again.data("BAND"), again.get("band")["n"], again.wants("Band")), (b"x", 1, False))
        self.assertEqual((again.styles("band", "disc"), again.styles("Band", "Nichts"), again.styles("Band", "Neu")), (["IDM"], [], None))
        self.assertFalse(again.wants("Leer"))
        again.entries[norm("Leer")]["day"] = "2020-01-01"
        self.assertTrue(again.wants("Leer"))

    def test_own_file(self):
        self.assertIsNone(artistpic.own_file(self.dir))
        open(os.path.join(self.dir, "ARTIST.JPG"), "wb").close()
        self.assertEqual(os.path.basename(artistpic.own_file(self.dir)), "ARTIST.JPG")

    def test_labels_and_compilations_are_no_artists(self):
        mine = [{"artist": "Band"}, {"artist": "Band feat. X"}, {"artist": "Y"}]
        self.assertTrue(artistpic.is_artist("Band", mine))
        self.assertFalse(artistpic.is_artist("Label", mine))
        self.assertFalse(artistpic.is_artist("Various Artists", [{"artist": "Various Artists"}]))
        self.assertEqual(artistpic.album_names([{"artist": "A", "album": "D"}, {"artist": "B", "album": "D"}], "F"), ("", "D"))


class TestNumbers(unittest.TestCase):
    def test_about_album(self):
        tracks = [{"artist": "Band", "title": "A", "rating": 5}, {"artist": "Band", "title": "B", "rating": 4}, {"artist": "Band", "title": "C"}]
        at = datetime(2026, 12, 23, 12).timestamp()
        heard = {plays.song_key("Band", "A"): (at, 3), plays.song_key("band", "b"): (at - 9e6, 4), plays.song_key("X", "Y"): (at, 9)}
        self.assertEqual(plays.about_album(tracks, heard, today=date(2026, 12, 24)),
                         "Titel daraus 7-mal gehört, zuletzt gestern  ·  Ø 4,5 Sterne")
        self.assertEqual(plays.about_album(tracks, heard, False, date(2027, 1, 5)), "Titel daraus 7-mal gehört, zuletzt am 23.12.2026")
        self.assertEqual(plays.about_album([], {}), "")


if __name__ == "__main__":
    unittest.main()
