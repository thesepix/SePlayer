"""Titelliste mit gezeichneten Sternen in der Bewertungsspalte.

ttk.Treeview kann weder einzelne Zellen färben noch (außer in #0) Bilder anzeigen; die Variante
mit Spalte #0 brach Klick, Spalten-Drag und Spalten-Dialog (v1.3.51). Hier bleibt die Spalte eine
normale Textspalte, darüber liegt EIN Canvas mit den Sternen der sichtbaren Zeilen. Mausereignisse
reicht er an die Liste weiter, sodass Auswahl, Klick-Bewertung, Doppelklick, Kontextmenü und
Mausrad unverändert dort behandelt werden. Die Spaltenköpfe bleiben frei.
"""
import math
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk

from . import theme
from .dpi import px

STAR_SIZE = 16  # 96-dpi-Pixel; passt in die normale Zeilenhöhe (20)
STAR_GAP = 2
DOUBLE_MS = 500  # wie Tk
_OVERSAMPLE = 8


def stars_width():
    return 5 * px(STAR_SIZE) + 4 * px(STAR_GAP)


def stars_from_x(x, cell_x, cell_width):
    """Klick-X -> 1..5 Sterne (Sterne sind in der Zelle zentriert; daneben = 1 bzw. 5)."""
    x0 = cell_x + (cell_width - stars_width()) // 2 - px(STAR_GAP) / 2.0
    return max(1, min(5, int((x - x0) // (px(STAR_SIZE) + px(STAR_GAP))) + 1))


def render_stars(stars, on, off):
    """RGBA-Bild mit fünf geglätteten Sternen, die ersten `stars` in Farbe `on`."""
    size, gap, k = px(STAR_SIZE), px(STAR_GAP), _OVERSAMPLE
    image = Image.new("RGBA", (stars_width() * k, size * k), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    outer = size * k * 0.52
    for i in range(5):
        cx, cy = (i * (size + gap) + size / 2) * k, size * k * 0.53
        points = []
        for j in range(10):
            r = outer if j % 2 == 0 else outer * 0.45
            points.append((cx + r * math.sin(j * math.pi / 5), cy - r * math.cos(j * math.pi / 5)))
        draw.polygon(points, fill=on if i < stars else off)
    return image.resize((stars_width(), size), Image.LANCZOS)


class StarTreeview(ttk.Treeview):
    """Treeview, deren Spalte `rating` mit Sternen aus `rating_of(iid)` übermalt wird."""

    COLUMN = "rating"

    def __init__(self, master, rating_of, **kw):
        self._rating_of = rating_of
        self._pending = None
        self._images = {}
        self._slots = []
        self._canvas = None
        self._last_press = None  # (Zeit, x, y) des letzten Linksklicks auf die Sterne
        super().__init__(master, **kw)
        self._canvas = tk.Canvas(self, highlightthickness=0, bd=0, takefocus=0)
        # Eigenes Bindtag: gui.py bindet dieselben Ereignisse direkt (ohne add) und würde sie ersetzen
        tag = f"SeStars{self}"
        self.bindtags(self.bindtags() + (tag,))
        for seq in ("<<TreeviewSelect>>", "<Configure>", "<FocusIn>", "<FocusOut>", "<B1-Motion>"):  # B1 = Spaltenbreite ziehen
            self.bind_class(tag, seq, self.schedule_stars)
        for seq in ("<ButtonPress>", "<ButtonRelease>", "<Motion>", "<MouseWheel>"):
            self._canvas.bind(seq, self._forward)

    # Jede Änderung an Zeilen/Spalten zeichnet die Sterne neu — so muss kein Aufrufer daran denken.
    def insert(self, *a, **kw):
        result = super().insert(*a, **kw)
        self.schedule_stars()
        return result

    def delete(self, *items):
        super().delete(*items)
        self.schedule_stars()

    def item(self, item, option=None, **kw):
        result = super().item(item, option, **kw)
        if kw:
            self.schedule_stars()
        return result

    def column(self, column, option=None, **kw):
        result = super().column(column, option, **kw)
        if kw:
            self.schedule_stars()
        return result

    def configure(self, cnf=None, **kw):
        for option in ("yscrollcommand", "xscrollcommand"):
            if callable(kw.get(option)):
                kw[option] = self._scroll_hook(kw[option])
        result = super().configure(cnf, **kw)
        if self._canvas is not None:
            self.schedule_stars()
        return result

    config = configure

    def __setitem__(self, key, value):
        self.configure({key: value})

    def _scroll_hook(self, command):
        def scrolled(*args):
            command(*args)
            self.draw_stars()  # sofort, sonst laufen die Sterne dem Text sichtbar hinterher
        return scrolled

    def refresh_theme(self):
        self._images.clear()
        self.schedule_stars()

    def schedule_stars(self, _event=None):
        if self._pending is None and self._canvas is not None:
            self._pending = self.after_idle(self._draw_pending)

    def _draw_pending(self):
        self._pending = None
        self.draw_stars()

    def _forward(self, event):
        """Mausereignis mit umgerechneten Koordinaten an die Liste geben (Shift/Strg und Zeit
        bleiben erhalten). Einen Doppelklick erkennt Tk bei weitergereichten Ereignissen nicht,
        deshalb hier selbst: statt des zweiten Klicks kommt <<StarDoubleClick>>."""
        opts = dict(x=event.x + self._canvas.winfo_x(), y=event.y + self._canvas.winfo_y(),
                    rootx=event.x_root, rooty=event.y_root, time=event.time, state=event.state)
        kind = event.type
        if kind == tk.EventType.ButtonPress and event.num == 1:
            last, self._last_press = self._last_press, (event.time, event.x_root, event.y_root)
            if last and 0 <= event.time - last[0] <= DOUBLE_MS and not event.state & 0x5 \
                    and max(abs(event.x_root - last[1]), abs(event.y_root - last[2])) <= px(5):
                self.event_generate("<<StarDoubleClick>>", x=opts["x"], y=opts["y"])
                return "break"
        if kind == tk.EventType.MouseWheel:
            self.event_generate("<MouseWheel>", delta=event.delta, **opts)
        elif kind == tk.EventType.Motion:
            self.event_generate("<Motion>", **opts)
        else:
            name = "ButtonPress" if kind == tk.EventType.ButtonPress else "ButtonRelease"
            self.event_generate(f"<{name}>", button=event.num, **opts)
        return "break"

    def row_look(self, row, selected):
        """Aussehen einer Zeile passend zur Treeview: Schlüssel der Hintergrund-/Sternfarbe."""
        if row in selected:
            return ("select_bg", "star_off_selected") if self.instate(("focus",)) else ("idle_bg", "star_off_idle")
        if "playing" in super().item(row, "tags"):
            return "heading_bg", "star_off"
        return "field_bg", "star_off"

    def _image(self, stars, off_key):
        key = (stars, off_key)
        if key not in self._images:
            p = theme.palette()
            self._images[key] = ImageTk.PhotoImage(render_stars(stars, p["star_on"], p[off_key]), master=self)
        return self._images[key]

    def _first_visible(self):
        """(iid, bbox der Bewertungszelle) der obersten sichtbaren Zeile oder None."""
        for y in range(1, self.winfo_height(), 4):
            row = self.identify_row(y)
            if row:
                # Über dem Spaltenkopf liefert Tk nach dem Scrollen eine Zeile ohne bbox -> weitersuchen
                box = self.bbox(row, self.COLUMN)
                if box:
                    return row, box
        return None

    def draw_stars(self):
        canvas = self._canvas
        shown = [str(c) for c in self["displaycolumns"]]
        if shown == ["#all"]:
            shown = [str(c) for c in self["columns"]]
        first = self._first_visible() if self.COLUMN in shown else None
        if not first:
            canvas.place_forget()
            return
        row, (x, top, width, row_h) = first
        p = theme.palette()
        selected = set(self.selection())
        bottom = self.winfo_height() - 1
        canvas.configure(bg=p["field_bg"])
        used, y = 0, top
        while row and y < bottom:
            bg_key, off_key = self.row_look(row, selected)
            if used == len(self._slots):
                self._slots.append((canvas.create_rectangle(0, 0, 0, 0, width=0), canvas.create_image(0, 0)))
            rect, image = self._slots[used]
            canvas.coords(rect, 0, y - top, width, y - top + row_h)
            canvas.itemconfigure(rect, fill=p[bg_key], state="normal")
            canvas.coords(image, width // 2, y - top + row_h // 2)
            canvas.itemconfigure(image, image=self._image(self._rating_of(row), off_key), state="normal")
            used += 1
            y += row_h
            row = self.next(row)
        for rect, image in self._slots[used:]:
            canvas.itemconfigure(rect, state="hidden")
            canvas.itemconfigure(image, state="hidden")
        canvas.place(x=x, y=top, width=width, height=min(y, bottom) - top)
