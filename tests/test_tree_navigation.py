"""Ordnerbaum per Tastatur und Maus: Reihenfolge, Pfeiltasten, Enter, Rücktaste, verzögertes Laden."""
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import wave
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["SEPLAYER_NO_TRAY"] = "1"

from tests.test_gui_typeahead import _FreshConfig, _tk_available  # noqa: E402


def _wav(path):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * 8000 * 30)


@unittest.skipUnless(_tk_available(), "braucht DISPLAY + tkinter")
class TestTreeNavigation(_FreshConfig, unittest.TestCase):
    """base/{Aaron/{x1,x2}, AK1200, Music/{Album1,Album2}, zebra}; Titel in Aaron, AK1200, Album1/2."""

    def setUp(self):
        super().setUp()
        import tkinter as tk
        from seplayer.gui import SePlayerApp
        self.base = os.path.realpath(tempfile.mkdtemp(prefix="seplayer_tree_"))
        self.addCleanup(shutil.rmtree, self.base, True)
        for d in ("Music/Album2", "Music/Album1", "AK1200", "Aaron", "zebra"):
            path = os.path.join(self.base, *d.split("/"))
            os.makedirs(path)
            if d != "zebra":
                _wav(os.path.join(path, "1.wav"))
                _wav(os.path.join(path, "2.wav"))
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.app = SePlayerApp(self.root)
        self.tree, self.lb = self.app.tree, self.app.listbox
        self.settle(200)  # Aufteilung wird nach 150 ms gesetzt
        self.root.focus_force()
        self.settle()

    def settle(self, ms=0):
        """Echte Ereignisschleife: der „Alle“-Thread meldet sich nur bei laufendem mainloop."""
        self.root.update()
        self.root.after(max(ms, 30), self.root.quit)
        self.root.mainloop()

    def go(self, *parts):
        self.app._select_path_in_tree(os.path.join(self.base, *parts))
        self.settle()
        self.tree.focus_force()
        self.settle()

    def key(self, name, widget=None, wait=250):
        (widget or self.tree).event_generate(f"<{name}>")
        self.settle(wait)

    def current(self):
        return self.tree.item(self.tree.selection()[0], "text")

    def children(self, node):
        return [self.tree.item(c, "text") for c in self.tree.get_children(node)]

    def click(self, node):
        self.tree.see(node)
        self.settle()
        x, y, _w, h = self.tree.bbox(node, "#0")
        x += 25  # bbox beginnt schon hinter der Einrückung
        self.tree.event_generate("<ButtonPress-1>", x=x, y=y + h // 2)
        self.tree.event_generate("<ButtonRelease-1>", x=x, y=y + h // 2)
        self.settle()

    def test_first_start_shows_tree(self):
        self.assertTrue(self.tree.winfo_viewable())
        self.assertGreater(self.tree.winfo_height(), 80)

    def test_jump_scrolls_to_folder(self):
        self.go("zebra")
        self.assertTrue(self.tree.bbox(self.tree.selection()[0]))

    def test_jump_keeps_alphabetical_order(self):
        self.go("Music", "Album2")
        music = self.tree.parent(self.tree.selection()[0])
        self.assertEqual(self.children(music), ["Alle", "Album1", "Album2"])
        self.assertEqual(self.children(self.tree.parent(music)), ["Alle", "Aaron", "AK1200", "Music", "zebra"])
        self.assertEqual(self.app.folder, os.path.join(self.base, "Music", "Album2"))

    def test_arrows_do_not_change_track(self):
        self.go("Aaron")
        self.app.play_index(0)
        playing = self.app.engine.current_path
        with mock.patch.object(self.app, "play_next") as nxt, mock.patch.object(self.app, "play_previous") as prev:
            for k in ("Right", "Down", "Left", "Up", "Left"):
                self.key(k, wait=0)
            self.app.search_entry.focus_force()
            self.settle()
            for k in ("Left", "Right", "space"):
                self.key(k, self.app.search_entry, wait=0)
            nxt.assert_not_called()
            prev.assert_not_called()
        self.assertEqual(self.app.engine.current_path, playing)
        self.assertFalse(self.app.engine.paused)  # Leertaste im Suchfeld pausiert nicht

    def test_ctrl_arrows_change_track_only(self):
        self.go("Aaron")
        self.app.play_index(0)
        self.tree.focus_force()
        self.settle()
        self.key("Control-Right")
        self.assertEqual(self.app.current_index, 1)
        self.key("Control-Left")
        self.assertEqual(self.app.current_index, 0)
        self.assertEqual(self.current(), "Aaron")

    def test_fast_walk_loads_only_last_folder(self):
        self.go("Aaron")
        with mock.patch.object(self.app, "load_folder", wraps=self.app.load_folder) as load:
            self.key("Down", wait=0)
            self.key("Down", wait=0)
            self.key("Down", wait=0)
            load.assert_not_called()
            self.settle(300)
            load.assert_called_once_with(os.path.join(self.base, "zebra"))

    def test_passing_alle_does_not_scan(self):
        self.go("Aaron")
        with mock.patch.object(self.app, "_load_all_from") as scan:
            self.key("Up", wait=250)   # auf „Alle“
            self.assertEqual(self.current(), "Alle")
            self.key("Down", wait=900)
            scan.assert_not_called()

    def test_enter_plays_folder_and_moves_to_list(self):
        self.go("Aaron")
        self.key("Down", wait=0)
        self.key("Return")  # ohne auf das verzögerte Laden zu warten
        want = os.path.join(self.base, "AK1200", "1.wav")
        self.assertEqual(self.app.engine.current_path, want)
        self.assertIs(self.root.focus_get(), self.lb)
        self.key("Down", self.lb)
        self.assertEqual(self.lb.selection(), ("1",))
        self.key("Return", self.lb)
        self.assertEqual(self.app.engine.current_path, os.path.join(self.base, "AK1200", "2.wav"))
        self.key("Left", self.lb)
        self.assertIs(self.root.focus_get(), self.tree)
        self.assertEqual(self.current(), "AK1200")
        self.assertEqual(self.app.current_index, 1)

    def test_enter_on_folder_without_tracks_opens_it(self):
        self.go("Music")
        self.key("Return")
        self.assertEqual(self.current(), "Album1")
        self.assertIsNone(self.app.engine.current_path)
        self.key("Return")
        self.assertEqual(self.app.engine.current_path, os.path.join(self.base, "Music", "Album1", "1.wav"))

    def test_enter_on_alle_plays_when_loaded(self):
        self.go("Music", "Album1")
        self.key("Up", wait=0)
        self.assertEqual(self.current(), "Alle")
        self.key("Return", wait=0)
        end = time.time() + 5
        while not self.app.engine.current_path and time.time() < end:
            self.settle(20)
        self.assertEqual(len(self.app.tracks), 4)
        self.assertIsNotNone(self.app.engine.current_path)

    def test_backspace_goes_up_and_folds(self):
        self.go("Music", "Album1")
        music = self.tree.parent(self.tree.selection()[0])
        base = self.tree.parent(music)
        self.key("BackSpace")
        self.assertEqual(self.tree.selection(), (music,))
        self.key("BackSpace")
        self.assertEqual(self.tree.selection(), (base,))
        self.assertTrue(self.tree.item(base, "open"))
        self.assertFalse(self.tree.item(music, "open"))

    def test_click_on_ancestor_shows_its_level(self):
        self.go("Music", "Album1")
        music = self.tree.parent(self.tree.selection()[0])
        base = self.tree.parent(music)
        self.click(base)
        self.assertEqual(self.tree.selection(), (base,))
        self.assertTrue(self.tree.item(base, "open"))
        self.assertFalse(self.tree.item(music, "open"))
        self.assertEqual(self.app.folder, self.base)

    def test_tab_switches_panels(self):
        self.go("Aaron")
        self.key("Tab")
        self.assertIs(self.root.focus_get(), self.lb)
        self.assertEqual(self.lb.selection(), ("0",))
        self.key("Tab", self.lb)
        self.assertIs(self.root.focus_get(), self.tree)

    def test_superseded_scan_stops(self):
        """Eine „Alle“-Suche hört auf, sobald ein anderer Ordner geladen wird."""
        from seplayer import tags as taglib
        real, started, release = taglib.read_metadata, threading.Event(), threading.Event()
        worker_reads = []

        def slow(path):
            if threading.current_thread() is not threading.main_thread():
                worker_reads.append(path)
                started.set()
                release.wait(5)
            return real(path)

        with mock.patch.object(taglib, "read_metadata", slow):
            self.app._load_all_from([self.base], "Alle")
            self.assertTrue(started.wait(5))
            self.app.load_folder(os.path.join(self.base, "Aaron"))
            release.set()
            self.settle(300)
        self.assertEqual(len(worker_reads), 1)
        self.assertEqual(len(self.app.tracks), 2)


if __name__ == "__main__":
    unittest.main()
