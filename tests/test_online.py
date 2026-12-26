"""Ein Album online vergleichen: Ausgabe erkennen, Fehlendes finden (nachgebautes MusicBrainz und Discogs)."""
import os
import shutil
import sys
import tempfile
import unittest
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_musicbrainz import FakeMusicBrainz, pressing  # noqa: E402

from seplayer import check, online  # noqa: E402
from seplayer import tags as taglib  # noqa: E402


def song(n, title, seconds, **more):
    f = {k: "" for k in (*taglib.EXTRA_FIELDS, "comment")}
    f.update(path=f"/m/{n:02d}.flac", track=f"{n:02d}", title=title, artist="The Band", albumartist="The Band", album="Disc", date="2005",
             duration=float(seconds))
    return {**f, **more}


THREE = [("One", 200), ("Two", 180), ("Three", 240)]


class TestLookUp(unittest.TestCase):
    def setUp(self):
        self.fake = FakeMusicBrainz().start(self)
        self.files = [song(n, t, s) for n, (t, s) in enumerate(THREE, 1)]

    def look(self, more=False):
        nap = lambda _s: None
        found, problem = online.look_up(self.files, "Ordner", online.MusicBrainz(sleep=nap),
                                        online.Discogs("abc", sleep=nap) if more else None)
        return found, problem

    def changes(self, found, sure=None):
        return {c.name: c for c in online.changes(self.files, found[0], online.is_sure(found, found[0]) if sure is None else sure)}

    def test_missing_facts_are_found(self):
        self.fake.pressings["g"] = [
            pressing("r1", "g", "Disc", "The Band", THREE, "2005-10-17", "Warp", "WARPCD1"),
            pressing("r2", "g", "Disc", "The Band", [*THREE, ("Bonus", 100)], "2005-10-05", "Beat", "BRC1", "JP", "2005-10-05")]
        found, problem = self.look()
        self.assertEqual((found[0].edition.id, problem), ("r1", ""))
        got = self.changes(found)
        self.assertEqual({k: (c.mine, c.there, c.missing) for k, c in got.items()}, {
            "Label": ("fehlt", "Warp", True), "Katalognummer": ("fehlt", "WARPCD1", True), "Erschienen": ("2005", "2005-10-17", True),
            "MusicBrainz-Kennung": ("fehlt", "gefunden", True)})
        self.assertEqual(got["MusicBrainz-Kennung"].writes["/m/01.flac"], {"mb_track": "rec-One", "mb_group": "g", "mb_album": "r1"})
        self.assertIn("Ausgabe mit 4 Titeln", online.notes(self.files, found[0], found)[0])

    def test_bonus_track_picks_the_other_edition(self):
        self.files.append(song(4, "Bonus (Japan Only)", 100))
        self.fake.pressings["g"] = [pressing("r1", "g", "Disc", "The Band", THREE, "2005", "Warp", "W1"),
                                    pressing("r2", "g", "Disc", "The Band", [*THREE, ("Bonus", 100)], "2005", "Beat", "B1")]
        self.assertEqual(self.look()[0][0].edition.id, "r2")

    def test_equal_editions_are_not_guessed(self):
        self.fake.pressings["g"] = [pressing(i, "g", "Disc", "The Band", THREE, "2005", "Warp", c) for i, c in (("r1", "A"), ("r2", "B"))]
        found, _problem = self.look()
        got = self.changes(found)
        self.assertNotIn("Katalognummer", got)
        self.assertNotIn("mb_album", got["MusicBrainz-Kennung"].writes["/m/01.flac"])
        self.assertIn("mb_album", self.changes(found, sure=True)["MusicBrainz-Kennung"].writes["/m/01.flac"])

    def test_spelling_length_and_gaps(self):
        self.files[0].update(artist="The band", duration=90.0)
        self.files[1]["title"] = "Tow"
        self.files[1]["track"] = ""
        self.fake.pressings["g"] = [pressing("r1", "g", "Disc", "The Band", [("One", 200), ("Tow’s", 180), ("Three", 240), ("Four", 60)],
                                             "2005")]
        self.files[1]["title"] = "Tow's"
        found, _problem = self.look()
        got = self.changes(found)
        self.assertEqual((got["Interpret"].mine, got["Interpret"].there, got["Interpret"].missing), ("The band", "The Band", False))
        self.assertFalse([k for k in got if k.startswith("Titel")])  # gerade und krumme Apostrophe sind dasselbe
        self.assertEqual((got["Nummer"].there, got["Nummer"].missing), ("02", True))
        text = "\n".join(online.notes(self.files, found[0], found))
        self.assertIn("Fehlt bei dir: 04 „Four“ (1:00)", text)
        self.assertIn("„One“ ist bei dir 1:30 lang, online 3:20", text)

    def test_own_year_stays(self):
        self.fake.pressings["g"] = [pressing("r1", "g", "Disc", "The Band", THREE, "2011-01-01", "Warp", "W")]
        found, _problem = self.look()
        self.assertNotIn("Erschienen", self.changes(found))
        year = self.changes(found)["Jahr"]
        self.assertEqual((year.mine, year.there, year.missing), ("2005", "2011-01-01", False))

    def test_only_upper_and_lower_case_is_one_line(self):
        self.fake.pressings["g"] = [pressing("r1", "g", "Disc", "The Band", [("ONE", 200), ("two", 180), ("Three", 240)], "2005")]
        found, _problem = self.look()
        self.assertEqual(len(self.changes(found)["Groß und klein (2 Titel)"].writes), 2)

    def test_other_album_with_the_same_name_is_refused(self):
        self.fake.pressings["g"] = [pressing("r1", "g", "Disc", "The Band", [("Ganz", 1), ("Was", 2), ("Anderes", 3)])]
        self.assertEqual(self.look(), ([], ""))

    def test_name_with_ep_is_found(self):
        self.assertEqual(online.spellings("Disc [LBL 1] EP"), ["Disc [LBL 1] EP", "Disc EP", "Disc"])
        self.assertEqual(online.spellings("EP"), ["EP"])
        for f in self.files:
            f["album"] = "Disc EP"
        self.fake.pressings["g"] = [pressing("r1", "g", "Disc", "The Band", THREE, "2005")]
        self.assertEqual(self.look()[0][0].edition.id, "r1")
        self.assertEqual(len(self.fake.calls), 2)          # eine Suche, einmal die Ausgaben
        self.fake.pressings.clear()
        self.fake.details[7] = self.discogs_disc()
        self.assertEqual(self.look(more=True)[0][0].edition.id, "7")

    def test_other_version_is_no_match(self):
        """Gleiche Titel, aber neu aufgenommen: Label und Nummer der alten CD gehören nicht zu diesem Album."""
        for f in self.files:
            f["album"] = "Disc (Fall version)"
        old = [(t, s + 20) for t, s in THREE]
        self.fake.pressings["g"] = [pressing("r1", "g", "Disc", "The Band", old, "2005", "Warp", "W1")]
        found, problem = self.look()
        self.assertEqual((found[0].edition.id, found[0].other, problem), ("r1", True, ""))
        self.assertNotIn("MusicBrainz-Kennung", self.changes(found))
        self.fake.details[7] = {**self.discogs_disc(), "title": "Disc (Fall version)"}
        found, _problem = self.look(more=True)                    # Discogs kennt die richtige
        self.assertEqual((found[0].edition.id, found[0].other), ("7", False))
        self.fake.details.clear()
        self.assertEqual(self.look(more=True)[0][0].edition.id, "r1")
        self.files[0]["duration"] += 20                           # nur ein Titel anders lang: dieselbe Ausgabe
        for f in self.files:
            f.update(album="Disc", duration=f["duration"] + 20)
        self.files[0]["duration"] -= 60
        self.assertFalse(self.look()[0][0].other)

    def test_wrong_album_name_is_found_by_the_titles(self):
        for f in self.files:
            f["album"] = "Ganz falsch"
        self.fake.pressings["g"] = [pressing("r1", "g", "Disc", "The Band", THREE, "2005")]
        self.fake.pressings["h"] = [pressing("r2", "h", "Sampler", "The Band", [("One", 200), ("Other", 9)], "2006")]
        found, _problem = self.look()
        self.assertEqual([m.edition.id for m in found], ["r1"])
        self.fake.pressings.clear()
        self.fake.details[7] = self.discogs_disc()
        self.assertEqual(self.look(more=True)[0][0].edition.id, "7")

    def test_outdated_id_does_not_stop_the_search(self):
        for f in self.files:
            f["mb_group"] = "weg"
        self.fake.pressings["g"] = [pressing("r1", "g", "Disc", "The Band", THREE, "2005")]
        self.assertEqual(self.look()[0][0].edition.id, "r1")

    @staticmethod
    def discogs_disc():
        return {"id": 7, "title": "Disc", "artists": [{"name": "The Band"}], "labels": [], "formats": [{"name": "File"}],
                "tracklist": [{"type_": "track", "title": t, "duration": f"{s // 60}:{s % 60:02d}"} for t, s in THREE]}

    def test_discogs_helps_out(self):
        self.fake.details[7] = {
            "id": 7, "title": "Disc", "artists": [{"name": "The Band (3)"}], "labels": [{"name": "Klein (2)", "catno": "KL 7"}],
            "released": "2005-03-00", "formats": [{"name": "File"}],
            "tracklist": [{"type_": "heading", "title": "A"}, *({"type_": "track", "title": t, "duration": f"{s // 60}:{s % 60:02d}"}
                                                                for t, s in THREE)]}
        found, _problem = self.look(more=True)
        got = self.changes(found)
        self.assertEqual({k: c.there for k, c in got.items()}, {"Label": "Klein", "Katalognummer": "KL 7", "Erschienen": "2005-03"})

    def test_busy_is_said(self):
        self.fake.busy = 99
        found, problem = self.look()
        self.assertEqual((found, problem), ([], "MusicBrainz ist gerade überlastet."))


class TestTags(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.path = os.path.join(self.dir, "01 - Funkstörung - Lied.wav")
        with wave.open(self.path, "wb") as w:
            w.setparams((1, 1, 8000, 0, "NONE", ""))
            w.writeframes(b"\x80" * 8000)

    def test_online_fields_and_full_date(self):
        fields = {"label": "Warp", "catalog": "W 1", "mb_album": "a", "mb_group": "b", "mb_track": "c", "year": "2005-10-17", "title": "Lied"}
        self.assertTrue(taglib.write_metadata(self.path, fields))
        meta = taglib.read_metadata(self.path)
        self.assertEqual({k: meta[k] for k in ("label", "catalog", "mb_album", "mb_group", "mb_track")}, {k: fields[k] for k in (
            "label", "catalog", "mb_album", "mb_group", "mb_track")})
        self.assertEqual((meta["year"], meta["date"]), ("2005", "2005-10-17"))
        taglib.write_metadata(self.path, {"year": "2005", "title": "Lied 2"})  # der Dialog schreibt nur das Jahr zurück
        self.assertEqual(taglib.read_metadata(self.path)["date"], "2005-10-17")
        taglib.write_metadata(self.path, {"year": "2006", "label": ""})
        meta = taglib.read_metadata(self.path)
        self.assertEqual((meta["date"], meta["label"], meta["catalog"]), ("2006", "", "W 1"))

    def test_lost_letters(self):
        fix = lambda **f: check.lost_letters(self.path, {"artist": "", "title": "", **f})
        self.assertEqual(fix(artist="Funkst rung", title="Lied"), {"artist": "Funkstörung"})
        self.assertEqual(fix(artist="Funkst?rung"), {"artist": "Funkstörung"})
        self.assertEqual(fix(artist="Funkstörung"), {})
        self.assertEqual(fix(artist="Funk st rung"), {})


if __name__ == "__main__":
    unittest.main()
