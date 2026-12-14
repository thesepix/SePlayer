"""Tests für den Qt-Prototyp (seplayer_qt) — offscreen, isolierte Konfiguration; skip ohne PySide6."""
import os
import shutil
import struct
import sys
import tempfile
import time
import unittest
import wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["SEPLAYER_NO_TRAY"] = "1"

try:
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtWidgets import QApplication
    HAVE_QT = True
except Exception:  # PySide6 nicht installiert -> skip
    HAVE_QT = False


def _make_wav(path, seconds=0.2):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(struct.pack("<h", 0) * int(8000 * seconds))


def _app():
    return QApplication.instance() or QApplication([])


def _wait(cond, timeout=5.0):
    app = _app()
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


@unittest.skipUnless(HAVE_QT, "PySide6 nicht installiert")
class TestQtProto(unittest.TestCase):
    def setUp(self):
        os.environ["SEPLAYER_CONFIG_DIR"] = tempfile.mkdtemp(prefix="seplayer_qtcfg_")
        self.base = tempfile.mkdtemp(prefix="seplayer_qt_")
        self.music = os.path.join(self.base, "Album")
        os.makedirs(self.music)
        for n in ("01 - Alpha.wav", "02 - Beta.wav", "03 - Gamma.wav"):
            _make_wav(os.path.join(self.music, n))
        for n in ("Alpha", "Funckarma - Solid State", "RJELEVEN - Remixes"):
            os.makedirs(os.path.join(self.base, n))
        _app()

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def test_star_hitbox_exact(self):
        from seplayer_qt.stars import STAR_GAP, STAR_SIZE, stars_from_x, stars_rect
        cell = QRect(100, 0, 140, 24)
        r = stars_rect(cell)
        step = STAR_SIZE + STAR_GAP
        for n in range(1, 6):
            x = r.x() + (n - 1) * step + STAR_SIZE / 2.0  # Mitte von Stern n
            self.assertEqual(stars_from_x(cell, x), n)
        self.assertEqual(stars_from_x(cell, cell.x()), 1)
        self.assertEqual(stars_from_x(cell, cell.right()), 5)

    def test_model_rating_writes_file_and_filter(self):
        from seplayer import tags as taglib
        from seplayer_qt.models import (RATING_COL, TrackFilterProxy, TrackModel,
                                        scan_folder)
        model = TrackModel()
        model.set_tracks([taglib.read_metadata(p) for p in scan_folder(self.music)])
        self.assertEqual(model.rowCount(), 3)
        self.assertTrue(model.setData(model.index(1, RATING_COL), 4, Qt.EditRole))
        self.assertEqual(taglib.read_rating(model.tracks[1]["path"]), 4)
        proxy = TrackFilterProxy()
        proxy.setSourceModel(model)
        proxy.set_filter_text("gam")
        self.assertEqual(proxy.rowCount(), 1)
        proxy.set_filter_text("")
        self.assertEqual(proxy.rowCount(), 3)

    def test_recursive_scan(self):
        from seplayer_qt.models import scan_folder
        self.assertEqual(len(scan_folder(self.base, recursive=True)), 3)

    def test_window_loads_folder_and_persists(self):
        from seplayer_qt.window import MainWindow, load_state
        win = MainWindow(_app())
        try:
            win.show_folder(self.music)
            self.assertTrue(_wait(lambda: win.model.rowCount() == 3))
            win.table.selectRow(0)
            sel = win.selected_tracks()
            self.assertEqual(len(sel), 1)
            win.rate_selection(3)
            self.assertEqual(sel[0]["rating"], 3)
            win._add_favorite(self.music)
            win.close()
            st = load_state()
            self.assertEqual(st.get("last_folder"), self.music)
            self.assertEqual(st.get("favorites"), [self.music])
            self.assertTrue(st.get("header"))
        finally:
            win.deleteLater()

    def test_resume_selects_track_and_restarts_at_end(self):
        from seplayer_qt.window import MainWindow, save_state
        target = os.path.join(self.music, "02 - Beta.wav")
        save_state({"last_folder": self.music, "last_track": target,
                    "last_position": 999.0, "last_playing": False})
        win = MainWindow(_app())
        try:
            self.assertTrue(_wait(lambda: win.player.current is not None))
            self.assertEqual(win.player.current["path"], target)
            sel = win.selected_tracks()
            self.assertEqual([t["path"] for t in sel], [target])
            self.assertLess(win.player.position(), 0.5)
        finally:
            win.close()
            win.deleteLater()

    def test_tree_type_ahead_builtin(self):
        """Qt-Bordmittel: keyboardSearch springt Funckarma -> RJELEVEN (Anforderung aus HANDOVER §5)."""
        from seplayer_qt.window import MainWindow
        win = MainWindow(_app())
        try:
            win.show()
            fk = win.fs_model.index(os.path.join(self.base, "Funckarma - Solid State"))
            win.tree.scrollTo(fk)            # klappt die Eltern auf -> Geschwister werden geladen
            win.tree.expand(fk.parent())
            self.assertTrue(_wait(lambda: win.fs_model.rowCount(fk.parent()) >= 4))
            win.tree.setCurrentIndex(fk)
            win.tree.keyboardSearch("r")
            self.assertTrue(win.fs_model.fileName(win.tree.currentIndex()).startswith("RJELEVEN"))
        finally:
            win.close()
            win.deleteLater()


if __name__ == "__main__":
    unittest.main()
