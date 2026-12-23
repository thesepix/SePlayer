"""Hörverlauf, Statistik, schlaue Listen und Radio."""
import io
import json
import os
import random
import shutil
import tempfile
import unittest
import urllib.error
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from seplayer import missing, plays, smart
from seplayer.plays import DAY, Play, Store
from seplayer.smart import Rule

NOW = 1_800_000_000


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp(prefix="seplayer_plays_")
        self.addCleanup(shutil.rmtree, folder, True)
        patcher = mock.patch.dict(os.environ, {"SEPLAYER_CONFIG_DIR": folder})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.store = Store()
        self.addCleanup(self.store.close)


class TestStatistics(Case):
    def test_ranking(self):
        self.store.add([Play(NOW, "Anna", "Eins", "Album", 100), Play(NOW + 500, "anna", "Zwei", "Album", 50),
                        Play(NOW + 1000, "Bert", "Drei", "", 10), Play(NOW + 1500, "Anna", "Eins", "Album", 100, "x.mp3")])
        ranks = lambda what: [(r.name, r.sub, r.count, r.seconds) for r in plays.ranking(self.store.plays(), what)]
        self.assertEqual(ranks("artists"), [("Anna", "", 3, 250), ("Bert", "", 1, 10)])
        self.assertEqual(ranks("albums"), [("Album", "Anna", 3, 250)])
        self.assertEqual(ranks("songs")[0], ("Eins", "Anna", 2, 200))
        self.assertEqual(plays.ranking(self.store.plays(), "songs")[0].path, "x.mp3")
        self.assertEqual(len(self.store.plays(NOW + 900)), 2)
        self.assertEqual(self.store.heard()[("anna", "eins")], (NOW + 1500, 2))
        self.assertEqual((plays.since("all"), plays.since("week", NOW)), (0, NOW - 7 * DAY))

    def test_same_play_from_two_sources_counts_once(self):
        self.store.add([Play(NOW, "Anna", "Eins", "Album", 100, "x.mp3")])
        self.store.add([Play(NOW + 3, "ANNA", "Eins!", "Album", 100), Play(NOW + 900, "Anna", "Eins")], "lb")
        self.assertEqual([p.at for p in self.store.plays()], [NOW, NOW + 900])


class TestListenBrainz(Case):
    def setUp(self):
        super().setUp()
        self.listens, self.calls, self.fail = [], [], None
        for p in (mock.patch.object(plays.urllib.request, "urlopen", self._open), mock.patch.object(plays, "PAGE", 3),
                  mock.patch.object(plays.time, "sleep")):
            p.start()
            self.addCleanup(p.stop)
        self.lb = plays.ListenBrainz("hörer")

    def _open(self, request, timeout=None):
        url = urlsplit(request.full_url)
        q = parse_qs(url.query)
        self.calls.append(request.full_url)
        if self.fail:
            raise self.fail
        before = int(q.get("max_ts", ["9999999999"])[0])
        found = sorted((x for x in self.listens if x["listened_at"] < before), key=lambda x: -x["listened_at"])
        return io.BytesIO(json.dumps({"payload": {"listens": found[:int(q["count"][0])]}}).encode())

    def hear(self, *numbers):
        self.listens += [{"listened_at": NOW + n * 1000, "track_metadata": {
            "artist_name": "Anna", "track_name": f"Lied {n}", "release_name": "Album",
            "additional_info": {"duration_ms": 60000}}} for n in numbers]

    def titles(self):
        return [p.title for p in self.store.plays()]

    def test_whole_history_then_only_new(self):
        self.hear(*range(8))
        self.lb.sync(self.store)
        self.assertEqual(self.titles(), [f"Lied {n}" for n in range(8)])
        self.assertEqual(self.store.plays()[0].seconds, 60)
        self.assertIn("h%C3%B6rer", self.calls[0])
        self.calls.clear()
        self.lb.sync(self.store)
        self.assertEqual(len(self.calls), 1)
        self.hear(*range(8, 15))
        self.lb.sync(self.store)
        self.assertEqual(self.titles(), [f"Lied {n}" for n in range(15)])

    def test_interrupted_history_goes_on(self):
        self.hear(*range(8))
        stop = [False]
        self.lb.stopped = lambda: stop[0]
        self.lb.sync(self.store, lambda: stop.__setitem__(0, True))
        self.assertEqual(len(self.titles()), 3)
        plays.ListenBrainz("hörer").sync(self.store)
        self.assertEqual(len(self.titles()), 8)

    def test_other_name_starts_over_and_keeps_own_plays(self):
        self.store.add([Play(NOW - 5000, "Bert", "Eigenes")])
        self.hear(1)
        self.lb.sync(self.store)
        self.listens.clear()
        plays.ListenBrainz("andere").sync(self.store)
        self.assertEqual(self.titles(), ["Eigenes"])

    def test_errors(self):
        self.fail = urllib.error.HTTPError("", 404, "", {}, None)
        self.assertRaises(plays.Unknown, self.lb.check)
        self.fail = urllib.error.HTTPError("", 503, "", {}, None)
        self.assertRaises(missing.Busy, self.lb.check)
        self.fail = OSError()
        self.assertRaises(missing.Offline, self.lb.check)


def song(n, rating=5, **more):
    return {"artist": f"A{n}", "title": f"T{n}", "rating": rating, "year": "2001", "genre": "", "rated": "", "duration": 200,
            "djtags": "", "old_comment": "", **more}


class TestSmart(Case):
    def pick(self, files, _known=None, **rule):
        return sorted(smart.pick(Rule("x", **rule), files, _known or {}, NOW, random.Random(1)))

    def test_rules(self):
        files = {"a": song(1), "b": song(2, 4, year="1995"), "c": song(3, 0), "d": song(4, 5, genre="Acid Techno"),
                 "e": song(5, 5, djtags="Breakcore; Breakcore/B-Sides"), "f": song(6, 5, old_comment="removed, double"),
                 "g": song(7, 4, year="")}
        self.assertEqual(self.pick(files), ["a", "b", "d", "e", "g"])  # Aussortiertes nie
        self.assertEqual(self.pick(files, low=0, high=0), ["c"])
        self.assertEqual(self.pick(files, words="acid, breakcore b-sides"), ["d", "e"])
        self.assertEqual(self.pick(files, last=1999), ["b"])
        self.assertEqual(self.pick(files, first=2000), ["a", "d", "e"])
        self.assertEqual(len(self.pick(files, limit=2)), 2)
        heard = {("a1", "t1"): (NOW - 10 * DAY, 3), ("a4", "t4"): (NOW - 200 * DAY, 9)}
        self.assertEqual(self.pick(files, heard, heard="month"), ["b", "d", "e", "g"])
        self.assertEqual(self.pick(files, heard, heard="year"), ["b", "e", "g"])
        self.assertEqual(self.pick(files, heard, heard="never"), ["b", "e", "g"])
        self.assertEqual(smart.pick(Rule("x", order="top"), files, heard, NOW), ["d", "a"])
        files["a"]["rated"], files["b"]["rated"] = "2025-01-01", "2026-01-01"
        self.assertEqual(smart.pick(Rule("x", order="rated"), files, {}, NOW), ["b", "a"])

    def test_radio(self):
        files = {f"p{n}": song(n % 5, 4 + n % 2) for n in range(100)}
        files |= {"mix": song(50, duration=3600), "bad": song(51, 2), "twice": song(52, djtags="Doppelt"), "today": song(53)}
        out = smart.radio(files, {("a53", "t53"): (NOW - DAY, 1)}, NOW, random.Random(2))
        self.assertEqual((len(out), len(set(out))), (60, 60))
        self.assertFalse({"mix", "bad", "twice", "today"} & set(out))
        names = [files[p]["artist"] for p in out]
        self.assertFalse([1 for a, b in zip(names, names[1:]) if a == b])
        self.assertEqual(smart.radio({"a": song(1)}, {}, NOW), ["a"])
        self.assertEqual(smart.radio({}, {}, NOW), [])

    def test_saved_rules(self):
        rules = [Rule("Meine", 3, 4, "Acid", 1990, 1999, "year", "top", 50, "u:1")]
        self.assertTrue(smart.save(rules))
        self.assertEqual(smart.load(), rules)
        self.assertEqual(smart.describe(rules[0]), "3 bis 4 Sterne, Acid, 1990 bis 1999, seit einem Jahr nicht gehört, "
                                                   "das Meistgehörte zuerst, höchstens 50 Titel")
        for r in smart.PRESETS:
            self.assertTrue(smart.describe(r))
        with open(smart._path(), "w", encoding="utf-8") as fh:
            fh.write('{"lists": [{"name": "Rest", "low": "drei", "unknown": 1}]}')
        self.assertEqual(smart.load(), [Rule("Rest")])


if __name__ == "__main__":
    unittest.main()
