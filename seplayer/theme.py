"""Farbschema (Hell/Dunkel) für die GUI. Wird in state.json persistiert."""
import sys
import tkinter as tk
from tkinter import ttk

PALETTES = {
    "light": dict(
        bg="#f0f0f0", fg="#1a1a1a", field_bg="#ffffff", trough="#dcdcdc",
        select_bg="#3874f2", select_fg="#ffffff", heading_bg="#e2e2e2", heading_fg="#1a1a1a",
        insert="#1a1a1a", disabled="#909090", border="#c0c0c0",
    ),
    "dark": dict(
        bg="#2b2b2b", fg="#e8e8e8", field_bg="#3c3c3c", trough="#1e1e1e",
        select_bg="#3a6ea5", select_fg="#ffffff", heading_bg="#424242", heading_fg="#e8e8e8",
        insert="#e8e8e8", disabled="#777777", border="#555555",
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
        import ctypes
        frame = root.wm_frame()
        if not frame:
            retry()
            return
        try:
            hwnd = int(frame, 16) if str(frame).lower().startswith("0x") else int(frame)
        except ValueError:
            hwnd = int(root.winfo_id(), 16)
        # uxtheme Dark-Mode-API (Win10 2004+), sonst ignoriert Windows DWM-Attr 20 teils:
        # 135 = AllowDarkModeForApp, 133 = AllowDarkModeForWindow, 104 = RefreshImmersiveColorPolicyState
        try:
            def _ux(ordinal, restype, argtypes):
                proto = ctypes.WINFUNCTYPE(restype, *argtypes)
                return proto((f"#{ordinal}", ctypes.windll.uxtheme))
            try:
                _ux(135, ctypes.c_int, [ctypes.c_bool])(True)
            except Exception:
                pass
            try:
                _ux(133, ctypes.c_int, [ctypes.c_void_p, ctypes.c_bool])(hwnd, True)
            except Exception:
                pass
            try:
                _ux(104, None, [])()
            except Exception:
                pass
        except Exception:
            pass
        # Win11 22H2+: SetWindowTheme("DarkMode_Explorer") färbt den Rahmen dunkel —
        # funktioniert auch OHNE Manifest-darkMode (dokumentierter Runtime-Workaround)
        try:
            ctypes.windll.uxtheme.SetWindowTheme(hwnd, ctypes.c_wchar_p("DarkMode_Explorer"), None)
        except Exception:
            pass
        try:
            _ux(139, ctypes.c_int, [ctypes.c_int])(1 if dark else 0)  # SetPreferredAppMode
        except Exception:
            pass
        val = ctypes.c_int(1 if dark else 0)
        ok = False
        for attr in (20, 19):  # USE_IMMERSIVE_DARK_MODE (Win10 2004+/Win11 bzw. älterer Fallback)
            try:
                hr = ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val),
                                                                 ctypes.sizeof(val))
                if hr == 0:
                    ok = True
            except Exception:
                pass
        # Win11 (22H2+): Caption (35), Text (36) UND Rahmen/Border (34) passend färben.
        # Ohne Attr 34 blieb direkt unter der Titelleiste eine hellgraue 1-px-Linie stehen
        # (Nutzer-Feedback v1.3.42). 0xFFFFFFFF = System-Default (für Hell-Modus zum Zurücksetzen).
        cap = ctypes.c_uint32(0x002B2B2B if dark else 0xFFFFFFFF)
        txt = ctypes.c_uint32(0x00E8E8E8 if dark else 0x00000000)
        border = ctypes.c_uint32(0x002B2B2B if dark else 0xFFFFFFFF)
        for attr, v in ((35, ctypes.byref(cap)), (36, ctypes.byref(txt)), (34, ctypes.byref(border))):
            try:
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, v,
                                                            ctypes.sizeof(ctypes.c_int(1)))
            except Exception:
                pass
        if ok:
            _titlebar_applied = bool(dark)
        else:
            retry()
    except Exception:
        retry()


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
    style.map("Treeview", background=[("selected", p["select_bg"])],
              foreground=[("selected", p["select_fg"])])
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
    try:
        root.bind("<Map>", lambda _e: _apply_titlebar(root, CURRENT == "dark"), add="+")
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
