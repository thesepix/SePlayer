"""Qt-Oberfläche (seplayer_qt) — offscreen, isolierte Konfiguration; skip ohne PySide6.

Tasten und Klicks laufen als echte Qt-Ereignisse durch die Widgets."""
import contextlib
import faulthandler
import os
import shutil
import sys
import tempfile
import time
import unittest
import wave
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["SEPLAYER_NO_TRAY"] = "1"

try:
    from PySide6.QtCore import SIGNAL, QBuffer, QByteArray, QEvent, QIODevice, QPoint, QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QDragEnterEvent, QDropEvent, QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMessageBox
    from seplayer_qt import albums, artistinfo, covermaker, dialogs, djsync, djview, labelpage, missingview, mixpanel, models, smartview, watch, window
    from seplayer_qt.library import PATH
    from seplayer_qt.models import COLUMN_IDS, RATING_COL, TITLE_COL
    from seplayer_qt.stars import STAR_GAP, STAR_SIZE, stars_rect
    HAVE_QT = True
except ImportError:
    if os.environ.get("SEPLAYER_REQUIRE_QT"):  # CI: still übersprungene Tests wären wertlos
        raise
    HAVE_QT = False

from fake_gonic import PASSWORD, USER, FakeGonic
from fake_musicbrainz import FakeMusicBrainz, details, issue, master, pressing
from test_loudness import tone
from test_traktor import make_nml
from test_traktorlists import add_lists

from seplayer import check, discogs, djlists, djtags, fileops, gonic, marks, missing, plays, smart, traktor
from seplayer import state as statelib
from seplayer import tags as taglib


EDIT_WAIT = 900  # länger als das Warten bis zum Bearbeiten


def _wav(path, seconds=30):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * int(8000 * seconds))


@unittest.skipUnless(HAVE_QT, "PySide6 nicht installiert")
class QtCase(unittest.TestCase):
    """base/{Aaron, AK1200, Music/{Album1, Album2}, zebra}; je zwei Titel in Aaron, AK1200, Album1/2."""

    def setUp(self):
        # hängt ein Test, zeigt das die Stelle in allen Threads, statt endlos zu warten
        faulthandler.dump_traceback_later(60, exit=True)
        self.addCleanup(faulthandler.cancel_dump_traceback_later)
        self.app = QApplication.instance() or QApplication([])
        cfg = tempfile.mkdtemp(prefix="seplayer_qtcfg_")
        self.addCleanup(shutil.rmtree, cfg, True)
        patcher = mock.patch.dict(os.environ, {"SEPLAYER_CONFIG_DIR": cfg})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.base = os.path.realpath(tempfile.mkdtemp(prefix="seplayer_qt_"))
        self.addCleanup(shutil.rmtree, self.base, True)
        for d in ("Music/Album2", "Music/Album1", "AK1200", "Aaron", "zebra"):
            path = os.path.join(self.base, *d.split("/"))
            os.makedirs(path)
            if d != "zebra":
                for n, name in ((1, "Alpha"), (2, "Beta")):
                    f = os.path.join(path, f"{n:02d} - {name}.wav")
                    _wav(f)
                    taglib.write_metadata(f, {"title": name, "track": str(n), "artist": "Band"})
        # kein Test darf in einem unerwarteten Dialog hängen bleiben
        self.warnings = []
        for name in ("warning", "information"):
            p = mock.patch.object(QMessageBox, name, side_effect=lambda *a, **k: self.warnings.append(a[-1]))
            p.start()
            self.addCleanup(p.stop)

    def path(self, *parts):
        return os.path.join(self.base, *parts)

    def wait(self, cond, timeout=8.0, msg=""):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.app.processEvents()
            if cond():
                return
            time.sleep(0.005)
        self.fail(f"Zeitüberschreitung {msg}")

    def settle(self, ms=30):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.002)

    def open(self, *folder, **state):
        if state:
            window.save_state(state)
        win = window.MainWindow(self.app)
        self.addCleanup(self._discard, win)
        self.win, self.tree, self.table = win, win.tree, win.table
        win.show()
        if win.width() < 780:
            win.resize(780, 740)  # Linux hat breitere Schriften, sonst weicht der Albumkopf der Titelliste
        win.activateWindow()
        if folder:
            self.go(*folder)
        self.settle()
        return win

    def _discard(self, win):
        win.close()
        win.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)

    def go(self, *parts):
        self.win.goto_folder(self.path(*parts))
        self.loaded()
        self.tree.setFocus()

    def loaded(self):
        self.wait(lambda: self.win._loader is None, msg="beim Laden")

    def key(self, key, widget=None, mods=Qt.NoModifier, wait=0):
        QTest.keyClick(widget or self.tree, key, mods)
        self.settle(wait or 5)

    def current(self, view=None):
        return (view or self.tree).currentIndex().data()

    def names(self, index):
        m = self.tree.folders
        return [m.index(r, 0, index).data() for r in range(m.rowCount(index))]

    def playing(self):
        return self.win.player.current["path"] if self.win.player.current else None

    def star_pos(self, row, star):
        rect = stars_rect(self.table.visualRect(self.win.proxy.index(row, RATING_COL)))
        return QPoint(round(rect.x() + (star - 1) * (STAR_SIZE + STAR_GAP) + STAR_SIZE / 2), round(rect.center().y()))


class TestTree(QtCase):
    def test_alphabetical_ignoring_case(self):
        self.open("Music", "Album2")
        music = self.tree.currentIndex().parent()
        self.assertEqual(self.names(music), ["Alle", "Album1", "Album2"])
        self.assertEqual(self.names(music.parent()), ["Alle", "Aaron", "AK1200", "Music", "zebra"])

    def test_arrows_never_change_playback(self):
        self.open("Aaron")
        self.win.play_row(0)
        with mock.patch.object(self.win.player, "_load") as load:
            for k in (Qt.Key_Right, Qt.Key_Down, Qt.Key_Left, Qt.Key_Up):
                self.key(k)
            self.win.search.setFocus()
            for k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Space):
                self.key(k, self.win.search)
            self.settle(250)
            load.assert_not_called()
        self.assertEqual(self.win.search.text(), " ")

    def test_fast_walk_loads_only_last_folder(self):
        self.open("Aaron")
        with mock.patch.object(window, "load_async", wraps=window.load_async) as load, \
                mock.patch("seplayer_qt.library.KEY_DELAY_MS", 1000):  # auch auf einem ausgelasteten Rechner schnell genug
            for _ in range(3):
                self.key(Qt.Key_Down)
            load.assert_not_called()
            self.wait(lambda: load.called, msg="Laden")
            self.settle(300)
            self.assertEqual([c.args[0] for c in load.call_args_list], [[self.path("zebra")]])

    def test_later_choice_beats_pending_load(self):
        self.open("Aaron")
        self.key(Qt.Key_Down)
        self.win.show_folder(self.path("Music", "Album1"))
        self.settle(400)
        self.assertEqual(self.win._folder, self.path("Music", "Album1"))

    def test_passing_alle_does_not_scan(self):
        self.open("Aaron")
        with mock.patch.object(self.win, "show_folder") as show:
            self.key(Qt.Key_Up, wait=250)
            self.assertEqual(self.current(), "Alle")
            show.assert_not_called()
            self.settle(600)
            show.assert_called_once_with(self.base, True)

    def test_enter_plays_and_moves_to_list(self):
        self.open("Aaron")
        self.key(Qt.Key_Down)
        self.key(Qt.Key_Return)
        self.loaded()
        self.assertEqual(self.playing(), self.path("AK1200", "01 - Alpha.wav"))
        self.assertTrue(self.table.hasFocus())
        self.key(Qt.Key_Down, self.table)
        self.key(Qt.Key_Return, self.table)
        self.assertEqual(self.playing(), self.path("AK1200", "02 - Beta.wav"))
        self.key(Qt.Key_Left, self.table)
        self.assertTrue(self.tree.hasFocus())
        self.assertEqual(self.current(), "AK1200")

    def test_enter_without_own_tracks_opens_folder(self):
        self.open("Music")
        self.key(Qt.Key_Return)
        self.assertEqual(self.current(), "Album1")
        self.assertIsNone(self.playing())
        self.key(Qt.Key_Return)
        self.loaded()
        self.assertEqual(self.playing(), self.path("Music", "Album1", "01 - Alpha.wav"))

    def test_enter_on_alle_plays_everything(self):
        self.open("Music", "Album1")
        self.key(Qt.Key_Up)
        self.key(Qt.Key_Return)
        self.loaded()
        self.assertEqual(self.win.model.rowCount(), 4)
        self.assertIsNotNone(self.playing())

    def test_arrows_work_deeper_than_the_tree_is_wide(self):
        """So weit eingerückt, dass für die Zeile keine Breite bleibt: Qt verlor dort die Auswahl."""
        deep = [f"e{n}" for n in range(12)]
        for name in ("A", "B"):
            os.makedirs(self.path(*deep, name))
        self.open(*deep, "B")
        self.assertLess(self.tree.visualRect(self.tree.currentIndex()).width(), 0)
        for key, name in ((Qt.Key_Up, "A"), (Qt.Key_Up, "Alle"), (Qt.Key_Down, "A"), (Qt.Key_Down, "B")):
            self.key(key)
            self.assertEqual(self.current(), name)
        for key in (Qt.Key_Home, Qt.Key_End, Qt.Key_PageUp, Qt.Key_PageDown):
            self.key(key)
            self.assertTrue(self.tree.currentIndex().isValid())

    def test_backspace_goes_up_and_folds(self):
        self.open("Music", "Album1")
        music = self.tree.currentIndex().parent()
        self.key(Qt.Key_Backspace)
        self.assertEqual(self.current(), "Music")
        self.key(Qt.Key_Backspace)
        self.assertEqual(self.tree.currentIndex().data(PATH), self.base)
        self.assertTrue(self.tree.isExpanded(self.tree.currentIndex()))
        self.assertFalse(self.tree.isExpanded(music))

    def test_click_on_ancestor_folds(self):
        self.open("Music", "Album1")
        music = self.tree.currentIndex().parent()
        self.tree.scrollTo(music.parent())
        QTest.mouseClick(self.tree.viewport(), Qt.LeftButton,
                         pos=self.tree.visualRect(music.parent()).center())
        self.settle()
        self.loaded()
        self.assertFalse(self.tree.isExpanded(music))
        self.assertEqual(self.win._folder, self.base)

    def test_collapse_keeps_selection_visible(self):
        self.open("Music", "Album1")
        self.tree.collapse(self.tree.currentIndex().parent())
        self.assertEqual(self.current(), "Music")

    def test_typing_jumps(self):
        self.open("Aaron")
        self.key(Qt.Key_Z)
        self.assertEqual(self.current(), "zebra")
        self.tree._typed_at = 0
        self.key(Qt.Key_M)
        self.key(Qt.Key_U)
        self.assertEqual(self.current(), "Music")
        self.tree._typed_at = 0
        self.key(Qt.Key_A)  # erst in die Unterordner des aktuellen
        self.assertEqual(self.current(), "Alle")
        self.tree._typed_at = 0
        self.key(Qt.Key_A)
        self.assertEqual(self.current(), "Album1")

    def test_hidden_folders_not_listed(self):
        os.makedirs(self.path("zebra", ".stfolder"))
        self.open("zebra")
        self.assertFalse(self.tree.folders.check_children(self.tree.currentIndex()))

    def test_chosen_folder_below_hidden_one_is_shown(self):
        deep = self.path("Aaron", ".versteckt", "Tief")
        os.makedirs(deep)
        self.open("zebra")
        self.assertTrue(self.tree.select_path(deep))
        self.assertEqual(self.current(), "Tief")
        self.assertFalse(self.tree.select_path(self.path("Aaron", "gibt es nicht")))

    def test_refresh_shows_new_folder(self):
        self.open("Aaron")
        os.makedirs(self.path("Neu"))
        self.win._refresh()
        self.loaded()
        self.assertEqual(self.current(), "Aaron")
        self.assertIn("Neu", self.names(self.tree.currentIndex().parent()))

    def test_unfolded_folder_moves_to_top(self):
        for i in range(30):
            os.makedirs(self.path("zebra", f"Album {i:02d}"))
        self.open("Aaron")
        idx = self.tree.index_of(self.path("zebra"))
        self.tree.scrollTo(idx, self.tree.ScrollHint.PositionAtBottom)
        self.settle(50)
        rect = self.tree.visualRect(idx)
        self.assertGreater(rect.y(), 60)
        QTest.mouseClick(self.tree.viewport(), Qt.LeftButton, pos=QPoint(rect.x() - 9, rect.center().y()))
        self.settle(50)
        self.assertTrue(self.tree.isExpanded(idx))
        self.assertLess(abs(self.tree.visualRect(idx).y()), 5)
        self.assertEqual(self.current(), "Aaron")

    def test_tab_switches(self):
        self.open("Aaron")
        self.key(Qt.Key_Tab)
        self.assertTrue(self.table.hasFocus())
        self.assertEqual(self.table.selected_rows(), [0])
        self.key(Qt.Key_Tab, self.table)
        self.assertTrue(self.tree.hasFocus())


class TestFavorites(QtCase):
    """Herzen ohne Musikserver: gemerkte Ordner, nur in SePlayer."""

    def test_heart_of_open_folder(self):
        self.open("Aaron")
        heart = self.win.library.heart
        self.assertFalse(heart.active)
        heart.click()
        self.assertTrue(heart.active)
        self.go("AK1200")
        self.assertFalse(heart.active)
        self.win._love_shown()
        self.assertEqual(self.win.favorites, [self.path("Aaron"), self.path("AK1200")])
        self.assertTrue(self.tree.loved(self.path("Aaron")))
        self.win.nav.buttons["saved"].click()
        self.win.saved.buttons["folders"].click()
        view = self.win.saved.views["folders"]
        self.assertEqual([view.item(i).data(albums.ALBUM).name for i in range(view.count())], ["Aaron", "AK1200"])
        QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=view.visualRect(view.model().index(0, 0)).center())
        self.loaded()
        self.assertEqual(self.win._folder, self.path("Aaron"))
        heart.click()
        self.assertEqual(self.win.favorites, [self.path("AK1200")])

    def test_offline_favorite_is_kept(self):
        gone = self.path("USB-Stick")
        self.open(favorites=[gone])
        self.win.close()
        self.assertEqual(window.load_state()["favorites"], [gone])


class TestList(QtCase):
    def rating(self, row=0):
        return taglib.read_rating(self.win._track_at(row)["path"])

    def test_click_stars_sets_and_clears(self):
        self.open("Aaron")
        vp = self.table.viewport()
        for star in (1, 5, 3):
            QTest.mouseClick(vp, Qt.LeftButton, pos=self.star_pos(1, star))
            self.assertEqual(self.rating(1), star)
        QTest.mouseClick(vp, Qt.LeftButton, pos=self.star_pos(1, 3))
        self.wait(lambda: self.rating(1) == 0)
        self.assertEqual(self.rating(0), 0)

    def test_double_click_on_golden_star_plays_and_keeps_rating(self):
        self.open("Aaron")
        self.win.rate_selection(0)
        self.win._rate_row(0, 4)
        pos, vp = self.star_pos(0, 4), self.table.viewport()
        QTest.mouseClick(vp, Qt.LeftButton, pos=pos)
        QTest.mouseDClick(vp, Qt.LeftButton, pos=pos)
        self.settle(600)
        self.assertEqual(self.rating(0), 4)
        self.assertEqual(self.playing(), self.path("Aaron", "01 - Alpha.wav"))

    def test_double_click_on_selected_title_plays_without_editing(self):
        self.open("Aaron")
        self.table.select_only(0)
        pos, vp = self.table.visualRect(self.win.proxy.index(0, TITLE_COL)).center(), self.table.viewport()
        QTest.mouseClick(vp, Qt.LeftButton, pos=pos)
        QTest.mouseDClick(vp, Qt.LeftButton, pos=pos)
        self.settle(QApplication.doubleClickInterval() + 200)
        self.assertNotEqual(self.table.state(), self.table.State.EditingState)
        self.assertIsNotNone(self.playing())

    def cell(self, row, col=TITLE_COL):
        return self.table.visualRect(self.win.proxy.index(row, col)).center()

    def editing(self):
        return self.table.state() == self.table.State.EditingState

    def click(self, pos, **kw):
        QTest.mouseClick(self.table.viewport(), Qt.LeftButton, pos=pos, **kw)

    def focus_list(self):
        self.table.setFocus()
        self.settle(600)  # ein Klick, der das Fenster erst aktiviert, soll nicht bearbeiten

    def test_double_click_plays_although_mouse_slipped(self):
        self.open("Aaron")
        self.click(self.cell(1))
        self.settle(100)
        self.click(self.cell(1) + QPoint(9, 2))
        self.assertEqual(self.playing(), self.path("Aaron", self.win._track_at(1)["filename"]))

    def test_double_click_plays_although_first_click_was_slow(self):
        self.open("Aaron")
        slow = lambda *_: time.sleep(QApplication.doubleClickInterval() / 1000 + 0.1)
        self.table.selectionModel().selectionChanged.connect(slow)
        self.click(self.cell(1))
        self.click(self.cell(1) + QPoint(1, 0))
        self.table.selectionModel().selectionChanged.disconnect(slow)
        self.assertIsNotNone(self.playing())

    def test_two_slow_clicks_or_two_rows_do_not_play(self):
        self.open("Aaron")
        self.click(self.cell(0))
        self.click(self.cell(1))
        self.settle(QApplication.doubleClickInterval() + 100)
        self.click(self.cell(1))
        self.assertIsNone(self.playing())

    def test_selecting_does_not_read_cover(self):
        self.open("Aaron")
        self.settle(700)
        with mock.patch.object(taglib, "read_cover", return_value=None) as read:
            self.click(self.cell(1))
            self.settle(100)
            self.assertFalse(read.called)

    def test_tree_arrow_opens_and_closes_by_mouse(self):
        self.open("Aaron")
        self.win.goto_folder(self.path("Music"))
        self.settle(100)
        idx = self.tree.currentIndex()
        for expected in (True, False, True):
            QTest.mouseClick(self.tree.viewport(), Qt.LeftButton,
                             pos=QPoint(self.tree.visualRect(idx).x() - 9, self.tree.visualRect(idx).center().y()))
            self.settle(QApplication.doubleClickInterval() + 50)
            self.assertEqual(self.tree.isExpanded(idx), expected)

    def test_window_edges(self):
        hit = lambda x, y, **kw: window.hit_code(x, y, 1000, 600, 12, **kw)
        self.assertEqual([hit(*p) for p in ((500, 300), (3, 300), (997, 300), (500, 3), (500, 597), (3, 3), (997, 3),
                                            (3, 597), (997, 597), (-5, 300), (12, 12))],
                         [1, 10, 11, 12, 15, 13, 14, 16, 17, 10, 1])
        self.assertEqual(hit(500, 3, vertical=False), 1)  # Mini-Player: feste Höhe

    @unittest.skipUnless(sys.platform == "win32", "nur Windows")
    def test_hit_test_is_answered_by_us(self):
        """Fragt Qt selbst, was unter der Maus liegt, schickt es einen zweiten Mausklick: alles zählte doppelt."""
        self.open("Aaron")
        msg = window.wintypes.MSG(hWnd=int(self.win.winId()), message=window.WM_NCHITTEST, lParam=0)
        self.win._frameless = True
        with mock.patch.object(self.win, "_hit", return_value=1) as hit:
            self.assertEqual(self.win.nativeEvent(b"windows_generic_MSG", window.ctypes.addressof(msg)), (True, 1))
        hit.assert_called_once()

    def test_clicking_through_list_never_edits(self):
        self.open("Aaron")
        self.focus_list()
        for row in (1, 0, 1, 0):
            self.click(self.cell(row))
            self.settle(250)
            self.assertFalse(self.editing())
            self.assertEqual(self.table.selected_rows(), [row])
        self.assertIsNone(self.playing())

    def test_one_click_and_holding_still_edits_also_from_the_tree(self):
        self.open("Aaron")
        self.settle(600)  # ein Klick, der das Fenster erst aktiviert, bearbeitet nicht
        self.tree.setFocus()
        self.click(self.cell(1))
        QTest.mouseMove(self.table.viewport(), self.cell(1) + QPoint(4, 1))  # leichtes Zittern
        self.settle(250)
        self.assertFalse(self.editing())
        self.wait(self.editing)
        self.assertEqual(self.table.selected_rows(), [1])

    def test_space_in_field_opened_by_waiting_toggles_playback(self):
        self.open("Aaron")
        self.focus_list()
        self.click(self.cell(0))
        self.wait(self.editing)
        self.key(Qt.Key_Space, self.table.findChild(dialogs.QLineEdit, "cell"))
        self.settle(50)
        self.assertFalse(self.editing())
        self.assertIsNotNone(self.playing())
        self.assertEqual(self.win._track_at(0)["title"], "Alpha")
        self.key(Qt.Key_F2, self.table)  # bewusst geöffnet: Leerzeichen ist ein Leerzeichen
        self.key(Qt.Key_Space, self.table.findChild(dialogs.QLineEdit, "cell"))
        self.assertTrue(self.editing())

    def drag(self, *points, mods=Qt.NoModifier, hold=0):
        vp = self.table.viewport()
        QTest.mousePress(vp, Qt.LeftButton, mods, points[0])
        for a, b in zip(points, points[1:]):
            for part in (0.3, 0.6, 1):
                QTest.mouseMove(vp, a + (b - a) * part)
        self.settle(hold)
        QTest.mouseRelease(vp, Qt.LeftButton, mods, points[-1])
        return self.table.selected_rows()

    def test_drag_selects_from_everywhere(self):
        for i in range(60):
            shutil.copy(self.path("AK1200", "01 - Alpha.wav"), self.path("zebra", f"{i:02d}.wav"))
        self.open("AK1200")
        self.assertEqual(self.drag(self.cell(0), self.cell(1)), [0, 1])
        self.assertEqual(self.drag(self.star_pos(0, 3), self.star_pos(1, 3)), [0, 1])  # auf einem Stern
        self.assertEqual([self.rating(r) for r in (0, 1)], [0, 0])
        below = self.cell(1) + QPoint(40, 90)
        self.assertEqual(self.drag(below, self.cell(1)), [1])  # in der freien Fläche
        self.assertEqual(self.drag(below, self.cell(1), self.cell(0), self.cell(1)), [1])
        self.assertEqual(self.drag(below, below + QPoint(50, 10)), [])
        self.go("zebra")
        self.table.select_only(0)
        self.assertEqual(self.drag(self.cell(3), self.cell(5), mods=Qt.ControlModifier), [0, 3, 4, 5])
        bottom = QPoint(self.cell(3).x(), self.table.viewport().height() + 60)
        self.assertEqual(self.drag(self.cell(3), bottom, hold=2500), list(range(3, 60)))  # rollt mit
        self.assertFalse(self.editing())
        self.assertIsNone(self.playing())

    def test_click_on_selected_row_and_holding_still_edits_that_cell(self):
        self.open("Aaron")
        self.focus_list()
        self.table.select_only(1)
        self.click(self.cell(1, COLUMN_IDS.index("artist")))
        self.assertFalse(self.editing())
        start = time.monotonic()
        self.wait(self.editing)
        self.assertLess(time.monotonic() - start, 0.5)
        self.assertEqual(self.table.findChild(dialogs.QLineEdit, "cell").text(), "Band")
        self.assertIsNone(self.playing())

    def test_slow_double_click_plays_although_the_field_is_open(self):
        for again in (QTest.mouseDClick, QTest.mouseClick):
            with self.subTest(again.__name__):
                self.open("Aaron")
                self.focus_list()
                self.table.select_only(1)
                with mock.patch.object(QApplication, "doubleClickInterval", return_value=5000):
                    self.click(self.cell(1))
                    self.wait(self.editing)
                    editor = self.table.findChild(dialogs.QLineEdit, "cell")
                    again(editor, Qt.LeftButton, pos=editor.mapFrom(self.table.viewport(), self.cell(1)))
                    self.settle(50)
                self.assertFalse(self.editing())
                self.assertEqual(self.playing(), self.path("Aaron", self.win._track_at(1)["filename"]))
                self.win.close()

    def test_moving_key_or_double_click_cancels_waiting_edit(self):
        self.open("Aaron")
        self.focus_list()
        self.table.select_only(1)
        vp, pos = self.table.viewport(), self.cell(1)
        for cancel in (lambda: QTest.mouseMove(vp, pos + QPoint(12, 0)),
                       lambda: self.key(Qt.Key_Right, self.table),
                       lambda: self.click(pos)):
            self.click(pos)
            self.settle(100)
            cancel()
            self.settle(EDIT_WAIT)
            self.assertFalse(self.editing())
            self.assertEqual(self.table.selected_rows(), [1])
        self.assertIsNotNone(self.playing())  # der letzte war ein Doppelklick

    def test_f2_edits_clicked_column_or_title(self):
        self.open("Aaron")
        self.table.setFocus()
        for col, expected in (("artist", "Band"), ("duration", "Beta")):
            idx = self.win.proxy.index(1, COLUMN_IDS.index(col))
            QTest.mouseClick(self.table.viewport(), Qt.LeftButton, pos=self.table.visualRect(idx).center())
            self.key(Qt.Key_F2, self.table)
            editor = self.table.findChild(dialogs.QLineEdit, "cell")
            self.assertEqual(editor.text(), expected)
            self.assertEqual(self.table.selected_rows(), [1])
            self.key(Qt.Key_Escape, editor)
            self.app.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_edit_cell_writes_tag(self):
        self.open("Aaron")
        self.table.setFocus()
        self.table.select_only(0)
        self.key(Qt.Key_F2, self.table)
        editor = self.table.findChild(dialogs.QLineEdit, "cell")
        editor.setText("Neuer Titel")
        self.key(Qt.Key_Return, editor)
        self.assertEqual(taglib.read_metadata(self.path("Aaron", "01 - Alpha.wav"))["title"], "Neuer Titel")
        self.assertIsNone(self.playing())

    def test_genre_cell_asks_instead_of_typing(self):
        self.open("Aaron")
        self.table.setColumnHidden(models.GENRE_COL, False)
        self.table.selectAll()
        idx = self.win.proxy.index(1, models.GENRE_COL)
        QTest.mouseClick(self.table.viewport(), Qt.LeftButton, pos=self.table.visualRect(idx).center())
        menu = QApplication.activePopupWidget()
        self.assertIsNone(self.table.findChild(dialogs.QLineEdit, "cell"))
        jungle = next(a.menu() for a in menu.actions() if a.text() == "Jungle")
        next(a for a in jungle.actions() if a.text() == "Oldschool").trigger()
        menu.close()
        self.assertEqual([self.win._track_at(r)["genre"] for r in (0, 1)], ["Jungle, Oldschool"] * 2)  # beide markiert
        self.table.select_only(0)
        self.table.edit_cell(self.win.proxy.index(0, models.GENRE_COL))  # F2
        menu = QApplication.activePopupWidget()
        self.assertTrue(next(a for a in menu.actions() if a.text() == "Jungle").isChecked())
        menu.close()

    def test_delete_key_clears_comment_and_dj_tags(self):
        self.open("Aaron")
        comment = COLUMN_IDS.index("comment")
        self.table.setColumnHidden(comment, False)
        tracks = [self.win._track_at(r) for r in (0, 1)]
        for t in tracks:
            self.win.model.write_fields(t, {"comment": "Breakcore B-Sides"})
        self.table.setFocus()
        QTest.mouseClick(self.table.viewport(), Qt.LeftButton,
                         pos=self.table.visualRect(self.win.proxy.index(0, comment)).center())
        self.key(Qt.Key_Delete, self.table)
        path = tracks[0]["path"]
        self.assertEqual(taglib.read_metadata(path)["comment"], "")
        self.assertEqual(taglib.read_dj(path)[0], "Breakcore; Breakcore/B-Sides")  # der Tag aus dem Kommentar bleibt
        self.assertTrue(taglib.read_metadata(tracks[1]["path"])["comment"])
        self.table.selectAll()
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.No) as ask:
            self.win._clear_field("dj")
            self.assertTrue(taglib.read_dj(path)[0])
            ask.return_value = QMessageBox.Yes
            next(a for a in self.win._dj_menu(tracks).actions() if a.text() == "DJ-Tags löschen").trigger()
        self.assertEqual([window.djtags.short(window.djtags.of(t)) for t in tracks], ["", ""])
        self.assertTrue(taglib.read_metadata(tracks[1]["path"])["comment"])  # der Kommentar bleibt
        self.table.setCurrentIndex(self.win.proxy.index(0, TITLE_COL))
        self.key(Qt.Key_Delete, self.table)
        self.assertEqual(self.meta_title(tracks[0]), "Alpha")

    def meta_title(self, track):
        return taglib.read_metadata(track["path"])["title"]

    def test_rejected_is_on_top_of_the_dj_menu(self):
        self.open("Aaron")
        track = self.win.model.tracks[0]
        menu = self.win._dj_menu([track])
        self.assertEqual([a.text() for a in menu.actions()[:2]], ["Aussortiert", "Doppelt"])
        menu.actions()[0].trigger()
        self.assertEqual(taglib.read_dj(track["path"])[0], "Aussortiert")
        self.assertNotIn("Weitere", [a.text() for a in self.win._dj_menu([track]).actions()])

    def test_rate_selection_by_key_and_row_does_not_jump(self):
        self.open("Aaron")
        self.table.sortByColumn(RATING_COL, Qt.AscendingOrder)
        first = self.win._track_at(0)["path"]
        self.table.setFocus()
        self.table.select_only(0)
        self.key(Qt.Key_5, self.table, Qt.ControlModifier)
        self.assertEqual(taglib.read_rating(first), 5)
        self.assertEqual(self.win._track_at(0)["path"], first)

    def test_failed_rating_reported_once(self):
        self.open("Aaron")
        self.table.selectAll()
        with mock.patch.object(taglib, "write_rating", return_value=False):
            self.win.rate_selection(3)
        self.assertEqual(len(self.warnings), 1)

    def test_rating_syncs_with_player_bar(self):
        self.open("Aaron")
        self.win.play_row(0)
        self.go("AK1200")
        self.go("Aaron")  # neue Dicts, gleiche Datei
        self.win._rate_row(0, 4)
        self.assertEqual(self.win.now_stars.rating, 4)
        self.win._rate_current(2)
        self.assertEqual(self.win._track_at(0)["rating"], 2)
        self.assertEqual(self.rating(0), 2)

    def test_filter_and_escape(self):
        self.open("Aaron")
        self.win.search.setText("bet band")
        self.assertEqual(self.win.proxy.rowCount(), 1)
        self.assertIn("1 von 2", self.win.foot.text())
        self.win.search.setFocus()
        self.key(Qt.Key_Escape, self.win.search)
        self.assertEqual(self.win.proxy.rowCount(), 2)

    def test_numeric_track_order_missing_last(self):
        key = models._sort_key
        tracks = [{"track": t, "title": "x"} for t in ("10", "", "2", "1/12")]
        self.assertEqual([t["track"] for t in sorted(tracks, key=lambda t: key(t, "nr"))], ["1/12", "2", "10", ""])

    def test_columns_fill_width(self):
        self.open("Aaron")
        self.table.set_column_visible(COLUMN_IDS.index("bpm"), False)

        def total():
            return sum(self.table.columnWidth(i) for i in range(len(COLUMN_IDS)) if not self.table.isColumnHidden(i))
        for width in (1500, 960, 1200):
            self.win.resize(width, 600)
            self.settle()
            self.assertEqual(total(), self.table.viewport().width())
        self.win.resize(1500, 600)
        self.settle()
        self.table.set_column_visible(COLUMN_IDS.index("genre"), True)
        self.assertEqual(total(), self.table.viewport().width())
        album = COLUMN_IDS.index("album")
        self.table.setColumnWidth(album, 250)
        self.settle()
        self.assertEqual((self.table.columnWidth(album), total()), (250, self.table.viewport().width()))

    def test_dragging_a_border_takes_from_the_neighbour(self):
        self.open("Aaron")
        self.table.set_column_visible(COLUMN_IDS.index("bpm"), False)
        self.win.resize(1500, 600)
        self.settle()
        self.table.set_column_visible(COLUMN_IDS.index("genre"), True)
        hh = self.table.horizontalHeader()
        genre, dj = COLUMN_IDS.index("genre"), models.DJ_COL
        shown = [i for i in map(hh.logicalIndex, range(hh.count())) if not hh.isSectionHidden(i)]
        self.assertEqual(shown[-2:], [genre, dj])
        before = {i: self.table.columnWidth(i) for i in shown}

        def drag(x, dx):
            y = hh.height() // 2
            QTest.mousePress(hh.viewport(), Qt.LeftButton, pos=QPoint(x, y))
            for step in range(1, 5):
                QTest.mouseMove(hh.viewport(), QPoint(x + dx * step // 4, y))
                self.settle()
            QTest.mouseRelease(hh.viewport(), Qt.LeftButton, pos=QPoint(x + dx, y))
            self.settle()
        drag(hh.sectionViewportPosition(dj) - 1, -40)
        after = {i: self.table.columnWidth(i) for i in shown}
        self.assertEqual(after, {**before, genre: before[genre] - 40, dj: before[dj] + 40})
        drag(hh.sectionViewportPosition(genre) - 1, -300)  # weiter, als die Spalte davor hergibt
        self.assertEqual(sum(self.table.columnWidth(i) for i in shown), self.table.viewport().width())
        self.assertGreater(self.table.columnWidth(genre), after[genre])
        self.assertEqual(self.table.columnWidth(dj), after[dj])

    def test_typing_jumps_to_title(self):
        self.open("Aaron")
        self.table.setFocus()
        self.table.select_only(0)
        self.key(Qt.Key_B, self.table)
        self.assertEqual(self.table.selected_rows(), [1])


class TestWindow(QtCase):
    def test_window_fits_small_screen(self):
        """Erster Start und gespeicherte Größe vom großen Bildschirm: nichts ragt hinaus."""
        from PySide6.QtCore import QRect
        win = self.open()
        area = QRect(0, 0, 1024, 600)
        screen = mock.Mock()
        screen.availableGeometry.return_value = area
        with mock.patch.object(win, "screen", return_value=screen):
            win._first_size()
            self.settle()
            self.assert_inside(win.geometry(), area)
            win.showNormal()
            win.setGeometry(QRect(600, 300, 1400, 900))
            win._keep_on_screen()
            self.settle()
            self.assert_inside(win.geometry(), area)

    def assert_inside(self, g, area, slack=4):
        """Der echte Fenstermanager verschiebt um ein paar Pixel (Rahmen), das ist egal."""
        self.assertLessEqual(g.width(), area.width(), g)
        self.assertLessEqual(g.height(), area.height(), g)
        self.assertGreaterEqual(g.left(), area.left() - slack, g)
        self.assertLessEqual(g.right(), area.right() + slack, g)
        self.assertLessEqual(g.bottom(), area.bottom() + slack, g)

    def test_ctrl_arrows_change_track(self):
        self.open("Aaron")
        self.win.play_row(0)
        self.key(Qt.Key_Right, mods=Qt.ControlModifier)
        self.assertEqual(self.playing(), self.path("Aaron", "02 - Beta.wav"))
        self.key(Qt.Key_Left, mods=Qt.ControlModifier)
        self.assertEqual(self.playing(), self.path("Aaron", "01 - Alpha.wav"))

    def test_audio_thread_never_waits_for_python(self):
        """Sonst kann das Programm beim Stoppen für immer hängen (siehe Player._avoid_deadlock)."""
        self.open("Aaron")
        audio = self.win.player.audio

        def links():
            return sum(audio.receivers(SIGNAL(s)) for s in ("volumeChanged(float)", "mutedChanged(bool)",
                                                            "deviceChanged()"))
        idle = links()
        self.win.play_row(0)
        self.settle(300)
        if links() == idle:
            self.skipTest("keine Tonausgabe")
        interval = sys.getswitchinterval()
        sys.setswitchinterval(10)  # dieser Thread gibt Python nicht her
        try:
            self.win.player.stop()
            end = time.perf_counter() + 0.3
            while time.perf_counter() < end:
                pass
            self.assertEqual(links(), idle)
        finally:
            sys.setswitchinterval(interval)

    def test_state_round_trip_and_resume(self):
        target = self.path("Aaron", "02 - Beta.wav")
        self.open(last_folder=self.path("Aaron"), last_track=target, last_position=999.0, last_playing=False)
        self.loaded()
        self.assertEqual(self.playing(), target)
        self.assertEqual(self.table.selected_rows(), [1])
        self.assertLess(self.win.player.position(), 0.5)
        self.win._toggle_theme()
        self.win._toggle_side()
        self.table.set_column_visible(COLUMN_IDS.index("genre"), True)
        self.win.close()
        self.open()
        self.assertFalse(self.win.dark)
        self.assertTrue(self.win.left.isHidden())
        self.assertFalse(self.table.isColumnHidden(COLUMN_IDS.index("genre")))

    def test_takes_over_old_settings_without_writing_them(self):
        statelib.save_state({**statelib.DEFAULT_STATE, "favorites": [self.path("Aaron")], "theme": "dark",
                             "last_folder": self.path("AK1200"), "volume": 33})
        before = open(statelib.state_path(), "rb").read()
        self.open()
        self.loaded()
        self.assertEqual(self.win.favorites, [self.path("Aaron")])
        self.assertEqual((self.win._folder, self.win.volume.value()), (self.path("AK1200"), 33))
        self.win.close()
        self.assertEqual(open(statelib.state_path(), "rb").read(), before)

    def test_broken_state_does_not_stop_start(self):
        self.open(volume="laut", favorites=5, geometry=7, header="!", split_main=None, layout=window.LAYOUT,
                  last_folder=3, last_track=[], loop_mode="x", last_position="?")
        self.assertTrue(self.win.isVisible())

    def test_compare_online_writes_what_is_ticked(self):
        fake = FakeMusicBrainz().start(self)
        fake.pressings["g"] = [pressing("r1", "g", "Album1", "The Band", [("Alpha", 30), ("Beta", 30)], "2001-05-04", "Warp", "W1")]
        files = [self.path("Music", "Album1", n) for n in ("01 - Alpha.wav", "02 - Beta.wav")]
        for f in files:
            taglib.write_metadata(f, {"album": "Album1", "year": "2001"})
        self.open("Music", "Album1")
        pill, seen = self.win.library.album.online, []
        self.assertEqual(pill.text(), "Online vergleichen")

        def run(dialog):
            self.wait(lambda: dialog.found or "…" not in dialog.status.text(), msg="auf die Antwort")
            seen.append([dialog.tree.topLevelItem(n).text(0) for n in range(dialog.tree.topLevelItemCount())])
            seen.append(dialog.ok.text())
            return 1
        with mock.patch.object(window.OnlineDialog, "exec", run):
            QTest.mouseClick(self.win.library.album.online, Qt.LeftButton)
        self.assertEqual(seen, [["Fehlt bei dir", "Steht bei dir anders – nur anhaken, was wirklich falsch ist"],
                                "Angehakte in 2 Dateien schreiben"])
        meta = taglib.read_metadata(files[1])
        self.assertEqual([meta[k] for k in ("label", "catalog", "date", "mb_track", "artist")], ["Warp", "W1", "2001-05-04", "rec-Beta", "Band"])
        self.assertEqual(self.win.model.tracks[0]["label"], "Warp")
        self.assertEqual(self.win.library.album.release.text(), "Warp  ·  W1  ·  erschienen am 04.05.2001")
        self.assertTrue(self.win.library.album.release.isVisible())
        self.assertEqual((pill.text(), pill.property("state")), ("✓ Online verglichen", "done"))
        self.assertIn("gefunden bei MusicBrainz", pill.toolTip())
        self.go("Music", "Album2")
        self.assertEqual((pill.text(), pill.property("state")), ("Online vergleichen", ""))
        self.go("Music", "Album1")
        self.assertEqual(pill.text(), "✓ Online verglichen")

    def test_compare_online_remembers_only_real_answers(self):
        fake = FakeMusicBrainz().start(self)
        for name in ("01 - Alpha.wav", "02 - Beta.wav"):
            taglib.write_metadata(self.path("Music", "Album1", name), {"album": "Album1"})
        self.open("Music", "Album1")
        pill = self.win.library.album.online

        def click(ready):
            def run(dialog):
                if ready:
                    self.wait(lambda: dialog.answered, msg="auf die Antwort")
                dialog.reject()
                return 0
            with mock.patch.object(window.OnlineDialog, "exec", run):
                QTest.mouseClick(pill, Qt.LeftButton)
        bar = self.win.library.check
        open_ = lambda: [f.kind for f in bar.result.findings if f.kind == "online"]
        self.wait(lambda: bar.result, msg="auf die Prüfung")
        click(False)  # zugemacht, bevor etwas kam
        self.assertEqual(pill.text(), "Online vergleichen")
        self.settle(200)
        before = bar.score.points
        self.assertEqual(open_(), ["online"])
        self.assertIn("noch&nbsp;nicht&nbsp;online&nbsp;verglichen", bar.text.text())

        def run(dialog):
            self.wait(lambda: dialog.answered, msg="auf die Antwort")
            return 0
        with mock.patch.object(window.OnlineDialog, "exec", run):
            bar.text.linkActivated.emit(str(next(n for n, f in enumerate(bar.result.findings) if f.kind == "online")))
        self.wait(lambda: not open_(), msg="auf die Punkte")
        self.assertEqual(bar.score.points, before + 10)          # nachgesehen zählt, auch wenn es online nichts gibt
        self.assertEqual((pill.text(), pill.property("state")), ("Online nicht gefunden", "none"))
        fake.pressings["g"] = [pressing("r1", "g", "Album1", "The Band", [("Alpha", 30), ("Beta", 30)], "2001", "Warp", "W1")]
        click(True)  # nur angesehen, nichts übernommen
        self.assertEqual(pill.text(), "✓ Online verglichen")

    def test_other_version_ticks_nothing(self):
        fake = FakeMusicBrainz().start(self)
        for name in ("01 - Alpha.wav", "02 - Beta.wav"):
            taglib.write_metadata(self.path("Music", "Album1", name), {"album": "Album1"})
        fake.pressings["g"] = [pressing("r1", "g", "Album1", "Band", [("Alpha", 300), ("Beta", 300)], "2001", "Warp", "W1")]
        self.open("Music", "Album1")
        seen = []

        def run(dialog):
            self.wait(lambda: dialog.answered, msg="auf die Antwort")
            seen.extend((dialog.chosen(), dialog.ok.isEnabled(), dialog.status.text()))
            return 0
        with mock.patch.object(window.OnlineDialog, "exec", run):
            QTest.mouseClick(self.win.library.album.online, Qt.LeftButton)
        self.assertEqual(seen[:2], [{}, False])
        self.assertIn("andere Fassung", seen[2])
        self.assertEqual(self.win.library.album.online.text(), "Online nicht gefunden")

    def test_old_index_is_shown_first_and_then_completed(self):
        """Angaben aus der Zeit vor den Punkten für den Vergleich: gleich zeigen, danach ergänzen."""
        self.open("Music", "Album1")
        checks = self.win.checks
        early = []
        with mock.patch.object(self.win, "_check_root", return_value=self.base):
            checks.refresh(self.base, True)
            self.wait(lambda: checks.ready and not checks.scanning, msg="beim Durchsehen")
            for path, (st, facts) in list(checks._known.items()):
                checks._known[path] = (st, {k: v for k, v in facts.items() if k != "mb_group"})
            checks.changed.connect(lambda: early.append(checks.scanning))
            checks.refresh(self.base, True)
            self.wait(lambda: early and not checks.scanning, msg="beim Ergänzen")
        self.assertEqual(early, [True, False])
        self.assertTrue(all("mb_group" in f for r in checks.results.values() for f in r.files.values()))

    def test_year_mismatch_offers_both_ways(self):
        old = self.path("Music", "[1998] Loada")
        shutil.copytree(self.path("Music", "Album1"), old)
        files = [os.path.join(old, n) for n in sorted(os.listdir(old)) if n.endswith(".wav")]
        for f in files:
            taglib.write_metadata(f, {"album": "Loada", "year": "1997"})
        self.open("Music")
        self.win.show_album(old)
        self.loaded()
        self.win._mark(old, window.marks.OK)
        check = self.win.library.check
        self.wait(lambda: check.result and any(f.fix == "year" for f in check.result.findings), msg="auf die Prüfung")
        finding = next(f for f in check.result.findings if f.fix == "year")
        self.assertEqual(finding.text, "Jahr: Ordner 1998, Titel 1997")
        self.win.play_row(0)
        self.wait(self.win.player.is_playing, msg="beim Abspielen")
        with mock.patch.object(window.QMenu, "popup"):
            self.win._repair(finding, QPoint(0, 0))
            menu = [m for m in self.win.findChildren(window.QMenu) if any("stimmt" in a.text() for a in m.actions())][-1]
        self.assertEqual([a.text() for a in menu.actions()][:2],
                         ["1997 stimmt: Ordner umbenennen …", "1998 stimmt: in die Titel schreiben"])
        with mock.patch.object(window.QMessageBox, "question", return_value=window.QMessageBox.Yes):
            menu.actions()[0].trigger()
        self.loaded()
        new = self.path("Music", "[1997] Loada")
        self.assertTrue(os.path.isdir(new) and not os.path.exists(old))
        self.assertEqual(os.path.dirname(self.win.player.current["path"]), new)
        self.wait(self.win.player.is_playing, msg="beim Weiterspielen")
        self.assertEqual(self.win._head, new)
        self.wait(lambda: check.result and check.result.path == new, msg="auf die neue Prüfung")
        self.assertFalse([f for f in check.result.findings if f.fix == "year"])
        self.wait(lambda: self.win.marks.get(new) == window.marks.OK, msg="auf die Markierung")
        self.win._write_years([t["path"] for t in self.win.model.tracks], "1996")
        self.assertEqual({taglib.read_metadata(t["path"])["date"] for t in self.win.model.tracks}, {"1996"})
        self.assertEqual({t["date"] for t in self.win.model.tracks}, {"1996"})

    def test_album_head_shows_artist_picture_and_more_albums(self):
        red, blue = (self._png(c) for c in ("#c03030", "#3030c0"))
        fake = FakeMusicBrainz().start(self)
        first, second = "https://i.discogs.com/1.jpg", "https://i.discogs.com/2.jpg"
        fake.discogs, fake.photos, fake.images = [(5, "Band", [])], {5: [first, second]}, {first: red, second: blue}
        fake.styled = [{"title": "Band - Loada", "style": ["IDM", "Acid"]}]
        for n in range(1, 6):
            shutil.copytree(self.path("Music", "Album1"), self.path("Lib", "Band", f"[200{n}] Loada" + "x" * (n - 1)))
        with mock.patch.object(window.gonic, "load_config", return_value={"music_dir": self.path("Lib")}):
            self.open()
            win, head = self.win, self.win.library.album
            win.resize(1500, 800)
            self.wait(lambda: len(win.collection.index.albums) == 5, msg="auf die Sammlung")
            self.go("Lib", "Band", "[2001] Loada")
            self.settle(900)
            self.assertFalse(fake.discogs_calls)  # ohne Schlüssel keine Anfrage
            self.assertTrue(head.more.isVisible() and head.picture.isHidden())
            self.assertEqual([a.name for a in head.more.strip.albums], ["[2002] Loadax", "[2003] Loadaxx", "[2004] Loadaxxx", "[2005] Loadaxxxx"])
            win.finder.token = "abc"
            QTest.mouseClick(head.more.strip, Qt.LeftButton, pos=QPoint(20, 20))
            self.loaded()
            self.assertEqual(os.path.basename(win._head), "[2002] Loadax")
            self.go("Lib", "Band", "[2001] Loada")
            win.pictures.again()
            self.wait(head.picture.isVisible, msg="auf das Bild")
            self.wait(head.styles.isVisible, msg="auf den Stil")
            self.assertEqual(head.styles.text(), "Laut Discogs: IDM, Acid")
            self.assertEqual(head.picture.image.pixelColor(5, 5).name(), "#c03030")
            with mock.patch.object(window.QMenu, "popup"):
                win._picture_menu(QPoint(0, 0))
                menu = [m for m in win.findChildren(window.QMenu) if any("Künstlerbild" in a.text() for a in m.actions())][-1]
            self.assertEqual([a.text() for a in menu.actions()],
                             ["Anderes Künstlerbild von Discogs", "Eigenes Künstlerbild wählen …", "Kein Künstlerbild"])
            menu.actions()[0].trigger()
            self.wait(lambda: head.picture.image.pixelColor(5, 5).name() == "#3030c0", msg="auf das nächste Bild")
            menu.actions()[2].trigger()
            self.assertTrue(head.picture.isHidden())
            with open(self.path("Lib", "Band", "Artist.png"), "wb") as fh:
                fh.write(red)
            win.pictures.again()
            self.wait(head.picture.isVisible, msg="auf das eigene Bild")
            self.assertEqual(head.picture.image.pixelColor(5, 5).name(), "#c03030")
            win.resize(760, 560)
            self.settle(50)
            self.assertTrue(head.picture.isHidden() and head.more.isHidden())
            self.assertTrue(win.search.isVisible())

    @staticmethod
    def _png(color):
        image = QImage(300, 200, QImage.Format_RGB32)
        image.fill(QColor(color))
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.WriteOnly)
        image.save(buffer, "PNG")
        return bytes(data)

    def test_tempo_and_key_columns(self):
        self.open("Aaron")
        track, model = self.win.model.tracks[0], self.win.model
        track.update(bpm="174.000000", key="1d")
        cell = lambda cid, role=Qt.DisplayRole: model.data(model.index(0, COLUMN_IDS.index(cid)), role)
        self.assertEqual((cell("bpm"), cell("key"), cell("key", Qt.ToolTipRole)), ("174", "1d", "C-Dur"))
        track.update(bpm="86.52", key="4m")
        self.assertEqual((cell("bpm"), cell("key", Qt.ToolTipRole)), ("86,5", "fis-Moll"))
        self.assertFalse(self.table.isColumnHidden(COLUMN_IDS.index("bpm")))

    def test_bpm_is_edited_and_doubled(self):
        self.open("Aaron")
        track, model = self.win._track_at(0), self.win.model
        index = self.win.proxy.index(0, COLUMN_IDS.index("bpm"))
        self.assertTrue(self.win.proxy.setData(index, "80,5"))
        self.assertFalse(self.win.proxy.setData(index, "schnell"))
        self.assertFalse(self.win.proxy.setData(index, "80,5"))
        self.assertEqual(taglib.read_metadata(track["path"])["bpm"], "80.5")
        self.win._write_bpm(self.win._bpm_plan([track], 2))
        self.assertEqual((taglib.read_metadata(track["path"])["bpm"], index.data()), ("161", "161"))
        self.assertTrue(self.win.proxy.setData(index, ""))
        self.assertEqual((taglib.read_metadata(track["path"])["bpm"], self.win._bpm_plan([track], 2)), ("", []))
        self.assertIs(model.tracks[model.row_of_path(track["path"])], track)

    def test_bpm_column_is_shown_once(self):
        col = COLUMN_IDS.index("bpm")
        self.open("Aaron")
        self.table.setColumnHidden(col, True)
        self.win.close()
        state = window.load_state()
        self.open("Aaron", **state)
        self.assertTrue(self.table.isColumnHidden(col))
        self.win.close()
        del state["bpm_shown"]
        self.open("Aaron", **state)
        self.assertFalse(self.table.isColumnHidden(col))

    def test_leftover_entries_are_shown_first_and_come_back(self):
        from test_tidy import make_flac, make_mp3
        os.makedirs(self.path("Lib", "Band", "Album"))
        flacs = [self.path("Lib", "Band", "Album", f"{n}.flac") for n in range(3)]
        for path in flacs:
            make_flac(path)
        old = self.path("Lib", "Alt", "x.mp3")
        os.makedirs(os.path.dirname(old))
        make_mp3(old)

        def read(path):
            with open(path, "rb") as fh:
                return fh.read()
        before = {p: read(p) for p in (*flacs, old)}
        with mock.patch.object(window.gonic, "load_config", return_value={"music_dir": self.path("Lib")}), \
                mock.patch.object(window.QMessageBox, "question", return_value=QMessageBox.Yes) as asked:
            self.open()
            self.win.check.junk.click()
            box = self.win.tidy
            self.wait(lambda: not box._job, msg="beim Suchen")
            tops = [box.tree.topLevelItem(i) for i in range(box.tree.topLevelItemCount())]
            self.assertEqual([(t.text(0), t.text(3)) for t in tops], [("Albumkünstler doppelt", "3"), ("Uraltes Traktor", "1")])
            row = tops[0].child(0)
            self.assertEqual([row.text(i) for i in range(4)], [os.path.join("Band", "Album"), "Band", "album artist, ensemble", "3"])
            self.assertEqual({p: read(p) for p in before}, before)  # bis hierher nur gelesen
            tops[1].setCheckState(0, Qt.Unchecked)
            self.assertEqual(box.status.text(), "Angehakt: 3 Dateien.")
            self.assertTrue(box.back.isHidden())
            box.playing = lambda: flacs[2]
            with mock.patch.object(window.QMessageBox, "warning") as warned:
                box.go.click()
                self.wait(lambda: not box._job and box.tree.topLevelItemCount(), msg="beim Aufräumen")
            self.assertIn("2.flac", warned.call_args[0][2])
            self.assertEqual([read(p) == before[p] for p in (*flacs, old)], [False, False, True, True])
            self.assertFalse(box.back.isHidden())
            box.back.click()
            self.wait(lambda: not box._job and box.tree.topLevelItem(0).text(3) == "3", msg="beim Zurückholen")
            self.assertTrue(box.back.isHidden())
            self.assertEqual(asked.call_count, 2)
            box.close()
            self.assertIsNone(self.win.tidy)
            self.app.sendPostedEvents(None, QEvent.DeferredDelete)
            self.assertFalse(self.win.findChildren(type(box)))

    def test_seek_bar_is_easy_to_hit(self):
        self.open("Aaron")
        bar = self.win.slider
        self.win.play_row(0)
        self.wait(bar.isEnabled, msg="beim Abspielen")
        self.assertGreater(bar.height(), 50)
        for y in (2, bar.height() - 3):  # ganz oben und ganz unten getroffen
            with mock.patch.object(self.win.player, "seek") as seek, \
                    mock.patch.object(self.win.player, "duration", return_value=100.0):
                QTest.mouseClick(bar, Qt.LeftButton, pos=QPoint(bar.width() // 2, y))
            self.assertAlmostEqual(seek.call_args[0][0], 50, delta=1)

    def test_album_page_names_the_artist_before_the_collection_is_read(self):
        gonic.save_config({"enabled": False, "music_dir": self.base})
        self.open("Aaron")
        path = os.path.join(self.base, "Band", "Albums", "[2005] Platte")
        self.assertEqual(self.win._album_artist(path), ("Band", os.path.join(self.base, "Band")))
        loose = os.path.join(self.base, "#Sampler", "Platte")
        self.assertEqual(self.win._album_artist(loose)[0], "#Sampler")

    def test_mini_player_and_back(self):
        self.open("Aaron")
        size = self.win.size()
        self.win._toggle_mini()
        self.settle()
        self.assertLess(self.win.height(), 140)
        self.assertFalse(self.win.main.isVisible())
        self.win._toggle_mini()
        self.settle()
        self.assertEqual(self.win.size(), size)
        self.assertTrue(self.win.main.isVisible())

    def test_outdated_load_is_ignored(self):
        self.open()
        self.win.show_folder(self.base, True)
        old = self.win._loader
        self.win.show_folder(self.path("Aaron"))
        self.assertTrue(old.cancelled)
        self.loaded()
        self.win._on_batch(old, [{}], 1)
        self.win._on_loaded(old)
        self.assertEqual(self.win.model.rowCount(), 2)

    def test_big_folder_arrives_in_batches_and_queue_grows(self):
        self.open("Aaron")
        with mock.patch.object(models.FolderLoader, "FIRST", 3):
            self.win._play_folder(self.base, True)
            self.wait(self.playing)
            first = self.playing()
            self.loaded()
        self.assertEqual(self.win.model.rowCount(), 8)
        self.assertEqual(self.playing(), first)
        self.assertEqual(len(self.win.player.queue), 8)
        shown = [t["track"] for t in self.win._visible_tracks()]
        self.assertEqual(shown, sorted(shown))

    def test_breadcrumb_goes_up(self):
        self.open("Music", "Album1")
        parts = self.win._path_parts()
        self.assertEqual([p[0] for p in parts[-2:]], ["Music", "Album1"])
        self.win.top.where.navigate.emit(parts[-2][1])
        self.assertEqual(self.win._folder, self.path("Music"))
        self.assertEqual(self.current(), "Music")

    def test_breadcrumb_click_does_not_move_the_window(self):
        self.open("Music", "Album1")
        where, moved = self.win.top.where, []
        self.win.top.mousePressEvent = lambda event: moved.append(event)
        where.resize(3000, where.height())
        name, rect, path = where._shown[-2]
        self.assertEqual((name, path), ("Music", self.path("Music")))
        QTest.mouseClick(where, Qt.LeftButton, pos=where._shown[-1][1].center())  # der offene Ordner: kein Ziel
        self.assertEqual((len(moved), self.win._folder), (1, self.path("Music", "Album1")))
        QTest.mouseClick(where, Qt.LeftButton, pos=rect.center())
        self.assertEqual((len(moved), self.win._folder), (1, self.path("Music")))

    def test_back_to_the_playing_album(self):
        self.open("Music", "Album1")
        button = self.win.nav.buttons["playing"]
        self.assertFalse(button.isEnabled())
        self.win.play_row(1)
        self.wait(self.playing)
        path = self.playing()
        self.assertTrue(button.isEnabled())
        for go in (button.click, lambda: QTest.mouseClick(self.win.now, Qt.LeftButton)):
            self.win.show_home()
            self.assertFalse(button.isChecked())
            go()
            self.loaded()
            self.assertTrue(self.win._album)
            self.assertEqual(self.win._folder, self.path("Music", "Album1"))
            self.assertEqual([t["path"] for t in self.win.selected_tracks()], [path])
            self.assertTrue(button.isChecked())
            self.assertEqual(self.playing(), path)
        self.win.show_album(self.path("AK1200"))
        self.loaded()
        self.assertFalse(button.isChecked())


class TestHome(QtCase):
    """Startseite und Leiste Start/Suche/Bibliothek (Umbau, Etappe 1)."""

    def test_start_page_first_library_returns_to_last_folder(self):
        self.open(last_folder=self.path("Aaron"))
        self.assertIs(self.win.pages.currentWidget(), self.win.home)
        self.assertTrue(self.win.nav.buttons["start"].isChecked())
        self.win.nav.buttons["library"].click()
        self.loaded()
        self.assertIs(self.win.pages.currentWidget(), self.win.library)
        self.assertEqual(self.win.model.rowCount(), 2)
        self.assertTrue(self.win.nav.buttons["library"].isChecked())
        self.win.nav.buttons["start"].click()
        self.assertIs(self.win.pages.currentWidget(), self.win.home)

    def test_start_page_can_be_switched_off(self):
        self.open("Aaron", start_home=False)
        self.assertIs(self.win.pages.currentWidget(), self.win.library)

    def test_played_folders_appear_under_recent(self):
        self.open("Aaron")
        self.win.play_row(0)
        self.go("AK1200")
        self.win.play_row(0)
        self.win.show_home()
        self.settle()
        names = [self.win.home.recent.row.item(i).text() or self.win.home.recent.row.item(i).data(Qt.UserRole + 1).name
                 for i in range(self.win.home.recent.row.count())]
        self.assertEqual(names[:2], ["AK1200", "Aaron"])

    def test_resumed_track_shows_under_recent(self):
        target = self.path("Aaron", "02 - Beta.wav")
        self.open(last_folder=self.path("Aaron"), last_track=target, last_position=1.0, last_playing=False)
        self.wait(lambda: self.win.home.recent.row.count() == 1, msg="Zuletzt gehört")
        self.assertEqual(self.win.home.recent.row.item(0).data(Qt.UserRole + 1).path, self.path("Aaron"))

    def test_ctrl_digit_on_start_page_rates_nothing(self):
        self.open("Aaron")
        self.table.select_only(0)
        self.win.show_home()
        with mock.patch.object(self.win.model, "write_rating") as write:
            self.key(Qt.Key_3, widget=self.win.home, mods=Qt.ControlModifier)
        write.assert_not_called()

    def test_new_shows_unfinished_folders_newest_first(self):
        new = self.path("Music")
        os.utime(self.path("Music", "Album1"), (1, 1))
        rated = self.path("Music", "Album2", "01 - Alpha.wav")
        taglib.write_rating(rated, 4)
        os.utime(rated, (time.time() + 60,) * 2)  # unter Linux zählt auch das Zurückdatieren oben als Änderung
        self.open(new_folder=new)
        self.wait(lambda: self.win.home.new.row.count() > 0, msg="Neu")
        albums = [self.win.home.new.row.item(i).data(Qt.UserRole + 1) for i in range(self.win.home.new.row.count())]
        self.assertEqual([a.name for a in albums], ["Album2", "Album1"])
        self.assertEqual(albums[0].artist, "1 von 2 bewertet")

    def test_rediscover_picks_folders_with_titles(self):
        self.open(favorites=[self.base])
        self.wait(lambda: self.win.home.rediscover.row.count() > 0, msg="Wiederentdecken")
        found = {self.win.home.rediscover.row.item(i).data(Qt.UserRole + 1).path
                 for i in range(self.win.home.rediscover.row.count())}
        self.assertEqual(found, {self.path(n) for n in ("Aaron", "AK1200")} | {self.path("Music", n) for n in ("Album1", "Album2")})

    def test_recently_added_leaves_out_the_new_folder(self):
        self.open(favorites=[self.base], new_folder=self.path("Music"))
        row = self.win.home.added.row
        self.wait(lambda: row.count() > 0, msg="Zuletzt hinzugefügt")
        self.assertEqual({row.item(i).data(Qt.UserRole + 1).path for i in range(row.count())},
                         {self.path(n) for n in ("Aaron", "AK1200")})

    def test_collection_recovers_from_an_error(self):
        from seplayer_qt import collection
        c = collection.Collection()
        with mock.patch.object(collection.time, "monotonic", return_value=60.0) as clock:  # Rechner gerade erst gestartet
            with mock.patch.object(collection, "scan", side_effect=ValueError), mock.patch.object(collection.errorlog, "write"):
                c.refresh([self.base])
                for _ in range(400):
                    self.app.processEvents()
                    if c._job is None:
                        break
                    QTest.qWait(5)
            self.assertIsNone(c._job)
            c.refresh([self.base])
            self.assertIsNotNone(c._job)
            self.assertTrue(clock.called)
        self.wait(lambda: c.ready, msg="zweiter Versuch")
        self.assertTrue(c.index.newest)

    def test_only_shown_covers_stay_in_memory(self):
        from seplayer_qt.albums import trim
        covers = {str(n): n for n in range(401)}
        trim(covers, ["5", "7"])
        self.assertEqual(covers, {"5": 5, "7": 7})
        trim(covers, [])
        self.assertEqual(len(covers), 2)

    def test_index_newest_by_creation_not_by_edit(self):
        from seplayer_qt.collection import Index
        index = Index([("R/A/Alt", 99, ["1.mp3"], 1), ("R/A/Doppel/CD1", 5, ["1.mp3"], 2),
                       ("R/A/Doppel/CD2", 5, ["1.mp3"], 7), ("R/B/Neu", 5, ["1.mp3"], 5)], ["R"])
        self.assertEqual([os.path.basename(p) for p in index.newest], ["Doppel", "Neu", "Alt"])

    def test_click_on_cover_opens_album_page(self):
        self.open(favorites=[self.base])
        row = self.win.home.rediscover.row
        self.wait(lambda: row.count() > 0, msg="Wiederentdecken")
        album = row.item(0).data(Qt.UserRole + 1)
        QTest.mouseClick(row.viewport(), Qt.LeftButton, pos=row.visualRect(row.model().index(0, 0)).center())
        self.loaded()
        self.assertIsNone(self.playing())  # öffnen heißt nicht abspielen
        self.assertTrue(self.win.library.album.isVisible())
        self.assertEqual((self.win._folder, self.win.model.rowCount()), (album.path, 2))
        page = self.win.library
        self.assertTrue(page.testAttribute(Qt.WA_TransparentForMouseEvents))  # zweiter Klick eines Doppelklicks
        self.wait(lambda: not page.testAttribute(Qt.WA_TransparentForMouseEvents))


class TestAlbumPage(QtCase):
    def setUp(self):
        super().setUp()
        self.album = self.path("Music", "[1999] Töne")
        for cd in ("CD1", "CD2", "CD10"):
            shutil.copytree(self.path("Aaron"), os.path.join(self.album, cd))
        gonic.save_config({"enabled": False, "music_dir": self.base})

    def show(self, *parts):
        self.win.show_album(self.path(*parts))
        self.loaded()
        self.settle()
        return self.win.library.album

    def test_head_order_and_artist_link(self):
        self.open()
        self.wait(lambda: self.win.collection.ready)
        head = self.show("Music", "[1999] Töne")
        self.assertEqual((head.name.text(), head.artist.text()), ("Töne", "Music"))
        self.assertIn("1999  ·  6 Titel", head.info.text())
        self.assertFalse(self.win.library.folders.isVisible())
        order = [os.path.relpath(t["path"], self.album).split(os.sep) for t in self.win._visible_tracks()]
        self.assertEqual([o[0] for o in order], ["CD1", "CD1", "CD2", "CD2", "CD10", "CD10"])
        head.artist.click()
        self.assertIs(self.win.pages.currentWidget(), self.win.artist)
        self.win.go_back()
        self.loaded()
        self.assertTrue(head.isVisible())

    def test_album_without_artist_folder_shows_artist_of_the_tags(self):
        self.open()
        head = self.show("Aaron")
        self.assertEqual((head.artist.text(), head.artist.isEnabled()), ("Band", False))

    def test_library_shows_the_head_beside_the_tree(self):
        self.open("Aaron")
        page, head = self.win.library, self.win.library.album
        self.assertEqual((head.isVisible(), page.head.isVisible(), page.folders.isVisible()), (True, False, True))
        self.assertEqual((head.name.text(), head.folder.isVisible(), page.filter.isVisible()), ("Aaron", False, True))
        self.assertFalse(head.again.isVisible())  # ohne Musikserver
        page.filter.setText("beta")
        self.assertEqual(len(self.win._visible_tracks()), 1)
        page.filter.clear()
        head.play.click()
        self.wait(self.playing)
        self.wait(lambda: head.play.name == "pause")
        self.wait(lambda: self.win.collection.ready)
        self.go("Music")  # kein Album: die Seite des Künstlers
        self.assertEqual((head.isVisible(), page.table.isVisible(), page.shown_artist), (False, False, self.win.artist))
        self.go()         # auch das nicht: die schmale Zeile, das Filterfeld wieder dort
        self.assertEqual((head.isVisible(), page.head.isVisible(), page.filter.isVisible()), (False, True, True))
        self.show("Aaron")
        self.assertEqual((page.folders.isVisible(), page.filter.isVisible(), head.folder.isVisible()), (False, False, True))
        self.win._show_library()
        self.assertTrue(head.isVisible() and page.filter.isVisible())

    def test_library_shows_all_discs_or_just_one(self):
        self.open("Music", "[1999] Töne")
        head = self.win.library.album
        order = [os.path.relpath(t["path"], self.album).split(os.sep)[0] for t in self.win._visible_tracks()]
        self.assertEqual(order, ["CD1", "CD1", "CD2", "CD2", "CD10", "CD10"])
        self.assertNotIn("Alle", [text for text, _path in self.win._path_parts()])
        self.go("Music", "[1999] Töne", "CD2")
        self.assertEqual((head.name.text(), self.win.model.rowCount()), ("Töne", 2))
        self.assertIn("CD2", head.info.text())
        self.assertEqual(self.win._shown_path(), self.album)  # das Herz gilt dem ganzen Album

    def test_play_pause_shuffle_and_rest_of_album(self):
        self.open()
        head = self.show("Aaron")
        head.play.click()
        self.wait(self.playing)
        self.assertEqual(self.playing(), self.path("Aaron", "01 - Alpha.wav"))
        self.wait(lambda: head.play.name == "pause")
        head.play.click()
        self.wait(lambda: head.play.name == "play")
        with mock.patch.object(window.random, "sample", side_effect=lambda tracks, n: tracks[::-1]):
            head.shuffle.click()
        self.wait(lambda: self.playing() == self.path("Aaron", "02 - Beta.wav"))
        self.assertEqual(len(self.win.player.queue), 2)
        self.win.play_row(1)
        self.assertEqual(self.win.player.index, 1)
        self.show("AK1200")
        self.assertEqual(head.play.name, "play")  # hier läuft gerade ein anderes Album

    def test_library_keeps_own_sorting(self):
        self.open("Aaron")
        self.table.sortByColumn(TITLE_COL, Qt.DescendingOrder)
        head = self.show("Aaron")
        self.assertEqual([t["title"] for t in self.win._visible_tracks()], ["Alpha", "Beta"])
        head.folder.click()
        self.assertTrue(self.win.library.folders.isVisible())
        self.assertTrue(head.isVisible())
        self.assertEqual(self.current(), "Aaron")
        self.assertEqual([t["title"] for t in self.win._visible_tracks()], ["Beta", "Alpha"])
        self.win.go_back()
        self.loaded()
        self.assertTrue(head.isVisible())
        self.win.close()
        self.open()
        self.loaded()
        self.win._show_library()
        self.assertEqual([t["title"] for t in self.win._visible_tracks()], ["Beta", "Alpha"])

    def test_backspace_leads_back_and_heart_marks(self):
        self.open()
        self.win.show_home()
        head = self.show("Aaron")
        self.assertTrue(self.table.hasFocus())
        head.heart.click()
        self.assertTrue(head.heart.active)
        self.assertEqual(self.win.favorites, [self.path("Aaron")])
        self.key(Qt.Key_Backspace, self.table)
        self.assertIs(self.win.pages.currentWidget(), self.win.home)

    def test_new_file_keeps_album_order(self):
        with mock.patch.multiple(watch.FolderWatch, EVERY_MS=60, SOON_MS=30):
            self.open()
            self.show("Aaron")
            self.settle(300)
            new = self.path("Aaron", "00 - Zugabe.wav")
            shutil.copy(self.path("AK1200", "01 - Alpha.wav"), new)
            taglib.write_metadata(new, {"title": "Zugabe", "track": "3"})
            self.wait(lambda: [t["title"] for t in self.win._visible_tracks()] == ["Alpha", "Beta", "Zugabe"])


class TestDj(QtCase):
    def setUp(self):
        super().setUp()
        gonic.save_config({"enabled": False, "music_dir": self.base})

    def act(self, menu, text):
        next(a for a in menu.actions() if a.text() == text).trigger()

    def test_column_menu_marks_all_selected(self):
        self.open("Aaron")
        self.table.selectAll()
        idx = self.win.proxy.index(1, models.DJ_COL)
        self.table.scrollTo(idx)
        QTest.mouseClick(self.table.viewport(), Qt.LeftButton, pos=self.table.visualRect(idx).center())
        m = QApplication.activePopupWidget()
        self.assertIsNotNone(m)
        self.assertEqual(len(self.table.selected_rows()), 2)
        braindance = next(a for a in m.actions() if a.text() == "Braindance")
        self.act(m, "      New")  # der erste gehört zu Braindance
        self.assertTrue(braindance.isChecked())
        m.close()
        for name in ("01 - Alpha.wav", "02 - Beta.wav"):
            self.assertEqual(taglib.read_dj(self.path("Aaron", name))[0], "Braindance; Braindance/New")
        self.assertEqual(idx.data(), "Braindance New")
        self.assertIsNone(self.playing())

    def test_playbar_button_prefers_marked_tracks(self):
        def click(text):
            m = QApplication.activePopupWidget()
            a = next(a for a in m.actions() if a.text().startswith(text))
            QTest.mouseClick(m, Qt.LeftButton, pos=m.actionGeometry(a).center())
            self.settle(80)
            return QApplication.activePopupWidget()
        paths = [self.path("Aaron", n) for n in ("01 - Alpha.wav", "02 - Beta.wav")]
        self.open("Aaron")
        self.table.selectAll()
        self.assertTrue(self.win.btn_dj.isEnabled())  # auch ohne laufenden Titel
        self.win.play_row(0)
        self.wait(self.win.player.is_playing)
        self.table.selectAll()
        QTest.mouseClick(self.win.btn_dj, Qt.LeftButton)
        self.assertIn("2 markierte Titel", QApplication.activePopupWidget().actions()[0].text())
        click("Breakcore")
        self.assertEqual([taglib.read_dj(p)[0] for p in paths], ["Breakcore"] * 2)
        m = click("Stattdessen für „")
        self.assertIn("DJ-Tags für „", m.actions()[0].text())
        click("Breakcore").close()
        self.assertEqual([taglib.read_dj(p)[0] for p in paths], ["", "Breakcore"])
        self.table.select_only(1)  # eine einzelne Zeile ist oft nur stehen geblieben: der laufende Titel gilt
        QTest.mouseClick(self.win.btn_dj, Qt.LeftButton)
        m = QApplication.activePopupWidget()
        self.assertNotIn("Beta", m.actions()[0].text())
        self.assertIn("Beta", m.actions()[1].text())
        m.close()

    def test_playbar_button_and_page(self):
        self.open("Aaron")
        self.table.clearSelection()
        self.assertFalse(self.win.btn_dj.isEnabled())
        self.win.play_row(0)
        self.wait(self.win.btn_dj.isEnabled)
        self.wait(self.win.player.is_playing)
        self.win.player.mp.setPosition(12000)
        self.wait(lambda: self.win.player.position() >= 12)
        self.win.btn_dj.click()
        m = QApplication.activePopupWidget()
        self.assertFalse(self.win.btn_dj.isChecked())
        self.act(m, "Breakcore")
        self.assertTrue(self.win.btn_dj.isChecked())
        m.close()
        with mock.patch.object(window.QInputDialog, "getText", return_value=("breakcore Hardcore", True)):
            self.win._new_dj_genre([self.win.player.current])
        self.wait(self.win.player.is_playing)  # spielt trotz schnell aufeinander folgenden Schreibens weiter
        self.wait(lambda: 12 <= self.win.player.position() < 20)
        self.win.nav.buttons["dj"].click()
        self.wait(lambda: self.win.dj.ready)
        self.loaded()
        head = self.win.library.dj
        self.assertTrue(head.isVisible())
        self.assertFalse(self.win.library.folders.isVisible())
        self.assertTrue(self.win.nav.buttons["dj"].isChecked())
        self.assertEqual([t["path"] for t in self.win.model.tracks], [self.path("Aaron", "01 - Alpha.wav")])
        head.sub_chips["New"].click()
        self.loaded()
        self.assertEqual(self.win.model.rowCount(), 0)
        self.assertEqual([a.text() for a in head.genre.menu().actions()], ["Hardcore"])
        head.genre.menu().actions()[0].trigger()
        self.loaded()
        self.assertEqual(self.win.model.rowCount(), 1)
        self.win.go_back()
        self.assertEqual(self.win._dj, "Breakcore/New")
        self.win.nav.buttons["library"].click()
        self.loaded()
        self.assertTrue(self.win.library.folders.isVisible())
        self.assertEqual(self.win._folder, self.path("Aaron"))

    def test_index_remembers_and_sees_changes_from_outside(self):
        a, b = self.path("Aaron", "01 - Alpha.wav"), self.path("AK1200", "02 - Beta.wav")
        taglib.write_dj(a, "Breakcore")
        self.open()
        self.win.show_dj("Breakcore")
        self.wait(lambda: self.win.model.rowCount() == 1)
        self.win.close()
        taglib.write_dj(b, "Breakcore")
        os.remove(a)
        self.open()
        with mock.patch.object(taglib, "read_dj", side_effect=taglib.read_dj) as read:
            self.win.show_dj("Breakcore")
            self.wait(lambda: self.win.dj.ready)
        self.assertEqual([c.args[0] for c in read.call_args_list], [b])  # nur die geänderte Datei gelesen
        self.assertEqual(self.win.dj.paths("Breakcore"), [b])

    def test_old_comments_fill_page_until_changed(self):
        path = self.path("Aaron", "01 - Alpha.wav")
        taglib.write_metadata(path, {"comment": "Breakcore B-Sides"})
        with open(path, "rb") as fh:
            before = fh.read()
        self.open()
        self.win.show_dj("Breakcore/B-Sides")
        self.wait(lambda: self.win.model.rowCount() == 1 and not self.win._loader)
        idx = self.win.proxy.index(0, models.DJ_COL)
        self.assertEqual(idx.data(), "Breakcore B-Sides")
        self.assertIn("alten Kommentar", idx.data(Qt.ToolTipRole))
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), before)
        track = self.win.model.tracks[0]
        self.win._change_dj([track], lambda tags: tags)  # keine Änderung, nichts schreiben
        self.assertEqual(taglib.read_dj(path)[0], "")
        self.win._change_dj([track], lambda tags: window.djtags.add(tags, "Breakcore/New"))
        self.assertEqual(taglib.read_dj(path), ("Breakcore; Breakcore/B-Sides; Breakcore/New", "Breakcore B-Sides"))
        self.win._change_dj([track], lambda tags: [])
        self.assertEqual((idx.data(), self.win.dj.paths("Breakcore/B-Sides")), ("", []))
        self.assertEqual(taglib.read_dj(path)[0], window.djtags.NONE)  # bleibt leer, auch nach dem Neueinlesen

    def test_preview_of_old_comments_changes_nothing(self):
        path = self.path("Aaron", "01 - Alpha.wav")
        taglib.write_metadata(path, {"comment": "Breakcore Rundown Five"})
        before = open(path, "rb").read()
        self.open()
        self.win.show_dj()
        self.wait(lambda: self.win.dj.ready)
        d = djview.CommentsDialog(self.win, self.win.dj.comments())
        self.addCleanup(d.deleteLater)
        self.assertEqual([d.tables["sure"].item(0, c).text() for c in range(3)],
                         ["Breakcore Rundown Five", "1", "Rundown 05"])
        self.assertEqual(open(path, "rb").read(), before)


class TestMixPlan(QtCase):
    """Mix-Plan neben der DJ-Liste, gespeichert als Playlist am nachgebauten Server."""

    def setUp(self):
        super().setUp()
        self.files = [self.path(d, n + ".wav") for d in ("Aaron", "AK1200") for n in ("01 - Alpha", "02 - Beta")]
        self.server = FakeGonic([os.path.relpath(f, self.base).replace(os.sep, "/") for f in self.files])
        self.addCleanup(self.server.close)
        for f in self.files:
            taglib.write_dj(f, "Breakcore")
        salt, token = gonic.make_token(PASSWORD)
        gonic.save_config({"enabled": True, "url": self.server.url, "user": USER, "salt": salt, "token": token,
                           "music_dir": self.base})
        self.open()
        self.win.show_dj("Breakcore")
        self.wait(lambda: self.win.model.rowCount() == 4 and not self.win._loader)
        self.mix = self.win.mix

    def order(self):
        return [self.files.index(p) for p in self.win.plans.current.paths]

    def add(self, *files):
        self.win._add_to_mix([next(t for t in self.win.model.tracks if t["path"] == self.files[i]) for i in files])

    def drop(self, paths, row, low=False):
        lst = self.mix.list
        rect = lst.visualRect(lst.model().index(row, 0))
        pos = QPointF(60, rect.bottom() - 4 if low else rect.top() + 4)
        mime = mixpanel.pack(paths)
        for kind in (QDragEnterEvent, QDropEvent):
            point = pos.toPoint() if kind is QDragEnterEvent else pos
            event = kind(point, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
            QApplication.sendEvent(lst.viewport(), event)
            self.assertTrue(event.isAccepted())

    def test_collect_reorder_and_play(self):
        self.assertTrue(self.mix.isVisible())
        self.assertFalse(self.mix.save_btn.isEnabled())
        row = 1
        path = self.win._track_at(row)["path"]
        idx = self.win.proxy.index(row, COLUMN_IDS.index("title"))
        for there in (True, False, True):
            QTest.mouseClick(self.table.viewport(), Qt.LeftButton, pos=self.table.plus_rect(idx).center())
            self.assertEqual((path in self.win.plans.current, self.table.collected(row)), (there, there))
        self.mix.remove([path])
        self.add(0, 1, 2)
        self.drop([self.files[2]], 0)
        self.assertEqual(self.order(), [2, 0, 1])
        self.drop([self.files[2]], 1, low=True)
        self.assertEqual(self.order(), [0, 2, 1])
        self.drop([self.files[3]], 0, low=True)  # aus der Liste links
        self.assertEqual(self.order(), [0, 3, 2, 1])
        self.assertEqual(self.mix.list.chosen(), [self.files[3]])
        self.key(Qt.Key_Up, self.mix.list, Qt.AltModifier)
        self.assertEqual(self.order(), [3, 0, 2, 1])
        self.key(Qt.Key_Down, self.mix.list, Qt.AltModifier)
        self.assertEqual(self.order(), [0, 3, 2, 1])
        self.assertIn("2:00", self.mix.length.text())
        rect = self.mix.list.visualRect(self.mix.list.model().index(1, 0))
        QTest.mouseDClick(self.mix.list.viewport(), Qt.LeftButton, pos=rect.center())
        self.wait(self.playing)
        self.assertEqual([self.files.index(t["path"]) for t in self.win.player.queue], [0, 3, 2, 1])
        self.assertEqual(self.win.player.index, 1)
        cross = self.mix.list.cross(self.mix.list.model().index(0, 0)).center()
        QTest.mouseClick(self.mix.list.viewport(), Qt.LeftButton, pos=cross)
        self.assertEqual(self.order(), [3, 2, 1])

    def test_dragging_a_row_carries_the_selection(self):
        self.table.selectAll()
        y = self.table.visualRect(self.win.proxy.index(1, 1)).center()
        with mock.patch.object(window, "start_drag") as carried:
            QTest.mousePress(self.table.viewport(), Qt.LeftButton, pos=y)
            QTest.mouseMove(self.table.viewport(), y + QPoint(60, 30))
            QTest.mouseRelease(self.table.viewport(), Qt.LeftButton, pos=y + QPoint(60, 30))
        self.assertEqual(len(carried.call_args.args[1]), 4)
        QTest.mouseClick(self.table.viewport(), Qt.LeftButton, pos=y)
        self.assertEqual(self.table.selected_rows(), [1])
        self.win.library.dj.plan.click()
        self.assertFalse(self.mix.isVisible())
        self.assertIsNotNone(self.table.carry)  # in Traktor ziehen geht auch ohne Plan daneben
        self.assertEqual([os.path.normpath(u.toLocalFile()) for u in mixpanel.pack(self.files[:2]).urls()],
                         [os.path.normpath(p) for p in self.files[:2]])
        self.win.show_folder(self.base) if hasattr(self.win, "show_folder") else self.win.goto_folder(self.base)
        self.assertIsNone(self.table.carry)

    def save(self):
        self.mix.save_btn.click()
        self.wait(lambda: not self.win.link._changing and not self.mix.busy)
        self.settle(20)

    def test_save_update_and_changed_elsewhere(self):
        self.mix.name.setText("Breakcore Rundown 24")
        self.mix.name.editingFinished.emit()
        self.add(1, 0)
        self.save()
        ids = [f"tr-{i + 1}" for i in range(4)]
        self.assertEqual(self.server.lists, {"pl-1": ["Breakcore Rundown 24", [ids[1], ids[0]], USER]})
        self.assertFalse(self.mix.save_btn.isEnabled())
        self.mix.add([self.files[0]], 0)
        self.assertEqual((self.mix.save_btn.text(), self.mix.save_btn.isEnabled()), ("Playlist speichern", True))
        self.save()
        self.assertEqual(self.server.lists["pl-1"][1], [ids[0], ids[1]])
        self.server.lists["pl-1"][1] = [ids[3]]  # am Handy geändert
        self.mix.add([self.files[2]])
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            self.save()
        self.assertEqual(self.server.lists["pl-1"][1], [ids[3]])
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            self.save()
            self.wait(lambda: self.server.lists["pl-1"][1] == [ids[0], ids[1], ids[2]])
        self.wait(lambda: not self.win.plans.current.unsaved)
        self.assertEqual(self.warnings, [])

    def test_playlist_becomes_plan_and_plan_survives_restart(self):
        self.server.lists["pl-1"] = ["Alt", ["tr-3", "tr-1"], USER]
        self.win.link.refresh_lists(now=True)
        self.wait(lambda: self.win.link.playlists)
        self.win._edit_playlist_as_mix(self.win.link.playlists[0])
        self.wait(lambda: self.win.plans.current.playlist == "pl-1")
        self.assertEqual((self.order(), self.win.plans.current.unsaved), ([2, 0], False))
        self.mix.add([self.files[1]], 1)
        self.win.close()
        self.open()
        self.win.show_dj("Breakcore")
        self.wait(lambda: len(self.win.mix.ready_tracks()) == 3)
        self.assertEqual(self.order(), [2, 1, 0])

    def test_finished_mix_tags_files_after_asking(self):
        self.mix.name.setText("Breakcore Rundown 24")
        self.mix.name.editingFinished.emit()
        self.add(0, 3)
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            self.mix.done_btn.click()
        self.assertEqual(taglib.read_dj(self.files[0])[0], "Breakcore")
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            self.mix.done_btn.click()
        self.assertEqual([taglib.read_dj(f)[0] for f in self.files],
                         ["Breakcore; Breakcore/Mixed/Rundown 24", "Breakcore", "Breakcore",
                          "Breakcore; Breakcore/Mixed/Rundown 24"])
        self.mix.new_plan()
        self.assertEqual(self.win.plans.current.name, "Breakcore Rundown 25")

    def test_columns_give_way_but_are_remembered(self):
        self.win.resize(1000, 700)
        self.settle()
        comment = COLUMN_IDS.index("comment")
        self.assertTrue(self.table.isColumnHidden(comment))
        self.assertTrue(self.table.column_on(comment))
        self.assertFalse(self.table.horizontalScrollBar().maximum())
        self.win.close()
        self.open("Aaron")
        self.assertFalse(self.table.isColumnHidden(comment))


class TestSameLoudness(QtCase):
    def heard(self, level):
        """Was aus den Boxen kommt: Pegel der Datei mal eingestellte Lautstärke."""
        return level * self.win.player.audio.volume()

    def test_loud_and_quiet_track(self):
        tone(self.path("Aaron", "01 - Alpha.wav"), 0.8)
        tone(self.path("Aaron", "02 - Beta.wav"), 0.2)
        self.open("Aaron")
        p = self.win.player
        self.assertTrue(p.level)
        self.win.volume.setValue(50)
        self.win.play_row(0)
        self.wait(lambda: len(p._known) == 2, msg="auf die Messung")  # der nächste ist schon mit dabei
        self.wait(lambda: p._gain == p._goal, msg="auf das Nachregeln")
        loud = self.heard(0.8)
        p.next()
        self.assertAlmostEqual(self.heard(0.2), loud, delta=0.01)  # sofort, ohne Nachregeln
        self.win.volume.setValue(100)
        self.assertLessEqual(p.audio.volume(), 1.0)
        p.set_level(False)
        self.assertEqual(p.audio.volume(), 1.0)
        self.win.volume.setValue(50)
        self.assertAlmostEqual(p.audio.volume(), 0.5, places=3)

    def broken(self):
        """Beta ist kaputt, danach kommt Gamma."""
        shutil.copy(self.path("Aaron", "01 - Alpha.wav"), self.path("Aaron", "03 - Gamma.wav"))
        taglib.write_metadata(self.path("Aaron", "03 - Gamma.wav"), {"track": "3"})
        self.open("Aaron")
        with open(self.path("Aaron", "02 - Beta.wav"), "wb") as fh:
            fh.write(b"kaputt")
        return self.win.player

    def test_broken_file_is_skipped(self):
        p = self.broken()
        self.win.play_row(0)
        p.next(auto=True)  # so geht es am Ende von Alpha weiter
        self.wait(lambda: p.index == 2, msg="auf den übernächsten Titel")
        self.wait(p.is_playing, msg="auf die Wiedergabe")

    def test_broken_file_started_by_hand_stays(self):
        p = self.broken()
        self.win.play_row(0)
        p.next(auto=True)
        self.wait(lambda: p.index == 2, msg="auf den übernächsten Titel")
        self.win.play_row(1)
        self.settle(300)
        self.assertEqual(p.index, 1)
        p.loop_mode = "one"
        with mock.patch.object(p, "_load", wraps=p._load) as load:
            p.next(auto=True)
            self.settle(300)
        self.assertEqual(load.call_count, 1)  # nicht endlos neu laden

    def test_rename_while_measuring(self):
        self.open("Aaron")
        p, old = self.win.player, self.path("Aaron", "02 - Beta.wav")
        self.win.play_row(0)
        with p.release_file(old):
            os.rename(old, old + ".neu.wav")
        self.assertTrue(os.path.exists(old + ".neu.wav"))


class TestHeard(QtCase):
    """Statistik, schlaue Listen und Radio."""

    def setUp(self):
        super().setUp()
        for n, folder in enumerate(("Album1", "Album2")):
            for m, name in enumerate(("01 - Alpha.wav", "02 - Beta.wav")):
                f = self.path("Music", folder, name)
                taglib.write_metadata(f, {"album": folder, "artist": f"Band{n}{m}"})
                taglib.write_rating(f, 5 if n else 4)
        gonic.save_config({"enabled": False, "music_dir": self.base})
        p = mock.patch.object(smart, "SHORT", 0)
        p.start()
        self.addCleanup(p.stop)

    def page(self, name):
        self.win.nav.buttons[name].click()
        self.wait(lambda: self.win.checks.ready, msg="auf die Sammlung")

    def titles(self):
        return [t["artist"] for t in self.win._visible_tracks()]

    def click(self, view, title, x=200):
        row = [r.title for r in view.rows()].index(title)
        box = view.visualRect(view.model().index(row, 0))
        QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=QPoint(box.x() + x, box.center().y()))

    def test_statistics(self):
        self.open("Aaron")
        self.page("stats")
        self.assertIn("nichts gehört", self.win.stats.empty.text())
        self.assertTrue(self.win.stats.empty.isVisible())
        now = time.time()
        track = {"artist": "Band10", "title": "Alpha", "album": "Album2", "duration": 60, "path": ""}
        for n in range(3):
            self.win.link.heard.emit(track, now - n * 1000)
        self.win.link.heard.emit({**track, "artist": "Fort", "title": "Weg", "album": ""}, now)
        self.win.link.heard.emit({**track, "artist": "Fort", "title": "Alt"}, now - 60 * 86400)
        view = self.win.stats.list
        self.assertEqual([(r.title, r.right) for r in view.rows()], [("Band10", "3 Mal"), ("Fort", "1 Mal")])
        self.win.stats.times["all"].click()
        self.assertEqual(view.rows()[1].right, "2 Mal")
        self.win.stats.tabs["songs"].click()
        self.click(view, "Weg")
        self.assertIn("nicht in deiner Sammlung", self.win.foot.text())
        self.click(view, "Alpha")
        self.loaded()
        self.assertEqual(self.win._folder, self.path("Music", "Album2"))
        self.win.go_back()
        self.assertIs(self.win.pages.currentWidget(), self.win.stats)
        self.win.stats.tabs["albums"].click()
        self.click(view, "Album2")
        self.loaded()
        self.assertEqual(self.titles(), ["Band10", "Band11"])

    def test_playing_counts_without_server(self):
        self.open("Aaron")
        track = {"artist": "Band", "title": "Alpha", "path": "x"}
        link = self.win.link
        link._heard_track, link._heard, link._last_pos = track, 0.0, 0.0
        with mock.patch.object(self.win.player, "is_playing", return_value=True):
            for second in range(1, 8):
                link._on_position(second, 10)
        self.assertEqual([p.title for p in self.win.history.plays("all")], ["Alpha"])

    def test_statistics_say_how_reporting_goes(self):
        self.open("Aaron")
        self.win.show_stats()
        self.assertFalse(self.win.stats.report.isVisible())  # kein Musikserver, nichts zu sagen
        self.win.stats.reported = lambda: "Gehörte Titel, die noch gemeldet werden: 4.\ngonic klemmt."
        self.win.stats._show_report()
        self.assertTrue(self.win.stats.report.isVisible())
        self.assertIn("werden: 4. gonic klemmt.", self.win.stats.report.text())
        self.win.show_check()
        self.assertFalse(self.win.stats._tick.isActive())

    def test_listenbrainz_name(self):
        self.open("Aaron")
        listen = {"listened_at": int(time.time()) - 5, "track_metadata": {"artist_name": "Fern", "track_name": "Lied"}}
        self.page("stats")
        with mock.patch.object(window.QInputDialog, "getText", return_value=("wer", True)), \
                mock.patch.object(plays.ListenBrainz, "_page", side_effect=plays.Unknown("Niemand")):
            self.win.stats.source.click()
            self.wait(lambda: self.warnings)
        self.assertFalse(self.win.state.get("listenbrainz_user"))
        with mock.patch.object(window.QInputDialog, "getText", return_value=("ich", True)), \
                mock.patch.object(plays, "delay", return_value=39000), mock.patch.object(plays.ListenBrainz, "_page", return_value=[listen]):
            self.win.stats.source.click()
            self.wait(lambda: [r.title for r in self.win.stats.list.rows()] == ["Fern"])
            self.wait(lambda: not self.win.history.running)
        self.assertEqual(self.win.state["listenbrainz_user"], "ich")
        self.win.stats._show_report()
        self.assertIn("für alle Nutzer etwa 11 Stunden hinterher", self.win.stats.report.text())
        with mock.patch.object(window.QInputDialog, "getText", return_value=("", True)):
            self.win.stats.source.click()
        self.assertEqual(self.win.stats.list.rows(), [])

    def test_smart_lists(self):
        self.open("Aaron")
        self.win.nav.buttons["smart"].click()
        self.click(self.win.smart.list, "Fünf Sterne")  # die Sammlung wird noch gelesen
        self.wait(lambda: self.win._playlist, msg="auf die Liste")
        self.loaded()
        self.assertEqual(sorted(self.titles()), ["Band10", "Band11"])
        self.assertEqual(self.win._path_parts()[0][0], "Schlaue Liste: Fünf Sterne")
        self.assertTrue(self.win.nav.buttons["smart"].isChecked())
        order = self.titles()
        self.win.model.write_rating(self.win._visible_tracks()[0], 3)
        self.win.nav.buttons["smart"].click()
        self.win.go_back()
        self.loaded()
        self.assertEqual(self.titles(), order)
        self.win._refresh()
        self.loaded()
        self.assertEqual(self.titles(), order[1:])

    def test_own_rule(self):
        self.open("Aaron")
        self.page("smart")
        page = self.win.smart

        def fill(dialog):
            dialog.name.setText("Meine")
            dialog.stars.setCurrentIndex(dialog.stars.findText("genau 4"))
            return True
        for rule in smart.PRESETS:
            self.assertEqual(smartview.RuleDialog(self.win, rule).rule(), rule)
        with mock.patch.object(smartview.RuleDialog, "exec", fill):
            page.add.click()
        self.assertEqual((page.own[0].name, page.own[0].low, page.own[0].high), ("Meine", 4, 4))
        self.click(page.list, "Meine")
        self.wait(lambda: self.win._playlist)
        self.loaded()
        self.assertEqual(sorted(self.titles()), ["Band00", "Band01"])
        self.assertEqual(smart.load(), page.own)
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            self.win._remove_rule(page.own[0])
        self.assertEqual((page.own, smart.load()), ([], []))

    def test_radio_plays(self):
        self.open("Aaron")
        self.page("smart")
        with mock.patch.object(self.win.player, "play_queue") as play:
            self.win.smart.start.click()
            self.wait(lambda: play.called)
        self.loaded()
        self.assertEqual(len(self.titles()), 4)


class TestMissing(QtCase):
    """Seite „Fehlende Alben“ mit nachgebautem MusicBrainz."""

    def setUp(self):
        super().setUp()
        self.fake = FakeMusicBrainz().start(self)
        self.fake.artists = [("a1", "Band", [("r1", "Album1", "Album", [], "2001"), ("r2", "Lost", "EP", [], "2002"),
                                             ("r3", "Fresh", "Album", [], f"{date.today().year}"),
                                             ("r4", "Stage", "Album", ["Live"], "2004")])]
        for folder in ("Album1", "Album2"):
            for name in ("01 - Alpha.wav", "02 - Beta.wav"):
                taglib.write_metadata(self.path("Music", folder, name), {"album": folder})
                taglib.write_rating(self.path("Music", folder, name), 5)
        gonic.save_config({"enabled": False, "music_dir": self.base})

    def titles(self):
        return [r.title for r in self.win.lost.list.model().rows]

    def start(self, **state):
        self.open("Aaron", **{**statelib.DEFAULT_STATE, **state})
        self.win.nav.buttons["missing"].click()
        self.wait(lambda: self.win.lost.ready and not self.win.finder.running, msg="auf die Sammlung")

    def pick(self, title, text):
        page = self.win.lost
        row = self.titles().index(title)
        page.list.scrollTo(page.list.model().index(row, 0))
        QTest.mouseClick(page.list.viewport(), Qt.LeftButton, pos=page.list.visualRect(page.list.model().index(row, 0)).center())
        menu = self.app.activePopupWidget()
        next(a for a in menu.actions() if a.text() == text).trigger()
        menu.close()

    def test_years_and_numbers(self):
        self.fake.artists[0][2].append(("r5", "Album2", "Album", [], "1999"))
        self.fake.editions = {"r1": [("2001-01-01", [["Beta", "Alpha"]])], "r5": [("1999", [["Alpha", "Beta"]])]}
        for name in ("01 - Alpha.wav", "02 - Beta.wav"):
            taglib.write_metadata(self.path("Music", "Album1", name), {"year": "2001"})
            taglib.write_metadata(self.path("Music", "Album2", name), {"year": "2005"})
        self.start()
        self.win.nav.buttons["facts"].click()
        page = self.win.facts
        self.assertIn("ändert dabei nichts", page.empty.text())
        page.go.click()
        rows = lambda: [(r.title, r.sub) for r in page.list.rows()]
        self.wait(lambda: rows() and not self.win.finder.running, msg="auf den Vergleich")
        self.assertEqual(rows(), [("Band – Album2", "Bei dir 2005, laut MusicBrainz 1999")])
        self.assertIn("2 von 2", page.status.text())
        page.show_tab("number")
        self.assertEqual(rows(), [("Band – Album1", "„Alpha“ ist bei dir 1, dort 2; „Beta“ ist bei dir 2, dort 1")])
        view = page.list
        QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=view.link_rect(view.model().index(0, 0)).center().toPoint())
        self.assertEqual(rows(), [])
        page.show_tab("fine")
        self.assertEqual(len(rows()), 1)
        page.show_tab("year")
        QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=QPoint(60, 20))
        self.loaded()
        self.assertEqual(self.win._folder, self.path("Music", "Album2"))
        for t in list(self.win.model.tracks):  # berichtigt: der Hinweis verschwindet von selbst
            self.win.model.write_fields(t, {"year": "1999"})
        self.wait(lambda: self.path("Music", "Album2") not in self.win.finder.facts, msg="auf das Verschwinden")
        calls = len(self.fake.calls)
        self.win.finder.configure({r.path: r.files for r in self.win.checks.results.values()}, True)
        self.wait(lambda: not self.win.finder.running)
        self.assertEqual(len(self.fake.calls), calls)  # schon Bekanntes wird nicht noch einmal gefragt
        self.assertEqual(list(self.win.finder.facts), [self.path("Music", "Album1")])

    def test_nothing_is_asked_without_permission(self):
        self.start()
        self.assertEqual(self.fake.calls, [])
        self.assertIn("nur die Künstlernamen", self.win.lost.empty.text())

    def test_find_hide_and_show_again(self):
        self.start()
        self.win.lost.go.click()
        self.wait(lambda: self.titles() == ["Band", "Fresh", "Lost"], msg="auf das Ergebnis")
        self.assertTrue(self.win.state["missing_on"])
        self.win.lost.show_tab("new")
        self.assertEqual(self.titles(), ["Fresh"])
        self.win.lost.show_tab("artists")
        self.win.lost.more.click()
        self.assertEqual(self.titles(), ["Band", "Fresh", "Stage", "Lost"])
        self.pick("Lost", "Will ich nicht")
        self.pick("Stage", "Habe ich schon")
        self.assertEqual(self.titles(), ["Band", "Fresh"])
        self.win.lost.show_tab("hidden")
        self.assertEqual(self.titles(), ["Lost", "Stage"])
        self.pick("Lost", "Wieder anzeigen")
        self.win.lost.show_tab("artists")
        self.assertEqual(self.titles(), ["Band", "Fresh", "Lost"])
        view = self.win.lost.list
        QTest.mouseClick(view.viewport(), Qt.LeftButton,
                         pos=missingview.cross_rect(QRectF(view.visualRect(view.model().index(1, 0)))).center().toPoint())
        self.assertEqual(self.titles(), ["Band", "Lost"])
        self.pick("Band", "Künstler ausblenden")
        self.assertEqual(self.titles(), [])

    def test_result_and_choice_survive_restart(self):
        with contextlib.closing(missing.Store()) as store:
            store.save("band", missing.Found(date.today().isoformat(), "a1", [
                missing.Release("r1", "Album1", "Album", [], "2001"), missing.Release("r2", "Lost", "EP", [], "2002"),
                missing.Release("r5", "Never", "EP", [], "2005")]))
            store.choose("r5", missing.NO)
        self.start(missing_on=True)
        self.wait(lambda: self.titles() == ["Band", "Lost"])
        self.assertEqual([c for c in self.fake.calls if c[0] != "release"], [])  # noch frisch genug

    def test_busy_server_is_said_and_tried_later(self):
        self.fake.busy = 999
        self.start(missing_on=True)
        self.assertIn("überlastet", self.win.lost.status.text())
        self.assertTrue(self.win.finder._later.isActive())
        self.win.lost.switch.click()
        self.assertFalse(self.win.finder._later.isActive())


    def use_discogs(self, token="abc"):
        discogs.save_token(token)
        self.fake.discogs = [(7, "Band (3)", [master(1, "Album1", 10), master(2, "LOST", 20), master(3, "Rare", 30)])]
        self.fake.details = {20: details("Vinyl", "EP"), 30: details("Vinyl", "LP", "Album")}

    def test_discogs_adds_what_musicbrainz_lacks(self):
        self.use_discogs()
        self.start(missing_on=True)
        self.assertEqual(self.titles(), ["Band", "Fresh", "Rare", "Lost"])
        self.assertIn("laut Discogs", self.win.lost.list.model().rows[2].sub)
        self.assertEqual(self.win.lost.status.text(), "MusicBrainz: 1, Discogs: 1 von 1 Künstlern nachgesehen")

    def test_artist_page_shows_what_is_missing(self):
        self.use_discogs()
        self.fake.artists[0][2].extend([("r7", "Alpha", "Single", [], "2003"), ("r8", "Solo", "Single", [], "2006")])
        with contextlib.closing(missing.Store()) as store:       # Antworten von früher, noch ohne Singles
            old = [missing.Release("r1", "Album1", "Album", [], "2001"), missing.Release("r2", "Lost", "EP", [], "2002")]
            store.save("band", missing.Found(date.today().isoformat(), "a1", old))
            store.save("band", missing.Found(date.today().isoformat(), "7", [missing.Release("d:master/3", "Rare", "", [], "")]), "Discogs")
            store.db.execute("DELETE FROM singles")
            store.db.commit()
        os.rename(os.path.join(self.base, "Music"), os.path.join(self.base, "Band"))
        self.start(missing_on=True)
        self.assertEqual(self.titles(), ["Band", "Lost"])
        win, page = self.win, self.win.artist
        win.show_artist(os.path.join(self.base, "Band"))
        names = lambda grid: [grid.item(i).data(albums.ALBUM).name for i in range(grid.count())]
        rows = lambda: names(page.records) + names(page.singles)
        self.wait(lambda: rows() == ["Fresh", "Rare", "Lost", "Solo"] and not win.finder.running, msg="auf die Singles")
        self.assertEqual((page.lost.isHidden(), page.lost_singles.isHidden(), page.missing.isHidden()), (False, False, True))
        self.assertIn("1 weitere", page.link.text())
        self.assertEqual(page.status.text(), "")
        self.assertEqual(page.count.text(), "2 Alben  ·  8 Titel  ·  Ø 5,0 Sterne")
        calls = len(self.fake.calls)
        win.show_artist(page.path)
        self.settle()
        self.assertEqual(len(self.fake.calls), calls)            # nur einmal gefragt
        grid = page.singles
        tile = grid.visualRect(grid.model().index(0, 0))
        QTest.mouseClick(grid.viewport(), Qt.LeftButton, pos=tile.center())
        menu = self.app.activePopupWidget()
        self.assertIn("Bei Bandcamp suchen", [a.text() for a in menu.actions()])
        menu.close()
        QTest.mouseClick(grid.viewport(), Qt.LeftButton, pos=albums.heart_rect(tile).center().toPoint())   # das Kreuz
        self.assertEqual(rows(), ["Fresh", "Rare", "Lost"])
        page.link.click()
        self.assertIn("Stage", self.titles())
        self.assertNotIn("Solo", self.titles())
        win.lost.show_tab("hidden")
        self.pick("Solo", "Wieder anzeigen")
        win.lost.show_tab("artists")
        win.lost.singles.click()
        self.assertIn("Solo", self.titles())
        win._toggle_missing()                                    # Suche aus: nur der alte Verweis
        win.show_artist(page.path)
        self.assertEqual((page.lost.isHidden(), page.missing.isHidden()), (True, False))

    def test_artist_page_tells_about_him(self):
        """Bild, Kurztext, Links, Stile und Cover; beim zweiten Mal alles ohne Netz."""
        self.use_discogs()
        raw = QBuffer()
        raw.open(QIODevice.WriteOnly)
        picture = QImage(600, 600, QImage.Format_RGB32)
        picture.fill(Qt.red)
        picture.save(raw, "PNG")
        data = bytes(raw.data())
        web = "https://i.discogs.com/"
        self.fake.images = {web + n: data for n in ("band.jpg", "rare.jpg")}
        self.fake.photos = {7: [web + "band.jpg"]}
        self.fake.about = {7: {"name": "Band (3)", "realname": "B. Erfunden", "groups": [{"name": "Trio (2)"}],
                               "profile": "Kommt von [l=Klein (2)]. " + "Viel Text. " * 60, "urls": ["https://band.bandcamp.com/", "javascript:x"]}}
        self.fake.found = [{"type": "master", "id": 3, "style": ["Jungle"], "cover_image": web + "rare.jpg"},
                           {"type": "master", "id": 99, "style": ["Schlager"], "cover_image": web + "fremd.jpg"}]
        self.fake.fronts = {"r3": data}
        os.rename(os.path.join(self.base, "Music"), os.path.join(self.base, "Band"))
        label = os.path.join(self.base, "#Label", "Sampler")
        os.makedirs(label)
        shutil.copy(self.path("Band", "Album1", "01 - Alpha.wav"), os.path.join(label, "05 - Gast.wav"))
        self.start(missing_on=True)
        win, page = self.win, self.win.artist
        win.show_artist(os.path.join(self.base, "Band"))
        self.wait(lambda: {"r3", "d:master/3"} <= page.records.covers.keys() and not page.portrait.image.isNull(), msg="auf die Cover")
        self.assertEqual(page.records.covers["r3"].width(), artistinfo.SIDE)
        self.assertEqual(page.styles.text(), "Laut Discogs: Jungle")
        self.assertEqual(page.people.text(), "Bürgerlich B. Erfunden  ·  Auch bei Trio")
        self.assertTrue(page.text.text().startswith("Kommt von Klein. Viel"))
        self.assertIn(">Mehr</a>", page.text.text())
        page.text.linkActivated.emit("#")
        self.assertIn(">Weniger</a>", page.text.text())
        self.assertIn("https://band.bandcamp.com/", page.links.text())
        self.assertNotIn("javascript", page.links.text())
        self.assertIn("discogs.com/artist/7", page.links.text())
        self.assertEqual(page.others.item(0).data(albums.ALBUM).name, "Sampler")
        for grid in page.grids():                                # nichts abgeschnitten
            if grid.count():
                self.assertLessEqual(grid.visualRect(grid.model().index(grid.count() - 1, 0)).bottom(), grid.viewport().height())
        win.close()
        self.fake.images, self.fake.fronts, asked = {}, {}, len(self.fake.discogs_calls)
        self.start(missing_on=True)
        page = self.win.artist
        self.win.show_artist(os.path.join(self.base, "Band"))
        self.wait(lambda: {"r3", "d:master/3"} <= page.records.covers.keys() and page.styles.text(), msg="auf das Gemerkte")
        self.assertEqual(len(self.fake.discogs_calls), asked)

    def test_covers_beside_the_missing_albums(self):
        """Nur für die sichtbaren Zeilen; was nur Discogs kennt, kommt von dort."""
        self.use_discogs()
        raw = QBuffer()
        raw.open(QIODevice.WriteOnly)
        picture = QImage(300, 300, QImage.Format_RGB32)
        picture.fill(Qt.red)
        picture.save(raw, "PNG")
        rare = "https://i.discogs.com/rare.jpg"
        self.fake.images, self.fake.about = {rare: bytes(raw.data())}, {7: {"name": "Band (3)"}}
        self.fake.found = [{"type": "master", "id": 3, "cover_image": rare}]
        self.fake.fronts = {"r3": bytes(raw.data())}
        self.fake.artists[0][2].extend((f"x{n}", f"Old {n}", "Album", [], str(1990 - n)) for n in range(40))
        self.start(missing_on=True)
        view = self.win.lost.list
        self.wait(lambda: {"r3", "d:master/3"} <= view.covers.keys(), msg="auf die Cover")
        row = view.model().index(self.titles().index("Fresh"), 0)
        at = view.visualRect(row).topLeft() + QPoint(30 + 24, 5 + 24)
        self.assertEqual(view.viewport().grab().toImage().pixelColor(at * view.devicePixelRatioF()).name(), "#ff0000")
        self.settle(400)
        self.assertNotIn("x39", self.fake.archive)
        view.scrollToBottom()
        self.wait(lambda: "x39" in self.fake.archive, msg="auf die unteren Zeilen")
        with mock.patch.object(missingview, "KEEP", 5):
            view.in_view()
        self.assertNotIn("r3", view.covers)                      # weit weg: nicht mehr im Speicher

    def test_favourites_are_prepared(self):
        self.use_discogs()
        self.fake.about = {7: {"name": "Band"}}
        with mock.patch.object(artistinfo, "START", 0), mock.patch.object(artistinfo, "BETWEEN", 0), mock.patch.object(artistinfo, "IMAGE", 0):
            self.start(missing_on=True)
            self.win._prepare_infos()
            self.wait(lambda: "r3" in self.fake.archive, msg="auf den Vorrat")
        self.assertNotIn("r1", self.fake.archive)               # das Album liegt hier

    def test_name_above_the_list_opens_the_artist_page(self):
        os.rename(os.path.join(self.base, "Music"), os.path.join(self.base, "Band"))
        loose = self.path("Band", "Album1", "01 - Alpha.wav")
        os.makedirs(os.path.join(self.base, "Solo"))
        shutil.copy(loose, os.path.join(self.base, "Solo", "Lied.wav"))
        taglib.write_metadata(os.path.join(self.base, "Solo", "Lied.wav"), {"artist": "Solo"})
        self.start(missing_on=True)
        win, title = self.win, self.win.library.title
        for name, linked in (("Band", True), ("Solo", True), ("Aaron", False)):
            win.goto_folder(os.path.join(self.base, name))
            self.settle()
            self.assertEqual((title.text(), title.linked), (name, linked))
            if name == "Band":                                   # keine eigenen Titel: die Seite steht neben dem Baum
                self.wait(lambda: win.library.shown_artist is win.artist, msg="Künstlerseite")
                self.assertIs(win.pages.currentWidget(), win.library)
                win.show_artist(win._folder)
                self.assertIs(win.pages.currentWidget(), win.artist)
                continue
            self.assertIsNone(win.library.shown_artist)
            if name == "Solo":
                win.show_album(win._folder)                      # wie „Läuft gerade“
                self.settle()
                self.assertTrue(win.library.album.artist.isEnabled())
                win.library.album.artist.click()
                self.assertEqual((win.pages.currentWidget() is win.artist, win.artist.name.text()), (True, "Solo"))
                win.goto_folder(os.path.join(self.base, name))
                self.settle()
                head, image = win.library.album, QImage(90, 60, QImage.Format_RGB32)
                image.fill(Qt.red)
                head.set_picture(image)                          # ohne Cover steht dort sein Bild, nicht noch einmal rechts
                at = lambda: head.cover.grab().toImage().pixelColor(head.cover.rect().center()).name()
                self.assertEqual((at(), head.picture.isVisible()), ("#ff0000", False))
                self.assertEqual((head.name.text(), head.artist.isVisible()), ("Solo", False))   # der Name steht nur einmal da
                QTest.mouseClick(head.name, Qt.LeftButton, pos=QPoint(head.name.width() - 3, 15))    # daneben: nichts
                self.assertIs(win.pages.currentWidget(), win.library)
                QTest.mouseClick(head.name, Qt.LeftButton, pos=QPoint(12, 15))
                self.assertIs(win.pages.currentWidget(), win.artist)
        win.go_back()

    def test_artist_in_the_bar_opens_his_page(self):
        os.rename(os.path.join(self.base, "Music"), os.path.join(self.base, "Band"))
        guest = os.path.join(self.base, "#Label", "Sampler")
        os.makedirs(guest)
        path = os.path.join(guest, "01 - Gast.wav")
        shutil.copy(self.path("Band", "Album1", "01 - Alpha.wav"), path)
        taglib.write_metadata(path, {"title": "Gast", "artist": "Unbekannt", "album": "Sampler"})
        self.start(missing_on=True)
        win, now = self.win, self.win.now
        spot = lambda n: now._parts()[n][1].center()
        win.goto_folder(self.path("Band", "Album1"))
        self.loaded()
        win.player.play_queue(list(win.model.tracks), 0, paused=True)
        win.nav.buttons["missing"].click()
        QTest.mouseMove(now, spot(0))
        QTest.mouseMove(now, spot(1))
        self.wait(lambda: "Künstlerseite" in now.toolTip(), msg="auf den Hinweis")
        QTest.mouseClick(now, Qt.LeftButton, pos=spot(1))
        self.assertIs(win.pages.currentWidget(), win.artist)
        self.assertEqual(win.artist.name.text(), "Band")
        QTest.mouseClick(now, Qt.LeftButton, pos=spot(0))        # auf den Titel: wie bisher das Album
        self.assertIsNot(win.pages.currentWidget(), win.artist)
        win.player.play_queue([taglib.read_metadata(path)], 0, paused=True)
        self.assertIsNone(win._playing_artist())                 # keine eigene Seite: kein Link
        QTest.mouseClick(now, Qt.LeftButton, pos=spot(1))
        self.assertIsNot(win.pages.currentWidget(), win.artist)

    def test_artist_page_beside_the_tree(self):
        os.rename(os.path.join(self.base, "Music"), os.path.join(self.base, "Band"))
        self.start(missing_on=True)
        win, page = self.win, self.win.artist
        folder = os.path.join(self.base, "Band")
        win.goto_folder(folder)
        self.wait(lambda: page.records.count(), msg="auf das, was fehlt")
        self.assertIs(win.library.shown_artist, page)
        self.assertEqual((page.name.text(), page.folder.isHidden(), win.library.folders.isVisible()), ("Band", True, True))
        self.assertIn("2 Alben", win.foot.text())
        at = lambda w: (w.mapTo(win, w.rect().topLeft()), w.size())
        portrait, name = at(page.portrait), at(page.name)[0]
        self.assertEqual(win._place(), ("folder", folder, False))
        page.view.opened.emit(page.view.item(0).data(albums.ALBUM))   # bleibt in der Bibliothek
        self.settle(300)
        self.assertEqual((win.library.shown_artist, win._folder, win._album), (None, os.path.join(folder, "Album1"), False))
        self.assertTrue(win.library.table.isVisible())
        self.assertEqual((at(win.library.album.cover), at(win.library.album.name)[0]), (portrait, name))   # beides an derselben Stelle
        high = win.library.album.height()
        win.goto_folder(os.path.join(folder, "Album2"))
        self.settle(300)
        win.library.album.set_release("Label")
        win.library.album.set_mine("oft")
        win.library.album.name.setText("Ein sehr langer Name " * 9)
        self.settle(100)
        self.assertEqual(win.library.album.height(), high)       # der Kopf springt nicht
        win.go_back()
        win.go_back()
        self.settle(300)
        self.assertIs(win.library.shown_artist, page)
        win.show_artist(folder)                                  # für sich, dann wieder neben dem Baum
        self.assertEqual((win.pages.currentWidget() is page, page.isVisible(), page.folder.isHidden()), (True, True, False))
        page.folder.click()
        self.settle(300)
        self.assertEqual((win.library.shown_artist is page, page.isVisible()), (True, True))
        win.show_folder(folder, True)                            # „Alle“ zeigt die Titel
        self.settle(300)
        self.assertIsNone(win.library.shown_artist)
        self.assertEqual(win.model.rowCount(), 4)

    def test_label_page(self):
        folder, source = os.path.join(self.base, "#Label", "Klein"), self.path("Music", "Album1", "01 - Alpha.wav")
        for album in ("(LAB001) Anna - Eins", os.path.join("Alben", "(LAB002) Bert - Zwei")):
            os.makedirs(os.path.join(folder, album))
            shutil.copy(source, os.path.join(folder, album))
        self.fake.labels = [("l1", "Klein", [
            issue("1", "g1", "Eins", "Anna", "LAB001"), issue("2", "g2", "Zwei", "Bert", "LAB002"), issue("4", "g4", "Vier", "Cleo", "LAB004"),
            issue("3", "g3", "Drei", "Anna", "LAB003"), issue("5", "g5", "Album1", "Band", "LAB005"), issue("6", "g6", "Hemd", "Dora", "SHIRT1")])]
        raw = QByteArray()
        buffer = QBuffer(raw)
        buffer.open(QIODevice.WriteOnly)
        image = QImage(300, 300, QImage.Format_RGB32)
        image.fill(QColor("red"))
        image.save(buffer, "PNG")
        self.fake.fronts = {"g3": bytes(raw)}
        self.start(missing_on=True)
        patch = mock.patch.object(labelpage, "AGAIN", 0.2)       # erst überlastet, dann von selbst noch einmal
        patch.start()
        self.addCleanup(patch.stop)
        self.fake.busy = 4
        win, page = self.win, self.win.label
        win.goto_folder(folder)
        self.wait(lambda: page.result and page.result.known, msg="auf das Label")
        self.assertIs(win.library.shown_artist, page)
        self.assertEqual([b.text() for b in page.tabs.values()], ["Bei dir (2)", "Fehlt dir (2)", "Weitere vom Label (1)"])
        self.assertIn("1 hast du an anderer Stelle", page.count.text())
        QTest.mouseClick(page.tabs["lost"], Qt.LeftButton)
        names = lambda: [page.lost.item(i).data(albums.ALBUM).name for i in range(page.lost.count())]
        self.assertEqual((names(), page.lost.isVisible(), page.view.isVisible()), (["Drei", "Vier"], True, False))
        self.assertEqual(page.lost.item(0).data(albums.ALBUM).artist, "LAB003  ·  Anna  ·  2005")
        self.wait(lambda: "g3" in page.lost.covers, msg="auf das Cover")
        page.menu.emit(page.covers_wanted()[1], QPoint(50, 50))
        menu = self.app.activePopupWidget()
        self.assertIn("Bei Discogs suchen", [a.text() for a in menu.actions()])
        next(a for a in menu.actions() if a.text() == "Will ich nicht").trigger()
        menu.close()
        self.assertEqual(names(), ["Drei"])
        asked = len(self.fake.calls)
        page.tabs["mine"].click()
        page.view.opened.emit(page.view.item(0).data(albums.ALBUM))
        self.settle(300)
        self.assertEqual((win.library.shown_artist, win.library.table.isVisible(), win.library.album.artist.text()), (None, True, "Klein"))
        win.library.album.artist.click()                       # zurück zum Label
        self.settle(400)
        self.assertIs(win.library.shown_artist, page)
        win.show_label(folder)                                 # für sich
        self.assertEqual((win.pages.currentWidget() is page, page.folder.isHidden(), win._place()), (True, False, ("label", folder)))
        page.folder.click()
        self.settle(400)
        self.assertIs(win.library.shown_artist, page)
        self.assertFalse([c for c in self.fake.calls[asked:] if "label" in c[0] or "label" in c[1]])   # gemerkt
        win.goto_folder(os.path.join(self.base, "Music"))
        self.settle(400)
        self.assertIsNot(win.library.shown_artist, page)

    def test_what_is_missing_is_worked_out_only_once(self):
        os.rename(os.path.join(self.base, "Music"), os.path.join(self.base, "Band"))
        self.start(missing_on=True)
        win, page = self.win, self.win.artist
        win.goto_folder(os.path.join(self.base, "Band"))
        self.wait(lambda: page.records.count(), msg="auf das, was fehlt")
        self.wait(lambda: not win.finder._run, msg="auf das Ende")
        self.assertTrue(page.missing.isHidden())   # „Was fehlt mir?“ ist überflüssig, es steht schon da
        entries = win.finder.entries
        again = AssertionError("noch einmal gerechnet")
        with mock.patch("seplayer_qt.missingview._entry", side_effect=again), mock.patch("seplayer_qt.missingview._fact", side_effect=again):
            win.finder._start()
            self.wait(lambda: not win.finder._run, msg="auf den zweiten Lauf")
        self.assertEqual({k: [r.id for r in e.lost] for k, e in win.finder.entries.items()},
                         {k: [r.id for r in e.lost] for k, e in entries.items()})
        win.finder._artists = {}                   # gleich nach dem Start
        page.show_lost(win.finder)
        self.assertEqual((page.status.text(), page.missing.isHidden()), ("Sieht nach, was dir fehlt …", True))

    def test_discogs_alone_and_hidden_once_is_hidden_everywhere(self):
        self.use_discogs()
        self.fake.busy = 999
        self.start(missing_on=True)
        self.assertEqual(self.titles(), ["Band", "LOST", "Rare"])
        self.assertIn("MusicBrainz ist gerade überlastet", self.win.lost.status.text())
        self.pick("LOST", "Will ich nicht")
        self.fake.busy = 0
        self.win.finder._start()
        self.wait(lambda: not self.win.finder.running)
        self.assertEqual(self.titles(), ["Band", "Fresh", "Rare"])
        self.win.lost.show_tab("hidden")
        self.pick("Lost", "Wieder anzeigen")
        self.win.lost.show_tab("artists")
        self.assertEqual(self.titles(), ["Band", "Fresh", "Rare", "Lost"])

    def test_refused_key_is_said_and_musicbrainz_goes_on(self):
        self.use_discogs("wrong")
        self.start(missing_on=True)
        self.assertEqual(self.titles(), ["Band", "Fresh", "Lost"])
        self.assertIn("Discogs nimmt den Schlüssel nicht an", self.win.lost.status.text())
        self.assertFalse(self.win.finder._later.isActive())

    def test_key_in_preferences(self):
        d = dialogs.PreferencesDialog(None, True, True, True, {})
        self.addCleanup(d.deleteLater)
        box = d.discogs
        self.assertEqual(box.token(), "")
        box.enabled.setChecked(True)
        d._save()
        self.assertEqual(d.result(), 0)
        self.assertIn("Bitte den Schlüssel", box.result.text())
        for key, text in (("wrong", "nimmt den Schlüssel nicht an"), ("abc", "angemeldet als hoerer")):
            box.key.setText(key)
            box.test.click()
            self.wait(box.test.isEnabled)
            self.assertIn(text, box.result.text())
        self.assertEqual(box.token(), "abc")
        saved = dialogs.DiscogsSettings("abc")
        self.addCleanup(saved.deleteLater)
        self.assertEqual((saved.token(), saved.key.text()), ("abc", ""))
        self.assertNotIn("abc", saved.key.placeholderText())
        saved.enabled.setChecked(False)
        self.assertEqual(saved.token(), "")


class TestDjPhone(QtCase):
    """DJ-Tags am Handy setzen und wegnehmen, über Playlists am nachgebauten Server."""

    def setUp(self):
        super().setUp()
        self.files = [self.path(d, n + ".wav") for d in ("Aaron", "AK1200") for n in ("01 - Alpha", "02 - Beta")]
        self.server = FakeGonic([os.path.relpath(f, self.base).replace(os.sep, "/") for f in self.files])
        self.addCleanup(self.server.close)
        self.ids = [f"tr-{i + 1}" for i in range(4)]
        taglib.write_dj(self.files[0], "Breakcore; Breakcore/New")
        salt, token = gonic.make_token(PASSWORD)
        gonic.save_config({"enabled": True, "url": self.server.url, "user": USER, "salt": salt, "token": token,
                           "music_dir": self.base})
        lists = djlists.DjLists()
        lists.wants = ["Breakcore", "Breakcore/New"]
        lists.save()

    def songs(self, name):
        return next((v[1] for v in self.server.lists.values() if v[0] == name), None)

    def sync(self):
        """Bis eine Runde ganz durch ist."""
        with mock.patch.object(self.win.djsync, "_finish", side_effect=self.win.djsync._finish) as finish:
            self.wait(lambda: not self.win.djsync.running)
            self.win.djsync._soon.stop()
            self.win.djsync._start()
            self.wait(lambda: finish.called)
        self.win.djsync._soon.stop()

    def start(self, *args):
        self.open(*args)
        self.wait(lambda: self.win.dj.ready)
        self.sync()
        self.assertEqual((self.songs("DJ Breakcore"), self.songs("DJ Breakcore New")), ([self.ids[0]], [self.ids[0]]))

    def change(self, name, songs):
        next(v for v in self.server.lists.values() if v[0] == name)[1] = songs

    def test_phone_and_player_change_tags(self):
        self.start("Aaron")
        self.change("DJ Breakcore New", [self.ids[0], self.ids[1], self.ids[2]])
        self.sync()
        for f in self.files[:3]:
            self.assertEqual(taglib.read_dj(f)[0], "Breakcore; Breakcore/New")
        self.assertEqual(self.win.model.tracks[1]["djtags"], "Breakcore; Breakcore/New")  # gleich zu sehen
        self.assertEqual(self.songs("DJ Breakcore"), self.ids[:3])
        self.change("DJ Breakcore New", [self.ids[1], self.ids[2]])
        self.sync()
        self.assertEqual(taglib.read_dj(self.files[0])[0], "Breakcore")
        self.win._change_dj([self.win.model.tracks[1]], lambda tags: djtags.remove(tags, "Breakcore"))
        self.sync()
        self.assertEqual((self.songs("DJ Breakcore"), self.songs("DJ Breakcore New")),
                         ([self.ids[0], self.ids[2]], [self.ids[2]]))
        self.assertEqual(taglib.read_dj(self.files[1])[0], "")
        self.assertEqual(self.warnings, [])

    def test_playlists_are_not_listed_twice(self):
        self.server.lists["pl-1"] = ["Mix", [self.ids[0]], USER]
        self.start("Aaron")
        self.win.link.refresh_lists(now=True)
        self.settle(20)
        self.wait(lambda: self.win.link.playlists)
        self.assertEqual([p.name for p in self.win.link.playlists], ["Mix"])

    def test_deleted_playlist_keeps_tags(self):
        self.start("Aaron")
        del self.server.lists[next(k for k, v in self.server.lists.items() if v[0] == "DJ Breakcore New")]
        self.sync()
        self.assertEqual(self.win.djsync.lists.wants, ["Breakcore"])
        self.assertEqual(taglib.read_dj(self.files[0])[0], "Breakcore; Breakcore/New")
        self.assertIsNone(self.songs("DJ Breakcore New"))

    def test_many_at_once_only_after_asking(self):
        self.start("Aaron")
        with mock.patch.object(djsync, "MANY", 0):
            self.win.djsync.ask = asked = mock.Mock(return_value=False)
            self.change("DJ Breakcore New", [])
            self.sync()
            self.assertTrue(asked.called)
            self.assertEqual(self.songs("DJ Breakcore New"), [self.ids[0]])  # wieder drin
            self.assertEqual(taglib.read_dj(self.files[0])[0], "Breakcore; Breakcore/New")
            self.change("DJ Breakcore New", [])
            asked.return_value = True
            self.sync()
        self.assertEqual(taglib.read_dj(self.files[0])[0], "Breakcore")

    def test_failed_write_is_tried_again(self):
        self.start("Aaron")
        self.change("DJ Breakcore New", self.ids[:2])
        with mock.patch.object(taglib, "write_dj", return_value=False):
            self.sync()
        self.assertEqual(self.songs("DJ Breakcore New"), self.ids[:2])
        self.sync()
        self.assertEqual(taglib.read_dj(self.files[1])[0], "Breakcore; Breakcore/New")

    def test_choose_tags(self):
        self.start("Aaron")
        dialog = djsync.PhoneDialog(self.win, self.win.dj, ["Breakcore"])
        self.assertEqual(dialog.wants(), ["Breakcore"])
        self.assertIn("(1 Titel)", dialog.boxes["Breakcore/New"].text())
        self.assertNotIn("Breakcore/Mixed", dialog.boxes)
        dialog.boxes["Breakcore/B-Sides"].setChecked(True)
        self.assertEqual(dialog.wants(), ["Breakcore", "Breakcore/B-Sides"])
        dialog.deleteLater()

    def test_mix_plan_follows_phone(self):
        self.server.lists["pl-1"] = ["Rundown", self.ids[:3], USER]
        self.start("Aaron")
        self.win.link.refresh_lists(now=True)
        self.wait(lambda: self.win.link.playlists)
        self.win._edit_playlist_as_mix(self.win.link.playlists[0])
        self.wait(lambda: self.win.plans.current.playlist == "pl-1")
        self.server.lists["pl-1"][1] = [self.ids[2], self.ids[0]]
        self.win.link.refresh_lists(now=True)
        plan = self.win.plans.current
        self.wait(lambda: plan.paths == [self.files[2], self.files[0]])
        self.assertFalse(plan.unsaved)
        self.win.mix.add([self.files[1]])  # hier Ungespeichertes: nichts überschreiben
        self.server.lists["pl-1"][1] = [self.ids[0]]
        self.win.link.refresh_lists(now=True)
        self.wait(lambda: self.win.link.playlists[0].count == 1)
        self.assertEqual(plan.paths, [self.files[2], self.files[0], self.files[1]])

    def test_lists_of_another_computer_stay_out_of_the_playlists(self):
        taglib.write_dj(self.path("Aaron", "01 - Alpha.wav"), "Eigenes")
        self.server.lists = {"pl-1": ["DJ Braindance New", ["tr-1"], USER], "pl-2": ["DJ Eigenes", ["tr-1"], USER],
                             "pl-3": ["Mix", ["tr-1"], USER]}
        self.open("Aaron")
        self.win.djsync.lists.wants = []
        self.win.show_dj()
        self.wait(lambda: self.win.dj.ready and [p.name for p in self.win.link.playlists] == ["Mix"], msg="bei den Playlists")
        self.assertEqual(len(self.server.lists), 3)


class TestFromPhone(QtCase):
    """Sterne und Genres vom Handy landen in den Dateien."""

    def setUp(self):
        super().setUp()
        self.files = [self.path("Aaron", n + ".wav") for n in ("01 - Alpha", "02 - Beta")]
        self.server = FakeGonic([os.path.relpath(f, self.base).replace(os.sep, "/") for f in self.files])
        self.addCleanup(self.server.close)
        salt, token = gonic.make_token(PASSWORD)
        gonic.save_config({"enabled": True, "url": self.server.url, "user": USER, "salt": salt, "token": token,
                           "music_dir": self.base})

    def meta(self, n, key):
        return taglib.read_metadata(self.files[n])[key]

    def test_written_shown_and_cleared(self):
        self.server.lists = {"pl-1": ["Handy Genre Braindance, Glitch", ["tr-1", "tr-2"], USER],
                             "pl-2": ["Handy Sterne 4", ["tr-2"], USER], "pl-3": ["Mix", ["tr-1"], USER]}
        self.open("Aaron")
        self.wait(lambda: list(self.server.lists) == ["pl-3"], msg="beim Abholen")
        self.assertEqual([self.meta(n, "genre") for n in (0, 1)], ["Braindance, Glitch"] * 2)
        self.assertEqual((self.meta(0, "rating"), self.meta(1, "rating")), (0, 4))
        self.assertEqual([t["genre"] for t in self.win.model.tracks], ["Braindance, Glitch"] * 2)
        self.wait(lambda: [p.name for p in self.win.link.playlists] == ["Mix"], msg="bei den Playlists")

    def test_failed_file_is_tried_again(self):
        self.server.lists = {"pl-1": ["Handy Sterne 5", ["tr-1", "tr-2"], USER]}
        write = taglib.write_rating
        with mock.patch.object(models.taglib, "write_rating", lambda p, s, **k: p != self.files[0] and write(p, s, **k)):
            self.open("Aaron")
            self.wait(lambda: self.server.lists["pl-1"][1] == ["tr-1"], msg="beim Abholen")
        self.wait(lambda: not self.win.inbox.running)
        self.win.inbox._start()
        self.wait(lambda: not self.server.lists, msg="beim zweiten Versuch")
        self.assertEqual(self.meta(0, "rating"), 5)

    def test_older_stars_of_new_music(self):
        self.server.ratings = {"tr-1": 3, "tr-2": 2}
        taglib.write_rating(self.files[1], 5)  # hier schon bewertet: bleibt
        self.open("Aaron", **statelib.DEFAULT_STATE, new_folder=self.path("Aaron"))
        self.wait(lambda: self.meta(0, "rating") == 3, msg="beim Nachtragen")
        self.assertEqual(self.meta(1, "rating"), 5)

    def test_server_gets_stars_of_renamed_files_back(self):
        taglib.write_rating(self.files[1], 4)  # der Server kennt die Datei, aber ohne Sterne
        self.open("Aaron")
        self.wait(lambda: self.server.ratings.get("tr-2") == 4, msg="beim Nachtragen")
        self.assertNotIn("tr-1", self.server.ratings)

    def test_own_genre_from_the_phone_is_in_the_menu(self):
        self.server.lists = {"pl-1": ["Handy Genre Techno, Schranz", ["tr-1"], USER]}
        self.open("Aaron")
        self.wait(lambda: self.meta(0, "genre") == "Techno, Schranz", msg="beim Abholen")
        self.assertEqual(self.win.state["own_genres"], ["Techno, Schranz"])
        menu = self.win._genre_menu(self.win.model.tracks[1:2])
        techno = next(a.menu() for a in menu.actions() if a.text() == "Techno")
        self.assertIn("Schranz", [a.text() for a in techno.actions()])
        with mock.patch.object(window.QInputDialog, "getText", return_value=("Footwork", True)):
            self.win._own_genre(self.win.model.tracks[1:2])
        self.assertEqual(self.meta(1, "genre"), "Footwork")
        self.assertEqual(self.win.state["own_genres"], ["Techno, Schranz", "Footwork"])


class TestTraktor(QtCase):
    """Sterne-Abgleich mit einer erfundenen Traktor-Sammlung."""

    def setUp(self):
        super().setUp()
        self.files = [self.path("Aaron", n + ".wav") for n in ("01 - Alpha", "02 - Beta")]
        self.nml = os.path.join(self.base, "collection.nml")
        self.opened = False
        running = mock.patch.object(traktor, "is_running", side_effect=lambda: self.opened)
        running.start()
        self.addCleanup(running.stop)
        self.asked = []
        ask = mock.patch.object(QMessageBox, "question", side_effect=lambda *a, **k: self.asked.append(a[2]) or QMessageBox.Yes)
        self.question = ask.start()
        self.addCleanup(ask.stop)

    def collection(self, *rankings):
        before = os.stat(self.nml).st_mtime_ns if os.path.exists(self.nml) else 0
        make_nml(self.nml, list(zip(self.files, rankings, strict=True)))
        after = os.stat(self.nml).st_mtime_ns
        if after <= before + 10**7:  # Linux zählt grob: zweimal kurz hintereinander hätte dieselbe Uhrzeit
            os.utime(self.nml, ns=(before + 10**8,) * 2)

    def rankings(self):
        return [e.ranking for e in traktor.Collection(self.nml).entries]

    def stars(self):
        return [taglib.read_rating(f) for f in self.files]

    def begin(self, *rankings):
        """Eingeschaltet und einmal abgeglichen."""
        self.collection(*rankings)
        self.open("Aaron", **statelib.DEFAULT_STATE, traktor={"on": True, "nml": self.nml})
        self.sync = self.win.traktor
        self.sync.start()
        self.done()
        self.asked.clear()

    def done(self):
        self.wait(lambda: not self.sync.busy, msg="beim Abgleichen")

    def look(self):
        self.sync._tick()
        self.sync._tick()
        self.done()

    def test_lists_on_the_dj_page(self):
        from PySide6.QtCore import QMimeData
        from PySide6.QtGui import QDropEvent
        from seplayer import traktorlists
        self.opened = True
        a, b = self.files
        gone = self.path("Aaron", "gibt es nicht.wav")
        make_nml(self.nml, [(a, 51), (b, 51), (gone, 51)])
        add_lists(self.nml, [("Archiv", "Alt", "u1", [a]), ("", "Neu", "u2", [a, gone, b])])
        stored = lambda: {p.id: p.paths for p in traktorlists.read(self.nml)}
        self.open("Aaron", **statelib.DEFAULT_STATE, traktor={"on": True, "nml": self.nml})
        win, sync, pane = self.win, self.win.traktor, self.win.library.traktor
        self.sync = sync
        win.show_dj("Breakcore")
        self.wait(lambda: not win.library.dj.traktor.isHidden(), msg="auf die Listen")
        self.assertTrue(pane.isHidden())                   # schmales Fenster, der Mix-Plan ist offen
        win.library.dj.traktor.click()
        self.assertEqual((pane.isHidden(), win.mix.isHidden()), (False, True))
        self.assertEqual([i.text(0) for i in pane._items()], ["Neu", "Archiv", "Alt"])
        item = next(i for i in pane._items() if i.text(0) == "Neu")
        QTest.mouseClick(pane.tree.viewport(), Qt.LeftButton, pos=pane.tree.visualItemRect(item).center())
        titles = lambda: [t["title"] for t in win._visible_tracks()]
        self.wait(lambda: win._loader is None and titles() == ["Alpha", "Beta"], msg="auf die Titel")
        self.assertEqual(win.library.title.text(), "Traktor: Neu")
        self.assertIn("1 weitere nicht auf diesem Rechner", win.foot.text())
        win.table.arrange([1], 0)                          # Beta nach oben
        self.assertEqual((titles(), win._traktor_paths), (["Beta", "Alpha"], [b, a, gone]))
        win.table.select_only(1)
        QTest.keyClick(win.table, Qt.Key_Delete)           # Alpha heraus
        self.assertEqual((titles(), win._traktor_paths), (["Beta"], [b, gone]))
        self.assertTrue(os.path.exists(a))
        mime = mixpanel.pack([a, b])
        old = next(i for i in pane._items() if i.text(0) == "Alt")
        old.parent().setExpanded(True)
        self.assertIsInstance(mime, QMimeData)
        pane.tree.dropEvent(QDropEvent(QPointF(pane.tree.visualItemRect(old).center()), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
        self.assertEqual(sync.lists.get("u1").paths, [a, b])
        self.assertIn("2 geänderte Listen", pane.status.text())
        self.assertEqual(stored(), {"u1": [a], "u2": [a, gone, b]})   # Traktor ist offen
        self.opened = False
        sync.start()                                       # erster Sterne-Abgleich
        self.done()
        self.assertEqual(stored(), {"u1": [a, b], "u2": [b, gone]})
        self.assertIn("Alles gleich", pane.status.text())
        with mock.patch.object(window.QInputDialog, "getText", return_value=(" Frisch ", True)):
            win._new_traktor([a])
        sync._due = 0
        self.look()
        self.assertEqual(sorted(p.name for p in traktorlists.read(self.nml)), ["Alt", "Frisch", "Neu"])
        win.go_back()
        self.wait(lambda: win._loader is None)
        win.show_dj(window.TRAKTOR + "u1")
        self.wait(lambda: win._loader is None and titles() == ["Alpha", "Beta"], msg="auf die andere Liste")
        make_nml(self.nml, [(a, 51), (b, 51)])             # in Traktor geändert
        add_lists(self.nml, [("", "Alt", "u1", [b])])
        os.utime(self.nml, ns=(time.time_ns() + 10**9,) * 2)
        sync._tick()
        self.wait(lambda: titles() == ["Beta"], msg="auf die Änderung aus Traktor")
        make_nml(self.nml, [(a, 51), (b, 51)])             # in Traktor gelöscht: zurück zu den DJ-Tags
        add_lists(self.nml, [("", "Neu", "u2", [b])])
        os.utime(self.nml, ns=(time.time_ns() + 3 * 10**9,) * 2)
        sync._tick()
        self.wait(lambda: win._dj == "Breakcore", msg="auf die DJ-Tags")
        menu = win.library.dj.traktor
        menu.click()
        self.assertTrue(pane.isHidden())
        menu.click()
        self.assertFalse(pane.isHidden())

    def test_off_by_default_and_first_run_from_the_settings(self):
        taglib.write_rating(self.files[0], 4)
        self.collection(None, 153)
        self.open("Aaron")
        self.sync = self.win.traktor
        self.assertFalse(self.sync.on or self.sync._look.isActive())
        self.question.side_effect = lambda *a, **k: self.asked.append(a[2]) or QMessageBox.No

        def fill(dialog):
            t = dialog.traktor
            self.assertFalse(t.enabled.isChecked() or t.now.isEnabled())
            t.enabled.setChecked(True)
            self.assertEqual(t.nml.text(), self.nml)
            t.nml.setText("")
            dialog._save()
            self.assertIn("collection.nml", t.result.text())
            t.nml.setText(self.nml)
            dialog._save()
            return dialog.result()
        with mock.patch.object(dialogs.PreferencesDialog, "exec", fill), \
                mock.patch.object(traktor, "find_collection", return_value=self.nml):
            self.win._open_preferences()
        self.done()
        self.assertIn("1× Sterne aus Traktor in die Datei", self.asked[0])
        self.assertEqual((self.stars(), self.rankings()), ([4, 0], [None, 153]))  # abgelehnt: nichts geändert
        self.look()
        self.assertEqual(len(self.asked), 1)  # von selbst fängt der erste Lauf nie an
        self.question.side_effect = lambda *a, **k: QMessageBox.Yes
        self.sync.start()
        self.done()
        self.assertEqual((self.stars(), self.rankings()), ([4, 3], [204, 153]))
        self.assertEqual([t["rating"] for t in self.win.model.tracks], [4, 3])
        self.assertEqual(taglib.read_metadata(self.files[1])["rated"], "")  # unbekannt alt
        self.assertTrue(self.win.state["traktor"]["on"])

    def test_after_traktor_was_closed(self):
        self.begin(None, 153)
        self.opened = True
        self.collection(255, 153)
        self.look()
        self.assertEqual(self.stars(), [0, 3])
        self.opened = False
        self.sync._tick()
        self.assertFalse(self.sync.busy)  # erst wenn die Sammlung zur Ruhe gekommen ist
        self.look()
        self.assertEqual((self.stars(), self.asked), ([5, 3], []))
        self.assertNotEqual(taglib.read_metadata(self.files[0])["rated"], "")  # gerade vergeben
        self.assertFalse(self.sync._due)
        self.look()
        self.assertFalse(self.sync.busy)

    def test_after_rating_here(self):
        self.begin(153, 153)
        self.sync._due = None
        self.win._rate_row(0, 5)
        self.look()
        self.assertEqual(self.rankings(), [153, 153])  # noch gebündelt
        self.sync._due = 0
        self.opened = True
        self.look()
        self.assertEqual(self.rankings(), [153, 153])
        self.opened = False
        self.look()
        self.assertEqual(self.rankings(), [255, 153])

    def test_opened_while_comparing(self):
        self.begin(153, 153)
        self.collection(153, 255)
        plan = traktor.plan
        with mock.patch.object(traktor, "plan", side_effect=lambda *a: (plan(*a), setattr(self, "opened", True))[0]):
            self.sync.start()
            self.done()
        self.assertEqual(self.stars(), [3, 3])
        self.assertIn("Neuer Versuch später", self.sync.status)

    def test_conflict_is_reported_and_settled_on_click(self):
        self.begin(153, 153)
        self.win._rate_row(0, 1)
        self.collection(255, 153)
        self.look()
        self.assertEqual((self.stars(), self.rankings()), ([1, 3], [255, 153]))
        self.assertIn("1 auf beiden Seiten verschieden", self.win.foot.text())
        self.win.traktor.settle = lambda plan: traktor.settle(plan, True)
        self.sync.start()
        self.done()
        self.assertEqual((self.stars(), self.rankings()), ([1, 3], [51, 153]))

    def test_many_removed_stars_need_a_yes(self):
        self.begin(153, 153)
        self.collection(0, 0)
        with mock.patch.object(traktor, "MANY_REMOVED", 1):
            self.look()
            self.assertEqual((self.stars(), self.asked), ([3, 3], []))
            self.assertIn("würden die Sterne verschwinden", self.win.foot.text())
            self.sync.start()
            self.done()
        self.assertEqual((self.stars(), len(self.asked)), ([0, 0], 1))

    def test_file_that_cannot_be_written_and_playing_file(self):
        self.begin(153, 153)
        self.collection(255, 255)
        self.win.play_row(1)
        write = taglib.write_rating
        with mock.patch.object(models.taglib, "write_rating", lambda p, s, **k: p != self.files[0] and write(p, s, **k)):
            self.look()
        self.assertEqual(self.stars(), [3, 5])
        self.assertIn("1 Dateien ließen sich nicht ändern", self.sync.status + self.win.foot.text())
        self.assertEqual(self.win.player.current["rating"], 5)
        self.sync.start()
        self.done()
        self.assertEqual(self.stars(), [5, 5])

    def test_stars_go_to_the_server_and_into_the_round(self):
        self.begin(153, 153)
        entry = mock.Mock(done="", old=3)
        entry._replace = lambda **k: k
        self.collection(255, 153)
        with mock.patch.object(self.win.link, "rate") as rate, mock.patch.object(self.win.round, "set") as put, \
                mock.patch.object(self.win.round.round, "get", return_value=entry), \
                mock.patch.object(self.win, "_in_round", return_value={}):
            self.look()
            self.assertEqual([c.args[0]["rating"] for c in rate.call_args_list], [5])
            self.assertTrue(put.call_args.args[0][self.files[0]]["done"])  # gerade in Traktor neu bewertet
            put.reset_mock()
            self.win._from_traktor(self.files[1], 4, False)
            put.assert_not_called()  # unbekannt alt: die Runde bleibt offen

    def test_cancel_and_close(self):
        self.begin(153, 153)
        with mock.patch.object(traktor, "plan", side_effect=lambda nml, cancelled, progress: self.stop_waiting(cancelled)):
            self.sync.start()
            self.assertTrue(self.sync.busy)
            self.sync.cancel()
            self.assertFalse(self.sync.busy)
        self.assertIn("abgebrochen", self.sync.status)

    def test_newer_stars_are_shown_once_and_brought_back(self):
        for f in self.files:
            taglib.write_rating(f, 5, confirm=False)
            os.utime(f, (1.5e9, 1.5e9))
        self.begin(102, 64)
        self.assertEqual((self.stars(), self.rankings()), ([5, 5], [255, 255]))
        shown = []

        def answer(result):
            def run(dialog):
                shown.append(dialog.list.count())
                return result
            return mock.patch.object(dialogs.NewerStarsDialog, "exec", run)
        with answer(False):
            self.sync.start()
            self.done()
        self.assertEqual(self.stars(), [5, 5])
        with answer(True):
            self.sync.start()
            self.done()
            self.sync.start()
            self.done()
        self.assertEqual((shown, self.stars(), self.rankings()), ([2, 2], [2, 2], [102, 102]))

    def test_server_hears_of_stars_traktor_wrote_itself(self):
        self.begin(153, 153)
        taglib.write_rating(self.files[0], 5, confirm=False)
        self.collection(255, 153)
        with mock.patch.object(self.win.link, "rate") as rate:
            self.look()
        self.assertEqual([c.args[0]["rating"] for c in rate.call_args_list], [5])
        self.assertNotEqual(taglib.read_metadata(self.files[0])["rated"], "")

    def looks(self, count=12):
        for _ in range(count):
            self.sync._tick()
            self.done()

    def test_failure_waits_even_if_traktor_changed_its_collection(self):
        self.begin(153, 153)
        folder = os.path.join(statelib.config_dir(), traktor.BACKUP_DIR)
        before = os.listdir(folder) if os.path.isdir(folder) else []
        self.win._rate_row(0, 5)
        self.collection(153, 204)
        replace = os.replace

        def locked(src, dst):
            if dst == self.nml:
                raise PermissionError("gesperrt")
            replace(src, dst)
        with mock.patch.object(traktor.os, "replace", side_effect=locked), \
                mock.patch.object(traktor, "plan", wraps=traktor.plan) as plan:
            self.looks()
            self.assertEqual(plan.call_count, 1)
        self.assertEqual(os.listdir(folder) if os.path.isdir(folder) else [], before)
        self.assertIn("gesperrt. Neuer Versuch später.", self.sync.status)
        self.sync._hold = 0  # Wartezeit um
        self.look()
        self.assertEqual((self.stars(), self.rankings()), ([5, 4], [255, 204]))

    def test_cancelled_run_does_not_start_again(self):
        self.begin(153, 153)
        self.collection(153, 204)
        with mock.patch.object(traktor, "plan", side_effect=lambda nml, cancelled, progress: self.stop_waiting(cancelled)) as plan:
            self.sync._tick()
            self.sync._tick()
            self.assertTrue(self.sync.busy)
            self.sync.cancel()
            self.looks()
            self.assertEqual(plan.call_count, 1)
        self.collection(255, 204)  # die nächste Änderung löst wieder aus
        self.look()
        self.assertEqual(self.stars(), [5, 4])

    @staticmethod
    def stop_waiting(cancelled):
        while not cancelled():
            time.sleep(0.005)


class TestRound(TestFromPhone):
    """„Neu bewerten“: alte Sterne ausgeblendet, Stand am Server."""
    test_written_shown_and_cleared = test_failed_file_is_tried_again = test_older_stars_of_new_music = None
    test_server_gets_stars_of_renamed_files_back = test_own_genre_from_the_phone_is_in_the_menu = None

    def setUp(self):
        super().setUp()
        ask = mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes)
        ask.start()
        self.addCleanup(ask.stop)

    def start(self):
        for f, stars in zip(self.files, (4, 2)):
            taglib.write_rating(f, stars)
        self.open("Aaron")
        self.win._again_entry(self.path("Aaron"))[1]()
        self.wait(lambda: self.win.pages.currentWidget() is self.win.again, msg="beim Starten")
        self.synced()

    def synced(self):
        self.wait(lambda: not self.win.round.round.waiting and not self.win.round._job, msg="beim Abgleich")

    def names(self):
        return {v[0]: v[1] for v in self.server.lists.values()}

    def shown(self):
        return [self.win.model.shown_rating(t) for t in self.win.model.tracks]

    def test_rate_again_and_finish(self):
        today = time.strftime("%Y-%m-%d")
        self.start()
        self.assertEqual(self.names(), {"Neu bewerten, früher 4": ["tr-1"], "Neu bewerten, früher 2": ["tr-2"]})
        self.assertEqual((self.shown(), self.meta(0, "rating")), ([0, 0], 4))  # nur ausgeblendet
        self.assertEqual([r.title for r in self.win.again.list.model().rows], ["Noch nicht gehört (1)", "Aaron"])
        self.go("Aaron")
        self.win._rate_row(0, 4)  # dieselben Sterne noch einmal: zählt
        self.synced()
        self.assertEqual((self.shown(), self.names()["Neu bewertet am " + today]), ([4, 0], ["tr-1"]))
        self.win._rate_row(1, 5)
        self.synced()
        self.win.nav.buttons["again"].click()
        self.assertEqual(self.win.again.status.text(), "1 von 1 Album fertig")
        self.assertEqual(self.win.link.playlists, [])  # die Playlists der Runde bleiben unsichtbar

    def test_button_in_the_album_head(self):
        self.open("Aaron")
        button = self.win.library.album.again
        self.wait(button.isVisible)
        button.click()
        self.wait(lambda: self.win.pages.currentWidget() is self.win.again, msg="beim Starten")
        self.synced()
        self.go("Aaron")
        self.assertEqual(button.text(), "Wird neu bewertet")
        button.click()
        self.synced()
        self.assertEqual((button.text(), self.names()), ("Neu bewerten", {}))

    def test_taking_stars_away_brings_the_old_ones_back(self):
        self.start()
        self.go("Aaron")
        self.win._rate_row(0, 1)
        self.win._rate_row(0, 0)
        self.synced()
        self.assertEqual((self.shown(), self.meta(0, "rating")), ([0, 0], 4))
        self.assertEqual(sorted(self.names()), ["Neu bewerten, früher 2", "Neu bewerten, früher 4"])

    def test_end_shows_old_stars(self):
        self.start()
        self.go("Aaron")
        self.win._rate_row(1, 5)
        self.win.nav.buttons["again"].click()
        self.win.again.end.click()
        self.synced()
        self.assertEqual((self.shown(), self.server.lists), ([4, 5], {}))

    def test_rated_on_the_phone(self):
        self.start()
        taglib_day = time.strftime("%Y-%m-%d")
        with mock.patch.object(taglib.time, "strftime", return_value="2020-01-01"):
            taglib.write_rating(self.files[0], 4)
        self.win.model.tracks[0]["rated"] = "2020-01-01"
        self.server.lists["a"] = [f"Neu bewertet am {taglib_day}", ["tr-1"], USER]
        self.server.lists["b"] = ["Handy Sterne 4", ["tr-1"], USER]
        self.win.inbox._start()
        self.win.round._start()
        self.wait(lambda: "b" not in self.server.lists, msg="beim Abholen")
        self.synced()
        self.assertEqual(self.meta(0, "rated"), taglib_day)  # auch dieselben Sterne gelten als neu
        self.go("Aaron")
        self.assertEqual(self.shown(), [4, 0])
        self.assertEqual(self.win.round.albums()[0][0].done, 1)


class TestSearch(QtCase):
    """Suche beim Tippen über die ganze Sammlung."""

    def setUp(self):
        super().setUp()
        for cd in ("CD1", "CD2"):
            shutil.copytree(self.path("Aaron"), self.path("Music", "[1999] Größte Töne", cd))
        os.rename(self.path("zebra"), self.path("#Mix"))
        shutil.copy(self.path("Aaron", "01 - Alpha.wav"), self.path("#Mix", "Sonderbar.wav"))
        shutil.copytree(self.path("Aaron"), self.path("µ-Ziq", "Lunatic"))
        gonic.save_config({"enabled": False, "music_dir": self.base})

    def names(self, view):
        return [view.item(i).data(albums.ALBUM).name for i in range(view.count())]

    def find(self, text):
        self.win.find.setText(text)
        self.wait(lambda: self.win.collection.ready and not self.win._find_timer.isActive())
        res = self.win.results
        return self.names(res.artists.row), self.names(res.albums.row), res.titles.count()

    def test_groups_accents_and_cds(self):
        self.open()
        self.assertEqual(self.find("u-ziq")[:2], (["µ-Ziq"], ["Lunatic"]))
        for text in ("grosste tone", "GRÖßTE  töne"):
            self.assertEqual(self.find(text)[1], ["[1999] Größte Töne"])  # CD1 + CD2 = ein Album
        self.assertEqual(self.find("mix")[0], [])  # „#Mix“ ist kein Künstler
        self.assertEqual(self.find("sonderbar")[2], 1)
        self.find("gibtsnicht")
        self.assertIn("Nichts gefunden", self.win.results.hint.text())

    def test_title_plays_and_back_leads_to_hits(self):
        self.open()
        self.find("lunatic beta")
        self.win.find.setFocus()
        self.key(Qt.Key_Return, self.win.find)
        self.assertTrue(self.win.results.titles.hasFocus())
        self.key(Qt.Key_Return, self.win.results.titles)
        self.loaded()
        self.wait(self.playing)
        self.assertEqual(self.playing(), self.path("µ-Ziq", "Lunatic", "02 - Beta.wav"))
        self.win.go_back()
        self.assertIs(self.win.pages.currentWidget(), self.win.results)
        self.win.go_back()
        self.assertIs(self.win.pages.currentWidget(), self.win.home)

    def test_album_of_two_cds_plays_as_one(self):
        self.open()
        self.find("größte")
        row = self.win.results.albums.row
        row.opened.emit(row.item(0).data(albums.ALBUM))
        self.loaded()
        self.win.library.album.play.click()
        self.wait(self.playing)
        self.assertEqual(self.win.model.rowCount(), 4)
        self.assertEqual(row.playing_path, self.path("Music", "[1999] Größte Töne"))

    def test_escape_and_empty_field(self):
        self.open("Aaron")
        self.win._open_search()
        self.assertTrue(self.win.nav.buttons["search"].isChecked())
        self.find("music")
        self.key(Qt.Key_Escape, self.win.find)
        self.assertEqual(self.win.find.text(), "")
        self.key(Qt.Key_Escape, self.win.find)
        self.assertIs(self.win.pages.currentWidget(), self.win.library)
        self.assertEqual(self.win._folder, self.path("Aaron"))

    def test_letters_jump_without_loading(self):
        self.open("Aaron")
        self.win.library.letters.jump.emit("M")
        self.settle(300)
        self.assertEqual((self.current(), self.win._folder), ("Music", self.path("Aaron")))
        self.win.library.letters.jump.emit("#")
        self.assertEqual(self.current(), "#Mix")
        self.win.library.letters.jump.emit("C")  # keiner mit C: der nächste
        self.assertEqual(self.current(), "Music")


class TestHomeHelpers(unittest.TestCase):
    def test_remember_folder_moves_to_front_without_duplicates(self):
        from seplayer_qt.home import RECENT_MAX, remember_folder
        recent = remember_folder(["C:/a", "C:/b"], "C:/b")
        self.assertEqual(recent, ["C:/b", "C:/a"])
        many = [f"C:/{i}" for i in range(40)]
        self.assertEqual(len(remember_folder(many, "C:/x")), RECENT_MAX)

    def test_unfinished_skips_fully_rated(self):
        from seplayer_qt import home
        with mock.patch.object(home, "audio_files", side_effect=lambda p: [p + "/1", p + "/2"]):
            got = home.unfinished([("A", 3), ("B", 2), ("C", 1)], read=lambda f: 5 if f.startswith("B") or f == "C/1" else 0)
        self.assertEqual(got, [("A", 0, 2), ("C", 1, 2)])


class TestWatch(QtCase):
    """Änderungen auf der Platte erscheinen von selbst, ohne Neustart und ohne F5."""

    def setUp(self):
        super().setUp()
        p = mock.patch.multiple(watch.FolderWatch, EVERY_MS=60, SOON_MS=30)
        p.start()
        self.addCleanup(p.stop)

    def titles(self):
        return [t["filename"] for t in self.win._visible_tracks()]

    def tree_names(self, *parts):
        return self.names(self.tree.folders._find(self.path(*parts)))

    def test_folders_appear_disappear_and_tree_stays(self):
        self.open("Music")
        self.tree.expand(self.tree.currentIndex())
        self.settle(300)
        os.makedirs(self.path("Music", "Album1b"))
        self.wait(lambda: self.tree_names("Music") == ["Alle", "Album1", "Album1b", "Album2"])
        self.assertTrue(self.tree.isExpanded(self.tree.currentIndex()))
        self.assertEqual(self.current(), "Music")
        os.rename(self.path("Music", "Album1b"), self.path("Music", "Neu"))
        self.wait(lambda: self.tree_names("Music") == ["Alle", "Album1", "Album2", "Neu"])
        os.makedirs(self.path("zebra", "Erstes"))  # bisher ohne Unterordner: bekommt einen Pfeil
        self.wait(lambda: self.tree.folders.check_children(self.tree.folders._find(self.path("zebra"))))

    def test_deleted_current_folder_goes_up(self):
        self.open("Music", "Album2")
        self.settle(300)
        shutil.rmtree(self.path("Music", "Album2"))
        self.wait(lambda: self.current() == "Music" and not self.win._loader)
        self.assertEqual(self.titles(), [])
        self.assertEqual(self.tree_names("Music"), ["Alle", "Album1"])

    def test_files_appear_change_and_disappear(self):
        self.open("Aaron")
        self.table.select_only(1)
        self.win.play_row(0)
        self.settle(300)
        new = self.path("Aaron", "00 - Neu.wav")
        shutil.copy(self.path("AK1200", "01 - Alpha.wav"), new)
        self.wait(lambda: len(self.titles()) == 3)
        self.assertEqual([t["filename"] for t in self.win.selected_tracks()], ["02 - Beta.wav"])
        self.assertEqual(self.playing(), self.path("Aaron", "01 - Alpha.wav"))
        self.settle(200)
        taglib.write_metadata(new, {"title": "Anderer Titel"})  # wie ein anderes Programm
        self.wait(lambda: "Anderer Titel" in [t["title"] for t in self.win._visible_tracks()])
        os.remove(new)
        self.wait(lambda: len(self.titles()) == 2)

    def test_alle_sees_new_album(self):
        self.open()
        self.win.show_folder(self.path("Music"), True)
        self.wait(lambda: len(self.titles()) == 4 and not self.win._loader)
        self.settle(200)
        shutil.copytree(self.path("Aaron"), self.path("Music", "Album3"))
        self.wait(lambda: len(self.titles()) == 6)

    def test_slow_drive_does_not_delay_what_is_already_noticed(self):
        self.open("Aaron")
        look = self.win.watch
        for settled, most in ((True, 60000), (False, 2000)):
            job = mock.Mock(gen=-1, folders={}, tree={}, took=2.0, settled=settled)
            look._on_done(job)
            self.assertEqual(look._timer.interval() <= 2000, not settled)
            self.assertLessEqual(look._timer.interval(), most)

    def test_waits_while_editing_and_keeps_list_of_missing_drive(self):
        self.open("Aaron")
        self.settle(200)
        self.table.edit_cell(self.win.proxy.index(0, TITLE_COL))
        shutil.copy(self.path("AK1200", "01 - Alpha.wav"), self.path("Aaron", "03.wav"))
        self.settle(400)
        self.assertEqual(len(self.titles()), 2)
        self.key(Qt.Key_Escape, self.table.findChild(dialogs.QLineEdit, "cell"))
        self.wait(lambda: len(self.titles()) == 3)
        with mock.patch.object(watch.os.path, "isdir", return_value=False):
            self.settle(300)
        self.assertEqual(len(self.titles()), 3)


class TestDialogs(QtCase):
    def props(self, *rows):
        self.open("Aaron")
        tracks = [self.win._track_at(r) for r in rows]
        return dialogs.PropertiesDialog(self.win, tracks, self.win.player.release_file,
                                        self.win.model.refresh_track, self.win._cover_changed)

    def test_properties_offer_genres(self):
        d = self.props(0)
        d.genre_pick.aboutToShow.emit()
        techno = next(a.menu() for a in d.genre_pick.actions() if a.text() == "Techno")
        next(a for a in techno.actions() if a.text() == "Acid").trigger()
        self.assertEqual(d.entries["genre"].text(), "Techno, Acid")

    def test_properties_single(self):
        d = self.props(0)
        d.entries["album"].setText("Neues Album")
        d.stars.button(4).setChecked(True)
        d.save()
        meta = taglib.read_metadata(self.path("Aaron", "01 - Alpha.wav"))
        self.assertEqual((meta["album"], meta["rating"], meta["title"]), ("Neues Album", 4, "Alpha"))

    def test_new_year_replaces_the_shown_date(self):
        taglib.write_metadata(self.path("Aaron", "01 - Alpha.wav"), {"year": "1996-05-01"})
        d = self.props(0)
        d.entries["year"].setText("1997")
        d.save()
        self.assertEqual(self.win._track_at(0)["date"], "1997")

    def test_dialogs_are_gone_after_use(self):
        self.open("Aaron")
        self.wait(lambda: self.win.library.check.result, msg="Prüfung")
        self.settle(100)
        tracks = [self.win._track_at(0)]
        steps = {"PropertiesDialog": lambda: self.win._open_properties(tracks), "CoverDialog": self.win._make_cover,
                 "OrganizeDialog": lambda: self.win._open_organize(tracks), "PreferencesDialog": self.win._open_preferences}
        for name, step in steps.items():
            with mock.patch.object(getattr(window, name), "exec", return_value=0):
                step()
            self.app.sendPostedEvents(None, QEvent.DeferredDelete)
            self.assertEqual([type(d).__name__ for d in self.win.findChildren(dialogs.QDialog)], [], name)

    def test_properties_show_cover_size(self):
        d = self.props(0)
        self.assertEqual(d.cover_info.text(), "Kein Cover")
        pm = dialogs.QWidget().grab().scaled(500, 400)
        pic = self.path("bild.jpg")
        pm.save(pic)
        with mock.patch.object(dialogs.QFileDialog, "getOpenFileName", return_value=(pic, "")):
            d._pick_cover()
        self.assertRegex(d.cover_info.text(), r"^500 × 400 Pixel  ·  .+B  ·  JPEG$")

    def test_properties_multi_changes_only_edited_fields(self):
        d = self.props(0, 1)
        self.assertEqual((d.entries["artist"].text(), d.entries["title"].text()), ("Band", ""))
        d.entries["genre"].setText("Breakcore")
        d.save()
        metas = [taglib.read_metadata(self.path("Aaron", n)) for n in ("01 - Alpha.wav", "02 - Beta.wav")]
        self.assertEqual([(m["title"], m["genre"]) for m in metas], [("Alpha", "Breakcore"), ("Beta", "Breakcore")])

    def test_organize_renames_playing_file(self):
        self.open("Aaron")
        self.win.play_row(0)
        self.settle(200)
        d = dialogs.OrganizeDialog(self.win, [self.win._track_at(0)], self.win.player.release_file, self.win._reload)
        d.pattern.setText("# title")
        d.rename()
        self.loaded()
        self.assertEqual(sorted(os.listdir(self.path("Aaron"))), ["01 Alpha.wav", "02 - Beta.wav"])
        self.assertEqual(self.playing(), self.path("Aaron", "01 Alpha.wav"))

    def test_rename_while_the_title_is_still_loading(self):
        self.open("Aaron")
        self.win.play_row(0)  # ohne Pause danach: Qt lädt noch und hält die Datei offen
        d = dialogs.OrganizeDialog(self.win, [self.win._track_at(0)], self.win.player.release_file, self.win._reload)
        d.pattern.setText("# title")
        d.rename()
        self.loaded()
        self.assertEqual(self.warnings, [])
        self.assertEqual(self.playing(), self.path("Aaron", "01 Alpha.wav"))
        self.wait(self.win.player.is_playing, msg="spielt weiter")

    def test_titles_from_filenames_asks_first(self):
        self.open("Aaron")
        taglib.write_metadata(self.path("Aaron", "01 - Alpha.wav"), {"title": "falsch"})
        self.go("Aaron")
        self.table.selectAll()
        for answer, title in ((QMessageBox.No, "falsch"), (QMessageBox.Yes, "Alpha")):
            with mock.patch.object(QMessageBox, "question", return_value=answer):
                self.win._titles_from_filenames()
            self.assertEqual(taglib.read_metadata(self.path("Aaron", "01 - Alpha.wav"))["title"], title)

    def test_convert(self):
        if not fileops.find_ffmpeg():
            self.skipTest("ffmpeg fehlt")
        self.open("Aaron")
        d = dialogs.ConvertDialog(self.win, [self.win._track_at(0)], self.win._reload)
        d.convert()
        self.wait(lambda: d.job is None, 20)
        self.loaded()
        self.assertEqual(self.win.model.rowCount(), 3)
        self.assertTrue(os.path.getsize(self.path("Aaron", "01 - Alpha.flac")) > 0)


class TestGonic(QtCase):
    """Weiterhören von Anfang bis Ende: Fenster, echte Wiedergabe, nachgebauter Server."""
    ALPHA, BETA = "Aaron/01 - Alpha.wav", "Aaron/02 - Beta.wav"

    def setUp(self):
        super().setUp()
        self.server = FakeGonic([f"{d}/{n}.wav" for d in ("Aaron", "AK1200", "Music/Album1", "Music/Album2")
                                 for n in ("01 - Alpha", "02 - Beta")])
        self.addCleanup(self.server.close)
        salt, token = gonic.make_token(PASSWORD)
        self.cfg = {"enabled": True, "url": self.server.url, "user": USER, "salt": salt, "token": token,
                    "music_dir": self.base}

    def start(self, *folder, **state):
        gonic.save_config(self.cfg)
        self.open(*folder, **state)

    def bar(self):
        """Karte auf der Startseite oder Leiste unten; None, wenn nichts angeboten wird."""
        home, card, bar = self.win._home_shown(), self.win.home.card, self.win.offer_bar
        self.assertFalse(home and not bar.isHidden())
        shown = card if home else bar
        return None if shown.isHidden() else shown

    def current_is(self, path):
        return self.server.queue and self.server.queue["current"] == self.server.id(path)

    def test_pc_to_phone(self):
        self.start("Aaron")
        self.win.play_row(1)
        self.wait(lambda: self.current_is(self.BETA))
        self.win.player.seek(12)
        self.wait(lambda: self.server.queue["position"] >= 12000)
        self.win.player.toggle()
        self.settle(300)
        self.win.player.previous()  # nach mehr als 3 s: Titelanfang
        self.win.player.previous()
        self.wait(lambda: self.current_is(self.ALPHA))
        self.wait(lambda: self.server.queue["current"] == self.server.id(self.ALPHA))
        self.assertEqual(len(self.server.queue["ids"]), 2)

    def test_phone_to_pc(self):
        self.server.phone_plays(self.BETA, ["AK1200/01 - Alpha.wav", self.BETA, self.ALPHA], 14)
        self.start()
        self.wait(self.bar)
        self.assertEqual((self.win.home.card.head.text(), self.win.home.card.detail.text()),
                         ("Weiterhören, 0:14, vom Handy", "Aaron"))
        self.win.nav.buttons["library"].click()
        self.assertIs(self.bar(), self.win.offer_bar)
        self.assertEqual(self.win.offer_bar.detail.text(), "0:14, vom Handy")
        self.win.show_home()
        self.assertIsNone(self.playing())  # nie von selbst
        QTest.mouseClick(self.bar().play, Qt.LeftButton)
        self.wait(lambda: self.win.player.position() >= 14)
        self.assertEqual(os.path.normpath(self.playing()), os.path.normpath(self.path(*self.BETA.split("/"))))
        self.assertEqual((len(self.win.player.queue), self.win.player.index), (3, 1))
        self.assertEqual(os.path.normpath(self.win._folder), os.path.normpath(self.path("Aaron")))
        self.assertFalse(self.bar())
        self.wait(lambda: self.server.queue["by"] == gonic.client_name())
        self.assertGreaterEqual(self.server.queue["position"], 14000)

    def test_slow_file_is_reported_once_it_plays(self):
        self.start("Aaron")
        link, player = self.win.link, self.win.player
        self.wait(lambda: link.sync.armed, msg="Server")
        with mock.patch.object(link, "_report") as report:
            player.user_started = True
            player.state_changed.emit(True)
            self.wait(lambda: report.called, 3, msg="Meldung")

    def test_finished_new_album_offers_heart_once(self):
        folder = self.path("Music", "Album1")
        self.start("Music", "Album1", new_folder=self.path("Music"))
        bar, tracks = self.win.done_bar, list(self.win.model.tracks)
        self.win.model.write_rating(tracks[0], 5)
        self.settle(1000)
        self.assertTrue(bar.isHidden())
        for t in tracks[1:]:
            self.win.model.write_rating(t, 4)
        self.wait(lambda: not bar.isHidden(), msg="Angebot")
        self.assertIn("4,5 Sterne: „Album1“", bar.label.text())
        QTest.mouseClick(bar.love, Qt.LeftButton)
        self.assertTrue(bar.isHidden())
        self.wait(lambda: self.win.is_loved(folder), msg="Herz")
        self.win.toggle_heart(folder)
        self.wait(lambda: not self.win.is_loved(folder))
        self.win.model.write_rating(tracks[0], 4)
        self.settle(1000)
        self.assertTrue(bar.isHidden())

    def test_finished_but_not_liked_or_not_new_offers_nothing(self):
        self.start("Music", "Album1", new_folder=self.path("Music"))
        for t in list(self.win.model.tracks):
            self.win.model.write_rating(t, 3)
        self.go("Aaron")
        for t in list(self.win.model.tracks):
            self.win.model.write_rating(t, 5)
        self.settle(1200)
        self.assertTrue(self.win.done_bar.isHidden())

    def test_late_offer_does_not_come_back(self):
        self.server.phone_plays(self.BETA, [self.BETA], 14)
        self.start("Aaron")
        self.wait(self.bar)
        offer, sync = self.win.link.offer, self.win.link.sync
        self.win.play_row(0)
        self.win.link._found.emit(sync, offer)  # war beim Abspielen schon unterwegs
        self.settle(50)
        self.assertFalse(self.bar())

    def test_resumed_playback_keeps_phone_state_until_user_plays(self):
        self.server.phone_plays(self.BETA, [self.BETA], 20)
        self.start(last_folder=self.path("Aaron"), last_track=self.path("Aaron", "01 - Alpha.wav"), last_position=3,
                   last_playing=True)
        self.wait(self.bar)
        self.wait(self.win.player.is_playing)
        self.win.player.toggle()  # Pause ist noch kein Abspielen
        self.settle(900)
        self.assertEqual(self.server.queue["by"], "Tempus")
        self.win.player.toggle()
        self.wait(lambda: self.current_is(self.ALPHA))
        self.assertFalse(self.bar())

    def test_offer_when_returning_to_window_and_dismiss(self):
        self.start("Aaron")
        self.settle(200)
        self.assertFalse(self.bar())
        self.server.phone_plays(self.ALPHA, [self.ALPHA], 5)
        self.win.link.window_activated()
        self.wait(self.bar)
        QTest.mouseClick(self.bar().close_btn, Qt.LeftButton)
        self.assertFalse(self.bar())
        self.win.close()
        self.assertEqual(self.server.queue["by"], "Tempus")

    def test_end_of_queue_leaves_nothing_to_continue(self):
        self.start("Aaron")
        self.win.play_row(1)
        self.wait(lambda: self.server.queue)
        self.win.player.next(auto=True)
        self.wait(lambda: not self.server.queue["current"])
        self.settle(900)
        self.assertEqual((self.server.queue["current"], self.server.bookmarks), ("", {}))

    def test_closing_reports_last_position(self):
        self.start("Aaron")
        self.win.play_row(0)
        self.wait(lambda: self.current_is(self.ALPHA))
        self.win.player.mp.setPosition(21000)
        self.wait(lambda: self.win.player.position() >= 21)
        self.win.close()
        self.assertGreaterEqual(self.server.queue["position"], 21000)

    def test_heard_track_is_reported_once(self):
        path = self.path("Aaron", "01 - Alpha.wav")
        _wav(path, 3)
        taglib.write_metadata(path, {"title": "Alpha", "artist": "Aaron", "track": "1"})
        taglib.write_metadata(self.path("Aaron", "02 - Beta.wav"), {"track": "2"})
        patcher = mock.patch("seplayer_qt.gonic_link.NOW_AFTER", 1.2)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.start("Aaron")
        self.win.play_row(0)
        self.wait(lambda: self.win.player.position() > 0.6)
        self.win.model.write_dj(self.win.player.current, "Breakcore")  # Datei kurz frei: zählt nicht von vorn
        self.wait(lambda: self.server.plays)
        self.wait(lambda: self.current_is(self.BETA))
        self.settle(300)
        self.assertEqual([p for p, _at in self.server.plays], [self.ALPHA])
        self.assertEqual(self.server.now.count(self.ALPHA), 1)
        self.assertLess(abs(self.server.plays[0][1] - time.time()), 20)

    def test_skipping_and_untagged_do_not_count(self):
        for name, tags in (("01 - Alpha.wav", {"title": "A", "artist": "B", "track": "1"}),
                           ("02 - Beta.wav", {"title": "B", "track": "2"})):
            _wav(self.path("Aaron", name), 3)
            taglib.write_metadata(self.path("Aaron", name), tags)
        self.start("Aaron")
        self.win.play_row(0)
        self.wait(self.win.player.is_playing)
        self.win.player.seek(2.4)
        self.wait(lambda: self.current_is(self.BETA))
        self.wait(lambda: self.win.link._counted)
        self.settle(200)
        self.assertEqual(self.server.plays, [])

    def test_off_or_unreachable_changes_nothing(self):
        for cfg in ({**self.cfg, "enabled": False}, {**self.cfg, "url": "http://127.0.0.1:9"}):
            gonic.save_config(cfg)
            self.open("Aaron")
            self.win.play_row(0)
            self.settle(900)
            self.assertTrue(self.win.player.is_playing())
            self.win.close()
        self.assertEqual((self.server.log, self.warnings), ([], []))

    def menu(self, widget, pos, show):
        """Rechtsklick-Menü öffnen: {Text: Aktion}, Untermenüs als „Menü/Eintrag“."""
        show(pos)
        m = QApplication.activePopupWidget()
        self.assertIsNotNone(m)
        out = {}
        for a in m.actions():
            out[a.text()] = a
            for b in a.menu().actions() if a.menu() else []:
                out[f"{a.text()}/{b.text()}"] = b
        m.hide()
        return out

    def list_menu(self, row=0):
        return self.menu(self.table, self.table.visualRect(self.win.proxy.index(row, TITLE_COL)).center(), self.win._table_menu)

    def side(self):
        m = self.win.lists.folders
        return [m.index(r, 0).data() for r in range(m.rowCount())]

    def test_love_album_and_play_it_from_the_view(self):
        self.start("Aaron")
        heart = self.win.library.heart
        heart.click()
        self.wait(lambda: self.server.stars)
        self.wait(lambda: heart.active)
        self.assertEqual(self.win.favorites, [])
        self.server.stars.append(self.server.dirs["AK1200"])  # inzwischen am Handy
        self.win.nav.buttons["saved"].click()
        self.wait(lambda: self.win.albums.count() == 2)
        self.assertTrue(self.win.albums.isVisible())
        self.assertIn("2 Alben", self.win.foot.text())
        self.assertEqual(self.win.albums.item(0).data(albums.ALBUM).path, self.path("AK1200"))
        self.win.albums.setCurrentRow(0)
        self.win.albums.take_focus()
        self.key(Qt.Key_Return, self.win.albums)
        self.loaded()
        self.key(Qt.Key_Return, self.table)  # Enter öffnet, noch einmal Enter spielt
        self.wait(self.playing)
        self.assertEqual(self.playing(), self.path("AK1200", "01 - Alpha.wav"))
        self.assertTrue(self.table.isVisible())
        self.assertTrue(self.win.library.album.heart.active)
        self.win.library.album.heart.click()
        self.wait(lambda: len(self.server.stars) == 1)
        self.wait(lambda: not self.win.library.album.heart.active)

    def tile_heart(self, view, row=0):
        rect = view.visualRect(view.model().index(row, 0))
        QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=albums.heart_rect(rect).center().toPoint())

    def test_artist_page_and_hearts(self):
        self.server.artists = {"ar-1": "Someone", "ar-2": "music"}
        self.start()
        self.wait(lambda: self.win.collection.ready and self.win.link._lists_ok)
        self.win.find.setText("musi")
        self.wait(lambda: self.win.results.artists.row.count() == 1)
        self.assertIs(self.win.pages.currentWidget(), self.win.results)
        row = self.win.results.artists.row
        QTest.mouseClick(row.viewport(), Qt.LeftButton, pos=row.visualRect(row.model().index(0, 0)).center())
        page = self.win.artist
        self.assertIs(self.win.pages.currentWidget(), page)
        self.assertEqual([page.view.item(i).data(albums.ALBUM).name for i in range(page.view.count())], ["Album1", "Album2"])
        page.heart.click()
        self.wait(lambda: self.server.artist_stars == ["ar-2"])
        self.wait(lambda: page.heart.active)
        self.tile_heart(page.view, 1)
        self.wait(lambda: self.server.stars == [self.server.dirs["Music/Album2"]])
        self.wait(lambda: self.win.is_loved(self.path("Music", "Album2")))
        self.assertIs(self.win.pages.currentWidget(), page)
        self.win.show_saved("artists")
        view = self.win.saved.views["artists"]
        self.wait(lambda: view.count() == 1)
        self.assertEqual(view.item(0).data(albums.ALBUM).path, self.path("Music"))
        self.tile_heart(view)
        self.wait(lambda: self.server.artist_stars == [])
        self.wait(lambda: view.count() == 0)
        self.win.top.back_btn.click()
        self.assertIs(self.win.pages.currentWidget(), page)
        self.win.top.back_btn.click()
        self.assertIs(self.win.pages.currentWidget(), self.win.results)
        self.assertEqual(self.win.find.text(), "musi")

    def test_artist_named_differently_in_tags(self):
        self.server.artists = {"ar-1": "Band"}  # so heißt er in den Tags, der Ordner heißt „Music“
        self.start()
        self.win.toggle_heart(self.path("Music"))
        self.wait(lambda: self.win.is_loved(self.path("Music")))
        self.assertEqual(self.server.artist_stars, ["ar-1"])
        self.win.close()
        self.open()
        self.wait(lambda: self.win.is_loved(self.path("Music")))

    def test_unknown_artist_is_told(self):
        self.start()
        self.win.toggle_heart(self.path("Music"))
        self.wait(lambda: self.warnings)
        self.assertIn("keinen Künstler", self.warnings[0])

    def test_old_favorites_become_hearts_once(self):
        self.server.artists = {"ar-1": "Music"}
        gonic.save_config(self.cfg)
        gone = self.path("USB-Stick")
        self.open(favorites=[self.path("Aaron"), self.path("Music"), self.path("zebra"), gone])
        self.wait(lambda: len(self.win.favorites) == 2)
        self.assertEqual(self.server.stars, [self.server.dirs["Aaron"]])
        self.assertEqual(self.server.artist_stars, ["ar-1"])
        self.assertEqual(self.win.favorites, [self.path("zebra"), gone])
        self.assertEqual(self.warnings, [])
        self.win.toggle_heart(self.path("Aaron"))
        self.wait(lambda: not self.server.stars)
        self.win.close()
        self.open()
        self.settle(300)
        self.assertEqual(self.server.stars, [])

    def test_play_button_on_cover_keeps_the_view(self):
        self.server.stars = [self.server.dirs["Aaron"], self.server.dirs["AK1200"]]
        self.start("Aaron")
        view = self.win.albums
        self.wait(lambda: view.count() == 2)
        self.win.show_saved("albums")
        self.wait(view.isVisible)
        row = {view.item(i).data(albums.ALBUM).path: i for i in (0, 1)}

        def press(path, event=QTest.mouseClick):
            rect = view.visualRect(view.model().index(row[path], 0))
            event(view.viewport(), Qt.LeftButton, pos=albums.button_rect(rect).center().toPoint())
        first, second = self.path("Aaron"), self.path("AK1200")
        press(first)
        self.wait(lambda: self.playing() and view.playing)
        self.assertEqual(os.path.dirname(self.playing()), first)
        self.assertEqual(view.playing_path, first)
        self.assertEqual(len(self.win.player.queue), 2)
        self.assertTrue(view.isVisible())
        press(first)
        self.wait(lambda: not view.playing)
        self.assertEqual(view.playing_path, first)
        press(second)
        self.wait(lambda: view.playing_path == second)
        self.assertEqual(self.playing(), self.path("AK1200", "01 - Alpha.wav"))
        press(second, QTest.mouseDClick)  # öffnet das Album nicht
        self.settle(100)
        self.assertTrue(view.isVisible())

    def test_album_order(self):
        tracks = [dict(title=t, track=n, disc=d) for t, n, d in
                  (("d", "1/9", "2"), ("c", "10", "1"), ("a", "2", "1"), ("b", "", "2"))]
        self.assertEqual("".join(t["title"] for t in models.album_order(tracks)), "acdb")

    def test_playlist_from_creation_to_deletion(self):
        self.start("Aaron")
        self.table.sortByColumn(TITLE_COL, Qt.DescendingOrder)
        self.table.selectAll()
        with mock.patch.object(window.QInputDialog, "getText", return_value=("Mix", True)):
            self.list_menu()["Zu Playlist hinzufügen (2 Dateien)/Neue Playlist …"].trigger()
            self.wait(lambda: "Mix" in self.side())
        self.assertIn("2 Titel zu „Mix“", self.win.foot.text())
        self.go("AK1200")
        self.table.select_only(1)
        self.list_menu(1)["Zu Playlist hinzufügen/Mix"].trigger()
        self.wait(lambda: len(self.server.lists["pl-1"][1]) == 3)
        self.settle(50)
        favs = self.win.lists
        self.assertEqual(self.side(), ["Playlists  ▾", "Mix"])
        favs.setCurrentIndex(favs.folders.index(1, 0))
        self.wait(lambda: self.win._playlist and not self.win._loader)
        expected = [self.BETA, self.ALPHA, "AK1200/01 - Alpha.wav"]  # eigene Reihenfolge, nicht sortiert
        self.assertEqual([os.path.relpath(t["path"], self.base).replace(os.sep, "/") for t in self.win._visible_tracks()],
                         expected)
        self.win.play_row(1)
        self.wait(lambda: self.current_is(self.ALPHA))
        self.assertEqual(len(self.server.queue["ids"]), 3)
        self.table.select_only(0)
        self.list_menu()["Aus Playlist entfernen"].trigger()
        self.wait(lambda: self.win.proxy.rowCount() == 2)
        self.assertEqual(self.server.lists["pl-1"][1], [self.server.id(p) for p in expected[1:]])
        self.assertEqual(self.playing(), self.path("Aaron", "01 - Alpha.wav"))
        self.go("Aaron")  # Ordner wieder sortiert wie vorher
        self.assertEqual([t["title"] for t in self.win._visible_tracks()], ["Beta", "Alpha"])
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            self.win._delete_playlist(self.win.link.playlists[0])
            self.wait(lambda: self.side() == [])

    def plus(self, row):
        self.click_list(self.table.plus_rect(self.win.proxy.index(row, TITLE_COL)).center())

    def click_list(self, pos):
        QTest.mouseClick(self.table.viewport(), Qt.LeftButton, pos=pos)

    def songs(self, key="pl-1"):
        return [self.server.songs[s] for s in self.server.lists[key][1]]

    def test_collecting_needs_one_click_per_title(self):
        self.server.lists.update({"pl-1": ["Mix", [], USER], "pl-2": ["Ruhig", [], USER]})
        self.start("Aaron")
        self.wait(lambda: "Mix" in self.side())
        self.win.top.collect_btn.click()
        self.assertTrue(self.win.collect.isVisible())
        self.assertIn("Mix", self.win.collect.pick.text())
        self.table.select_only(0)
        self.plus(1)
        self.assertTrue(self.table.collected(1))  # sofort, nicht erst nach der Antwort
        self.plus(0)
        self.wait(lambda: self.songs() == [self.BETA, self.ALPHA])
        self.wait(lambda: not self.win.link._changing)
        self.assertEqual(self.table.selected_rows(), [0])
        self.plus(1)
        self.wait(lambda: self.songs() == [self.ALPHA])
        self.wait(lambda: not self.win.link._changing)
        self.assertEqual([self.table.collected(r) for r in (0, 1)], [True, False])
        self.win.collect.menu.aboutToShow.emit()
        next(a for a in self.win.collect.menu.actions() if a.text() == "Ruhig").trigger()
        self.assertFalse(self.table.collected(0))
        self.table.selectAll()
        self.plus(0)  # mehrere markiert: alle
        self.wait(lambda: len(self.songs("pl-2")) == 2)
        self.settle(QApplication.doubleClickInterval() + 100)
        self.assertIsNone(self.playing())
        self.win.collect.close_btn.click()
        self.assertIsNone(self.table.collected)

    def test_failed_change_takes_mark_back(self):
        self.server.lists["pl-1"] = ["Mix", ["tr-999"], USER]  # Entfernen lehnt SePlayer hier ab
        self.server.lists["pl-1"][1].append(self.server.id(self.ALPHA))
        self.start("Aaron")
        self.wait(lambda: "Mix" in self.side())
        self.win._set_collect(True)
        self.assertTrue(self.table.collected(0))
        self.plus(0)
        self.assertFalse(self.table.collected(0))
        self.wait(lambda: self.warnings)
        self.assertTrue(self.table.collected(0))

    def test_plus_of_playing_title_stays_open(self):
        self.server.lists.update({"pl-1": ["Mix", [], USER], "pl-2": ["Ruhig", [], USER]})
        self.start("Aaron")
        self.wait(lambda: "Mix" in self.side())
        self.assertFalse(self.win.btn_add.isEnabled())
        self.win.play_row(0)
        self.wait(self.win.btn_add.isEnabled)
        self.win.btn_add.click()
        m = QApplication.activePopupWidget()
        for a in m.actions()[:2]:
            QTest.mouseClick(m, Qt.LeftButton, pos=m.actionGeometry(a).center())
            self.assertTrue(a.isChecked())
            self.assertTrue(m.isVisible())
        m.close()
        self.wait(lambda: self.songs("pl-1") == self.songs("pl-2") == [self.ALPHA])
        self.assertEqual(self.win.btn_add.name, "check")

    def test_playlists_fold(self):
        self.server.lists["pl-1"] = ["Mix", [], USER]
        self.start("Aaron")
        self.wait(lambda: self.side() == ["Playlists  ▾", "Mix"])
        lists = self.win.lists
        QTest.mouseClick(lists.viewport(), Qt.LeftButton, pos=lists.visualRect(lists.folders.index(0, 0)).center())
        self.assertEqual(self.side(), ["Playlists (1)  ▸"])
        self.win.close()
        self.open()
        self.wait(lambda: self.side() == ["Playlists (1)  ▸"])

    def test_whole_folder_to_playlist_and_failures_are_told(self):
        self.server.lists["pl-1"] = ["Mix", [], USER]
        self.start("Aaron")
        self.wait(lambda: "Mix" in self.side())
        pos = self.tree.visualRect(self.tree.currentIndex()).center()
        self.menu(self.tree, pos, lambda p: self.win._tree_menu(self.tree, p))["Zu Playlist hinzufügen/Mix"].trigger()
        self.wait(lambda: len(self.server.lists["pl-1"][1]) == 2)
        self.win._love(self.path("zebra"), True)  # kennt der Server nicht
        self.wait(lambda: self.warnings)
        self.assertIn("nicht als Album", self.warnings[0])
        self.assertEqual(self.server.stars, [])

    def test_late_playlist_does_not_replace_newer_choice(self):
        self.server.lists["pl-1"] = ["Mix", [self.server.id(self.ALPHA)], USER]
        self.start("Aaron")
        self.settle(200)
        self.server.delay = 0.15
        self.win.show_playlist("pl-1")
        self.go("AK1200")
        self.settle(900)
        self.assertIsNone(self.win._playlist)
        self.assertEqual(len(self.win.model.tracks), 2)

    def test_without_server_nothing_is_shown(self):
        self.open("Aaron")
        self.assertEqual(self.side(), [])
        self.assertFalse(any("Playlist" in t or "Lieblings" in t for t in self.list_menu()))

    def test_saving_settings_starts_sync_and_says_so(self):
        self.open("Aaron")
        self.assertIsNone(self.win.link.sync)

        def fill(dialog):
            g = dialog.gonic
            g.enabled.setChecked(True)
            for field, text in ((g.url, self.server.url), (g.user, USER), (g.password, PASSWORD), (g.music_dir, self.base)):
                field.setText(text)
            dialog._save()
            return dialog.result()
        with mock.patch.object(dialogs.PreferencesDialog, "exec", fill):
            self.win._open_preferences()
        self.assertIn("eingeschaltet", self.win.foot.text())
        self.win.play_row(0)
        self.wait(lambda: self.server.queue)
        self.wait(lambda: "Zuletzt gemeldet" in self.win.link.sync.status())

    def test_hearts_do_not_wait_for_many_ratings(self):
        files = [self.path(*p.split("/")) for p in self.server.songs.values()]
        self.cfg["ratings"] = dict.fromkeys(files, 4)
        self.server.stars = [self.server.dirs["Aaron"]]
        done, set_rating = [], gonic.Client.set_rating

        def slow(client, song, stars):
            time.sleep(0.4)
            done.append(len(self.win.link.albums) if hasattr(self, "win") else 0)
            set_rating(client, song, stars)
        with mock.patch.object(gonic.Client, "set_rating", slow):
            self.start("Aaron")
            self.wait(lambda: self.win.link.albums, msg="auf die Herzen")
            self.assertLess(len(done), 4)
            self.wait(lambda: len(self.server.ratings) == len(files), msg="auf die Sterne")

    def test_hearts_that_cannot_be_loaded_are_no_missing_hearts(self):
        self.server.stars = [self.server.dirs["Aaron"]]
        problem = gonic.GonicError("offline", "Der Server ist nicht erreichbar.")
        with mock.patch.object(gonic.Shelf, "hearts", side_effect=problem):
            self.start("Aaron")
            self.win.show_home()
            self.wait(lambda: "nicht erreichbar" in self.win.link.lists_note)
            self.assertIn("nicht erreichbar", self.win.home.loved.hint.text())
        with mock.patch.object(gonic.Shelf, "playlists", side_effect=problem):  # die Herzen kommen trotzdem
            self.win.link.refresh_lists(now=True)
            self.wait(lambda: self.win.link.albums)
        self.win.link._on_tick()
        self.win.link.refresh_lists(now=True)
        self.wait(lambda: not self.win.link.lists_note)

    def test_heard_elsewhere(self):
        self.server.recent = ["Music/Album1", "AK1200"]
        self.start("Aaron", **statelib.DEFAULT_STATE, recent_folders=[self.path("Aaron")])

        def shown():
            return [os.path.relpath(p, self.base).replace(os.sep, "/") for p in self.win.state["recent_folders"]]
        self.wait(lambda: shown() == ["Aaron", "Music/Album1", "AK1200"], msg="beim ersten Mal")
        self.server.recent = ["Music/Album2", "AK1200", "Music/Album1"]
        self.win.link.refresh_lists(now=True)
        self.wait(lambda: shown() == ["Music/Album2", "AK1200", "Aaron", "Music/Album1"], msg="bei neu Gehörtem")
        self.win.play_row(0)
        self.wait(lambda: shown()[0] == "Aaron")
        self.server.recent = ["Aaron", *self.server.recent]
        self.win.link.refresh_lists(now=True)
        self.settle(300)
        self.assertEqual(shown(), ["Aaron", "Music/Album2", "AK1200", "Music/Album1"])

    def test_ratings_reach_server(self):
        self.start("Aaron")
        self.win._rate_row(0, 4)
        self.wait(lambda: self.server.ratings == {self.server.id(self.ALPHA): 4})
        self.win.table.selectAll()
        self.win.rate_selection(3)
        self.wait(lambda: self.server.ratings == {self.server.id(self.ALPHA): 3, self.server.id(self.BETA): 3})
        self.server.ratings = {self.server.id(self.BETA): 5}  # am Handy geändert

        def use(dialog):
            g = dialog.gonic
            g.upload.click()
            self.assertIn("abbrechen", g.upload.text())
            self.wait(lambda: "Fertig" in g.result.text())
            self.assertEqual(g.upload.text(), g.UPLOAD)
            g.url.setText("http://anders")
            g.upload.click()
            self.assertIn("zuerst", g.result.text())
            return 0
        with mock.patch.object(dialogs.PreferencesDialog, "exec", use):
            self.win._open_preferences()
        self.assertEqual(self.server.ratings, {self.server.id(self.ALPHA): 3, self.server.id(self.BETA): 5})
        self.assertIn("1 Titel: am Server andere Sterne", self.win.foot.text())

    def test_settings(self):
        def dialog(cfg):
            d = dialogs.PreferencesDialog(None, True, True, True, cfg)
            self.addCleanup(d.deleteLater)
            return d.gonic
        g = dialog({})
        self.assertFalse(g.enabled.isChecked())
        self.assertFalse(g.changed())
        g.enabled.setChecked(True)
        self.assertIn("Adresse", g.problem())
        g.url.setText(self.server.url.removeprefix("http://") + "/")
        g.user.setText(USER)
        self.assertIn("Passwort", g.problem())
        g.password.setText("falsch")
        g.music_dir.setText(self.base)
        g.test.click()
        self.wait(lambda: "Passwort stimmen nicht" in g.result.text())
        g.password.setText(PASSWORD)
        g.test.click()
        self.wait(lambda: "3 von 3" in g.result.text())
        self.assertIn("Speichern", g.result.text())
        cfg = g.config({"own_bookmarks": ["tr-1"]})
        self.assertNotIn("own_bookmarks", cfg)  # galt für einen anderen Server
        self.assertNotIn(PASSWORD, str(cfg))
        self.assertTrue(gonic.is_ready(cfg))
        again = dialog(cfg)
        self.assertFalse(again.changed())
        self.assertEqual(again.problem(), "")
        self.assertEqual(again.password.text(), "")


class TestCheck(QtCase):
    """Prüfleiste, Ampel im Baum, Cover.jpg und die Seite „Prüfen“."""

    def setUp(self):
        super().setUp()
        self.album = self.path("Music", "Album1")
        p = mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes)
        self.question = p.start()
        self.addCleanup(p.stop)

    def bar(self):
        return self.win.library.check

    def hint(self, kind, right=False):
        """Einen Hinweis in der Leiste anklicken; liefert das Menü, falls eines aufgeht."""
        n = next(i for i, f in enumerate(self.bar().result.findings) if f.kind == kind)
        if right:
            self.bar().text.linkHovered.emit(str(n))
            self.bar().text.customContextMenuRequested.emit(QPoint(1, 1))
        else:
            self.bar().text.linkActivated.emit(str(n))
        self.settle(5)
        return QApplication.activePopupWidget()

    def click(self, menu, text):
        action = next(a for a in menu.actions() if text in a.text())
        QTest.mouseClick(menu, Qt.LeftButton, Qt.NoModifier, menu.actionGeometry(action).center())
        self.settle(5)

    def checked(self):
        bar = self.bar()
        self.wait(lambda: bar.isVisible() and bar.result and self.win.checks._job is None
                  and not self.win._check_timer.isActive(), msg="beim Prüfen")
        return [f.kind for f in bar.result.findings]

    def image(self, name, w=1400, h=1400):
        from PySide6.QtGui import QColor, QImage
        image = QImage(w, h, QImage.Format_RGB32)
        image.fill(QColor("teal"))
        path = os.path.join(self.album, name)
        self.assertTrue(image.save(path))
        return path

    def test_dot_asks_and_kind_is_chosen_in_menu(self):
        gonic.save_config({"enabled": False, "music_dir": self.base})
        self.open("Aaron")
        self.win.nav.buttons["check"].click()
        self.wait(lambda: self.win.checks.ready, msg="beim Durchsehen")
        page = self.win.check
        view, count = page.list, page.list.model().rowCount()
        path = view.model().rows[0].path

        def dot(text):
            row = next(n for n, r in enumerate(view.model().rows) if r.path == path)
            box = view.visualRect(view.model().index(row, 0))
            QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=QPoint(box.x() + 21, box.center().y()))
            menu = self.app.activePopupWidget()
            next(a for a in menu.actions() if a.text() == text).trigger()
            menu.close()
        dot("Muss ich noch machen (rot)")
        self.assertEqual(self.win.marks.get(path), "todo")
        self.assertEqual(view.model().rowCount(), count)  # bleibt stehen
        dot("Album ist fertig (grün)")
        self.assertEqual(self.win.marks.get(path), "ok")
        self.assertNotIn(path, [r.path for r in view.model().rows])
        page.kinds["cover"].trigger()
        self.assertTrue(page.pick.text().startswith("Zeigt: Cover ("), page.pick.text())

    def test_bar_shows_findings_and_selects_tracks(self):
        taglib.write_rating(os.path.join(self.album, "02 - Beta.wav"), 4)
        self.open("Music", "Album1")
        self.assertIn("sterne", self.checked())
        self.click(self.hint("sterne", right=True), "Titel in der Liste")
        self.assertEqual([t["filename"] for t in self.win.selected_tracks()], ["01 - Alpha.wav"])

    def test_bar_follows_edits(self):
        self.open("Music", "Album1")
        self.checked()
        for t in self.win.model.tracks:
            self.win.model.write_fields(t, {"album": "Hallo"})
        self.wait(lambda: not any("ohne Album" in f.text for f in self.bar().result.findings), msg="nach dem Ändern")

    def test_click_on_the_dot_marks_without_loading(self):
        self.open("Aaron")
        self.tree.select_path(self.path("Music"))
        self.go("Music", "Album1")
        self.checked()
        self.win.marks.set_albums([self.album, self.path("Music", "Album2")])
        index = self.tree.currentIndex().siblingAtRow(self.tree.currentIndex().row() + 1)
        path = index.data(PATH)
        dot = QPoint(self.tree.viewport().width() - 10, self.tree.visualRect(index).center().y())
        seen = []
        for _ in range(3):
            QTest.mouseClick(self.tree.viewport(), Qt.LeftButton, Qt.NoModifier, dot)
            self.settle(300)
            seen.append(self.win.marks.get(path))
        self.assertEqual(seen, ["ok", "todo", None])
        self.assertEqual(self.win._folder, self.album)

    def test_shortcut_marks_the_open_album(self):
        self.open("Music", "Album1")
        self.checked()
        self.win._mark_shown("ok")
        self.assertTrue(self.bar().good.isChecked())
        self.assertEqual(self.win.marks.get(self.album), "ok")
        self.win._mark_shown("ok")
        self.assertIsNone(self.win.marks.get(self.album))

    def test_numbers_from_file_names(self):
        path = os.path.join(self.album, "02 - Beta.wav")
        taglib.write_metadata(path, {"track": ""})
        self.open("Music", "Album1")
        self.assertIn("nummer", self.checked())
        self.hint("nummer")
        self.assertEqual(taglib.read_metadata(path)["track"], "02")
        self.question.assert_called_once()

    def test_dj_tags_from_old_comments_and_the_button_reach_the_file(self):
        path = os.path.join(self.album, "01 - Alpha.wav")
        taglib.write_metadata(path, {"comment": "Breakcore All"})
        self.open("Music", "Album1")
        self.checked()
        self.assertEqual(taglib.read_metadata(path)["djtags"], "")
        self.hint("dj")
        self.assertEqual(taglib.read_metadata(path)["djtags"], djtags.effective("", "Breakcore All"))
        self.assertEqual(taglib.read_metadata(path)["comment"], "Breakcore All")
        track = next(t for t in self.win.model.tracks if t["path"] == path)
        self.win._change_dj([track], lambda tags: djtags.add(tags, "Breakcore/New"))
        self.assertIn("Breakcore/New", taglib.read_metadata(path)["djtags"])

    def test_cover_is_made_embedded_and_old_one_trashed(self):
        self.image("Cover.jpg", 300, 300)
        self.image("front.png")
        self.open("Music", "Album1")
        self.assertIn("cover", self.checked())
        self.assertNotIn("Cover&nbsp;passt", self.bar().text.text())
        trashed = []

        def trash(path):
            trashed.append(os.path.basename(path))
            os.remove(path)
            return True

        def run(dialog):
            self.assertEqual(dialog.list.count(), 2)
            dialog.make()
            return dialog.result()

        with mock.patch.object(covermaker.CoverDialog, "exec", run), \
                mock.patch.object(covermaker.QFile, "moveToTrash", side_effect=trash):
            self.hint("cover")
        self.assertEqual(trashed, ["Cover.jpg", "front.png"])
        cover = check.read_cover_file(self.album)
        self.assertEqual((cover["name"], cover["side"], check.cover_problem(cover)), ("Cover.jpg", (500, 500), ""))
        with open(os.path.join(self.album, "Cover.jpg"), "rb") as fh:
            self.assertEqual(taglib.read_cover(os.path.join(self.album, "01 - Alpha.wav")), fh.read())
        self.settle(400)
        self.assertNotIn("cover", self.checked())
        self.assertIn("Cover&nbsp;passt", self.bar().text.text())
        self.assertFalse([n for n in os.listdir(self.album) if n.endswith(".neu")])

    def test_click_on_loose_files_trashes_the_ticked_ones(self):
        self.image("alt.jpg")
        self.image("behalten.jpg")
        self.open("Music", "Album1")
        self.assertIn("dateien", self.checked())
        trashed = []

        def run(dialog):
            self.assertEqual(len(dialog.chosen()), 2)
            dialog.list.item(1).setCheckState(Qt.Unchecked)
            return True

        n = next(i for i, f in enumerate(self.bar().result.findings) if f.kind == "dateien")
        self.assertIn(f"href='{n}'", self.bar().text.text())
        with mock.patch.object(covermaker.TrashDialog, "exec", run), \
                mock.patch.object(covermaker.QFile, "moveToTrash",
                                  side_effect=lambda p: (trashed.append(p), os.remove(p), True)[-1]):
            self.bar().text.linkActivated.emit(str(n))
        self.assertEqual(trashed, [os.path.join(self.album, "alt.jpg")])
        self.assertTrue(os.path.exists(os.path.join(self.album, "behalten.jpg")))

    def test_cover_from_the_net(self):
        def png(side):
            raw = QBuffer()
            raw.open(QIODevice.WriteOnly)
            QImage(side, side, QImage.Format_RGB32).save(raw, "PNG")
            return bytes(raw.data())
        fake = FakeMusicBrainz().start(self)
        web = "https://i.discogs.com/"
        fake.pressings = {"g1": [pressing("p1", "g1", "Album1", "Band", [("Alpha", 1)])]}
        fake.fronts, fake.images = {"g1": png(1200)}, {web + "a.jpg": png(600), web + "b.jpg": png(500)}
        row = lambda i, title, url, kind="release", **more: {"id": i, "type": kind, "title": title, "cover_image": web + url, "year": "1999", **more}
        fake.found = [row(1, "Band - Album1", "a.jpg", "master", master_id=1), row(2, "Band - Album1", "b.jpg", master_id=1),
                      row(3, "Band - Ganz anders", "b.jpg")]
        self.image("Cover.jpg", 300, 300)
        files = [os.path.join(self.album, n) for n in ("01 - Alpha.wav", "02 - Beta.wav")]
        for f in files:
            taglib.write_metadata(f, {"album": "Album1"})
        dialog = covermaker.CoverDialog(None, self.album, files, contextlib.nullcontext, "Album1", "abc")
        self.addCleanup(dialog.deleteLater)
        self.assertEqual((fake.calls, fake.discogs_calls), ([], []))   # erst auf Klick
        dialog.show()
        QTest.mouseClick(dialog.search, Qt.LeftButton)
        self.wait(lambda: "gefunden" in dialog.hint.text(), msg="auf die Bilder")
        self.assertEqual([dialog.list.item(n).text().split("\n")[0] for n in range(dialog.list.count())],
                         ["MusicBrainz", "Discogs · 1999", "Cover.jpg"])
        self.assertEqual((dialog.list.currentRow(), dialog.hint.text()[:18]), (0, "2 Bilder gefunden,"))
        dialog.trash.setChecked(False)
        with mock.patch.object(covermaker.QFile, "moveToTrash", side_effect=lambda p: (os.remove(p), True)[-1]):
            dialog.make()
        self.assertEqual(check.read_cover_file(self.album)["side"], (500, 500))
        fake.pressings, fake.found = {}, []
        again = covermaker.CoverDialog(None, self.album, files, contextlib.nullcontext, "Album1")
        self.addCleanup(again.deleteLater)
        again.search.click()
        self.wait(lambda: "Kein Bild" in again.hint.text(), msg="auf nichts")
        self.assertTrue(again.search.isEnabled())
        fake.busy = 99
        with mock.patch.object(covermaker.online.MusicBrainz, "waits", (0,)):
            again.search.click()
            self.wait(lambda: "Kein Bild gefunden. MusicBrainz" in again.hint.text(), msg="auf die Störung")

    def test_shrink_keeps_wide_covers_and_size_limit(self):
        import random
        from PySide6.QtGui import QImage
        noise = QImage(random.Random(1).randbytes(700 * 700 * 4), 700, 700, QImage.Format_RGB32)
        self.assertEqual(check.jpeg_size(covermaker.shrink(noise)), (500, 500))
        wide = covermaker.shrink(noise.scaled(1000, 500))
        self.assertEqual(check.jpeg_size(wide), (500, 250))

    def test_page_lists_albums_and_opens_them(self):
        self.open("Aaron")
        with mock.patch.object(self.win, "_check_root", return_value=self.base):
            self.win.nav.buttons["check"].click()
            self.wait(lambda: self.win.checks.ready, msg="beim Durchsehen")
        page = self.win.check
        self.assertEqual(page.list.model().rowCount(), 4)
        self.win._mark(self.album, "ok")
        self.assertEqual(page.list.model().rowCount(), 3)
        page.states["broken"].click()
        self.assertEqual([r.path for r in page.list.model().rows], [self.album])
        page.list.opened.emit(self.album)
        self.loaded()
        self.assertEqual(self.win._folder, self.album)
        self.win.go_back()
        self.assertIs(self.win.pages.currentWidget(), page)

    def test_old_stars_are_confirmed_from_the_menu_or_by_green(self):
        path = os.path.join(self.album, "01 - Alpha.wav")
        with mock.patch.object(taglib.time, "strftime", return_value="2020-01-01"):
            taglib.write_rating(path, 4)
        taglib.write_rating(path, 4, confirm=False)
        self.assertEqual(taglib.read_metadata(path)["rated"], "2020-01-01")
        self.open("Music", "Album1")
        self.assertIn("alt", self.checked())
        self.win._mark(self.album, "ok")
        self.settle(100)
        self.assertNotIn("alt", self.checked())
        self.win._mark(self.album, None)
        self.settle(100)
        self.assertIn("alt", self.checked())
        self.click(self.hint("alt"), "bestätigen")
        self.assertEqual(taglib.read_metadata(path)["rated"], time.strftime("%Y-%m-%d"))
        self.assertEqual(taglib.read_metadata(path)["rating"], 4)
        self.settle(400)
        self.assertNotIn("alt", self.checked())
        taglib.write_rating(path, 0)
        self.assertEqual(taglib.read_metadata(path)["rated"], "")

    def test_points_in_bar_and_list(self):
        for n in ("01 - Alpha", "02 - Beta"):
            taglib.write_rating(os.path.join(self.album, n + ".wav"), 5)
        self.open("Music", "Album1")
        self.checked()
        points = self.bar().score.points
        self.assertEqual(points, self.bar().result.score[0])
        self.assertIn("✓ Sterne: 20 von 20", self.bar().score.toolTip())
        with mock.patch.object(self.win, "_check_root", return_value=self.base):
            self.win.nav.buttons["check"].click()
            self.wait(lambda: self.win.checks.ready, msg="beim Durchsehen")
        page = self.win.check
        page.order.menu().actions()[1].trigger()
        self.assertEqual(page.list.model().rows[0].path, self.album)
        page.order.menu().actions()[2].trigger()
        self.assertEqual(page.list.model().rows[-1].path, self.album)
        self.assertIn("im Schnitt", page.status.text())

    def test_loose_tracks_have_their_own_tab(self):
        gonic.save_config({"enabled": False, "music_dir": self.base})
        loose = self.path("Music", "Lose.wav")
        shutil.copy(self.path("Aaron", "01 - Alpha.wav"), loose)
        self.open("Music")
        self.assertNotIn("cover", self.checked())
        self.assertTrue(self.bar().result.loose)
        self.wait(lambda: self.win.library.album.isVisible(), msg="auf den Kopf des Künstlers")
        self.win.nav.buttons["check"].click()
        self.wait(lambda: self.win.checks.ready, msg="beim Durchsehen")
        page, music = self.win.check, self.path("Music")
        shown = lambda: [r.path for r in page.list.model().rows]
        self.assertNotIn(music, shown())
        self.assertIn("1 Ordner mit Einzeltiteln", page.status.text())
        page.states["loose"].click()
        self.assertEqual(shown(), [music])
        text, change = self.win._loose_entry(self.album)
        self.assertEqual(text, "Als Einzeltitel prüfen")
        change()
        self.wait(lambda: self.album in shown(), msg="beim Umstellen")
        self.win._loose_entry(self.album)[1]()
        self.wait(lambda: shown() == [music], msg="beim Zurückstellen")

    def test_folder_of_single_tracks(self):
        """Ein Künstler, von dem nur ein paar einzelne Titel da sind."""
        from PySide6.QtGui import QColor, QImage
        from seplayer import songs
        gonic.save_config({"enabled": False, "music_dir": self.base})
        folder = self.path("Solo")
        os.makedirs(folder)
        files = [os.path.join(folder, n + ".wav") for n in ("Solo - Eins", "Solo - Zwei", "Solo - Drei")]
        for f, title in zip(files, ("Eins", "zwei", "Drei")):
            shutil.copy(self.path("Aaron", "01 - Alpha.wav"), f)
            taglib.write_metadata(f, {"artist": "Solo", "title": title, "album": "", "track": ""})
        image = QImage(80, 80, QImage.Format_RGB32)
        image.fill(QColor("teal"))
        image.save(self.path("Cover_Default.jpg"))
        self.open("Solo")
        kinds, head = self.checked(), self.win.library.album
        self.assertFalse({"cover", "nummer", "name", "dateien"} & set(kinds))
        self.assertTrue(self.bar().result.single)
        self.assertTrue(head.isVisible())
        self.assertEqual(head.online.text(), "Online nachschlagen")
        menu = self.hint("bild")
        next(a for a in menu.actions() if a.text().startswith("Standardbild")).trigger()
        menu.close()
        self.settle(400)
        self.assertNotIn("bild", self.checked())
        self.assertTrue(os.path.exists(os.path.join(folder, "Cover_Default.jpg")))
        self.wait(lambda: head.cover.info, msg="auf das Standardbild")
        with mock.patch.object(window.SpellingDialog, "exec", lambda d: 1):
            self.hint("klein")
        self.assertEqual(taglib.read_metadata(files[1])["title"], "Zwei")
        asked = []

        def look_up(track, services, owner):
            asked.append(track["title"])
            self.assertEqual(owner, "Solo")
            if track["title"] == "Drei":
                return [songs.Hit("MusicBrainz", "Hits", "Star", "https://example.org", "1990", "Album", original=True)], ""
            if track["title"] == "Zwei" and asked.count("Zwei") == 1:
                return [], "überlastet"
            return ([songs.Hit("MusicBrainz", "Platte", "Solo", "https://example.org", "1999", "Album"),
                     songs.Hit("MusicBrainz", "Album1", "Solo", "https://example.org", "2001", "Album")] if track["title"] == "Eins" else [], "")

        def run(dialog):
            self.wait(lambda: "Gefunden" in dialog.status.text(), msg="auf die Antwort")
            top = next(t for t in dialog.tops if "Eins" in t.text(0))
            self.assertEqual((top.child(0).text(4), top.child(1).text(4)), ("", "hast du"))
            self.assertFalse(dialog.ok.isEnabled())
            top.child(1).setCheckState(0, Qt.Checked)
            top.child(0).setCheckState(0, Qt.Checked)     # nur eine Platte je Titel
            self.assertEqual(top.child(1).checkState(0), Qt.Unchecked)
            self.assertIn("1 von 3", dialog.status.text())
            shown = lambda: [(p.text(0), p.isExpanded()) for p in dialog.parts if not p.isHidden()]
            self.assertEqual(shown(), [("Gefunden  (1)", True), ("Nur das Original eines anderen gefunden, nicht deine Fassung  (1)", False),
                                       ("Keine Antwort bekommen  (1)", False)])
            self.assertEqual(dialog.parts[1].child(0).child(0).text(4), "Original von Star")
            dialog.tree.setCurrentItem(top.child(0))
            self.assertRegex(dialog.writes.text(), "^Würde eintragen:  Album „Platte“.*  ·  Jahr „1999“")
            dialog.retry.click()                          # nur die ohne Antwort
            self.wait(lambda: "Gefunden" in dialog.status.text(), msg="auf die zweite Antwort")
            self.assertEqual((shown()[-1][0], dialog.retry.isHidden()), ("Nicht gefunden  (1)", True))
            self.assertEqual(top.child(0).checkState(0), Qt.Checked)
            return 1
        self.wait(lambda: self.win.collection.ready, msg="auf die Sammlung")
        with mock.patch.object(songs, "look_up", look_up), mock.patch.object(window.SongsDialog, "exec", run):
            head.online.click()
        self.assertEqual(sorted(asked), ["Drei", "Eins", "Zwei", "Zwei"])
        meta = taglib.read_metadata(files[0])
        self.assertEqual((meta["album"], meta["year"], meta["track"]), ("Platte", "1999", ""))

    def test_short_numbers_of_the_whole_collection(self):
        gonic.save_config({"enabled": False, "music_dir": self.base})
        raw = lambda p: str(taglib.MutagenFile(p).tags.getall("TRCK")[0].text[0])
        files = [self.path(*d, n + ".wav") for d in (("Aaron",), ("Music", "Album1")) for n in ("01 - Alpha", "02 - Beta")]
        from mutagen.id3 import TRCK
        for n, f in enumerate(files):
            audio = taglib.MutagenFile(f)
            audio.tags.setall("TRCK", [TRCK(encoding=3, text=[f"{n % 2 + 1}/2"])])
            audio.save()
        self.open("Music", "Album1")
        self.assertIn("nummer", self.checked())
        self.hint("nummer")                       # ein Klick richtet das offene Album
        self.assertEqual([raw(f) for f in files], ["1/2", "2/2", "01/2", "02/2"])
        self.assertEqual(self.win.model.tracks[0]["track"], "01")
        page = self.win.check
        self.win.nav.buttons["check"].click()
        self.wait(lambda: self.win.checks.ready and not self.win.checks.scanning, msg="beim Durchsehen")
        self.assertTrue(page.numbers.isVisible())
        page.numbers_go.click()
        self.assertIn("Sicherung", self.question.call_args[0][2])
        self.wait(lambda: not self.win.padder.running and not self.win.checks.scanning, msg="beim Schreiben")
        self.assertEqual([raw(f) for f in files], ["01/2", "02/2", "01/2", "02/2"])
        self.wait(lambda: not self.win.checks.scanning and not any(f.fix for r in self.win.checks.results.values() for f in r.findings
                  if r.path in (self.path("Aaron"), self.album)), msg="beim Nachsehen")

    def test_second_scan_reads_nothing_again(self):
        self.open("Aaron")
        self.win.checks.refresh(self.base)
        self.wait(lambda: self.win.checks.ready)
        from seplayer_qt.checkindex import CheckIndex
        other = CheckIndex()
        other.look(self.album)
        self.wait(lambda: other._job is None)
        with mock.patch.object(check, "read") as read:
            other.refresh(self.base)
            self.wait(lambda: other.ready)
            read.assert_not_called()
        self.assertEqual(len(other.results), 4)

    def test_album_page_and_library_both_show_the_check(self):
        self.image("cover.jpg", 2000, 2000)
        self.open("Aaron")
        self.win.show_album(self.album)
        self.loaded()
        self.assertIn("cover", self.checked())
        badge = self.win.library.album.badge
        self.assertTrue(badge.isVisible())
        self.assertIn("2000×2000", badge.toolTip())
        self.win.library.album.folder.click()
        self.assertIn("cover", self.checked())
        self.assertFalse(self.win._album)
        head = self.win.library.album
        self.assertEqual((head.isVisible(), self.win.library.folders.isVisible(), head.folder.isVisible()), (True, True, False))
        self.wait(badge.isVisible)

    def test_folder_above_albums_has_no_check(self):
        self.open("Music", "Album1")
        self.checked()
        self.win.show_folder(self.path("Music"), True)
        self.loaded()
        self.settle(400)
        self.assertFalse(self.bar().isVisible())
        self.assertFalse(self.win.library.album.isVisible())

    def test_properties_say_whether_the_cover_fits(self):
        path = os.path.join(self.album, "01 - Alpha.wav")
        with open(self.image("big.jpg", 700, 700), "rb") as fh:
            taglib.write_cover(path, fh.read(), "image/jpeg")
        self.open("Music", "Album1")
        self.checked()
        track = next(t for t in self.win.model.tracks if t["path"] == path)
        dialog = dialogs.PropertiesDialog(self.win, [track], self.win.player.release_file, lambda t: None,
                                          self.win._cover_changed, None, lambda: self.win._make_cover(self.album))
        self.addCleanup(dialog.deleteLater)
        self.assertIn("700×700", dialog.cover_check.text())
        with mock.patch.object(covermaker.CoverDialog, "exec", lambda d: (d.make(), d.result())[1]):
            dialog._make_cover()
        self.assertEqual(dialog.cover_check.text(), "✓ Größe passt")

    def test_names_and_adverts_from_the_menu(self):
        path = os.path.join(self.album, "01 - Alpha.wav")
        taglib.write_metadata(path, {"comment": "Visit https://band.bandcamp.com"})
        self.open("Music", "Album1")
        self.checked()
        self.hint("kommentar")
        self.assertEqual(taglib.read_metadata(path)["comment"], "")
        with mock.patch.object(dialogs.OrganizeDialog, "exec", lambda d: d.rename()):
            self.hint("name")
        self.loaded()
        self.assertEqual(sorted(os.listdir(self.album)), ["01 - Band - Alpha.wav", "02 - Band - Beta.wav"])

    def test_cover_dialog_prefers_the_chosen_cover(self):
        self.image("anderes.jpg", 3000, 3000)
        self.image("cover.jpg", 2000, 2000)
        self.assertEqual([s[0] for s in covermaker.sources(self.album, [])], ["cover.jpg", "anderes.jpg"])

    def test_hint_can_be_overruled(self):
        self.open("Music", "Album1")
        self.checked()
        before = self.bar().score.points
        self.click(self.hint("sterne"), "Passt so")
        self.settle(100)
        self.assertNotIn("sterne", self.checked())
        self.assertEqual(self.bar().score.points, before + 20)
        self.assertIn("Sterne:&nbsp;passt&nbsp;so", self.bar().text.text())
        self.win._mark(self.album, "ok")  # eine Markierung ändert daran nichts
        self.win._mark(self.album, None)
        self.assertEqual(marks.Marks().fine(self.album), ("sterne",))
        self.bar().text.linkActivated.emit("fine:sterne")
        self.settle(100)
        self.assertIn("sterne", self.checked())

    def test_stars_and_genre_from_the_hint(self):
        self.open("Music", "Album1")
        self.checked()
        self.click(self.hint("sterne"), "★★★★")
        self.assertNotIn("sterne", self.checked())
        menu = self.hint("genre")
        sub = next(a for a in menu.actions() if a.text() == "Braindance").menu()
        next(a for a in sub.actions() if a.text() == "Glitch").trigger()
        menu.close()
        self.settle(400)
        self.assertNotIn("genre", self.checked())
        for n in ("01 - Alpha", "02 - Beta"):
            self.assertEqual(taglib.read_metadata(os.path.join(self.album, n + ".wav"))["genre"], "Braindance, Glitch")

    def test_missing_tags_open_the_properties(self):
        self.open("Music", "Album1")
        self.checked()
        shown = []
        with mock.patch.object(dialogs.PropertiesDialog, "exec", lambda dialog: shown.append(len(dialog.tracks))):
            self.hint("tags")
        self.assertEqual(shown, [2])

    def test_bar_can_be_switched_off(self):
        self.open("Music", "Album1")
        self.checked()
        self.win.act_check.trigger()
        self.assertFalse(self.bar().isVisible())
        self.win.act_check.trigger()
        self.checked()


@unittest.skipUnless(HAVE_QT and sys.platform == "win32", "nur Windows")
class TestTray(QtCase):
    def test_click_pauses_and_plays(self):
        from PySide6.QtWidgets import QSystemTrayIcon
        with mock.patch.dict(os.environ), mock.patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=True):
            os.environ.pop("SEPLAYER_NO_TRAY")
            win = self.open("Aaron")
        with mock.patch.object(win, "toggle_play") as play:
            win.tray.activated.emit(QSystemTrayIcon.Trigger)
            play.assert_called_once()

    def test_new_exe_is_shown_but_the_users_choice_stays(self):
        import winreg
        from seplayer_qt.trayicon import show_in_taskbar
        key = r"Software\SePlayerTest%d" % os.getpid()
        entry = winreg.CreateKey(winreg.HKEY_CURRENT_USER, key + r"\1")
        self.addCleanup(winreg.DeleteKey, winreg.HKEY_CURRENT_USER, key)
        self.addCleanup(winreg.DeleteKey, winreg.HKEY_CURRENT_USER, key + r"\1")
        self.addCleanup(entry.Close)
        winreg.SetValueEx(entry, "ExecutablePath", 0, winreg.REG_SZ, r"C:\X\SePlayer.exe")
        self.assertFalse(show_in_taskbar(r"C:\X\Neu.exe", key))
        self.assertTrue(show_in_taskbar(r"c:\x\seplayer.exe", key))
        self.assertEqual(winreg.QueryValueEx(entry, "IsPromoted")[0], 1)
        winreg.SetValueEx(entry, "IsPromoted", 0, winreg.REG_DWORD, 0)
        self.assertTrue(show_in_taskbar(r"C:\X\SePlayer.exe", key))
        self.assertEqual(winreg.QueryValueEx(entry, "IsPromoted")[0], 0)


if __name__ == "__main__":
    unittest.main()
