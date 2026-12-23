"""Runde „Neu bewerten“ (seplayer/rounds.py) gegen den nachgebauten Server."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from test_gonic import A, B, GonicCase  # noqa: E402

from seplayer import gonic, rounds  # noqa: E402
from seplayer.rounds import Entry  # noqa: E402


class TestRounds(GonicCase):
    def setUp(self):
        super().setUp()
        self.round = rounds.Round()
        self.a, self.b = self.local(A), self.local(B)

    def sync(self, r=None):
        r, c = r or self.round, self.client()
        return r.apply(r.exchange(c, gonic.Library(c, self.root)))

    def names(self):
        return {v[0]: v[1] for v in self.server.lists.values()}

    def test_names(self):
        self.assertEqual(rounds.parse("Neu bewerten, früher 4"), ("old", 4))
        self.assertEqual(rounds.parse("Neu bewertet am 2026-12-23"), ("done", "2026-12-23"))
        for name in ("Neu bewerten, früher 6", "Neu bewertet am Montag", "Neu bewerten", None):
            self.assertIsNone(rounds.parse(name))

    def test_two_devices(self):
        self.round.set({self.a: Entry(4), self.b: Entry(4)})
        self.sync()
        other = rounds.Round()
        other.tracks, other.waiting = {}, {}
        self.assertTrue(self.sync(other))
        self.assertTrue(other.pending(self.a))
        other.set({self.a: Entry(4, "2026-12-23")})
        self.round.set({self.b: Entry(4, "2026-12-22")})  # gleichzeitig hier
        self.sync(other)
        self.sync()
        self.assertEqual(self.round.get(self.a), Entry(4, "2026-12-23"))
        self.assertEqual(self.round.get(self.b), Entry(4, "2026-12-22"))
        self.round.set({self.a: None, self.b: None})
        self.sync()
        self.assertEqual(self.names(), {})
        self.assertTrue(self.sync(other))
        self.assertEqual(other.tracks, {})

    def test_change_during_exchange_stays(self):
        self.round.set({self.a: Entry(3)})
        c = self.client()
        result = self.round.exchange(c, gonic.Library(c, self.root))
        self.round.set({self.a: Entry(3, "2026-12-23")})
        self.round.apply(result)
        self.assertEqual(self.round.get(self.a).done, "2026-12-23")
        self.assertEqual(len(rounds.Round().waiting), 1)  # auch nach einem Neustart
        self.sync()
        self.assertEqual(sorted(self.names()), ["Neu bewerten, früher 3", "Neu bewertet am 2026-12-23"])

    def test_unknown_to_the_server_stays_here(self):
        path = os.path.join(self.root, "Neu", "Gibt es dort nicht.mp3")
        self.round.set({path: Entry(2), self.a: Entry(1)})
        self.sync()
        self.sync()
        self.assertEqual((self.round.get(path), self.round.waiting), (Entry(2, "", True), {}))


if __name__ == "__main__":
    unittest.main()
