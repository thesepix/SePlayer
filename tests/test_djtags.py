"""DJ-Tags: Regeln, alte Kommentare, Schreiben in Dateien."""
import os
import shutil
import tempfile
import unittest
import wave

from seplayer import djtags as dj
from seplayer import tags as taglib


class TestRules(unittest.TestCase):
    def test_add_brings_group_and_remove_takes_all_below(self):
        tags = dj.add([], "Breakcore/Mixed/Rundown 5")
        self.assertEqual(tags, ["Breakcore", "Breakcore/Mixed/Rundown 05"])
        self.assertEqual(dj.split("Breakcore; Breakcore/Mixed/Rundown 5; Breakcore/Mixed/Rundown 05"), tags)  # alt und neu
        self.assertEqual(dj.remove(tags, "Breakcore/Mixed/Rundown 5"), ["Breakcore"])
        self.assertEqual(dj.tidy("Braindance/Mixed/Roundup 13"), "Braindance/Mixed/Roundup 13")
        self.assertTrue(dj.has(tags, "Breakcore/Mixed"))
        self.assertFalse(dj.has(tags, "Break"))
        self.assertEqual(dj.add(tags, "breakcore"), tags)
        self.assertEqual(dj.remove(dj.add(tags, "Braindance/New"), "Breakcore"), ["Braindance", "Braindance/New"])

    def test_text_form(self):
        text = "Breakcore; Breakcore/New; Doppelt"
        self.assertEqual(dj.join(dj.split(text)), text)
        self.assertEqual(dj.split(" ;Breakcore ; breakcore;/;"), ["Breakcore"])
        self.assertEqual(dj.short("Breakcore; Breakcore/New; Breakcore/Mixed/Rundown 5; Doppelt"),
                         "Breakcore New, Rundown 05 · Doppelt")
        self.assertEqual(dj.short("Breakcore; Breakcore/Mixed/Rundown 5; Braindance/New"),
                         "Rundown 05 · Braindance New")
        self.assertEqual(dj.parse_genre("braindance  Techno"), "Braindance/Techno")
        self.assertEqual(dj.parse_genre("Breakcore new"), "Breakcore/New")
        self.assertEqual(dj.parse_genre("Dub; Step/x"), "Dub Step x")

    def test_choice_leaves_out_b_sides_and_doubles(self):
        self.assertTrue(dj.chosen(["Breakcore"], "Breakcore"))
        b = ["Breakcore", "Breakcore/B-Sides"]
        self.assertFalse(dj.chosen(b, "Breakcore"))
        self.assertTrue(dj.chosen(b, "Breakcore/B-Sides"))
        self.assertFalse(dj.chosen(["Breakcore", "Doppelt"], "Breakcore"))
        self.assertTrue(dj.chosen(["Breakcore", "Doppelt"], "Doppelt"))

    def test_old_comments(self):
        for text, want, sure in (
                ("Breakcore All", "Breakcore", True), ("Braindance B-Sides", "Braindance B-Sides", True),
                ("Breakcore Rundown Nineteen", "Rundown 19", True),
                ("Braindance Roundup 09", "Roundup 09", True),
                ("Braindance Roundup 10 + Breakcore Rundown 3", "Roundup 10 · Rundown 03", True),
                ("Breakcore Rundown 23 oder 22 oder so", "Rundown 21", False),
                ("removed, double", "Doppelt", True), ("Breakcore 2024 - Double?", "Doppelt", False),
                ("removed, not good enough", "Aussortiert", False), ("Braindance 2025", "Braindance", True), ("Jungle 2024", "Jungle", True),
                ("Breakcore, Oldschool 2024", "Breakcore Oldschool", False), ("Breakcore B-Sides 2024", "Breakcore B-Sides", True),
                ("Rock, ganz cool aber kein Braindance", "", False), ("lustig aber nicht braindance", "", False),
                ("Braindance, Acid", "Braindance Acid", False), ("Braindance 202", "Braindance", True),
                ("Braindance, Acid, mag ich nicht", "Braindance Acid", False), ("kein Braindance", "", False), ("Jungle B-Sides", "Jungle B-Sides", True),
                ("Visit https://breakcore.example", "", True), ("Piano", "", True), ("", "", True)):
            tags, ok = dj.from_comment(text)
            self.assertEqual((dj.short(dj.join(tags)), ok), (want, sure), text)


class TestFile(unittest.TestCase):
    def test_own_field_leaves_everything_else(self):
        folder = tempfile.mkdtemp(prefix="seplayer_dj_")
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "a.wav")
        with wave.open(path, "wb") as w:
            w.setparams((1, 2, 8000, 0, "NONE", ""))
            w.writeframes(b"\0\0" * 800)
        taglib.write_metadata(path, {"title": "A", "comment": "Breakcore All"})
        taglib.write_rating(path, 4)
        before = taglib.read_metadata(path)
        self.assertTrue(taglib.write_dj(path, "Breakcore; Breakcore/New"))
        after = taglib.read_metadata(path)
        self.assertEqual(after["djtags"], "Breakcore; Breakcore/New")
        self.assertEqual(taglib.read_dj(path), ("Breakcore; Breakcore/New", "Breakcore All"))
        self.assertEqual({**after, "djtags": "", "size": 0}, {**before, "size": 0})
        self.assertTrue(taglib.write_dj(path, ""))
        self.assertEqual(taglib.read_metadata(path)["djtags"], "")


if __name__ == "__main__":
    unittest.main()
