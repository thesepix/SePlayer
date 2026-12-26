"""Was von einem Label fehlt: Katalognummern, Vergleich, Abfrage (nachgebaut)."""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
from fake_musicbrainz import FakeMusicBrainz, issue  # noqa: E402

from seplayer import labels  # noqa: E402
from seplayer.labels import Label, LabelDiscogs, LabelMB, Mine, Record  # noqa: E402
from seplayer.missing import Artist  # noqa: E402


def record(title, artist, *codes, kind="Album", which=""):
    return Record(which or title, title, artist, kind, [], "2005", list(codes))


class TestCodes(unittest.TestCase):
    def test_number_in_folder(self):
        for folder, code in (("(LAB001) Anna - Eins (2015)", "LAB001"), ("[LAB CD 104] Anna - Eins - 2003", "LABCD104"),
                             ("Anna - 1999 - Eins [kat 080 cd]", "KAT 080 LP"), ("[8LB003] Anna - Eins", "8LB003"),
                             ("LAB 04 - Anna - Eins 1995", "LAB-04"), ("(LAB018LP) Anna - Eins", "LAB018"),
                             ("(LAB019.1) Anna - Eins", "LAB019.1"), ("LAB20 - Anna", "LAB20²")):
            self.assertTrue(labels.codes_in(folder) & labels.codes_of(code), (folder, code))
        for folder, code in (("(LAB005X) Eins", "LAB005Y"), ("[LAB CD 10] Eins", "LAB10"), ("(LAB001) Eins", "LAB010"),
                             ("Anna - 2003 - Eins", "2003"), ("[LAB CD 104] Eins", "LABCD10")):
            self.assertFalse(labels.codes_in(folder) & labels.codes_of(code), (folder, code))

    def test_names_and_folders(self):
        self.assertEqual(labels.label_name("Klein µ (KL001-7xx)"), "Klein Mu")
        self.assertEqual(labels.core("KLEIN Records"), labels.core("Klein (2)"))
        root = os.path.abspath("M")
        album = os.path.join(root, "#Label", "Klein", "Albums", "Eins")
        self.assertEqual(labels.label_folder(album, root), os.path.join(root, "#Label", "Klein"))
        for path in (os.path.join(root, "#Label"), os.path.join(root, "Anna", "Eins"), root, ""):
            self.assertIsNone(labels.label_folder(path, root))


class TestCompare(unittest.TestCase):
    def test_split(self):
        mine = Mine(["(LAB001) Anna - Eins", "(LAB002) Bert - Zwei", "Cleo - Ohne Nummer", "[SAMP 7] Various - Allerlei"],
                    {"anna": Artist("anna", "Anna", 0, {"Drei"})})
        records = [record("Zehn", "Anna", "LAB010"), record("Eins", "Anna", "LAB001LP", "LAB001CD"), record("Drei", "Anna", "LAB003"),
                   record("Vier", "Bert", "LAB004"), record("Ohne Nummer", "Cleo", "LAB099"), record("Hemd", "Various Artists", "SHIRT 1"),
                   record("Ganz Anders", "Bert", "LAB002")]
        here, there, lost, rest = labels.split(Label("", {}, records), mine)
        self.assertEqual([r.title for r in here], ["Eins", "Ganz Anders", "Ohne Nummer"])
        self.assertEqual([r.title for r in there], ["Drei"])                 # liegt beim Künstler
        self.assertEqual([r.title for r in lost], ["Vier", "Zehn"])          # nach Nummer
        self.assertEqual([r.title for r in rest], ["Hemd"])
        self.assertEqual(labels.shown_code(record("X", "Y", "OTHER 5", "LAB005"), {"lab"}), "LAB005")

    def test_merge(self):
        first = [record("Eins", "Anna", "LAB001"), record("Zwei", "Bert", "LAB002")]
        second = [record("Eins", "Anna", "none", which="d:release/1"), record("Zwo", "Bert", "LAB 002 CD", which="d:release/2"),
                  record("Neu", "Cleo", "LAB003", which="d:release/3")]
        out = labels.merge(first, second)
        self.assertEqual([(r.title, r.twin) for r in out], [("Eins", "d:release/1"), ("Zwei", "d:release/2"), ("Neu", "")])


class TestLookUp(unittest.TestCase):
    def setUp(self):
        self.fake = FakeMusicBrainz().start(self)

    def test_musicbrainz(self):
        rows = [issue(f"i{n}", f"g{n}", f"Titel {n}", "Anna", f"LAB{n:03}") for n in range(1, 120)]
        rows += [issue("lp", "g1", "Titel 1", "Anna", "LAB001LP", day="2001"), issue("b", "gb", "Raub", "Anna", "LAB500", status="Bootleg")]
        self.fake.labels = [("l0", "Klein", [issue("x", "gx", "Fremd", "Zoe", "Z1", "l0")]), ("l1", "Klein Records", rows), ("l2", "Kleiner", [])]
        which, records = labels.look_up(LabelMB(sleep=lambda s: None), "Klein", Mine(["(LAB001) Anna - Titel 1"]))
        self.assertEqual((which, len(records)), ("l1", 119))
        self.assertEqual((records[0].codes, records[0].day), (["LAB001", "LAB001LP"], "2001"))
        self.assertEqual(labels.look_up(LabelMB(sleep=lambda s: None), "Klein", Mine(["Etwas"])), ("", []))
        self.assertEqual(labels.look_up(LabelMB(sleep=lambda s: None), "Klein", Mine(["Etwas"]), True)[0], "l1")

    def test_discogs(self):
        row = lambda i, title, form, **kw: {"id": i, "title": title, "artist": "Anna (2)", "catno": "LAB001, LAB001B", "format": form, "year": 2005, **kw}
        self.fake.label_pages = {7: ("Klein (3)", [row(1, "Eins", '12", EP', thumb="https://i.discogs.com/1.jpg"), row(2, "Eins", "CD, EP", year=2003),
                                                   row(3, "Raub", "LP, Unofficial"), row(4, "Alle", "CD, Comp", catno="none", year=0)])}
        which, records = labels.look_up(LabelDiscogs("abc", sleep=lambda s: None), "Klein", Mine(["LAB001 - Anna - Eins"]))
        self.assertEqual(which, "7")
        self.assertEqual([(r.title, r.artist, r.kind, r.day, r.codes) for r in records],
                         [("Eins", "Anna", "EP", "2003", ["LAB001", "LAB001B"]), ("Alle", "Anna", "Compilation", "", [])])
        self.assertEqual(records[0].image, "https://i.discogs.com/1.jpg")

    def test_store(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        with mock.patch.dict(os.environ, {"SEPLAYER_CONFIG_DIR": folder}):
            store = labels.Store()
            self.addCleanup(store.close)
            label = Label("2026-01-01", {"MusicBrainz": "l1"}, [record("Eins", "Anna", "LAB001")], ["MusicBrainz"])
            store.save("k", label)
            self.assertEqual(store.load("k"), label)
            store.set_name("k", "Klein & Fein")
            self.assertEqual((store.load("k"), store.name("k")), (None, "Klein & Fein"))
            store.set_name("k", "")
            self.assertEqual(store.name("k"), "")


if __name__ == "__main__":
    unittest.main()
