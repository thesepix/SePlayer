"""Scharfe Darstellung bei Windows-Skalierung (125 %, 175 % …).

Ohne Anmeldung zeichnet Windows das Fenster klein und zieht es unscharf hoch. `enable()` meldet
den Prozess als skalierungsfähig an (VOR dem ersten Fenster), `init(root)` ermittelt den Faktor.
Schriften in Punkt skaliert Tk selbst; alle Pixelmaße im Code laufen über `px()`.

Gespeicherte Maße (Fenstergröße, Sashes, Spaltenbreiten) stehen in state.json UNSKALIERT
(96-dpi-Pixel) — alte Dateien passen weiter, und ein Wechsel der Skalierung schadet nicht.
"""
import re
import sys

FACTOR = 1.0
_enabled = False


def enable():
    """Prozess als „system DPI aware“ anmelden. Tk 8.6 kann keine Umschaltung pro Monitor."""
    global _enabled
    if sys.platform != "win32":
        return False
    import ctypes
    try:
        # 0 = S_OK; alles andere (z. B. schon per Manifest gesetzt): tatsächlichen Stand abfragen
        if ctypes.windll.shcore.SetProcessDpiAwareness(1) == 0:
            _enabled = True
        else:
            level = ctypes.c_int(0)
            ctypes.windll.shcore.GetProcessDpiAwareness(None, ctypes.byref(level))
            _enabled = level.value > 0
    except Exception:
        _enabled = False
    return _enabled


def init(root):
    """Skalierungsfaktor aus dem Tk-Fenster lesen (nur wenn angemeldet, sonst 1.0)."""
    global FACTOR
    FACTOR = 1.0
    if _enabled:
        try:
            FACTOR = max(1.0, round(root.winfo_fpixels("1i") / 96.0, 2))
        except Exception:
            pass
    return FACTOR


def px(value):
    """96-dpi-Pixel -> Bildschirmpixel; Tupel (z. B. für padx) werden elementweise skaliert."""
    if isinstance(value, (tuple, list)):
        return tuple(px(v) for v in value)
    return int(round(value * FACTOR))


def unpx(value):
    """Bildschirmpixel -> 96-dpi-Pixel (zum Speichern)."""
    return int(round(value / FACTOR))


def _convert_geometry(text, conv):
    """„BxH+X+Y“ umrechnen; X/Y dürfen negativ sein („+-8“). Unbekanntes bleibt unverändert."""
    m = re.fullmatch(r"(\d+)x(\d+)(?:([+-])(-?\d+)([+-])(-?\d+))?", str(text).strip())
    if not m:
        return text
    out = f"{conv(int(m[1]))}x{conv(int(m[2]))}"
    if m[3]:
        out += f"{m[3]}{conv(int(m[4]))}{m[5]}{conv(int(m[6]))}"
    return out


def geometry(text):
    return _convert_geometry(text, px)


def unscale_geometry(text):
    return _convert_geometry(text, unpx)
