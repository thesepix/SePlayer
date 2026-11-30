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


def _tk_available():
    if not os.environ.get("DISPLAY"):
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
class TestTreeTypeahead(unittest.TestCase):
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


@unittest.skipUnless(_tk_available(), "braucht DISPLAY + tkinter (Xvfb siehe tests/README.md)")
class TestAlleAndFilter(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
