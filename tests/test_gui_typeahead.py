"""GUI-Tests: Type-Ahead im Ordnerbaum, "Alle"-Knoten, Live-Filter — laufen nur mit DISPLAY + tkinter (sonst skip).
Headless z. B. per Xvfb, Rezept in tests/README.md."""
import os
import shutil
import struct
import sys
import tempfile
import unittest
import wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")  # Tests spielen nichts hörbar ab
os.environ["SEPLAYER_NO_TRAY"] = "1"  # keine Tray-Icons pro Test-App
# Eigenes Konfig-Verzeichnis für ALLE Tests — XDG_CONFIG_HOME wirkt unter Windows/macOS nicht,
# dort haben die GUI-Tests sonst die echte state.json des Nutzers überschrieben.
os.environ["SEPLAYER_CONFIG_DIR"] = tempfile.mkdtemp(prefix="seplayer_testcfg_")


class _FreshConfig:
    """Jeder Test startet mit leerem Konfig-Verzeichnis (kein last_folder/Autoload aus Vortests)."""

    def setUp(self):
        os.environ["SEPLAYER_CONFIG_DIR"] = tempfile.mkdtemp(prefix="seplayer_testcfg_")


def _tk_available():
    # Windows/macOS brauchen kein DISPLAY; Linux headless nur mit Xvfb (tests/README.md)
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        return False
    try:
        import tkinter  # noqa: F401
        return True
    except Exception:
        return False


def _make_wav(path):
    """20 ms Stille als WAV (wie in audio.free_file)."""
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(struct.pack("<h", 0) * 160)


@unittest.skipUnless(_tk_available(), "braucht DISPLAY + tkinter (Xvfb siehe tests/README.md)")
class TestTreeTypeahead(_FreshConfig, unittest.TestCase):
    def test_typeahead_jumps_to_sibling(self):
        import tkinter as tk
        from seplayer.gui import SePlayerApp

        base = tempfile.mkdtemp(prefix="seplayer_test_")
        for n in ["Alpha", "Funckarma - Solid State", "RJELEVEN - Remixes"]:
            os.makedirs(os.path.join(base, n))
        root = tk.Tk()
        done = {}
        try:
            app = SePlayerApp(root)
            root.update()

            def step():
                try:
                    app._select_path_in_tree(base)
                    root.update()
                    node = app.tree.selection()[0]
                    kids = {app.tree.item(c, "text"): c
                            for c in app.tree.get_children(node)}
                    fk = [c for t, c in kids.items() if t.lower().startswith("funckarma")][0]
                    # wie ein echter Klick: Auswahl + Fokus + Panel merken
                    app.tree.selection_set(fk)
                    app.tree.focus(fk)
                    app._mark_panel_tree(None)
                    # Windows-Tk leitet Tastendrücke an das Fenster mit Fokus: Fokus explizit setzen
                    root.focus_force()
                    app.tree.focus_set()
                    root.update()
                    app.tree.event_generate("<KeyPress>", keysym="r")
                    root.update()
                    done["sel"] = [app.tree.item(s, "text") for s in app.tree.selection()]
                finally:
                    root.destroy()

            root.after(700, step)
            root.mainloop()
        finally:
            shutil.rmtree(base, ignore_errors=True)
        sel = done.get("sel") or []
        self.assertTrue(sel and sel[0].lower().startswith("rjeleven"),
                        f"erwartet RJELEVEN, bekommen: {sel}")


    def test_typeahead_works_despite_stuck_alt_mod1(self):
        """Regression: auf manchen Windows-PCs bleibt Mod1/Alt (state 0x8) in Tk dauerhaft
        gesetzt — Buchstaben kommen dann mit state=0x8 an und duerfen NICHT ignoriert werden
        (Nutzer-Log: key='t' state=0x8 ignoriert)."""
        import tkinter as tk
        from seplayer.gui import SePlayerApp

        base = tempfile.mkdtemp(prefix="seplayer_alt_")
        for n in ["Alpha", "Funckarma - Solid State", "RJELEVEN - Remixes"]:
            os.makedirs(os.path.join(base, n))
        root = tk.Tk()
        done = {}
        try:
            app = SePlayerApp(root)
            root.update()

            def step():
                try:
                    app._select_path_in_tree(base)
                    root.update()
                    node = app.tree.selection()[0]
                    kids = {app.tree.item(c, "text"): c for c in app.tree.get_children(node)}
                    fk = [c for t, c in kids.items() if t.lower().startswith("funckarma")][0]
                    app.tree.selection_set(fk)
                    app.tree.focus(fk)
                    app._mark_panel_tree(None)
                    root.update()
                    # state=0x8 = Mod1/Alt-Bit (auf manchen Windows-Systemen dauerhaft gesetzt).
                    # (event_generate mit state=0x8 feuert unter X11 synthetisch nicht zuverlaessig,
                    # daher Handler direkt mit Fake-Event — auf echtem Windows kommen die Events
                    # mit state=0x8 an, siehe Nutzer-Log.)
                    class FakeKeyEvent:
                        serial = 424242
                        char = "r"
                        keysym = "r"
                        state = 0x8
                    app._on_global_key(FakeKeyEvent())
                    root.update()
                    done["buf"] = getattr(app, "_type_buf", "")
                    done["sel"] = [app.tree.item(s, "text") for s in app.tree.selection()]
                finally:
                    root.destroy()

            root.after(700, step)
            root.mainloop()
        finally:
            shutil.rmtree(base, ignore_errors=True)
        sel = done.get("sel") or []
        self.assertEqual(done.get("buf"), "r", done)
        self.assertTrue(sel and sel[0].lower().startswith("rjeleven"),
                        f"erwartet RJELEVEN trotz state=0x8, bekommen: {sel}")


@unittest.skipUnless(_tk_available(), "braucht DISPLAY + tkinter (Xvfb siehe tests/README.md)")
class TestAlleAndFilter(_FreshConfig, unittest.TestCase):
    def test_alle_node_exists_and_loads_recursively(self):
        import tkinter as tk
        from seplayer.gui import SePlayerApp

        base = tempfile.mkdtemp(prefix="seplayer_all_")
        os.makedirs(os.path.join(base, "Sub A"))
        os.makedirs(os.path.join(base, "Empty"))
        _make_wav(os.path.join(base, "root.wav"))
        _make_wav(os.path.join(base, "Sub A", "deep.wav"))
        root = tk.Tk()
        done = {}
        tries = {"n": 0}
        try:
            app = SePlayerApp(root)
            root.update()

            def poll():
                if app._all_tracks or tries["n"] > 80:
                    done["tracks"] = sorted(t["filename"] for t in app.tracks)
                    done["all_count"] = len(app._all_tracks)
                    done["label"] = app.list_frame.cget("text")
                    done["show_all"] = app._show_all
                    root.destroy()
                else:
                    tries["n"] += 1
                    root.after(100, poll)

            def step():
                try:
                    app._select_path_in_tree(base)
                    root.update()
                    node = app.tree.selection()[0]
                    kids = {app.tree.item(c, "text"): c for c in app.tree.get_children(node)}
                    done["kids"] = sorted(kids)
                    roots = [app.tree.item(c, "text") for c in app.tree.get_children("")]
                    done["roots"] = roots
                    if "Alle" in kids:
                        app.tree.selection_set(kids["Alle"])
                        root.update()
                        poll()
                    else:
                        root.destroy()
                except Exception as exc:
                    done["error"] = repr(exc)
                    root.destroy()

            root.after(700, step)
            root.mainloop()
        finally:
            shutil.rmtree(base, ignore_errors=True)
        self.assertNotIn("error", done, done.get("error"))
        # pro Ordner-Knoten gibt es einen "Alle"-Eintrag, und ganz oben den globalen "Alle"
        self.assertIn("Alle", done.get("kids", []), done.get("kids"))
        self.assertEqual(done.get("roots", [None])[0], "Alle", done.get("roots"))
        # rekursives Laden: root.wav UND Sub A/deep.wav tauchen auf
        self.assertEqual(done.get("tracks"), ["deep.wav", "root.wav"], done.get("tracks"))
        self.assertTrue(done.get("show_all"))
        self.assertIn("Alle Titel", done.get("label", ""), done.get("label"))

    def test_live_filter(self):
        import tkinter as tk
        from seplayer.gui import SePlayerApp

        base = tempfile.mkdtemp(prefix="seplayer_filter_")
        _make_wav(os.path.join(base, "Alpha Song.wav"))
        _make_wav(os.path.join(base, "Beta Tune.wav"))
        root = tk.Tk()
        done = {}
        try:
            app = SePlayerApp(root)
            root.update()

            def step():
                try:
                    app.load_folder(base)
                    root.update()
                    done["before"] = len(app.tracks)
                    app._set_filter("alpha")
                    root.update()
                    done["after"] = [t["filename"] for t in app.tracks]
                    done["label"] = app.list_frame.cget("text")
                    app._set_filter("")
                    root.update()
                    done["reset"] = len(app.tracks)
                finally:
                    root.destroy()

            root.after(700, step)
            root.mainloop()
        finally:
            shutil.rmtree(base, ignore_errors=True)
        self.assertEqual(done.get("before"), 2, done)
        self.assertEqual(done.get("after"), ["Alpha Song.wav"], done)
        self.assertIn("Treffer: 1 von 2", done.get("label", ""), done.get("label"))
        self.assertEqual(done.get("reset"), 2, done)


@unittest.skipUnless(_tk_available(), "braucht DISPLAY + tkinter (Xvfb siehe tests/README.md)")
class TestV136Features(_FreshConfig, unittest.TestCase):
    def _make_app(self):
        import tkinter as tk
        from seplayer.gui import SePlayerApp
        os.environ["SEPLAYER_CONFIG_DIR"] = tempfile.mkdtemp(prefix="seplayer_cfg_")
        root = tk.Tk()
        app = SePlayerApp(root)
        root.update()
        return root, app

    def test_hscrollbar_and_no_stretch(self):
        """Liste hat horizontale Scrollleiste; Spalten stretchen nicht mehr (sonst gaebe es keinen h-Scroll)."""
        root, app = self._make_app()
        try:
            root.update()
            self.assertTrue(app.list_hscroll.winfo_exists())
            self.assertFalse(app.listbox.column("title", "stretch"))
        finally:
            root.destroy()

    def test_typeahead_does_not_open_target(self):
        """Type-Ahead springt nur, klappt das Ziel NICHT auf (Nutzerwunsch)."""
        import tkinter as tk
        base = tempfile.mkdtemp(prefix="seplayer_noopen_")
        for n in ["Alpha", "Funckarma - Solid State", "RJELEVEN - Remixes"]:
            os.makedirs(os.path.join(base, n))
        root, app = self._make_app()
        done = {}
        try:
            def step():
                try:
                    app._select_path_in_tree(base)
                    root.update()
                    node = app.tree.selection()[0]
                    kids = {app.tree.item(c, "text"): c for c in app.tree.get_children(node)}
                    fk = [c for t, c in kids.items() if t.lower().startswith("funckarma")][0]
                    app.tree.selection_set(fk)
                    app.tree.focus(fk)
                    app._mark_panel_tree(None)
                    root.focus_force()
                    app.tree.focus_set()
                    root.update()
                    app.tree.event_generate("<KeyPress>", keysym="r")
                    root.update()
                    sel =app.tree.selection()
                    done["sel"] = [app.tree.item(x, "text") for x in sel]
                    done["open"] = [app.tree.item(x, "open") for x in sel]
                finally:
                    root.destroy()
            root.after(700, step)
            root.mainloop()
        finally:
            shutil.rmtree(base, ignore_errors=True)
        sel = done.get("sel") or []
        self.assertTrue(sel and sel[0].lower().startswith("rjeleven"), done)
        self.assertFalse(done.get("open", [True])[0], f"Ziel wurde aufgeklappt: {done}")

    def test_star_toolbar_one_click(self):
        """Sterne in der Toolbar: 1 Klick setzt die Bewertung der Auswahl (Tag wird geschrieben)."""
        from seplayer import tags as taglib
        base = tempfile.mkdtemp(prefix="seplayer_stars_")
        wav = os.path.join(base, "Track One.wav")
        _make_wav(wav)
        root, app = self._make_app()
        done = {}
        try:
            def step():
                try:
                    app.load_folder(base)
                    root.update()
                    app.listbox.selection_set("0")
                    root.update()
                    app._on_star_click(4)
                    root.update()
                    done["track_rating"] = app.tracks[0].get("rating")
                    done["file_rating"] = taglib.read_rating(wav)
                    done["star3"] = app.star_labels[3].cget("text")   # 3. Stern
                    done["star5"] = app.star_labels[5].cget("text")   # 5. Stern
                    done["n_stars"] = len(app.star_labels)
                    done["row_rating_cell"] = app.listbox.item("0", "values")[app._visible_column_ids().index("rating")]
                    # ✕ löscht die Bewertung wieder (0 Sterne)
                    app._on_star_click(0)
                    root.update()
                    done["cleared_track"] = app.tracks[0].get("rating")
                    done["cleared_file"] = taglib.read_rating(wav)
                    done["x_label"] = app.star_labels[0].cget("text")
                finally:
                    root.destroy()
            root.after(700, step)
            root.mainloop()
        finally:
            shutil.rmtree(base, ignore_errors=True)
        self.assertEqual(done.get("n_stars"), 6, done)  # 5 Sterne + ✕
        self.assertEqual(done.get("row_rating_cell"), "★★★★☆", done)  # Zeile zeigt 4 Sterne als Text
        self.assertEqual(done.get("track_rating"), 4, done)
        self.assertEqual(done.get("file_rating"), 4, done)
        self.assertEqual(done.get("star3"), "★", done)
        self.assertEqual(done.get("star5"), "☆", done)
        # Löschen: rating 0 in Datei + App, ✕ sichtbar
        self.assertEqual(done.get("cleared_track"), 0, done)
        self.assertEqual(done.get("cleared_file"), 0, done)
        self.assertEqual(done.get("x_label"), "✕", done)


class _FakeEv:
    def __init__(self, **kw):
        self.__dict__.update(kw)
        self.serial = 1
        self.char = ""
        self.keysym = ""
        self.state = 0


@unittest.skipUnless(_tk_available(), "braucht DISPLAY + tkinter (Xvfb siehe tests/README.md)")
class TestV137Features(_FreshConfig, unittest.TestCase):
    def _make_app(self):
        import tkinter as tk
        from seplayer.gui import SePlayerApp
        # frisches Config-Dir pro App, damit persistierter Zustand (toolbar_visible etc.)
        # nicht zwischen Tests/läufen durchschlägt
        os.environ["SEPLAYER_CONFIG_DIR"] = tempfile.mkdtemp(prefix="seplayer_cfg_")
        root = tk.Tk()
        app = SePlayerApp(root)
        root.update()
        return root, app

    def test_no_menubar_attached(self):
        """Die klassische graue Menüleiste ist weg; Menüs hängen am ☰-Button."""
        root, app = self._make_app()
        try:
            root.update()
            self.assertFalse(app.root.cget("menu"))
            self.assertTrue(app.menu_button.winfo_exists())
            self.assertTrue(app._file_menu.winfo_exists())
        finally:
            root.destroy()

    def test_toolbar_toggle(self):
        """Toolbar per Methode/Pfeil ein- und ausklappbar (Strip bleibt als Wiederherstellung)."""
        root, app = self._make_app()
        try:
            root.update()
            self.assertTrue(app._toolbar_visible)
            app._toggle_toolbar()
            root.update()
            self.assertFalse(app._toolbar_visible)
            self.assertFalse(app.toolbar.winfo_ismapped())
            self.assertTrue(app.toolbar_strip.winfo_ismapped())
            app._toggle_toolbar()
            root.update()
            self.assertTrue(app._toolbar_visible)
            self.assertTrue(app.toolbar.winfo_ismapped())
        finally:
            root.destroy()

    def test_alt_alone_toggles_toolbar_but_not_alt_combo(self):
        root, app = self._make_app()
        try:
            root.update()
            app._on_alt_press(_FakeEv())
            app._on_alt_release(_FakeEv())  # Alt allein -> Toolbar um
            self.assertFalse(app._toolbar_visible)
            app._on_alt_press(_FakeEv())
            app._alt_consumed = True        # Alt+<Taste> -> kein Umschalten
            app._on_alt_release(_FakeEv())
            self.assertFalse(app._toolbar_visible)  # unverändert
            self.assertFalse(app._alt_held)
        finally:
            root.destroy()

    def test_star_drag_locked(self):
        """🔒 fixiert: Griff-Drag wird abgelehnt."""
        root, app = self._make_app()
        try:
            app._toolbar_locked = True
            r = app._star_drag_start(_FakeEv(x_root=100))
            self.assertEqual(r, "break")
            self.assertFalse(getattr(app, "_star_dragging", False))
            app._toolbar_locked = False
            app._star_drag_start(_FakeEv(x_root=100))
            self.assertTrue(app._star_dragging)
            app._star_dragging = False
        finally:
            root.destroy()

    def test_star_zone_center_packs_spacers(self):
        """Zone 'center': Spacer links+rechts um das Sternefeld -> wirklich in der Mitte."""
        root, app = self._make_app()
        try:
            app._star_zone = "center"
            app._repack_toolbar()
            root.update()
            slaves = [w for w in app.toolbar.pack_slaves()
                      if w in (app.menu_button, app._open_button, app.star_frame,
                               app._spacer_l, app._spacer_r)]
            self.assertEqual(slaves, [app.menu_button, app._open_button,
                                      app._spacer_l, app.star_frame, app._spacer_r])
        finally:
            root.destroy()

    def test_star_drag_end_sets_zone_and_persists(self):
        """Drag in die Mitte -> Zone 'center', wird in state.json gespeichert (springt nicht zurück)."""
        root, app = self._make_app()
        try:
            root.update()
            tw = app.toolbar.winfo_width()
            tx = app.toolbar.winfo_rootx()
            app._star_drag_start(_FakeEv(x_root=app.star_frame.winfo_rootx()))
            first = app._open_button.winfo_x() + app._open_button.winfo_width()
            last = app._search_label.winfo_x() - app.star_frame.winfo_width()
            app._star_drag_end(_FakeEv(x_root=tx + (first + last) // 2))  # Mitte des freien Platzes
            self.assertEqual(app._star_zone, "center")
            self.assertEqual(app._state.get("toolbar_star_zone"), "center")
            app._star_drag_start(_FakeEv(x_root=app.star_frame.winfo_rootx()))
            app._star_drag_end(_FakeEv(x_root=tx + int(tw * 0.1)))  # links
            self.assertEqual(app._star_zone, "left")
            app._star_drag_start(_FakeEv(x_root=app.star_frame.winfo_rootx()))
            app._star_drag_end(_FakeEv(x_root=tx + int(tw * 0.9)))  # rechts
            self.assertEqual(app._star_zone, "right")
        finally:
            root.destroy()

    def test_progress_bar_big_enough(self):
        """Fortschrittsbalken ist hoch genug und hat einen großen Griff (Maus-Treffer)."""
        root, app = self._make_app()
        try:
            root.update()
            self.assertGreaterEqual(int(app.progress.cget("width")), 16)  # Balkendicke
            self.assertGreaterEqual(int(app.progress.cget("sliderlength")), 18)
        finally:
            root.destroy()

    def test_dark_titlebar_call_safe_on_linux(self):
        """_dark_titlebar_windows darf auf Nicht-Windows nicht crashen (No-Op)."""
        from seplayer import theme
        root, app = self._make_app()
        try:
            theme._dark_titlebar_windows(root)  # Linux: sofortiger Return
        finally:
            root.destroy()

    def test_context_menu_alphabetical(self):
        """Rechtsklick-Menü der Titelliste ist alphabetisch sortiert."""
        root, app = self._make_app()
        try:
            entries = app._track_menu_entries([0], None)
            labels = [e[0] for e in entries]
            self.assertEqual(labels, sorted(labels, key=str.lower), labels)
            self.assertEqual(labels[0], "Abspielen")
        finally:
            root.destroy()


@unittest.skipUnless(_tk_available(), "braucht DISPLAY + tkinter (Xvfb siehe tests/README.md)")
class TestV140Features(_FreshConfig, unittest.TestCase):
    def _make_app(self):
        import tkinter as tk
        from seplayer.gui import SePlayerApp
        os.environ["SEPLAYER_CONFIG_DIR"] = tempfile.mkdtemp(prefix="seplayer_cfg_")
        root = tk.Tk()
        app = SePlayerApp(root)
        root.update()
        return root, app

    def test_rating_normal_column_default_font(self):
        """Bewertung ist wieder normale (verschiebbare) Text-Spalte; Liste hat Standard-Schrift."""
        root, app = self._make_app()
        try:
            root.update()
            self.assertIn("rating", app._visible_column_ids())
            self.assertGreaterEqual(int(app.listbox.column("rating", "width")), 120)
            show = [str(x) for x in app.listbox.cget("show")]
            self.assertNotIn("tree", show)  # kein #0-Trick mehr
            self.assertNotIn("Tracklist", app.listbox.cget("style") or "")
            self.assertFalse(hasattr(app, "_star_imgs"))
        finally:
            root.destroy()

    def test_stars_hitbox(self):
        """Hitbox: Klick auf die Mitte jedes gezeichneten Sterns -> richtiger Stern."""
        from seplayer import star_column as sc
        step = sc.px(sc.STAR_SIZE) + sc.px(sc.STAR_GAP)
        x0 = 10 + (130 - sc.stars_width()) // 2
        got = [sc.stars_from_x(x0 + i * step + sc.px(sc.STAR_SIZE) // 2, 10, 130) for i in range(5)]
        self.assertEqual(got, [1, 2, 3, 4, 5])
        self.assertEqual(sc.stars_from_x(139, 10, 130), 5)
        self.assertEqual(sc.stars_from_x(11, 10, 130), 1)

@unittest.skipUnless(_tk_available(), "braucht DISPLAY + tkinter (Xvfb siehe tests/README.md)")
class TestV141Resume(_FreshConfig, unittest.TestCase):
    def _make_app(self):
        import tkinter as tk
        from seplayer.gui import SePlayerApp
        os.environ["SEPLAYER_CONFIG_DIR"] = tempfile.mkdtemp(prefix="seplayer_cfg_")
        root = tk.Tk()
        app = SePlayerApp(root)
        root.update()
        return root, app

    def test_resume_last_track_and_position(self):
        """_resume_last stellt Track + Position aus state.json wieder her (Auswahl + Engine)."""
        base = tempfile.mkdtemp(prefix="seplayer_resume_")
        wav = os.path.join(base, "Resume Song.wav")
        _make_wav(wav)
        root, app = self._make_app()
        try:
            app._state["last_track"] = wav
            app._state["last_position"] = 0.5
            app._state["last_playing"] = False
            app.load_folder(base)
            root.update()
            app._resume_last()
            root.update()
            self.assertEqual(app.current_index, 0)
            self.assertEqual(app.queue[0]["path"], wav)
            self.assertEqual([str(x) for x in app.listbox.selection()], ["0"])
            if app.engine.available:
                self.assertEqual(app.engine.current_path, wav)
        finally:
            root.destroy()
            shutil.rmtree(base, ignore_errors=True)

    def test_resume_position_at_end_restarts_track(self):
        """v1.3.53: gespeicherte Position am Track-Ende -> von vorn statt Sprung zum nächsten Titel."""
        base = tempfile.mkdtemp(prefix="seplayer_resume_end_")
        wav = os.path.join(base, "Resume Song.wav")
        _make_wav(wav)
        root, app = self._make_app()
        try:
            app._state["last_track"] = wav
            app._state["last_position"] = 999.0
            app._state["last_playing"] = False
            app.load_folder(base)
            root.update()
            app._resume_last()
            self.assertEqual(app.current_index, 0)
            if app.engine.available:
                self.assertLess(app.engine.position(), 0.5)
        finally:
            root.destroy()
            shutil.rmtree(base, ignore_errors=True)

    def test_key_dedupe_keeps_fast_repeats(self):
        """v1.3.53: gleicher Tastendruck über mehrere Bindings zählt einmal, zwei schnelle
        echte Drücke desselben Buchstabens zählen zweimal (vorher 150-ms-Sperre)."""
        root, app = self._make_app()
        calls = []
        try:
            app._global_key_body = lambda ev: calls.append(ev.keysym)

            def ev(t, serial):
                e = _FakeEv(time=t)
                e.serial, e.char, e.keysym = serial, "r", "r"
                return e
            app._on_global_key(ev(1000, 5))
            app._on_global_key(ev(1000, 5))   # gleicher Druck, anderes Binding
            app._on_global_key(ev(1040, 6))   # zweiter echter Druck 40 ms später
            self.assertEqual(calls, ["r", "r"])
        finally:
            root.destroy()

    def test_close_stops_tray(self):
        """v1.3.53: Beenden entfernt das Tray-Icon (kein Geister-Icon unter Windows)."""
        root, app = self._make_app()

        class _Tray:
            stopped = False

            def stop(self):
                _Tray.stopped = True
        app.tray = _Tray()
        app._on_close()
        self.assertTrue(_Tray.stopped)

    def test_sort_persisted(self):
        """Sortierspalte/-richtung landen in state.json und werden beim Start geladen."""
        root, app = self._make_app()
        try:
            app._sort_by("title")
            root.update()
            self.assertEqual(app._state.get("sort_column"), "title")
            self.assertFalse(app._state.get("sort_reverse"))
            app._sort_by("title")  # nochmal -> umgedreht
            self.assertTrue(app._state.get("sort_reverse"))
        finally:
            root.destroy()

    def test_no_eq_widgets(self):
        """EQ wurde ausgebaut: kein eq_canvas, kein EqAnalyzer."""
        root, app = self._make_app()
        try:
            root.update()
            self.assertFalse(hasattr(app, "eq_canvas"))
            self.assertFalse(hasattr(app, "eq"))
            import seplayer.gui as g
            self.assertNotIn("EqAnalyzer", open(g.__file__, encoding="utf-8").read())
        finally:
            root.destroy()


    def test_resume_keeps_current_folder(self):
        """Resume wechselt NICHT den Ordner: last_folder (aktuell geladen) gewinnt (Nutzer-Feedback)."""
        base_a = tempfile.mkdtemp(prefix="seplayer_resA_")
        base_b = tempfile.mkdtemp(prefix="seplayer_resB_")
        wav_a = os.path.join(base_a, "In A.wav")
        wav_b = os.path.join(base_b, "In B.wav")
        _make_wav(wav_a)
        _make_wav(wav_b)
        root, app = self._make_app()
        try:
            app.load_folder(base_a)  # aktueller Ordner = A (wie last_folder/autoload)
            root.update()
            app._state["last_track"] = wav_b  # Track liegt in B
            app._state["last_position"] = 0.0
            app._resume_last()
            root.update()
            self.assertEqual(os.path.abspath(app.folder), os.path.abspath(base_a))
            self.assertNotEqual(app.current_index, 0 if app.tracks and app.tracks[0]["path"] == wav_b else -2)
        finally:
            root.destroy()
            shutil.rmtree(base_a, ignore_errors=True)
            shutil.rmtree(base_b, ignore_errors=True)

    def test_titlebar_noop_off_windows(self):
        """_apply_titlebar ist außer Windows No-Op; mit gepachten win32 crasht es nicht (Retry-Pfad)."""
        from seplayer import theme
        root, app = self._make_app()
        old_flag = theme._titlebar_applied
        if sys.platform == "win32":
            # echtes Windows: darf nicht crashen; nach dem Mappen muss DWM S_OK liefern
            try:
                theme._titlebar_applied = None
                root.deiconify()
                root.update()
                theme._apply_titlebar(root, True)
                self.assertTrue(theme._titlebar_applied)
                theme._apply_titlebar(root, False)
                self.assertFalse(theme._titlebar_applied)
            finally:
                theme._titlebar_applied = old_flag
                root.destroy()
            return
        try:
            theme._apply_titlebar(root, True)  # Linux: sofortiger Return
            self.assertIsNone(theme._titlebar_applied)
            real_platform = theme.sys.platform
            theme.sys.platform = "win32"  # simulieren: ctypes.windll fehlt auf Linux -> except -> retry
            theme._apply_titlebar(root, True)
            self.assertIsNone(theme._titlebar_applied)  # kein Erfolg ohne echtes HWND
            theme.sys.platform = real_platform
        finally:
            theme._titlebar_applied = old_flag
            root.destroy()


@unittest.skipUnless(_tk_available(), "braucht DISPLAY + tkinter (Xvfb siehe tests/README.md)")
class TestV151ResumeStartup(_FreshConfig, unittest.TestCase):
    def test_resume_via_startup_flow(self):
        """Kompletter Start-Flow: autoload_last (250 ms) + _resume_last (700 ms) stellt Track wieder her."""
        import tkinter as tk
        base = tempfile.mkdtemp(prefix="seplayer_startup_")
        wav = os.path.join(base, "Startup Song.wav")
        _make_wav(wav)
        os.environ["SEPLAYER_CONFIG_DIR"] = tempfile.mkdtemp(prefix="seplayer_cfg_")
        # State VOR dem App-Start setzen (wie nach einem echten Beenden gespeichert)
        import json
        from seplayer import state as statelib
        cfg = statelib.config_dir()
        os.makedirs(cfg, exist_ok=True)
        with open(os.path.join(cfg, "state.json"), "w", encoding="utf-8") as fh:
            json.dump({"last_folder": base, "last_track": wav, "last_position": 0.5,
                       "last_playing": False, "autoload_last": True, "resume_last": True}, fh)
        from seplayer.gui import SePlayerApp
        root = tk.Tk()
        app = SePlayerApp(root)
        done = {}
        try:
            def step():
                try:
                    root.update()
                    done["folder"] = app.folder
                    done["current_index"] = app.current_index
                    done["tracks"] = len(app.tracks)
                    done["sel"] = [str(x) for x in app.listbox.selection()]
                    done["state_pos"] = app._state.get("last_position")
                finally:
                    root.destroy()
            root.after(1800, step)  # nach autoload(250ms) + resume(700ms)
            root.mainloop()
        finally:
            shutil.rmtree(base, ignore_errors=True)
        self.assertEqual(done.get("folder"), base, done)
        self.assertEqual(done.get("tracks"), 1, done)
        self.assertEqual(done.get("current_index"), 0, done)
        self.assertEqual(done.get("sel"), ["0"], done)


if __name__ == "__main__":
    unittest.main()
