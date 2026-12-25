"""Farben, Icons und Stylesheet der Qt-Oberfläche (hell/dunkel) — eine Quelle für alle Widgets."""
import os
import sys

from PySide6.QtCore import QByteArray, QLibraryInfo, QRectF, Qt, QTranslator
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer

from seplayer.util import resource_path

DARK = {
    "bg": "#1b1c1e", "side": "#232427", "bar": "#26282b", "line": "#34363a", "fg": "#e6e7e9",
    "dim": "#9a9da3", "off": "#4b4e54", "hover": "#2d3034", "sel": "#2c4f73", "sel_idle": "#3a3d42",
    "sel_dim": "#b9c9d9", "sel_off": "#4b719a", "idle_off": "#575b62", "acc": "#5aa2e0", "acc_sel": "#9fd0ff",
    "star": "#ffb400", "star_hover": "#ffd25e", "field": "#17181a", "heart": "#ff5c7a",
    "good": "#3fbf6b", "bad": "#ff5a4f", "warn": "#f0a35a",
}
LIGHT = {
    "bg": "#ffffff", "side": "#f3f4f5", "bar": "#eceef0", "line": "#d8dadd", "fg": "#1c1d1f",
    "dim": "#666a70", "off": "#c9ccd1", "hover": "#eef1f4", "sel": "#cfe2f5", "sel_idle": "#e1e4e8",
    "sel_dim": "#4d5a68", "sel_off": "#b0c8df", "idle_off": "#b3b8bf", "acc": "#1f6fb5", "acc_sel": "#145a98",
    "star": "#e89b00", "star_hover": "#f7b733", "field": "#ffffff", "heart": "#e0294f",
    "good": "#1f9d4d", "bad": "#d8332a", "warn": "#b45a00",
}

colors = dict(DARK)  # aktuelles Schema; apply() tauscht den Inhalt


def color(name):
    return QColor(colors[name])


# ---------- Icons (24er-Raster): (gefüllt?, Pfade) ----------

ICONS = {
    "menu": (False, '<path d="M4 7h16M4 12h16M4 17h16"/>'),
    "sidebar": (False, '<rect x="3.5" y="5" width="17" height="14" rx="2"/><path d="M9.5 5v14"/>'),
    "moon": (False, '<path d="M20 14.5A8 8 0 1 1 9.5 4 6.5 6.5 0 0 0 20 14.5z"/>'),
    "sun": (False, '<circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4'
                   'M17 17l1.4 1.4M18.4 5.6L17 7M7 17l-1.4 1.4"/>'),
    "mini": (False, '<path d="M5 9l7-5 7 5M5 15l7 5 7-5"/>'),
    "folder": (False, '<path d="M3.5 7a2 2 0 0 1 2-2h4l2 2.5h7a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>'),
    "pin": (False, '<path d="M9 4h6l-1 6 3 3H7l3-3zM12 13v7"/>'),
    "all": (False, '<path d="M4 7h11M4 12h11M4 17h7M18 8v8.5"/><circle cx="16" cy="17" r="2"/>'),
    "closed": (True, '<path d="M9 7l6 5-6 5z"/>'),
    "open": (True, '<path d="M7 9h10l-5 6z"/>'),
    "prev": (True, '<path d="M6 5h2.4v14H6zM19 5v14L9 12z"/>'),
    "next": (True, '<path d="M15.6 5H18v14h-2.4zM5 5l10 7L5 19z"/>'),
    "play": (True, '<path d="M8 5l11 7-11 7z"/>'),
    "pause": (True, '<path d="M7 5h3.6v14H7zM13.4 5H17v14h-3.6z"/>'),
    "loop": (False, '<path d="M17 3l3 3-3 3M4 11V9a3 3 0 0 1 3-3h13M7 21l-3-3 3-3M20 13v2a3 3 0 0 1-3 3H4"/>'),
    "loop1": (False, '<path d="M17 3l3 3-3 3M4 11V9a3 3 0 0 1 3-3h13M7 21l-3-3 3-3M20 13v2a3 3 0 0 1-3 3H4'
                     'M11 10.5l1.5-1v5.5"/>'),
    "volume": (False, '<path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM15.5 9a4 4 0 0 1 0 6M18 6.5a8 8 0 0 1 0 11"/>'),
    "mute": (False, '<path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM16 9.5l5 5M21 9.5l-5 5"/>'),
    "win_min": (False, '<path d="M6 12h12"/>'),
    "win_max": (False, '<rect x="6" y="6" width="12" height="12" rx="1"/>'),
    "win_restore": (False, '<rect x="5.5" y="8.5" width="10" height="10" rx="1"/><path d="M8.5 8.5v-3h10v10h-3"/>'),
    "win_close": (False, '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>'),
    "heart": (False, '<path d="M12 19.5C6 15.3 3.5 12.3 3.5 9A4.4 4.4 0 0 1 12 7.2 4.4 4.4 0 0 1 20.5 9c0 3.3-2.5 6.3-8.5 10.5z"/>'),
    "heart_on": (True, '<path d="M12 20.3C5.5 15.8 2.7 12.6 2.7 9A5.2 5.2 0 0 1 12 6 5.2 5.2 0 0 1 21.3 9c0 3.6-2.8 6.8-9.3 11.3z"/>'),
    "plus": (False, '<circle cx="12" cy="12" r="8.5"/><path d="M12 8v8M8 12h8"/>'),
    "check": (True, '<path fill-rule="evenodd" d="M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM10.9 16.4l-4-4 1.5-1.5'
                    ' 2.5 2.5 5-5 1.5 1.5z"/>'),
    "playlist_add": (False, '<path d="M4 6.5h16M4 11.5h10M4 16.5h7M17.5 13v7M14 16.5h7"/>'),
    "playlist": (False, '<path d="M4 6.5h16M4 11.5h9M4 16.5h9"/><path d="M16.5 12v7l4.5-3.5z"/>'),
    "shuffle": (False, '<path d="M4 7h3.5c5 0 5 10 10 10H20M4 17h3.5c1.6 0 2.7-1 3.5-2.3M13.6 9.2C14.500 7.900'
                       ' 15.700 7 17.500 7H20M17.500 4.300L20.200 7l-2.700 2.700M17.500 14.300l2.700 2.700-2.700 2.700"/>'),
    "back": (False, '<path d="M19 12H6M11.5 6L5.5 12l6 6"/>'),
    "note": (False, '<circle cx="8" cy="17" r="2.5"/><circle cx="17" cy="15" r="2.5"/><path d="M10.5 17V6l9-2v11"/>'),
}
_renderers = {}


def draw_icon(painter, name, rect, color_hex):
    """Zeichnet das Icon als Vektor direkt in `rect` — auf jeder Bildschirmskalierung scharf."""
    key = (name, color_hex)
    if key not in _renderers:
        filled, body = ICONS[name]
        style = (f'fill="{color_hex}"' if filled else
                 f'fill="none" stroke="{color_hex}" stroke-width="1.7" stroke-linecap="round" '
                 f'stroke-linejoin="round"')
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><g {style}>{body}</g></svg>'
        _renderers[key] = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    _renderers[key].render(painter, QRectF(rect))


def icon_pixmap(name, size, color_hex, dpr=1.0):
    pm = QPixmap(round(size * dpr), round(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    draw_icon(p, name, QRectF(0, 0, size, size), color_hex)
    p.end()
    return pm


# ---------- Anwenden ----------

def _stylesheet(c):
    return f"""
QWidget {{ color: {c['fg']}; }}
QMainWindow, QDialog {{ background: {c['bg']}; }}
QToolTip {{ background: {c['bar']}; color: {c['fg']}; border: 1px solid {c['line']}; padding: 3px 6px; }}
#topbar {{ background: {c['bar']}; border-bottom: 1px solid {c['line']}; }}
#now {{ font-size: 15px; }}
#playbar {{ background: {c['bar']}; border-top: 1px solid {c['line']}; }}
#side {{ background: {c['side']}; }}
#offer {{ background: {c['hover']}; border-top: 1px solid {c['line']}; }}
#continue {{ background: {c['hover']}; border: 1px solid {c['line']}; border-radius: 8px; }}
QPushButton#coverbadge {{ background: {c['good']}; color: #ffffff; border: 0; border-radius: 10px; padding: 3px 9px; font-weight: 600; }}
QPushButton#coverbadge[bad="true"] {{ background: #c25a00; }}
QPushButton#coverbadge[bad="true"]:hover {{ background: #d96a0a; }}
#checkbar {{ background: {c['bar']}; border-bottom: 1px solid {c['line']}; }}
#checklist {{ background: {c['bg']}; border: 0; }}
QPushButton#tab[tight="true"] {{ padding: 4px 9px; }}
#collect {{ background: {c['bar']}; border-bottom: 1px solid {c['line']}; }}
#small::menu-indicator {{ subcontrol-position: right center; right: 6px; }}
#small {{ padding: 3px 12px; }}
#foot {{ background: {c['bg']}; color: {c['dim']}; border-top: 1px solid {c['line']}; padding: 0 12px; }}
#dim, #hint {{ color: {c['dim']}; }}
QTreeView {{ background: {c['side']}; border: 0; outline: 0; }}
QTableView {{ background: {c['bg']}; border: 0; outline: 0; }}
QHeaderView {{ background: {c['bar']}; border: 0; }}
QHeaderView::section {{ background: {c['bar']}; color: {c['dim']}; border: 0;
    border-bottom: 1px solid {c['line']}; padding: 0 10px; height: 29px; }}
QHeaderView::up-arrow, QHeaderView::down-arrow {{ image: none; width: 0; height: 0; }}
QHeaderView::section:hover {{ color: {c['fg']}; }}
QLineEdit, QPlainTextEdit, QListWidget {{ background: {c['field']}; border: 1px solid {c['line']}; border-radius: 6px;
    padding: 4px 8px; selection-background-color: {c['acc']}; selection-color: #ffffff; }}
QLineEdit:focus {{ border-color: {c['acc']}; }}
QLineEdit#cell {{ border-radius: 0; padding: 0 8px; border-color: {c['acc']}; }}
QListWidget#albums {{ background: {c['bg']}; border: 0; border-radius: 0; padding: 6px; }}
#home {{ background: {c['bg']}; }}
QLabel#homehead {{ font-size: 15px; font-weight: 700; }}
QLabel#homehead[link="true"]:hover {{ text-decoration: underline; }}
QPushButton#pill {{ background: transparent; border: 1px solid {c['off']}; border-radius: 11px; padding: 2px 11px; color: {c['fg']}; }}
QPushButton#pill[state="done"] {{ color: {c['good']}; border-color: {c['good']}; }}
QPushButton#pill[state="none"] {{ color: {c['dim']}; }}
QPushButton#pill:hover {{ background: {c['hover']}; border-color: {c['acc']}; }}
QPushButton#homelink {{ background: transparent; border: 0; padding: 2px 4px; color: {c['acc']}; }}
QPushButton#homelink:hover {{ text-decoration: underline; }}
QPushButton#nav {{ background: transparent; border: 0; border-radius: 6px; padding: 5px 12px; text-align: left;
    font-weight: 600; color: {c['dim']}; }}
QPushButton#nav:hover {{ background: {c['hover']}; color: {c['fg']}; }}
QPushButton#nav:checked {{ background: {c['sel_idle']}; color: {c['fg']}; }}
QPushButton#nav:disabled {{ color: {c['off']}; background: transparent; }}
QPushButton#djbtn {{ background: transparent; border: 1px solid {c['off']}; border-radius: 6px; padding: 0;
    font-size: 11px; font-weight: 700; color: {c['dim']}; }}
QPushButton#djbtn:hover {{ background: {c['hover']}; color: {c['fg']}; }}
QPushButton#djbtn:checked {{ border-color: {c['acc']}; color: {c['acc']}; }}
QPushButton#tab::menu-indicator {{ image: none; width: 0; }}
QPushButton#tab {{ background: transparent; border: 0; border-radius: 12px; padding: 4px 14px; font-weight: 600;
    color: {c['dim']}; }}
QPushButton#tab:hover {{ background: {c['hover']}; color: {c['fg']}; }}
QPushButton#tab:checked {{ background: {c['sel_idle']}; color: {c['fg']}; }}
QLabel#genres {{ font-size: 14px; font-weight: 600; }}
QLabel#bio {{ color: {c['fg']}; }}
#traktorpane {{ background: {c['side']}; border-right: 1px solid {c['line']}; }}
#traktorlists {{ background: {c['side']}; border: 0; }}
#traktorlists::item {{ padding: 3px 4px; }}
#mixpanel QPushButton {{ padding-left: 8px; padding-right: 8px; }}
#mixpanel {{ background: {c['side']}; border-left: 1px solid {c['line']}; }}
QListWidget#plan {{ background: {c['side']}; border: 0; border-top: 1px solid {c['line']}; border-radius: 0; padding: 0; }}
QLineEdit#planname {{ background: transparent; border-color: transparent; font-size: 16px; font-weight: 700; }}
QLineEdit#planname:hover {{ border-color: {c['line']}; }}
QLineEdit#planname:focus {{ border-color: {c['acc']}; background: {c['field']}; }}
QLabel#albumtitle {{ font-size: 26px; font-weight: 700; }}
QPushButton#artistlink {{ background: transparent; border: 0; padding: 0; text-align: left; font-size: 15px;
    font-weight: 600; color: {c['fg']}; }}
QPushButton#artistlink:hover:enabled {{ text-decoration: underline; }}
QLabel#pagetitle {{ font-size: 22px; font-weight: 700; }}
#pagehead {{ background: {c['bg']}; }}
QListWidget#titles {{ background: {c['bg']}; border: 0; border-radius: 0; padding: 0 12px; }}
QListWidget#titles::item {{ padding: 5px 8px; border-radius: 5px; }}
QListWidget#titles::item:hover {{ background: {c['hover']}; }}
#navline {{ background: {c['line']}; }}
QListWidget::item {{ padding: 2px; }}
QListWidget::item:selected {{ background: {c['sel']}; color: {c['fg']}; }}
QPushButton {{ background: {c['hover']}; border: 1px solid {c['line']}; border-radius: 6px; padding: 6px 16px; }}
QPushButton:hover {{ border-color: {c['acc']}; }}
QPushButton:default {{ background: {c['acc']}; color: {'#0d1b28' if c['bg'] == DARK['bg'] else '#ffffff'};
    border-color: {c['acc']}; }}
QPushButton:disabled {{ color: {c['off']}; background: {c['bar']}; border-color: {c['line']}; }}
QRadioButton::indicator {{ width: 13px; height: 13px; border-radius: 7px; border: 1px solid {c['dim']};
    background: {c['field']}; }}
#online::item {{ padding: 4px 0; }}
#online::item:selected, #online::branch:selected {{ background: {c['hover']}; color: {c['fg']}; }}
#online::indicator {{ width: 13px; height: 13px; border-radius: 3px; border: 1px solid {c['dim']}; background: {c['field']}; }}
#online::indicator:checked {{ border: 1px solid {c['acc']}; background: {c['acc']}; }}
QRadioButton::indicator:hover {{ border-color: {c['acc']}; }}
QRadioButton::indicator:checked {{ border-color: {c['acc']}; background: qradialgradient(cx:0.5, cy:0.5, radius:0.5,
    fx:0.5, fy:0.5, stop:0 {c['acc']}, stop:0.55 {c['acc']}, stop:0.65 {c['field']}, stop:1 {c['field']}); }}
QMenu {{ background: {c['bar']}; border: 1px solid {c['line']}; padding: 5px; }}
QMenu::item {{ padding: 6px 26px 6px 24px; border-radius: 4px; }}
QMenu::item:selected {{ background: {c['sel']}; }}
QMenu::item:disabled {{ color: {c['off']}; }}
QMenu::separator {{ height: 1px; background: {c['line']}; margin: 5px 8px; }}
QTabWidget::pane {{ border: 0; border-top: 1px solid {c['line']}; }}
QTabBar::tab {{ background: transparent; color: {c['dim']}; padding: 8px 14px; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {c['fg']}; border-bottom-color: {c['acc']}; }}
QTabBar::tab:hover {{ color: {c['fg']}; }}
QSplitter::handle {{ background: {c['line']}; }}
QScrollBar {{ background: transparent; border: 0; }}
QScrollBar:vertical {{ width: 11px; }}
QScrollBar:horizontal {{ height: 11px; }}
QScrollBar::handle {{ background: {c['off']}; border-radius: 3px; margin: 2px; }}
QScrollBar::handle:vertical {{ min-height: 32px; margin: 2px 2px 2px 3px; }}
QScrollBar::handle:horizontal {{ min-width: 32px; }}
QScrollBar::handle:hover {{ background: {c['dim']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QAbstractScrollArea::corner {{ background: transparent; }}
"""


def is_dark():
    return colors.get("bg") == DARK["bg"]


def logo_path(dark):
    """Weißes Logo für dunklen Grund, schwarzes für hellen."""
    return resource_path(os.path.join("seplayer", "assets", "icon_dark.png" if dark else "icon.png"))


def taskbar_is_dark():
    """Die Windows-Taskleiste hat ihr eigenes Hell/Dunkel, unabhängig vom Design im SePlayer."""
    if sys.platform != "win32":
        return is_dark()
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return not winreg.QueryValueEx(key, "SystemUsesLightTheme")[0]
    except OSError:
        return False


def install_translation(app):
    """Deutsche Qt-Texte: „Strg“ in Menüs, Ja/Nein in Rückfragen."""
    if not app.findChild(QTranslator, "qt_de"):
        tr = QTranslator(app)
        tr.setObjectName("qt_de")
        if tr.load("qtbase_de", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
            app.installTranslator(tr)


def apply(app, dark):
    """Schema umschalten. Titelleisten von Dialogen färbt Qt über das Farbschema selbst mit."""
    colors.clear()
    colors.update(DARK if dark else LIGHT)
    c = colors
    app.setStyle("Fusion")
    hints = app.styleHints()
    if hasattr(hints, "setColorScheme"):  # Qt >= 6.8
        hints.setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
    if sys.platform == "win32":
        font = QFont("Segoe UI")
        font.setPixelSize(13)
        app.setFont(font)
    pal = QPalette()
    for role, name in ((QPalette.Window, "bg"), (QPalette.WindowText, "fg"), (QPalette.Base, "field"),
                       (QPalette.AlternateBase, "side"), (QPalette.Text, "fg"), (QPalette.Button, "bar"),
                       (QPalette.ButtonText, "fg"), (QPalette.Highlight, "acc"),
                       (QPalette.PlaceholderText, "dim"), (QPalette.ToolTipBase, "bar"),
                       (QPalette.ToolTipText, "fg"), (QPalette.Mid, "line"), (QPalette.Link, "acc"),
                       (QPalette.Accent, "acc")):
        pal.setColor(role, QColor(c[name]))
    pal.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    for role in (QPalette.Text, QPalette.ButtonText, QPalette.WindowText):
        pal.setColor(QPalette.Disabled, role, QColor(c["off"]))
    app.setPalette(pal)
    app.setStyleSheet(_stylesheet(c))
