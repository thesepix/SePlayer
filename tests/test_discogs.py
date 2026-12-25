"""Discogs als zweite Quelle für fehlende Alben (nachgebaut, ohne Netz)."""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
from fake_musicbrainz import FakeMusicBrainz, details, master, single  # noqa: E402

from seplayer import discogs, missing  # noqa: E402
from seplayer.missing import Artist, Release  # noqa: E402


class TestDiscogs(unittest.TestCase):
    def setUp(self):
        self.fake = FakeMusicBrainz().start(self)
        self.anna = Artist("anna", "Anna", 3, {"Eins"})

    def look_up(self, known=None, elsewhere=()):
        return discogs.Discogs("abc", sleep=lambda _s: None).look_up(self.anna, known, elsewhere)

    def test_kinds(self):
        for text, kind, extra in (("CD, Album", "Album", []), ("2xLP, Comp", "Album", ["Compilation"]), ('12", EP, W/Lbl', "EP", []),
                                  ("4xFile, MP3, EP, 320", "EP", []), ('7", Single', "Single", []), ("2xFile, FLAC", "Single", []), ("CD, Comp", "-", []), ("DVD", "-", []), ("CD, Album, Unofficial", "-", []),
                                  ("CD, Album, Promo", "-", []), ("CD, MiniAlbum", "EP", []), ("", "-", [])):
            self.assertEqual(discogs.kind_of(text.split(",")), (kind, extra), text)
        self.assertEqual(discogs.kind_of(["EP"], "Eins Remixes"), ("EP", ["Remix"]))

    def test_right_artist_and_only_albums(self):
        self.fake.discogs = [(1, "Anna", [single(9, "Volkslieder", "LP, Album")]),
                             (2, "Anna (2)", [master(10, "Eins", 100), master(11, "Zwei", 110), master(12, "Drei", 120),
                                              single(13, "Vier", '12", EP'), single(14, "Fremd", "CD, Album", role="TrackAppearance"),
                                              single(15, "Raub", "CD, Album", role="UnofficialRelease"), master(16, "Weg", 160)]),
                             (3, "Annabell", [single(17, "Eins", "LP, Album")])]
        self.fake.details = {110: details("Vinyl", "LP", "Album", released="2005-03-00"), 120: details("Vinyl", '7"', "Single")}
        found = self.look_up()
        self.assertEqual(found.id, "2")
        self.assertEqual([(r.id, r.kind, r.day) for r in found.releases], [
            ("d:master/10", discogs.OPEN, "2005"), ("d:master/11", "Album", "2005-03"), ("d:master/12", "Single", "2005"),
            ("d:release/13", "EP", "2005"), ("d:master/16", "-", "2005")])
        self.assertNotIn(("/releases/100", {}), self.fake.discogs_calls)  # liegt da: nicht nachgesehen
        self.fake.discogs_calls.clear()
        again = self.look_up(found)
        self.assertEqual(again.releases, found.releases)
        self.assertFalse([p for p, _ in self.fake.discogs_calls if p.startswith("/releases/")])  # Art ist schon bekannt

    def test_many_pages(self):
        self.fake.discogs = [(1, "Anna", [single(n, f"Eins {n}" if n else "Eins", "CD, Album") for n in range(230)])]
        self.assertEqual(len(self.look_up().releases), 230)

    def test_merge(self):
        first = [Release("m1", "Der lange Weg", "Album", [], "2001-02-03"), Release("m2", "Zwei", "EP", [], "2002")]
        second = [Release("d:master/1", "Der Lange Weg", "Album", [], "2001"), Release("d:release/2", "Drei EP", "EP", [], "2003"),
                  Release("d:release/3", "Drei", "EP", [], "2004"), Release("d:release/4", "Single", "", [], "2004")]
        out, twin = discogs.merge(first, second)
        self.assertEqual([r.id for r in out], ["m1", "m2", "d:release/2"])
        self.assertEqual(twin, {"m1": "d:master/1"})
        self.assertEqual(discogs.link("d:master/1"), "https://www.discogs.com/master/1")

    def test_wrong_key(self):
        self.fake.token = "other"
        self.assertRaises(missing.Refused, self.look_up)

    def test_only_the_name_is_sent(self):
        self.fake.discogs = [(1, "Anna", [single(1, "Zwei", "CD, Album")])]
        self.look_up()
        self.assertNotIn("Eins", str(self.fake.discogs_calls))

    def test_token_file(self):
        folder = tempfile.mkdtemp(prefix="seplayer_discogs_")
        self.addCleanup(shutil.rmtree, folder, True)
        with mock.patch.dict(os.environ, {"SEPLAYER_CONFIG_DIR": folder}):
            self.assertEqual(discogs.load_token(), "")
            self.assertTrue(discogs.save_token("abc"))
            self.assertEqual(discogs.load_token(), "abc")


if __name__ == "__main__":
    unittest.main()
