"""Umbenannte Dateien bleiben in Playlists, bei den Herzen und beim Melden (seplayer/follow.py)."""
import itertools
import os
import unittest
from unittest import mock

from test_gonic import ALBUM, A, B, C, GonicCase

from seplayer import follow, gonic

NEW_B = f"{ALBUM}/02 - Band - Grüße.flac"
NEW_ALBUM = "µ-Ziq/[1996] In Pine Effect"


class TestFollow(GonicCase):
    def setUp(self):
        super().setUp()
        self.server.lists = {"pl-1": ["Meine", [self.server.id(p) for p in (A, B, C)], "tester"],
                             "pl-2": ["Fremde", [self.server.id(B)], "wer"]}
        self.box, self.count = self.sync(), itertools.count()

    def rename(self, *pairs, tell=False, scan=True):
        moved = {self.local(a): self.local(b) for a, b in pairs}
        for old, new in moved.items():
            os.makedirs(os.path.dirname(new), exist_ok=True)
            os.rename(old, new)
        if tell:
            self.box.moved(moved)
        if scan:
            self.scan(*pairs)

    def scan(self, *pairs):
        """Der Server liest neu ein: Für ihn sind es neue Titel und neue Ordner."""
        for old, new in pairs:
            del self.server.songs[self.server.id(old)]
            self.server.songs[f"tr-neu{next(self.count)}"] = new
            self.server.dirs.setdefault(new.rpartition("/")[0], "al-neu")
        self.box.library.forget()

    def repair(self, hearts=()):
        shelf = self.box.shelf
        return shelf.repair(self.box.follow, [gonic.Album("", "", "", 0, self.local(p)) for p in hearts])

    def stored(self, key="pl-1"):
        return [self.server.songs.get(i) for i in self.server.lists[key][1]]

    def test_renamed_title_returns_to_its_place(self):
        for tell, new in ((True, f"{ALBUM}/ganz anders.flac"), (False, NEW_B)):
            with self.subTest(tell=tell):
                self.setUp()
                self.assertEqual(self.repair(), (0, 0))
                self.rename((B, new), tell=tell, scan=False)
                self.assertEqual(self.repair(), (0, 0))  # der Server führt noch den alten Namen
                self.scan((B, new))
                self.assertEqual(self.repair(), (1, 0))
                self.assertEqual(self.stored(), [A, new, C])
                self.assertEqual(self.stored("pl-2"), [None])  # fremde Playlists bleiben, wie sie sind
                self.assertEqual(self.repair(), (0, 0))

    def test_waits_for_the_scan_even_after_a_restart(self):
        self.repair()
        self.rename((B, f"{ALBUM}/x.flac"), tell=True)
        song = next(i for i, p in self.server.songs.items() if p.endswith("/x.flac"))
        path = self.server.songs.pop(song)
        self.assertEqual(self.repair(), (0, 0))
        self.box.stop()
        self.box = self.sync()
        self.assertEqual(self.repair(), (0, 0))
        self.server.songs[song] = path
        self.box.library.forget()
        self.assertEqual(self.repair(), (1, 0))
        self.assertEqual(self.stored(), [A, path, C])

    def test_renamed_folder_brings_playlist_and_heart(self):
        self.repair([ALBUM])
        self.rename(*((p, p.replace("1995", "1996")) for p in (A, B, C)))
        os.rmdir(self.local(ALBUM))
        self.assertEqual(self.repair(), (3, 1))
        self.assertEqual(self.stored(), [p.replace("1995", "1996") for p in (A, B, C)])
        self.assertEqual(self.server.stars, ["al-neu"])
        self.assertEqual(self.repair([NEW_ALBUM]), (0, 0))

    def test_unknown_hidden_entries_are_kept(self):
        self.repair()
        self.server.lists["pl-1"][1].append("tr-weg")
        self.rename((B, NEW_B))
        self.assertEqual(self.repair(), (1, 0))
        self.assertIn("tr-weg", self.server.lists["pl-1"][1])
        self.assertEqual(self.stored()[-1], NEW_B)

    def test_removed_titles_and_missing_drive_change_nothing(self):
        self.repair()
        del self.server.lists["pl-1"][1][1]  # am Handy entfernt
        self.assertEqual(self.repair(), (0, 0))
        self.assertEqual(self.stored(), [A, C])
        with mock.patch.object(self.box.library, "root", self.local("gibt es nicht")):
            self.assertEqual(self.repair(), (0, 0))
        self.assertEqual(self.stored(), [A, C])

    def test_waiting_listen_is_sent_under_the_new_name(self):
        self.server.reject = "non-200: 400: 400: ungültig"
        self.box.listened(self.local(B), 1000)
        self.wait(lambda: self.box.listens.waiting and self.box.listens.waiting[0][2])
        self.server.reject = ""
        self.rename((B, NEW_B))
        self.box.listens.waiting[0][3] = 0
        with self.box.listens._cond:
            self.box.listens._cond.notify()
        self.wait(lambda: self.server.plays)
        self.assertEqual(self.server.plays, [(NEW_B, 1000)])

    def test_reporting_survives_the_start_with_waiting_titles(self):
        """Der Thread lief los, bevor Sync fertig war, stürzte beim Speichern ab und meldete bis zum Neustart nichts."""
        real, seen = gonic.Listens, []

        def slow(*args):
            made = real(*args)
            seen.append(made._thread.is_alive())
            return made
        with mock.patch.object(gonic, "Listens", slow):
            box = self.sync(listens=[[self.local("weg/x.flac"), 1, 0, 0], [self.local(A), 2000, 0, 0]])
        self.assertEqual(seen, [False])
        self.wait(lambda: self.server.plays)
        with mock.patch.object(gonic.errorlog, "write"), mock.patch.object(box.listens, "_save", side_effect=OSError):
            box.listened(self.local(C), 3000)
            self.wait(lambda: len(self.server.plays) == 2)
        self.assertTrue(box.listens._thread.is_alive())

    def test_guess_only_when_unambiguous(self):
        for name in ("03 - x - Lied.flac", "04 - y - Lied.flac"):
            open(self.local(f"{ALBUM}/{name}"), "wb").close()
        self.assertIsNone(follow.find_file(self.local(f"{ALBUM}/09 - Lied.flac")))
        self.assertIsNone(follow.find_file(self.local(f"{ALBUM}/09 - Anderes.flac")))
        self.assertEqual(follow.find_file(self.local(f"{ALBUM}/Band - Album - 01 Eins.flac")), self.local(A))


if __name__ == "__main__":
    unittest.main()
