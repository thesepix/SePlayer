"""Farbschema (Hell/Dunkel) für die GUI. Wird in state.json persistiert."""
import sys
import tkinter as tk
from tkinter import ttk

from .dpi import px

PALETTES = {
    "light": dict(
        bg="#f0f0f0", fg="#1a1a1a", field_bg="#ffffff", trough="#dcdcdc",
        select_bg="#3874f2", select_fg="#ffffff", heading_bg="#e2e2e2", heading_fg="#1a1a1a",
        insert="#1a1a1a", disabled="#909090", border="#c0c0c0",
        star_on="#f5a300", star_off="#d0d0d0", star_off_selected="#8fb2fa",
        idle_bg="#d3d9e0", idle_fg="#1a1a1a", star_off_idle="#aab3bd",
    ),
    "dark": dict(
        bg="#2b2b2b", fg="#e8e8e8", field_bg="#3c3c3c", trough="#1e1e1e",
        select_bg="#3a6ea5", select_fg="#ffffff", heading_bg="#424242", heading_fg="#e8e8e8",
        insert="#e8e8e8", disabled="#777777", border="#555555",
        star_on="#ffb400", star_off="#606060", star_off_selected="#86a9cb",
        idle_bg="#50565d", idle_fg="#ffffff", star_off_idle="#858c94",
    ),
}

CURRENT = "light"


def palette():
    return PALETTES[CURRENT]


_titlebar_applied = None  # letzter ERFOLGREICH gesetzter Modus (True=dark, False=light, None=offen)


def _apply_titlebar(root, dark, tries=0):
    """Windows: Titelleiste per DWM auf Dark/Light setzen.

    wm_frame() liefert das HWND erst nach dem Mapping; ein DWM-Aufruf auf ein frühes/ungueltiges
    HWND schlägt mit HRESULT != 0 fehl (kein Exception!) — deshalb nur bei HRESULT==S_OK als
    „erledigt" markieren und sonst weiter-retryen. Zusätzlich <Map>-Binding + Polling aus _tick.
    Sonst blieb die Titelleiste direkt nach dem Start grau und wurde erst beim manuellen
    Theme-Wechsel dunkel (Nutzer-Feedback v1.3.41)."""
    global _titlebar_applied
    if sys.platform != "win32" or _titlebar_applied == bool(dark):
        return

    def retry():
        if tries < 100:
            try:
                root.after(200, lambda: _apply_titlebar(root, dark, tries + 1))
            except Exception:
                pass

    try:
        hwnd = _toplevel_hwnd(root)
        if not hwnd:
            retry()
            return
        if _set_window_dark(hwnd, dark):
            _titlebar_applied = bool(dark)
        else:
            retry()
    except Exception:
        retry()


def _toplevel_hwnd(win):
    """HWND des echten Windows-Rahmenfensters eines Tk-Fensters (0, wenn noch nicht gemappt).

    winfo_id() liefert das innere Tk-Child-Fenster; DWM-Attribute wirken nur auf das
    Rahmenfenster darüber -> GetParent. wm_frame() ist der Fallback."""
    import ctypes
    try:
        win.update_idletasks()
    except Exception:
        pass
    hwnd = 0
    try:
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or 0
    except Exception:
        hwnd = 0
    if not hwnd:
        try:
            frame = str(win.wm_frame() or "")
            hwnd = int(frame, 16) if frame.lower().startswith("0x") else int(frame or 0)
        except (ValueError, Exception):
            hwnd = 0
    return hwnd


def _uxtheme_ordinal(ordinal, restype, argtypes):
    import ctypes
    proto = ctypes.WINFUNCTYPE(restype, *argtypes)
    return proto((ordinal, ctypes.windll.uxtheme))


def _set_window_dark(hwnd, dark):
    """Dark/Light für ein Rahmenfenster setzen und den Fensterrahmen sofort neu zeichnen.
    Rückgabe True, wenn DWM das Attribut akzeptiert hat (HRESULT == S_OK).

    v1.3.53-Fixes gegenüber v1.3.51/52:
    - uxtheme-Ordinal 135 ist seit Win10 1903 SetPreferredAppMode(int) (2 = ForceDark,
      3 = ForceLight) — vorher wurde fälschlich 139 (= IsDarkModeAllowedForApp, nur eine Abfrage)
      als SetPreferredAppMode aufgerufen, also wirkungslos.
    - SetWindowTheme("DarkMode_Explorer") wurde auch im Hell-Modus gesetzt -> jetzt nur bei dark.
    - Hauptursache „bleibt grau bis zum Fokuswechsel": Windows zeichnet den Nicht-Client-Bereich
      nach DwmSetWindowAttribute nicht selbst neu. Jetzt SetWindowPos(SWP_FRAMECHANGED) +
      WM_NCACTIVATE-Toggle, damit die Titelleiste sofort umgefärbt wird."""
    import ctypes
    from ctypes import wintypes
    try:
        _uxtheme_ordinal(135, ctypes.c_int, [ctypes.c_int])(2 if dark else 3)  # SetPreferredAppMode
    except Exception:
        pass
    try:
        _uxtheme_ordinal(133, ctypes.c_bool, [wintypes.HWND, ctypes.c_bool])(hwnd, bool(dark))
    except Exception:
        pass
    try:
        _uxtheme_ordinal(104, None, [])()  # RefreshImmersiveColorPolicyState
    except Exception:
        pass
    try:
        ctypes.windll.uxtheme.SetWindowTheme(
            wintypes.HWND(hwnd), ctypes.c_wchar_p("DarkMode_Explorer") if dark else None, None)
    except Exception:
        pass
    dwm = ctypes.windll.dwmapi.DwmSetWindowAttribute
    val = ctypes.c_int(1 if dark else 0)
    ok = False
    for attr in (20, 19):  # USE_IMMERSIVE_DARK_MODE (Win10 2004+/Win11, davor 19)
        try:
            if dwm(wintypes.HWND(hwnd), attr, ctypes.byref(val), ctypes.sizeof(val)) == 0:
                ok = True
                break
        except Exception:
            pass
    # Win11 22H2+: Caption (35), Text (36), Rahmen (34). 0xFFFFFFFF = DWMWA_COLOR_DEFAULT.
    default = 0xFFFFFFFF
    for attr, color in ((35, 0x002B2B2B if dark else default),
                        (36, 0x00E8E8E8 if dark else default),
                        (34, 0x002B2B2B if dark else default)):
        c = ctypes.c_uint32(color)
        try:
            dwm(wintypes.HWND(hwnd), attr, ctypes.byref(c), ctypes.sizeof(c))
        except Exception:
            pass
    _repaint_frame(hwnd)
    return ok


def _repaint_frame(hwnd):
    """Nicht-Client-Bereich (Titelleiste/Rahmen) sofort neu zeichnen lassen."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    SWP = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020  # NOSIZE|NOMOVE|NOZORDER|NOACTIVATE|FRAMECHANGED
    try:
        user32.SetWindowPos(wintypes.HWND(hwnd), None, 0, 0, 0, 0, SWP)
    except Exception:
        pass
    try:
        # Win10 färbt die Caption erst beim nächsten (De-)Aktivieren um -> einmal simulieren
        active = user32.GetForegroundWindow() == hwnd
        user32.SendMessageW(wintypes.HWND(hwnd), 0x0086, not active, 0)  # WM_NCACTIVATE
        user32.SendMessageW(wintypes.HWND(hwnd), 0x0086, active, 0)
    except Exception:
        pass


def apply_titlebar_window(win, tries=0):
    """Titelleiste eines Dialogs (Toplevel) passend zum aktuellen Theme färben (nur Windows)."""
    if sys.platform != "win32":
        return
    try:
        hwnd = _toplevel_hwnd(win)
        if hwnd and _set_window_dark(hwnd, CURRENT == "dark"):
            return
    except Exception:
        pass
    if tries < 20:
        try:
            win.after(100, lambda: apply_titlebar_window(win, tries + 1))
        except Exception:
            pass


def _dark_titlebar_windows(root, tries=0):
    """Abwärtskompatibel: Dark-Mode-Titelleiste anwenden (No-Op außer Windows + dark)."""
    _apply_titlebar(root, CURRENT == "dark")


def apply(root, name="light"):
    """Setzt das Farbschema für root und alle ttk-Widgets (Toplevels teilen den Style)."""
    global CURRENT
    CURRENT = name if name in PALETTES else "light"
    p = PALETTES[CURRENT]
    root.configure(bg=p["bg"])
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure(".", background=p["bg"], foreground=p["fg"],
                    fieldbackground=p["field_bg"], troughcolor=p["trough"],
                    bordercolor=p["border"], insertcolor=p["insert"])
    # Pixelmaße des clam-Themes mitskalieren (bei 100 % identisch zu dessen Vorgaben)
    style.configure("Treeview", rowheight=px(20), indent=px(20))
    style.configure("Treeview.Item", indicatorsize=px(12))
    style.configure("Heading", padding=px(3))
    style.configure("TButton", padding=px(5))
    style.configure("TNotebook.Tab", padding=px((6, 2, 6, 2)))
    style.map("TNotebook.Tab", padding=[("selected", px((6, 4, 6, 2)))])
    style.configure("TSpinbox", arrowsize=px(10), padding=px((2, 0, 10, 0)))
    style.configure("Sash", sashthickness=px(6), gripcount=px(10))
    style.configure("TScrollbar", arrowsize=px(14))
    for widget in ("TCheckbutton", "TRadiobutton"):
        style.configure(widget, indicatorsize=px(10), indicatormargin=px((1, 1, 4, 1)), padding=px(2))
    for widget in ("TFrame", "TPanedwindow", "TSeparator"):
        style.configure(widget, background=p["bg"])
    style.configure("TLabel", background=p["bg"], foreground=p["fg"])
    style.configure("TLabelframe", background=p["bg"], bordercolor=p["border"])
    style.configure("TLabelframe.Label", background=p["bg"], foreground=p["fg"])
    style.configure("TButton", background=p["heading_bg"], foreground=p["fg"], bordercolor=p["border"])
    style.map("TButton", background=[("active", p["trough"])],
              foreground=[("disabled", p["disabled"])])
    style.configure("TEntry", fieldbackground=p["field_bg"], foreground=p["fg"])
    style.configure("TNotebook", background=p["bg"], bordercolor=p["border"])
    style.configure("TNotebook.Tab", background=p["heading_bg"], foreground=p["fg"])
    style.map("TNotebook.Tab", background=[("selected", p["bg"])])
    style.configure("Treeview", background=p["field_bg"], fieldbackground=p["field_bg"],
                    foreground=p["fg"], bordercolor=p["border"])
    # Auswahl nur dort blau, wo die Tastatur gerade wirkt — im anderen Bereich grau
    style.map("Treeview", background=[("selected", "!focus", p["idle_bg"]), ("selected", p["select_bg"])],
              foreground=[("selected", "!focus", p["idle_fg"]), ("selected", p["select_fg"])])
    style.configure("Treeview.Heading", background=p["heading_bg"], foreground=p["heading_fg"])
    style.map("Treeview.Heading", background=[("active", p["trough"])])
    for widget in ("TCheckbutton", "TRadiobutton"):
        style.configure(widget, background=p["bg"], foreground=p["fg"])
    style.configure("TSpinbox", fieldbackground=p["field_bg"], foreground=p["fg"])
    style.configure("TCombobox", fieldbackground=p["field_bg"], foreground=p["fg"])
    style.configure("TScale", background=p["bg"], troughcolor=p["trough"])
    for orient in ("Vertical", "Horizontal"):
        style.configure(f"{orient}.TScrollbar", background=p["heading_bg"],
                        troughcolor=p["trough"], arrowcolor=p["fg"], bordercolor=p["border"])
        style.map(f"{orient}.TScrollbar", background=[("active", p["select_bg"])])
    _apply_titlebar(root, CURRENT == "dark")
    if not getattr(root, "_seplayer_map_bound", False):  # nur einmal binden (apply läuft bei jedem Theme-Wechsel)
        try:
            root.bind("<Map>", lambda _e: _apply_titlebar(root, CURRENT == "dark"), add="+")
            root._seplayer_map_bound = True
        except Exception:
            pass


def style_tk_widget(w):
    """Färbt ein klassisches tk-Widget (Listbox, Scale, Entry …) passend ein.

    Jede Option einzeln setzen — manche Optionen existieren je nach Widget nicht
    (z. B. troughcolor nur bei Scale), ein Sammel-Aufruf würde sonst alles blockieren.
    """
    p = palette()
    for opt, val in (("bg", p["bg"]), ("fg", p["fg"]),
                     ("selectbackground", p["select_bg"]),
                     ("selectforeground", p["select_fg"]),
                     ("highlightbackground", p["bg"]),
                     ("highlightcolor", p["border"]),
                     ("troughcolor", p["trough"]),
                     ("insertbackground", p["insert"])):
        try:
            w.configure({opt: val})
        except tk.TclError:
            pass


def style_menu(m):
    p = palette()
    try:
        m.configure(bg=p["field_bg"], fg=p["fg"], activebackground=p["select_bg"],
                    activeforeground=p["select_fg"])
    except tk.TclError:
        pass


def style_toplevel(top):
    """Hintergrund eines Dialog-Fensters (Toplevel) passend einfärben."""
    try:
        top.configure(bg=palette()["bg"])
    except tk.TclError:
        pass
    try:
        top.after(10, lambda: apply_titlebar_window(top))  # Dialoge bekommen dieselbe Titelleiste
    except Exception:
        pass
