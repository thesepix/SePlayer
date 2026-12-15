"""Auto-Organize: ausgewählte Dateien per Muster aus ihren Tags umbenennen (wie MediaMonkey)."""
import contextlib
import tkinter as tk
from tkinter import messagebox, ttk

from . import dpi, theme
from .dpi import px
from .fileops import DEFAULT_PATTERN, planned_names, rename_tracks


class AutoOrganizeDialog(tk.Toplevel):
    def __init__(self, master, tracks, on_done=None, guard=None):
        super().__init__(master)
        theme.style_toplevel(self)
        self.tracks = tracks
        self.on_done = on_done
        self.guard = guard or (lambda *a, **k: contextlib.nullcontext())
        self.title(f"Auto-Organize — {len(tracks)} Datei(en) umbenennen")
        self.geometry(dpi.geometry("720x460"))
        self.transient(master)

        top = ttk.Frame(self, padding=8)
        top.pack(fill=tk.X)
        ttk.Label(top, text="Muster:").pack(side=tk.LEFT)
        self.pattern_var = tk.StringVar(value=DEFAULT_PATTERN)
        entry = ttk.Entry(top, textvariable=self.pattern_var)
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=px(6))
        entry.bind("<KeyRelease>", lambda _e: self._refresh_preview())
        ttk.Label(top, text="## = Track-Nr. zweistellig, # = Track-Nr., <feld> oder Feldname = Tag-Wert"
                  ).pack(side=tk.LEFT, padx=px(6))

        self.preview = tk.Listbox(self, font=("TkDefaultFont", 9))
        theme.style_tk_widget(self.preview)
        self.preview.pack(fill=tk.BOTH, expand=True, padx=px(8), pady=px(4))

        buttons = ttk.Frame(self)
        buttons.pack(fill=tk.X, padx=px(8), pady=px((0, 8)))
        ttk.Button(buttons, text="Umbenennen", command=self._do_rename).pack(side=tk.RIGHT)
        ttk.Button(buttons, text="Abbrechen", command=self.destroy).pack(side=tk.RIGHT, padx=px((0, 6)))

        self._refresh_preview()
        self.grab_set()

    def _planned_names(self):
        return planned_names(self.tracks, self.pattern_var.get())

    def _refresh_preview(self):
        self.preview.delete(0, tk.END)
        for track, new_name in self._planned_names():
            self.preview.insert(tk.END, f"{track['filename']}  ->  {new_name or '(unverändert)'}")

    def _do_rename(self):
        try:
            renamed, skipped, errors = rename_tracks(self._planned_names(), self.guard)
        finally:
            # Anzeige IMMER neu laden (auch bei Fehlern) - sonst zeigen alte Namen
            # auf nicht mehr existente Dateien ("Datei nicht gefunden")
            if self.on_done:
                self.on_done()
        msg = f"{len(renamed)} Datei(en) umbenannt."
        if skipped:
            msg += f"\n{len(skipped)} unverändert/übersprungen."
        if errors:
            msg += "\n\nFehler:\n" + "\n".join(errors[:10])
        if errors:
            messagebox.showerror("Auto-Organize", msg, parent=self)
        else:
            messagebox.showinfo("Auto-Organize", msg, parent=self)
        self.destroy()
