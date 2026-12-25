"""Fehlende Alben: Künstler der Sammlung, Titelvergleich, MusicBrainz (nachgebaut)."""
import http.client
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
from fake_musicbrainz import FakeMusicBrainz  # noqa: E402

from seplayer import artistinfo, artistpic, missing, plays  # noqa: E402
from seplayer.missing import Artist, Found, MusicBrainz, Owned, Release, Store  # noqa: E402


def song(artist, album, rating=0):
    return {"artist": artist, "album": album, "rating": rating}


def albums(*items):
    """(Ordner, Künstler, Album, Sterne) mit je drei Titeln"""
    return {os.path.join("M", *folder.split("/")): {f"{folder}/{n}": song(a, t, s) for n in range(3)} for folder, a, t, s in items}


class TestBrokenAnswer(unittest.TestCase):
    def test_torn_connection_counts_as_offline(self):
        """Riss die Verbindung mitten in der Antwort, brach früher die ganze Suche bis zum nächsten Start ab."""
        torn = mock.patch("urllib.request.urlopen", side_effect=http.client.IncompleteRead(b"x"))
        with torn, self.assertRaises(missing.Offline):
            missing.MusicBrainz(sleep=lambda s: None).releases("1")
        with torn, self.assertRaises(missing.Offline):
            artistinfo.load("https://coverartarchive.org/x")
        with torn, self.assertRaises(missing.Offline):
            artistpic.load("https://i.discogs.com/x")
        with torn, self.assertRaises(missing.Offline):
            plays.ListenBrainz("jemand").check()


class TestCollection(unittest.TestCase):
    def test_artists(self):
        found = missing.artists(albums(("Anna/[2001] Eins", "Anna", "Eins", 5), ("#Label/X1 - Zwei", "ANNA", "Zwei", 3),
                                       ("Anna/[2003] Drei", "Anna & Bert", "Drei", 5), ("Bert/Vier", "Bert", "Vier", 4),
                                       ("#Mix", "Various Artists", "Fünf", 5)))
        self.assertEqual(found["anna"].albums, {"Eins", "[2001] Eins", "Zwei", "X1 - Zwei", "Drei", "[2003] Drei"})
        self.assertIn("Drei", found["bert"].albums)  # gemeinsames Album
        self.assertNotIn("variousartists", found)
        self.assertEqual([a.key for a in missing.favourites(found)], ["anna", "annabert", "bert"])

    def test_same_title(self):
        def has(title, *mine):
            return Owned(Artist("anna", "Anna", 0, set(mine))).has(title)
        for title, mine in (("Der Weg", "[2004] Der Weg"), ("Der Weg", "Anna - Der Weg EP"), ("Der Weg EP", "Der Weg"),
                            ("Großer Weg", "[ZIQ 12] Grosser Weg (Vinyl)"), ("Café Nord", "Cafe Nord"), ("9", "[2012] 9"),
                            ("Langer Titel", "Langr Titel"), ("Anna × Bert", "[2018] Anna x Bert"), ("Blaue Berge", "LAB012 - Anna - Blaue Berge")):
            self.assertTrue(has(title, mine), (title, mine))
        for title, mine in (("9", "3"), ("Weg Vol. 2", "Weg Vol. 3"), ("Skizzen 1", "Skizzen 2"), ("Blaue Berge", "Blaue Berge Remixes"),
                            ("Blaue Berge Remixes", "Blaue Berge"), ("Berge", "Blaue Berge"), ("Skizzen I", "Skizzen II"),
                            ("Blaue Berge", "Blaue Berge Vol. 2")):
            self.assertFalse(has(title, mine), (title, mine))

    def test_new(self):
        today = date(2026, 12, 23)
        for day, new in (("2026-01-05", True), ("2025-12-24", True), ("2025-11-30", False), ("2026", True), ("2025", True),
                         ("2024", False), ("", False), ("2027-02", True)):
            self.assertEqual(Release("i", "t", "EP", [], day).is_new(today), new, day)


class TestService(unittest.TestCase):
    def setUp(self):
        self.fake = FakeMusicBrainz().start(self)
        self.mb = MusicBrainz(sleep=lambda _s: None)
        self.anna = Artist("anna", "Anna", 3, {"Eins"})

    def test_right_one_of_the_same_name(self):
        self.fake.artists = [("a1", "Anna", [("r0", "Volkslieder", "Album", [], "1970")]),
                             ("a2", "Anna", [("r1", "Eins", "Album", [], "2001"), ("r2", "Zwei", "EP", ["Live"], "2002-03")]),
                             ("a3", "Anna Banana", [("r3", "Eins", "Album", [], "2001")])]
        found = self.mb.look_up(self.anna)
        self.assertEqual((found.id, [r.title for r in found.releases]), ("a2", ["Eins", "Zwei"]))
        query = next(p for n, p in self.fake.calls if n == "release-group")
        self.assertEqual((query["type"], query["release-group-status"]), ("album|ep|single", "website-default"))  # nur Offizielles

    def test_known_by_its_singles(self):
        """Nur Einzeltitel da: Mehrere Singles mit diesen Titeln machen ihn sicher, eine allein nicht."""
        self.anna.albums.clear()
        self.anna.songs = {"blau", "rot", "grun"}
        self.fake.artists = [("a1", "Anna", [("r0", "Blau", "Single", [], "1970")]),
                             ("a2", "Anna", [("r1", "Rot / Grün", "Single", [], "2001"), ("r2", "Blau", "Single", [], "2002"),
                                             ("r3", "Rot / Gelb", "Single", [], "2003"), ("r4", "Neu", "EP", [], "2004")])]
        found = self.mb.look_up(self.anna)
        have, lost = missing.split(self.anna, found.releases)
        self.assertEqual((found.id, [r.id for r in have], [r.id for r in lost]), ("a2", ["r1", "r2"], ["r3", "r4"]))
        self.fake.artists.pop()
        self.assertEqual(self.mb.look_up(self.anna).id, "")

    def test_songs(self):
        self.assertEqual([missing._song(t) for t in ("Blau (Master)", "Blau (Rot Remix)", "(Blau)", None)], ["blau", "blaurotremix", "blau", ""])
        self.assertTrue(Owned(Artist("anna", "Anna", 0, set(), {"blau"})).has_songs("Anna - Blau EP"))

    def test_unsure_is_not_claimed(self):
        self.fake.artists = [("a1", "Anna", [("r0", "Volkslieder", "Album", [], "1970")])]
        self.assertEqual(self.mb.look_up(self.anna).id, "")

    def test_many_releases_and_patience(self):
        self.fake.artists = [("a1", "Anna", [(f"r{n}", f"Eins {n}" if n else "Eins", "Album", [], "2001") for n in range(150)])]
        self.fake.busy = 2
        self.assertEqual(len(self.mb.look_up(self.anna).releases), 150)
        self.fake.busy = 99
        self.assertRaises(missing.Busy, self.mb.look_up, self.anna)
        self.fake.offline = True
        self.assertRaises(missing.Offline, self.mb.look_up, self.anna)

    def test_only_the_name_is_sent(self):
        self.fake.artists = [("a1", "Anna", [])]
        self.mb.look_up(self.anna)
        self.assertNotIn("Eins", str(self.fake.calls))


class TestStore(unittest.TestCase):
    def test_remembers(self):
        folder = tempfile.mkdtemp(prefix="seplayer_fehlt_")
        self.addCleanup(shutil.rmtree, folder, True)
        with mock.patch.dict(os.environ, {"SEPLAYER_CONFIG_DIR": folder}):
            store = Store()
            store.save("anna", Found("2026-12-01", "a1", [Release("r1", "Eins", "EP", ["Live"], "2001")]))
            store.choose("r1", missing.NO)
            store.choose("r2", missing.HAVE)
            store.choose("r2", None)
            store.close()
            again = Store()
            self.assertEqual(again.found(), {"anna": Found("2026-12-01", "a1", [Release("r1", "Eins", "EP", ["Live"], "2001")])})
            self.assertEqual(again.choices(), {"r1": missing.NO})
            again.close()
        self.assertFalse(missing.due(Found("2026-12-01"), date(2026, 12, 23)))
        self.assertTrue(missing.due(Found("2026-11-01"), date(2026, 12, 23)))
        self.assertTrue(missing.due(None))


if __name__ == "__main__":
    unittest.main()
