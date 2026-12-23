"""Sterne und Genres vom Handy (Playlists als Eingang) und die Genre-Auswahl."""
import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
from fake_gonic import USER  # noqa: E402
from test_gonic import FILES, OTHER, A, B, GonicCase  # noqa: E402

from seplayer import genres, gonic, inbox  # noqa: E402


class TestGenres(unittest.TestCase):
    def test_split_and_choose(self):
        self.assertEqual(genres.split("Braindance, Glitch"), ["Braindance", "Glitch"])
        self.assertEqual(genres.split("Other"), [])
        self.assertEqual(genres.choose("", "Breakcore"), "Breakcore")
        self.assertEqual(genres.choose("Breakcore", "Breakcore", "Noise"), "Breakcore, Noise")
        self.assertEqual(genres.choose("Breakcore, Noise", "Breakcore", "Noise"), "Breakcore")
        self.assertEqual(genres.choose("Breakcore, Noise", "Breakcore"), "")
        self.assertEqual(genres.choose("Breakcore, Noise", "Braindance", "Acid"), "Braindance, Acid")

    def test_own(self):
        self.assertTrue(genres.is_own("Footwork") and genres.is_own("Techno, Schranz"))
        self.assertFalse(genres.is_own("Techno, Acid") or genres.is_own("Other") or genres.is_own("Techno"))
        got = genres.table(["Footwork", "Techno, Schranz", "Techno, Acid", "", "Footwork, Intro"])
        self.assertEqual((got["Footwork"], got["Techno"]), (["Intro"], [*genres.MAIN["Techno"], "Schranz"]))
        self.assertNotIn("Schranz", genres.MAIN["Techno"])

    def test_phone_has_the_same_list(self):
        path = os.path.join(os.path.dirname(__file__), "..", "handy/app/src/main/java/net/seplayer/handy/Genres.kt")
        with open(path, encoding="utf-8") as fh:
            table = fh.read().split("val main", 1)[1].split("\n    )\n", 1)[0]
        there = {m[1]: tuple(re.findall(r'"([^"]+)"', m[2])) for m in re.finditer(r'"([^"]+)" to (.*?)(?=\n        "|$)', table, re.S)}
        self.assertEqual(there, genres.MAIN)


class TestInbox(GonicCase):
    def lists(self, *lists):
        self.server.lists = {f"pl-{n}": [name, [self.server.id(f) for f in files], USER]
                             for n, (name, files) in enumerate(lists, 1)}

    def test_names(self):
        self.assertEqual(inbox.parse("Handy Sterne 0"), ("rating", 0))
        self.assertEqual(inbox.parse("Handy Genre ohne"), ("genre", ""))
        for name in ("Handy Sterne 6", "Handy Sterne ", "Handy Genre ", "Handy", "DJ Breakcore", None):
            self.assertIsNone(inbox.parse(name))

    def test_pull_and_clear(self):
        self.lists(("Handy Sterne 4", [A, OTHER]), ("Handy Genre Breakcore", [A, B]), ("Meine", [A]))
        c = self.client()
        post = inbox.pull(c, self.root)
        self.assertEqual(post.changes, {self.local(A): {"rating": 4, "genre": "Breakcore"},
                                        self.local(B): {"genre": "Breakcore"}})
        new = next(f for f in FILES if f not in (A, B, OTHER))
        self.server.lists["pl-2"][1].append(self.server.id(new))  # inzwischen am Handy dazugekommen
        inbox.clear(c, post, {self.local(B)})
        self.assertEqual({v[0]: v[1] for v in self.server.lists.values()}, {
            "Handy Sterne 4": [self.server.id(OTHER)],  # gibt es hier nicht
            "Handy Genre Breakcore": [self.server.id(B), self.server.id(new)], "Meine": [self.server.id(A)]})

    def test_someone_elses_list_is_ignored(self):
        self.lists(("Handy Sterne 4", [A]))
        self.server.lists["pl-1"][2] = "jemand"
        self.assertEqual(inbox.pull(self.client(), self.root).changes, {})

    def test_missing_stars(self):
        self.server.ratings = {self.server.id(A): 4, self.server.id(B): 3}
        folder = os.path.dirname(self.local(A))
        with mock.patch.object(inbox.taglib, "read_rating", lambda p: 0):
            c = self.client()
            found, _lost = inbox.missing_stars(c, gonic.Library(c, self.root), folder)
            self.assertEqual(found.get(self.local(A)), 4)
            self.assertNotIn(self.local(A), inbox.missing_stars(c, gonic.Library(c, self.root), folder, {self.local(A)})[0])

    def test_renamed_files_get_their_stars_back(self):
        self.server.ratings = {self.server.id(B): 3}
        folder, c, seen = os.path.dirname(self.local(A)), self.client(), {}
        with mock.patch.object(inbox.taglib, "read_rating", lambda p: 4 if p in (self.local(A), self.local(B)) else 0):
            found, lost = inbox.missing_stars(c, gonic.Library(c, self.root), folder)
            self.assertEqual((found, lost), ({}, {self.local(A): 4}))
            self.assertEqual(inbox.lost_stars(c, self.root, {}, {self.local(A)}), {})  # am Handy gerade geändert
            self.assertEqual(inbox.lost_stars(c, self.root, seen), {self.local(A): 4})
            self.assertEqual(inbox.lost_stars(c, self.root, seen), {})  # schon nachgesehen


if __name__ == "__main__":
    unittest.main()
