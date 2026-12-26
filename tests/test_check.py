"""Prüfregeln, Ampel-Gedächtnis und Cover-Verkleinerung, ohne Fenster."""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from seplayer import check, marks

DIR = os.path.join("X:" + os.sep, "Label", "[1996] Hello")
GOOD = {"name": "Cover.jpg", "side": (500, 500), "kb": 60, "md5": "c"}


def album(n=3, **over):
    files = {}
    for i in range(1, n + 1):
        f = {"track": f"{i:02d}", "disc": "", "title": f"Stück {i}", "artist": "Band", "album": "Hello", "year": "1996",
             "genre": "IDM", "comment": "", "rating": 4, "rated": date.today().isoformat(), "duration": 100.0 + i, "djtags": "Ambient", "old_comment": "",
             "cover": "c", **over}
        files[os.path.join(DIR, f"{i:02d} - Band - Stück {i}.mp3")] = f
    return files


class TestRules(unittest.TestCase):
    def kinds(self, files, others=(), cover=GOOD):
        return [f.kind for f in check.findings(DIR, files, {DIR: list(others)}, {DIR: cover})]

    def change(self, i, **over):
        files = album()
        files[sorted(files)[i]].update(over)
        return files

    def test_a_tidy_album_has_no_findings(self):
        self.assertEqual(self.kinds(album(), ["Cover.jpg"]), [])

    def test_each_rule(self):
        for files, kind in ((self.change(0, track=""), "nummer"), (self.change(0, track="2"), "nummer"),
                            (self.change(1, track="A1"), "nummer"), (self.change(1, rating=0), "sterne"),
                            (self.change(1, djtags=""), "dj"), (self.change(1, year="2011"), "tags"),
                            (self.change(1, genre="Other"), "genre"), (self.change(1, genre=""), "genre"), (self.change(1, title=""), "tags"),
                            (self.change(1, album="Bye"), "tags"), (self.change(1, cover=""), "cover"),
                            (self.change(1, cover="x"), "cover"),
                            (self.change(1, comment="Visit https://band.bandcamp.com"), "kommentar")):
            with self.subTest(kind):
                self.assertIn(kind, self.kinds(files))
        self.assertEqual(self.kinds(album(), ["info.nfo"]), ["dateien"])

    def test_score(self):
        def points(files, others=(), cover=GOOD):
            return check.score(check.findings(DIR, files, {DIR: list(others)}, {DIR: cover}, compared=True), len(files))[0]
        self.assertEqual(sum(check.POINTS.values()), 100)
        self.assertEqual(points(album()), 100)
        self.assertEqual(points(album(djtags="")), 100)          # nur ein Hinweis
        self.assertEqual(points(album(rating=0)), 80)
        self.assertEqual(points(self.change(0, rating=0)), 93)   # ein Titel von dreien
        self.assertEqual(points(album(), cover=None), 92)
        self.assertEqual(points(album(cover=""), cover=None), 85)
        self.assertEqual(points(album(genre="")), 90)
        self.assertLess(points(self.change(0, year="")), 100)
        self.assertGreater(points(album(year="")), points(album(year="", album="")))
        found = check.findings(DIR, album(), {DIR: []}, {DIR: GOOD}, compared=False)
        self.assertEqual(([f.kind for f in found], check.score(found, 3)[0]), (["online"], 90))
        self.assertEqual(check.findings(DIR, album(), {}, {}, loose=True, compared=False), [])
        bad = album(rating=0, genre="", comment="www.x.com", track="", title="", artist="", album="", year="", cover="")
        self.assertEqual(points({p.replace(" - ", "_"): f for p, f in bad.items()}, ["a.txt"], None), 10)

    def test_loose_tracks_need_less(self):
        files = album(track="", album="", year="", cover="")
        found = check.findings(DIR, files, {DIR: ["a.txt"]}, {DIR: None}, loose=True)
        self.assertEqual((found, check.score(found, 3, True)[0]), ([], 100))
        found = check.findings(DIR, album(artist="", rating=0), {}, {}, loose=True)
        self.assertEqual([f.kind for f in found], ["tags", "sterne"])
        self.assertEqual(sum(check.LOOSE_POINTS.values()), 100)

    def test_which_folder_is_loose(self):
        at = lambda *parts: os.path.join("X:" + os.sep, *parts)
        for folder, above, chosen, loose in (
                (at("Band"), True, None, True), (at("Band"), False, None, False),
                (at("Band", "[1996] Hello"), True, None, False),            # Album mit Unterordner
                (at("#Intros", "Lustiges"), False, None, True), (at("#Intros", "Lustiges"), False, (False, False), False),
                (at("Band"), True, (True, False), False), (at("Band"), True, (False, False), True),
                (at("Band", "[1996] Hello"), False, (False, True), True)):
            with self.subTest(folder=folder, chosen=chosen):
                self.assertEqual(bool(check.is_loose(folder, above, chosen)), loose)

    def test_numbers_have_two_digits(self):
        files = album(track="1", title="", artist="")
        path = sorted(files)[0]
        self.assertTrue(check.is_short_number(path, files[path]))
        self.assertFalse(check.is_short_number(path[:-3] + "m4a", files[path]))  # kann keine führende Null
        for text, want in (("1", "01"), ("1/12", "01/12"), ("12", "12"), ("01", "01"), ("A1", "A1"), ("", ""), ("0", "0"), ("101", "101")):
            self.assertEqual(check.taglib.tidy_track(text), want)
        found = [f for f in check.findings(DIR, self.change(0, track="1"), {}, {DIR: GOOD}) if f.fix == "pad"]
        self.assertEqual([(f.kind, len(f.paths)) for f in found], [("nummer", 1)])

    def test_old_stars(self):
        def found(day, confirmed=""):
            files = album(rated=day)
            f = check.findings(DIR, files, {}, {DIR: GOOD}, confirmed)
            return [x.kind for x in f], check.score(f, 3)[0]
        today = date.today()
        old = (today - timedelta(days=800)).isoformat()
        fresh = (today - timedelta(days=700)).isoformat()
        self.assertEqual(found(fresh), ([], 100))
        self.assertEqual(found(old), (["alt"], 100))
        self.assertEqual(found(old, fresh), ([], 100))    # später grün markiert
        self.assertEqual(found(""), (["datum"], 100))     # nur ein Hinweis

    def test_gap_in_the_numbers(self):
        files = album()
        del files[sorted(files)[1]]
        self.assertEqual([f.text for f in check.findings(DIR, files, {}, {DIR: GOOD})], ["Nummer 2 fehlt in der Reihe"])

    def test_cover_rules(self):
        self.assertEqual(check.cover_problem(GOOD), "")
        self.assertEqual(check.cover_problem({**GOOD, "side": (500, 250)}), "")
        for bad in (None, {**GOOD, "side": (1400, 1400)}, {**GOOD, "side": None}, {**GOOD, "kb": 300}):
            self.assertTrue(check.cover_problem(bad))

    def test_names_ignore_characters_windows_forbids(self):
        f = {"track": "3", "artist": "AC/DC", "title": "Why?"}
        self.assertTrue(check.name_fits("03 - AC-DC - Why.mp3", f))
        self.assertFalse(check.name_fits("04 - AC-DC - Why.mp3", f))
        self.assertFalse(check.name_fits("AC-DC - Why.mp3", f))

    def test_number_in_name(self):
        for name, number in (("07 - A - B.mp3", 7), ("1. B.mp3", 1), ("A - EP - 03 B.flac", 3), ("A - 99 - B.mp3", None), ("1999 - B.mp3", None), ("B.mp3", None), ("00 - B.mp3", None)):
            self.assertEqual(check.number_in_name(name), number, name)


class TestLoose(unittest.TestCase):
    def folder(self, *names, **over):
        files = {}
        for n, name in enumerate(names):
            base = next(iter(album(1).values()))
            files[os.path.join("X:" + os.sep, "Band", name + ".mp3")] = {**base, "track": "", "album": "", "cover": "", "title": name, **over}
        return files

    def test_seen_in_the_content(self):
        path, look = os.path.join("X:" + os.sep, "Band"), check.looks_loose
        self.assertTrue(look(path, self.folder("a", "b", "c")))
        self.assertTrue(look(path, self.folder("a")))
        self.assertFalse(look(path, self.folder("a", "b", "c", track="01")))
        self.assertFalse(look(path, self.folder("01 - a", "02 - b", "03 - c")))
        self.assertFalse(look(path, self.folder("a", "b", "c", album="Hello")))   # hier fehlen nur die Nummern
        self.assertFalse(look(DIR, self.folder("a", "b", "c")))
        self.assertFalse(look(path, {}))

    def test_no_number_name_or_cover_errors(self):
        path = os.path.join("X:" + os.sep, "Band")
        kinds = lambda files, *others: [f.kind for f in check.findings(path, files, {path: list(others)}, {path: None}, loose=True, single=True)]
        self.assertEqual(kinds(self.folder("A", "B")), ["bild"])
        self.assertEqual(kinds(self.folder("A", "B"), "Cover_Default.jpg"), [])
        self.assertEqual(kinds(self.folder("A", "b"), "cover_default.JPG"), ["klein"])
        self.assertEqual(kinds(self.folder("a", "b"), "Cover_Default.jpg"), [])     # durchgehend klein ist Absicht

    def test_default_picture_in_an_album(self):
        kinds = lambda files, cover=None: [f.kind for f in check.findings(DIR, files, {DIR: ["Cover_Default.jpg"]}, {DIR: cover})]
        self.assertEqual(kinds(album(cover="")), [])
        self.assertEqual(kinds(album(), GOOD), ["dateien"])      # es gibt ein richtiges, das Standardbild ist überholt

    def test_a_single_track_needs_no_number(self):
        files = {os.path.join(DIR, "Band - Stück 1.mp3"): {**next(iter(album(1).values())), "track": ""}}
        self.assertEqual([f.kind for f in check.findings(DIR, files, {DIR: []}, {DIR: GOOD})], [])


class TestMarks(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        p = mock.patch.dict(os.environ, {"SEPLAYER_CONFIG_DIR": self.dir})
        p.start()
        self.addCleanup(p.stop)

    def make(self, *parts):
        path = os.path.join(self.dir, *parts)
        os.makedirs(path)
        return path

    def test_kept_and_removed(self):
        a = self.make("A")
        marks.Marks().set(a, marks.OK)
        self.assertEqual(marks.Marks().get(a), marks.OK)
        self.assertEqual(marks.Marks().confirmed(a), date.today().isoformat())
        marks.Marks().set(a, None)
        self.assertEqual(marks.Marks().confirmed(a), "")
        self.assertIsNone(marks.Marks().get(a))

    def test_follows_a_renamed_folder_but_not_a_copy(self):
        a, copy = self.make("A"), self.make("Kopie")
        m = marks.Marks()
        m.set(a, marks.OK, "s")
        self.assertFalse(m.adopt({copy: "s"}))
        self.assertIsNone(m.get(copy))
        new = os.path.join(self.dir, "Neu")
        os.rename(a, new)
        self.assertTrue(m.adopt({new: "s"}))
        self.assertEqual((marks.Marks().get(new), marks.Marks().get(a)), (marks.OK, None))

    def test_loose_choice_covers_everything_below(self):
        a, m = self.make("K", "A"), marks.Marks()
        above = os.path.dirname(a)
        m.set_loose(a, False)
        m.set_loose(above, True)
        self.assertEqual(marks.Marks().chosen_loose(a), (False, True))
        m.set_loose(a, False)
        self.assertEqual((m.is_loose(a, False), m.is_loose(above, True)), (False, True))
        m.set_loose(above, None)
        self.assertIsNone(marks.Marks().chosen_loose(a))

    def test_summary_above(self):
        a, b = self.make("K", "A"), self.make("K", "B")
        m = marks.Marks()
        m.set_albums([a, b])
        m.set(a, marks.OK)
        self.assertEqual(m.below(os.path.join(self.dir, "K")), (2, 1, 0))
        m.set(b, marks.TODO)
        self.assertEqual(m.below(os.path.join(self.dir, "K")), (2, 1, 1))

    def test_broken_file_is_set_aside(self):
        with open(os.path.join(self.dir, marks.FILE), "w") as fh:
            fh.write("{kaputt")
        marks.Marks().set(self.make("A"), marks.OK)
        self.assertTrue(os.path.exists(os.path.join(self.dir, marks.FILE + ".defekt")))


if __name__ == "__main__":
    unittest.main()
