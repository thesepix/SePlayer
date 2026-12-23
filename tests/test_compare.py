"""Jahre und Titelnummern gegen die Ausgaben bei MusicBrainz."""
import unittest

from seplayer import compare
from seplayer.compare import Edition
from seplayer.missing import Release


def files(*titles, year="2001", album="Album", artist="Band", numbers=None):
    return {f"{n}.mp3": {"artist": artist, "title": t, "album": album, "year": year,
                         "track": str((numbers or range(1, 99))[n])} for n, t in enumerate(titles)}


R = Release("r1", "Album", "Album", [], "2001-05-01")


class TestCompare(unittest.TestCase):
    def check(self, mine, *editions):
        f = compare.compare("x", mine, R, list(editions), "Band", "Album")
        return f.year, f.numbers

    def test_year(self):
        e = Edition("2009", [["A", "B"]])
        self.assertEqual(self.check(files("A", "B"), e), ("", []))
        self.assertEqual(self.check(files("A", "B", year="2009-01-01"), e), ("", []))  # Neuauflage
        self.assertEqual(self.check(files("A", "B", year="2005"), e), ("2001", []))
        self.assertEqual(self.check(files("A", "B", year=""), e), ("2001", []))

    def test_numbers(self):
        cd = Edition("2001", [["Intro", "Alpha", "Beta (feat. C)", "Gamma"]])
        self.assertEqual(self.check(files("Intro", "Alpha", "Beta", "Gamma"), cd)[1], [])
        self.assertEqual(self.check(files("Intro", "Alpha", "Beta", "Gamma", numbers=[1, 3, 2, 0]), cd)[1],
                         [("Alpha", 3, 2), ("Beta", 2, 3), ("Gamma", 0, 4)])
        other = Edition("2001", [["Intro", "Beta", "Alpha", "Gamma"]])
        self.assertEqual(self.check(files("Intro", "Beta", "Alpha", "Gamma"), cd, other)[1], [])  # eine Ausgabe passt

    def test_two_discs_and_double_titles(self):
        e = Edition("2001", [["Alpha", "Beta"], ["Alpha", "Delta"]])
        self.assertEqual(self.check(files("Alpha", "Beta", "Alpha", "Delta", numbers=[1, 2, 1, 2]), e)[1], [])
        self.assertEqual(self.check(files("Alpha", "Beta", "Alpha", "Delta"), e)[1], [])
        self.assertEqual(self.check(files("Alpha", "Alpha", "Alpha", "Beta", "Delta"), Edition("", [["Alpha", "Beta", "Delta", "E", "F"]]))[1], [])

    def test_unclear_is_not_reported(self):
        e = Edition("2001", [["Alpha", "Beta", "Gamma"]])
        for mine in (files("Alpha", "Ganz anders", numbers=[3, 2]), files("Beta", numbers=[1]),
                     files("Alpha (Remix)", "Beta", numbers=[3, 2])):
            self.assertEqual(self.check(mine, e)[1], [])

    def test_which_album(self):
        self.assertEqual(compare.album_of("M/Band/[2001] X", files("A", "B", album="")), ("band", "[2001] X"))
        mixed = files("A", artist="Anna", album="S") | {"9": files("B", artist="Bert", album="S")["0.mp3"]}
        self.assertIsNone(compare.album_of("x", mixed))
        guests = {n: {**f, "artist": a} for (n, f), a in zip(files("A", "B", "C").items(), ("Band", "Band & X", "Band feat. Y"))}
        self.assertEqual(compare.album_of("x", guests)[0], "band")
        self.assertIsNone(compare.album_of("x", {}))
        rs = [R, Release("r2", "Album (Remixes)", "EP", ["Remix"], "2003"), Release("r3", "Same", "EP", [], ""),
              Release("r4", "Same", "Album", [], "")]
        pick = lambda name: getattr(compare.release_of(name, "Band", rs), "id", None)
        self.assertEqual([pick(n) for n in ("album", "[2001] Album [CAT 1]", "Band - Album EP", "Album Remixes", "Same", "Albun", "")],
                         ["r1", "r1", "r1", "r2", None, None, None])

    def test_answer(self):
        r = {"date": "2001-05-01", "media": [{"tracks": [{"title": "A"}]}, {}]}
        self.assertEqual(compare.editions({"releases": [r, r, {"media": None}]}), [Edition("2001", [["A"]]), Edition("", [])])
        fact = compare.Fact("x", "r", "Band", "Album", numbers=[("A", 0, 1), ("B", 3, 2)])
        self.assertEqual(compare.describe_numbers(fact, 1), "„A“ ist bei dir ohne Nummer, dort 1; und 1 weitere")


if __name__ == "__main__":
    unittest.main()
