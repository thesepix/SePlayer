"""DJ-Playlists fürs Handy: Abgleich in beide Richtungen am nachgebauten Server."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
from fake_gonic import USER  # noqa: E402
from test_gonic import FILES, GonicCase  # noqa: E402

from seplayer import djlists, djtags, gonic  # noqa: E402
from seplayer.djlists import DjLists, Known, Remote, pull, push, put_in, take_out  # noqa: E402

W = "Breakcore/New"
NAME = "DJ Breakcore New"


class TestRules(unittest.TestCase):
    def test_put_in_really_belongs_to_the_list(self):
        for tags, want in (([], "Breakcore"), (["Breakcore", "Breakcore/B-Sides"], "Breakcore"), (["Doppelt"], W),
                           (["Aussortiert"], "Breakcore"), (["Breakcore"], "Doppelt"), (["Braindance"], W)):
            self.assertTrue(djtags.chosen(put_in(tags, want), want), (tags, want))
        self.assertEqual(put_in(["Braindance"], W), ["Braindance", "Breakcore", W])

    def test_take_out_keeps_mix_history(self):
        tags = ["Breakcore", W, "Breakcore/Mixed/Rundown 05", "Braindance"]
        self.assertEqual(take_out(tags, W), ["Breakcore", "Breakcore/Mixed/Rundown 05", "Braindance"])
        self.assertEqual(take_out(tags, "Breakcore"), ["Braindance", "Breakcore", "Breakcore/Mixed/Rundown 05"])
        self.assertEqual(take_out(["Breakcore", W], "Breakcore"), [])


class TestDjLists(GonicCase):
    def setUp(self):
        super().setUp()
        self.c = self.client()
        self.lib = gonic.Library(self.c, self.root)
        self.a, self.b, self.d = (self.local(f) for f in (FILES[0], FILES[1], FILES[2]))
        self.ids = {p: self.server.id(f) for p, f in zip((self.a, self.b, self.d), FILES, strict=False)}
        self.known = {}

    def pull(self):
        return pull(self.c, self.lib, [W], self.known)[W]

    def push(self, remote, *paths):
        done = push(self.c, self.lib, W, remote, paths)
        if done:
            self.known[W] = done[0]
        return done

    def songs(self):
        return next(iter(self.server.lists.values()))[1]

    def test_both_directions(self):
        self.assertEqual(self.push(self.pull(), self.a, self.b)[1], 0)
        self.assertEqual(self.server.lists, {"pl-1": [NAME, [self.ids[self.a], self.ids[self.b]], USER]})
        r = self.pull()
        self.assertEqual((r.added, r.removed), ([], []))
        self.push(r, self.a, self.b)
        reads = len(self.server.calls("getPlaylist"))
        self.pull()  # unverändert: nur die Übersicht wird gelesen
        self.assertEqual(len(self.server.calls("getPlaylist")), reads)
        self.server.lists["pl-1"][1] = [self.ids[self.d], self.ids[self.b]]  # am Handy
        r = self.pull()
        self.assertEqual((r.added, r.removed), ([self.d], [self.a]))
        self.push(r, self.b, self.d)
        self.assertEqual(self.songs(), [self.ids[self.d], self.ids[self.b]])  # Reihenfolge vom Handy bleibt
        self.push(self.pull(), self.b)  # hier entfernt: kein „am Handy dazugekommen“
        self.assertEqual(self.songs(), [self.ids[self.b]])
        r = self.pull()
        self.assertEqual((r.added, r.removed), ([], []))

    def test_missing_at_server_is_not_removed_by_hand(self):
        self.push(self.pull(), self.a, self.b)
        self.push(self.pull(), self.a, self.b)
        gone = self.ids[self.a]
        path = self.server.songs.pop(gone)
        self.assertEqual(self.pull().removed, [])
        self.server.songs["tr-99"] = path  # neu eingelesen, neue ID
        songs = self.songs()  # gonic merkt sich Pfade: dieselbe Playlist zeigt danach die neue ID
        songs[songs.index(gone)] = "tr-99"
        self.assertEqual(self.pull().removed, [])
        with self.assertRaises(gonic.GonicError):  # die gemerkte ID gilt nicht mehr
            self.push(Remote("pl-1", self.pull().state, self.known[W].entries), self.a)
        self.known[W].state = []  # so macht es DjSync danach
        r = self.pull()
        self.assertEqual((r.added, r.removed), ([], []))
        self.push(r, self.a, self.b)
        self.assertEqual(sorted(self.songs()), sorted(["tr-99", self.ids[self.b]]))

    def test_deleted_and_recreated(self):
        self.push(self.pull(), self.a, self.b)
        self.server.lists = {"pl-7": [NAME, [self.ids[self.b]], USER]}  # App legt beim Ändern neu an
        r = self.pull()
        self.assertEqual((r.id, r.removed, r.first), ("pl-7", [self.a], False))
        self.server.lists = {}
        self.assertTrue(self.pull().deleted)
        self.known = {}
        self.assertFalse(self.pull().deleted)

    def test_existing_playlist_is_only_merged(self):
        self.server.lists = {"pl-1": [NAME, [self.ids[self.d]], USER], "pl-2": [NAME, [], "fremd"]}
        r = self.pull()
        self.assertEqual((r.id, r.added, r.removed, r.first), ("pl-1", [self.d], [], True))

    def test_change_in_between_writes_nothing(self):
        self.push(self.pull(), self.a)
        r = self.pull()
        self.server.lists["pl-1"][1] = [self.ids[self.d]]
        self.assertIsNone(self.push(r, self.a, self.b))
        self.assertEqual(self.songs(), [self.ids[self.d]])
        self.assertIsNone(push(self.c, self.lib, W, self.pull(), [self.b], cancelled=lambda: True))

    def test_change_right_after_writing_is_seen(self):
        self.push(self.pull(), self.a)
        self.server.lists["pl-1"][1].append(self.ids[self.d])
        self.assertEqual(self.pull().added, [self.d])

    def test_songs_not_on_this_computer_stay(self):
        other = next(i for i, p in self.server.songs.items() if not os.path.isfile(self.local(p)))
        self.server.lists = {"pl-1": [NAME, [other, self.ids[self.a]], USER]}
        self.push(self.pull(), self.a, self.b)
        self.assertEqual(self.songs(), [other, self.ids[self.a], self.ids[self.b]])
        self.push(self.pull(), self.b)
        self.assertEqual(self.songs(), [other, self.ids[self.b]])

    def test_unknown_song_and_empty_list(self):
        self.push(self.pull())
        self.assertEqual(self.songs(), [])
        self.assertEqual(self.push(self.pull(), self.a, self.local("Band/fehlt.mp3"))[1], 1)
        self.assertEqual(self.songs(), [self.ids[self.a]])

    def test_lists_of_another_computer(self):
        lists = djlists.DjLists()
        lists.wants, lists.known = [], {}
        for name, want in (("DJ Braindance New", True), ("DJ Breakcore", True), ("DJ Acid", False), ("DJ Set 2024", False),
                           ("Braindance New", False), (None, False)):
            self.assertEqual(lists.owns({"id": "x", "name": name}), want, name)
        lists.names = djlists.USUAL | djlists.names_of(["Acid"])
        self.assertTrue(lists.owns({"id": "x", "name": "DJ Acid"}))

    def test_file_survives_and_belongs_to_one_server(self):
        lists = DjLists()
        lists.use("a")
        lists.wants, lists.known = [W], {W: Known("pl-1", ["x", 1], [["tr-1", self.a]])}
        lists.save()
        again = DjLists()
        self.assertEqual((again.wants, again.known), (lists.wants, lists.known))
        self.assertTrue(again.owns({"id": "pl-1", "name": "umbenannt"}))
        self.assertTrue(again.owns({"id": "neu", "name": NAME}))
        self.assertFalse(again.owns({"id": "pl-2", "name": "Mix"}))
        again.use("b")
        self.assertEqual((again.wants, again.known), ([W], {}))
        with open(DjLists._file(), "w") as fh:
            fh.write("{kaputt")
        self.assertEqual(DjLists().wants, [])

    def test_lookup_error_is_reported(self):
        with mock.patch.object(self.c, "create_playlist", side_effect=gonic.GonicError("server", "nein")):
            with self.assertRaises(gonic.GonicError):
                push(self.c, self.lib, W, Remote(), [self.a])
        self.assertEqual(djlists.list_name("Breakcore/Bloody Fist"), "DJ Breakcore Bloody Fist")


if __name__ == "__main__":
    unittest.main()
