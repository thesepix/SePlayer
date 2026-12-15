"""Gezeichnete Sterne in der Titelliste + Skalierung: alles über echte Ereignisse auf der
Sterne-Ebene, bei 100 % und 175 %."""
import os
import shutil
import sys
import tempfile
import unittest
import wave
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["SEPLAYER_NO_TRAY"] = "1"

from seplayer import dpi  # noqa: E402
from tests.test_gui_typeahead import _FreshConfig, _tk_available  # noqa: E402


class TestDpi(unittest.TestCase):
    def test_roundtrip(self):
        for factor in (1.0, 1.25, 1.5, 1.75, 2.0):
            with mock.patch.object(dpi, "FACTOR", factor):
                for text in ("1939x1069+54+38", "1100x680", "800x600+-8+-12", "800x600-5+20"):
                    self.assertEqual(dpi.unscale_geometry(dpi.geometry(text)), text)
                self.assertEqual(dpi.px((0, 4)), (0, dpi.px(4)))
        with mock.patch.object(dpi, "FACTOR", 1.75):
            self.assertEqual(dpi.geometry("100x200+-8+4"), "175x350+-14+7")
            self.assertEqual(dpi.geometry("kaputt"), "kaputt")


@unittest.skipUnless(_tk_available(), "braucht DISPLAY + tkinter")
class TestStarColumn(_FreshConfig, unittest.TestCase):
    factor = 1.0

    def setUp(self):
        super().setUp()
        import tkinter as tk
        from seplayer import tags as taglib
        from seplayer.gui import SePlayerApp

        def init(_root):
            dpi.FACTOR = self.factor

        patcher = mock.patch.object(dpi, "init", init)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(setattr, dpi, "FACTOR", 1.0)
        self.taglib = taglib
        self.dir = tempfile.mkdtemp(prefix="seplayer_stars_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.wav = os.path.join(self.dir, "a.wav")
        with wave.open(self.wav, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\0\0" * 800)
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.app = SePlayerApp(self.root)
        self.lb = self.app.listbox
        fields = dict(track="", disc="", title="t", artist="", album="", rating=0, duration=1, bitrate=0,
                      genre="", year="", comment="", size=1, ext="wav", filename="a.wav", path=self.wav)
        self.app.tracks = [{**fields, "rating": i % 6} for i in range(200)]
        self.app._fill_list()
        self.settle()

    def settle(self):
        for _ in range(3):
            self.root.update()

    def star_point(self, row, star):
        """Canvas-Koordinaten der Mitte eines Sterns."""
        from seplayer import star_column as sc
        box = self.lb.bbox(str(row), "rating")
        x = box[0] + (box[2] - sc.stars_width()) // 2 + (star - 1) * (dpi.px(18)) + dpi.px(8)
        return x - self.lb._canvas.winfo_x(), box[1] + box[3] // 2 - self.lb._canvas.winfo_y()

    def click(self, row, star=3, state=0, time=1000):
        x, y = self.star_point(row, star)
        c = self.lb._canvas
        c.event_generate("<ButtonPress-1>", x=x, y=y, state=state, time=time)
        c.event_generate("<ButtonRelease-1>", x=x, y=y, state=state | 0x100, time=time + 10)
        self.settle()

    def slots(self):
        """[(Sterne-Bild, Hintergrund)] der gezeichneten Zeilen."""
        c = self.lb._canvas
        return [(c.itemcget(i, "image"), c.itemcget(r, "fill")) for r, i in self.lb._slots
                if c.itemcget(r, "state") != "hidden"]

    def check_matches(self):
        """Gezeichnete Sterne gehören zu den sichtbaren Zeilen und liegen genau auf der Spalte."""
        row = int(self.lb._first_visible()[0])
        box = self.lb.bbox(str(row), "rating")
        c = self.lb._canvas
        self.assertEqual((c.winfo_x(), c.winfo_y(), c.winfo_width()), box[:3])
        selected = set(self.lb.selection())
        slots = self.slots()
        self.assertGreater(len(slots), 5)
        for k, (image, _bg) in enumerate(slots):
            want = self.lb._image(self.app.tracks[row + k]["rating"],
                                  self.lb.row_look(str(row + k), selected)[1])
            self.assertEqual(image, str(want), row + k)

    def test_drawn_and_scrolled(self):
        self.check_matches()
        self.lb.yview_moveto(0.5)
        self.settle()
        self.assertGreater(int(self.lb._first_visible()[0]), 50)
        self.check_matches()

    def test_mousewheel_over_stars(self):
        if sys.platform != "win32":
            self.skipTest("MouseWheel-Ereignis nur Windows/macOS")
        self.lb._canvas.event_generate("<MouseWheel>", x=5, y=5, delta=-120)
        self.settle()
        self.assertGreater(self.lb.yview()[0], 0)
        self.check_matches()

    def test_click_selects_then_rates(self):
        self.click(2, star=5)
        self.assertEqual(self.lb.selection(), ("2",))
        self.assertEqual(self.app.tracks[2]["rating"], 2)  # erster Klick wählt nur aus
        self.click(2, star=5, time=5000)
        self.assertEqual(self.app.tracks[2]["rating"], 5)
        self.assertEqual(self.taglib.read_rating(self.wav), 5)
        self.check_matches()

    def wait(self, ms):
        done = []
        self.root.after(ms, lambda: done.append(1))
        while not done:
            self.root.update()

    def test_click_on_current_rating_clears(self):
        self.app.tracks = [dict(t, path=self.wav if i == 3 else t["path"] + str(i))
                           for i, t in enumerate(self.app.tracks)]
        self.taglib.write_rating(self.wav, 3)
        self.click(3, star=3, time=1000)   # auswählen
        self.click(3, star=3, time=5000)   # gleicher Stern -> löschen
        self.wait(400)
        self.assertEqual(self.app.tracks[3]["rating"], 0)
        self.assertEqual(self.taglib.read_rating(self.wav), 0)
        self.check_matches()

    def test_double_click_on_selected_row_keeps_rating(self):
        self.click(3, star=3, time=1000)
        with mock.patch.object(self.app, "play_index") as play:
            self.click(3, star=3, time=5000)
            self.click(3, star=3, time=5100)
        self.wait(400)
        play.assert_called_once_with(3)
        self.assertEqual(self.app.tracks[3]["rating"], 3)

    def test_star_field_drag_zones(self):
        from types import SimpleNamespace as Event
        app, frame, bar = self.app, self.app.star_frame, self.app.toolbar
        start = app._open_button.winfo_x() + app._open_button.winfo_width()
        end = app._search_label.winfo_x() - frame.winfo_width()
        for zone, target in (("right", end), ("center", (start + end) // 2), ("left", start)):
            app._star_drag_start(Event(x_root=frame.winfo_rootx() + 3))
            move = Event(x_root=bar.winfo_rootx() + target + 3)
            app._star_drag_motion(move)
            app._star_drag_end(move)
            self.settle()
            self.assertEqual(app._star_zone, zone)

    def test_shift_drag_and_context_menu(self):
        self.click(1)
        self.click(4, state=0x1, time=5000)
        self.assertEqual(self.lb.selection(), ("1", "2", "3", "4"))
        self.assertEqual([t["rating"] for t in self.app.tracks[1:5]], [1, 2, 3, 4])
        c = self.lb._canvas
        x, y = self.star_point(6, 3)
        c.event_generate("<ButtonPress-1>", x=x, y=y, time=9000)
        x, y = self.star_point(8, 3)
        c.event_generate("<Motion>", x=x, y=y, state=0x100, time=9050)
        c.event_generate("<ButtonRelease-1>", x=x, y=y, state=0x100, time=9100)
        self.settle()
        self.assertEqual(self.lb.selection(), ("6", "7", "8"))
        seen = []
        self.lb.bind("<Button-3>", lambda e: seen.append(self.lb.identify_row(e.y)))
        x, y = self.star_point(3, 3)
        c.event_generate("<ButtonPress-3>", x=x, y=y)
        self.assertEqual(seen, ["3"])

    def test_double_click_reaches_list(self):
        seen = []
        self.lb.bind("<<StarDoubleClick>>", lambda e: seen.append(self.lb.identify_row(e.y)))
        self.click(3, star=5, time=1000)
        self.click(3, star=5, time=1100)
        self.assertEqual(seen, ["3"])
        self.assertEqual(self.app.tracks[3]["rating"], 3)  # Doppelklick spielt ab, bewertet nicht

    def test_columns_hidden_moved_resized(self):
        col = next(c for c in self.app.column_config if c["id"] == "rating")
        col["visible"] = False
        self.app._apply_columns()
        self.settle()
        self.assertFalse(self.lb._canvas.winfo_ismapped())
        col["visible"] = True
        self.app.column_config.remove(col)
        self.app.column_config.insert(0, col)
        self.app._apply_columns()
        self.settle()
        self.assertTrue(self.lb._canvas.winfo_ismapped())
        self.check_matches()
        self.lb.column("rating", width=dpi.px(200))
        self.settle()
        self.check_matches()
        self.assertEqual(self.lb.identify_region(self.lb._canvas.winfo_x() + 5, 5), "heading")

    def test_theme_switch(self):
        from seplayer import theme
        before = self.slots()[0][1]
        theme.apply(self.root, "dark" if theme.CURRENT == "light" else "light")
        self.app._restyle_tk()
        self.settle()
        self.assertNotEqual(self.slots()[0][1], before)
        self.check_matches()
        theme.apply(self.root, "light")

    def test_mark_playing_only_touches_changes(self):
        """Läuft alle 200 ms — darf die Liste ohne Titelwechsel nicht neu zeichnen."""
        app = self.app
        app.tracks = [dict(t, path=f"{t['path']}{i}") for i, t in enumerate(app.tracks)]
        app.queue, app.current_index = list(app.tracks), 1
        app.engine.paused = True
        app._mark_playing()
        self.assertEqual(self.lb.tag_has("playing"), ("1",))
        app.current_index = 4
        app._mark_playing()
        self.assertEqual(self.lb.tag_has("playing"), ("4",))
        self.settle()
        from seplayer import theme
        self.assertEqual(self.slots()[4][1], theme.palette()["heading_bg"])  # wie die übrige Zeile
        with mock.patch.object(type(self.lb), "item") as item:
            app._mark_playing()
        item.assert_not_called()

    def test_empty_list(self):
        self.app.tracks = []
        self.app._fill_list()
        self.settle()
        self.assertFalse(self.lb._canvas.winfo_ismapped())

    def test_saved_sizes_stay_unscaled(self):
        self.app._save_state()
        w = int(self.app._state["geometry"].split("x")[0])
        self.assertAlmostEqual(w * self.factor, self.root.winfo_width(), delta=2)


class TestStarColumnScaled(TestStarColumn):
    factor = 1.75


if __name__ == "__main__":
    unittest.main()
