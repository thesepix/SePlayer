"""Kleine Bausteine: Icon-Knöpfe, Schieberegler, kürzende Beschriftung, Cover, obere Zeile."""
import html
import sys

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QSizePolicy,
                               QPushButton, QSlider, QWidget)

from seplayer.util import format_size

from . import theme


class IconButton(QAbstractButton):
    def __init__(self, name, tip, size=(34, 28), round_=False, parent=None):
        super().__init__(parent)
        self.name = name
        self.round = round_
        self.tint = "acc"
        self.icon_size = 18
        self.active = False  # in Akzentfarbe (eingeschaltet)
        self.setFixedSize(QSize(*size))
        self.setFocusPolicy(Qt.NoFocus)  # die Tasten bleiben bei Baum/Liste
        self.setAttribute(Qt.WA_Hover)
        self.set_tip(tip)

    def set_tip(self, tip):
        self.setToolTip(tip)
        self.setAccessibleName(tip)

    def set_icon(self, name, active=None):
        self.name = name
        if active is not None:
            self.active = active
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c, r = theme.colors, QRectF(self.rect())
        hover = self.underMouse() and self.isEnabled()
        if self.round:
            p.setOpacity(0.86 if hover else 1.0)
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color("fg"))
            p.drawEllipse(r.adjusted(0.5, 0.5, -0.5, -0.5))
            fg, size = c["bar"], 19
        else:
            if hover or self.isDown():
                p.setPen(Qt.NoPen)
                p.setBrush(theme.color("line" if self.isDown() else "hover"))
                p.drawRoundedRect(r, 5, 5)
            fg, size = c[self.tint] if self.active else c["fg"] if hover else c["dim"], self.icon_size
        theme.draw_icon(p, self.name, QRectF(r.center().x() - size / 2, r.center().y() - size / 2, size, size), fg)


class WindowButton(IconButton):
    """Minimieren/Maximieren/Schließen (nur Windows): volle Höhe, Schließen wird rot."""

    def __init__(self, name, tip):
        super().__init__(name, tip, (44, TopBar.HEIGHT - 1))

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        hover, close = self.underMouse(), self.name == "win_close"
        if hover:
            p.fillRect(self.rect(), QColor("#c42b1c") if close else theme.color("line"))
        fg = "#ffffff" if hover and close else theme.colors["fg" if hover else "dim"]
        theme.draw_icon(p, self.name, QRectF(self.width() / 2 - 9, self.height() / 2 - 9, 18, 18), fg)


class Slider(QSlider):
    """Schieberegler, der beim Klick direkt an die Stelle springt."""

    def __init__(self, maximum, name, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.setRange(0, maximum)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedHeight(18)
        self.setAttribute(Qt.WA_Hover)
        self.setAccessibleName(name)

    def _value_at(self, x):
        span = max(1.0, self.width() - 14.0)
        return round(max(0.0, min(1.0, (x - 7.0) / span)) * self.maximum())

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.setSliderDown(True)
            self.setSliderPosition(self._value_at(event.position().x()))

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self.setSliderPosition(self._value_at(event.position().x()))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.isSliderDown():
            self.setSliderDown(False)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        cy, w = self.height() / 2.0, self.width() - 14.0
        x = 7.0 + w * (self.sliderPosition() / self.maximum() if self.maximum() else 0)
        p.setBrush(theme.color("off"))
        p.drawRoundedRect(QRectF(7, cy - 2, w, 4), 2, 2)
        if not self.isEnabled():
            return
        p.setBrush(theme.color("acc"))
        p.drawRoundedRect(QRectF(7, cy - 2, x - 7, 4), 2, 2)
        r = 7 if self.underMouse() or self.isSliderDown() else 5.5
        p.drawEllipse(QRectF(x - r, cy - r, 2 * r, 2 * r))


class NowLabel(QWidget):
    """„Titel  Interpret · Album“ in einer Zeile, rechts gekürzt."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._title, self._rest = "", ""
        self.setFixedHeight(20)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_text(self, title, rest):
        self._title, self._rest = title, rest
        self.setToolTip(f"{title}\n{rest}".strip())
        self.setAccessibleName(f"{title} {rest}".strip())
        self.update()

    def text(self):
        return f"{self._title} {self._rest}".strip()

    def paintEvent(self, _event):
        p = QPainter(self)
        font = self.font()
        font.setBold(True)
        p.setFont(font)
        p.setPen(theme.color("fg"))
        fm, r = p.fontMetrics(), self.rect().adjusted(7, 0, 0, 0)
        title = fm.elidedText(self._title, Qt.ElideRight, r.width())
        p.drawText(r, Qt.AlignVCenter, title)
        r.setLeft(r.left() + fm.horizontalAdvance(title) + 9)
        if r.width() > 30:
            p.setFont(self.font())
            p.setPen(theme.color("dim"))
            p.drawText(r, Qt.AlignVCenter, p.fontMetrics().elidedText(self._rest, Qt.ElideRight, r.width()))


class OfferBar(QFrame):
    """Schmale Leiste: woanders zuletzt gehörten Titel hier weiterhören. Drängt sich nicht auf, kein Dialog."""
    accepted = Signal()
    dismissed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("offer")
        self.setFixedHeight(40)
        self._title = ""
        self.label, self.detail = QLabel(), QLabel()
        for w in (self.label, self.detail):
            w.setTextFormat(Qt.PlainText)  # Text kommt vom Server
        self.label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.detail.setObjectName("dim")
        self.play = QPushButton("Weiterhören")
        self.play.setObjectName("small")
        self.play.setFocusPolicy(Qt.NoFocus)
        self.play.clicked.connect(self.accepted)
        self.close_btn = IconButton("win_close", "Nicht jetzt", (28, 28))
        self.close_btn.clicked.connect(self.dismissed)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 8, 0)
        lay.setSpacing(10)
        lay.addWidget(self.label, 1)
        lay.addWidget(self.detail)
        lay.addWidget(self.play)
        lay.addWidget(self.close_btn)
        self.hide()

    def set_offer(self, title, detail):
        self._title = title
        self.detail.setText(detail)
        self.label.setToolTip(html.escape(title))
        self._elide()

    def _elide(self):
        self.label.setText(self.label.fontMetrics().elidedText(
            f"Weiterhören: {self._title}", Qt.ElideRight, self.label.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def showEvent(self, event):
        super().showEvent(event)
        self.layout().activate()
        self._elide()


class CheckMenu(QMenu):
    """Menü mit Häkchen, das beim Anklicken offen bleibt: mehrere Playlists hintereinander wählen."""

    def mouseReleaseEvent(self, event):
        action = self.actionAt(event.position().toPoint())
        if action and action.isCheckable() and action.isEnabled():
            action.trigger()
        else:
            super().mouseReleaseEvent(event)


class CollectBar(QFrame):
    """Leiste über der Liste: Playlist wählen, dann genügt in jeder Zeile ein Klick auf das Plus."""
    closed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("collect")
        self.setFixedHeight(38)
        self.pick = QPushButton()
        self.pick.setObjectName("small")
        self.pick.setFocusPolicy(Qt.NoFocus)
        self.menu = QMenu(self.pick)
        self.pick.setMenu(self.menu)
        self.hint = QLabel("＋ in der Zeile fügt hinzu, ✓ nimmt wieder heraus")
        self.hint.setObjectName("dim")
        self.hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.close_btn = IconButton("win_close", "Fertig", (28, 28))
        self.close_btn.clicked.connect(self.closed)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 8, 0)
        lay.setSpacing(10)
        lay.addWidget(QLabel("Sammeln in"))
        lay.addWidget(self.pick)
        lay.addWidget(self.hint, 1)
        lay.addWidget(self.close_btn)
        self.hide()


class CoverView(QWidget):
    love_clicked = Signal()
    BADGE = 38

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pm = QPixmap()
        self._scaled = None
        self.info = ""
        self.love = None  # None = kein Herz, sonst: ist dieses Album ein Lieblingsalbum?
        self._on_badge = self._pressed = False
        self.setMouseTracking(True)
        self.setMinimumHeight(90)

    def set_cover(self, data):
        pm = QPixmap()
        if data:
            pm.loadFromData(data)
        self._pm, self._scaled = pm, None
        self.info = ""  # z. B. „500 × 500 Pixel  ·  84 KB  ·  JPEG“
        if not pm.isNull():
            kind = {b"\xff\xd8": "JPEG", b"\x89P": "PNG", b"GI": "GIF", b"BM": "BMP", b"RI": "WebP"}.get(bytes(data[:2]))
            self.info = "  ·  ".join(filter(None, (f"{pm.width()} × {pm.height()} Pixel", format_size(len(data)), kind)))
        self.setToolTip(self.info)
        self.update()

    def set_love(self, love):
        if love != self.love:
            self.love = love
            self.update()

    def _badge(self):
        """Platz des Herzens: unten rechts im Cover."""
        side = max(10, min(self.width(), self.height()) - 24)
        x, y = (self.width() + side) / 2, (self.height() + side) / 2
        return QRectF(x - self.BADGE - 8, y - self.BADGE - 8, self.BADGE, self.BADGE)

    def mouseMoveEvent(self, event):
        on = self.love is not None and self._badge().contains(event.position())
        if on != self._on_badge:
            self._on_badge = on
            self.setCursor(Qt.PointingHandCursor if on else Qt.ArrowCursor)
            self.setToolTip(("Aus Lieblingsalben entfernen" if self.love else "Zu Lieblingsalben") if on else self.info)
            self.update()

    def leaveEvent(self, _event):
        self._on_badge = False
        self.update()

    def mousePressEvent(self, event):
        self._pressed = event.button() == Qt.LeftButton and self.love is not None \
            and self._badge().contains(event.position())

    def mouseReleaseEvent(self, event):
        pressed, self._pressed = self._pressed, False
        if pressed and self._badge().contains(event.position()):
            self.love_clicked.emit()

    def mouseDoubleClickEvent(self, event):
        # auf dem Herz selbst hat schon der erste Klick umgeschaltet
        if event.button() == Qt.LeftButton and self.love is not None and not self._badge().contains(event.position()):
            self.love_clicked.emit()

    def _paint_love(self, p):
        if self.love is None:
            return
        r = self._badge()
        p.setClipping(False)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 190 if self._on_badge else 140))
        p.drawEllipse(r)
        size = 25 if self._on_badge else 23
        theme.draw_icon(p, "heart_on" if self.love else "heart",
                        QRectF(r.center().x() - size / 2, r.center().y() - size / 2 + 0.5, size, size),
                        "#ff5c7a" if self.love else "#ffffff")

    def has_cover(self):
        return not self._pm.isNull()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        side = max(10, min(self.width(), self.height()) - 24)
        box = QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)
        if self._pm.isNull():
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color("hover"))
            p.drawRoundedRect(box, 5, 5)
            s = min(44.0, side / 2)
            theme.draw_icon(p, "note", QRectF(box.center().x() - s / 2, box.center().y() - s / 2, s, s),
                            theme.colors["off"])
            self._paint_love(p)
            return
        dpr = self.devicePixelRatioF()
        want = round(side * dpr)
        if self._scaled is None or self._scaled[0] != want:
            pm = self._pm.scaled(want, want, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            pm.setDevicePixelRatio(dpr)
            self._scaled = (want, pm)
        pm = self._scaled[1]
        w, h = pm.width() / dpr, pm.height() / dpr
        target = QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)
        clip = QPainterPath()
        clip.addRoundedRect(target, 5, 5)
        p.setClipPath(clip)
        p.drawPixmap(target.topLeft(), pm)
        self._paint_love(p)


class Breadcrumb(QLabel):
    """Pfad als „Music › Label › Album“; die oberen Ebenen sind anklickbar."""

    navigate = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._parts = []
        self.setTextFormat(Qt.RichText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setFocusPolicy(Qt.NoFocus)
        self.linkActivated.connect(self._on_link)

    def set_parts(self, parts):
        """[(Name, Pfad)] von oben nach unten; nur so viele Ebenen, wie Platz haben."""
        self._parts = list(parts)
        self.setToolTip(parts[-1][1] if parts else "")
        self._render()

    def _on_link(self, href):
        self.navigate.emit(self._parts[int(href)][1])

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._render()

    def _render(self):
        if not self._parts:
            self.setText("")
            return
        fm, sep, width = self.fontMetrics(), "  ›  ", self.width()
        last = fm.elidedText(self._parts[-1][0], Qt.ElideRight, max(20, width))
        used, start = fm.horizontalAdvance(last), len(self._parts) - 1
        while start > 0:
            used += fm.horizontalAdvance(self._parts[start - 1][0] + sep) + 2
            if used > width:
                break
            start -= 1
        dim = theme.colors["dim"]
        out = "".join(f'<a href="{i}" style="color:{dim};text-decoration:none">{html.escape(self._parts[i][0])}</a>'
                      f'<span style="color:{dim}">&nbsp;&nbsp;›&nbsp;&nbsp;</span>'
                      for i in range(start, len(self._parts) - 1))
        self.setText(f'<span style="white-space:pre">{out}{html.escape(last)}</span>')


class Logo(QWidget):
    """SePlayer-Logo in der oberen Zeile, hell oder dunkel passend zum Design."""

    SIZE = 22

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(self.SIZE + 8, self.SIZE)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)  # dort lässt sich das Fenster ziehen
        self._pixmaps = {dark: QPixmap(theme.logo_path(dark)) for dark in (True, False)}

    def paintEvent(self, _event):
        p = QPainter(self)
        dpr = self.devicePixelRatioF()
        px = self._pixmaps[theme.is_dark()].scaledToWidth(round(self.SIZE * dpr), Qt.SmoothTransformation)
        px.setDevicePixelRatio(dpr)
        p.drawPixmap(6, 0, px)


class TopBar(QFrame):
    """Die eine obere Zeile. Unter Windows/macOS ist sie zugleich die Titelleiste. macOS zeichnet
    seine Ampel selbst (links bleibt Platz), unter Windows stehen rechts eigene Fensterknöpfe;
    unter Linux behält das Fenster seinen normalen Rahmen."""

    HEIGHT = 36

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("topbar")
        self.setFixedHeight(self.HEIGHT)
        lay = QHBoxLayout(self)
        lay.setSpacing(3)
        windows = sys.platform == "win32"
        lay.setContentsMargins(78 if sys.platform == "darwin" else 6, 0, 0 if windows else 6, 1)
        self.menu_btn = IconButton("menu", "Menü")
        self.side_btn = IconButton("sidebar", "Seitenleiste ein/aus")
        self.where = Breadcrumb()
        self.search = QLineEdit(placeholderText="In der Liste suchen")
        self.search.setClearButtonEnabled(True)
        self.search.setToolTip("Filtert die angezeigten Titel (Strg+F)")
        self.search.setAccessibleName("In der Liste suchen")
        self.search.setFixedHeight(26)
        self.search.setMinimumWidth(90)
        self.search.setMaximumWidth(290)
        self.collect_btn = IconButton("playlist_add", "Titel für eine Playlist sammeln (Strg+P)")
        self.collect_btn.icon_size = 21
        self.collect_btn.hide()
        self.heart_btn = IconButton("heart", "")
        self.heart_btn.tint, self.heart_btn.icon_size = "heart", 22
        self.heart_btn.hide()
        self.theme_btn = IconButton("moon", "Hell/Dunkel umschalten")
        self.mini_btn = IconButton("mini", "Mini-Player ein/aus")
        self.logo = Logo()
        for w in (self.logo, self.menu_btn, self.side_btn):
            lay.addWidget(w)
        lay.addSpacing(6)
        lay.addWidget(self.where, 5)
        lay.addWidget(self.heart_btn)
        lay.addWidget(self.collect_btn)
        lay.addSpacing(8)
        lay.addWidget(self.search, 3)
        lay.addStretch(2)
        lay.addWidget(self.theme_btn)
        lay.addWidget(self.mini_btn)
        self.max_btn = None
        if windows:
            lay.addSpacing(6)
            self.min_btn = WindowButton("win_min", "Minimieren")
            self.max_btn = WindowButton("win_max", "Maximieren")
            self.close_btn = WindowButton("win_close", "Schließen")
            self.min_btn.clicked.connect(lambda: self.window().showMinimized())
            self.max_btn.clicked.connect(self._toggle_max)
            self.close_btn.clicked.connect(lambda: self.window().close())
            for b in (self.min_btn, self.max_btn, self.close_btn):
                lay.addWidget(b)

    def update_max_button(self):
        if self.max_btn:
            big = self.window().isMaximized()
            self.max_btn.set_icon("win_restore" if big else "win_max")
            self.max_btn.set_tip("Verkleinern" if big else "Maximieren")

    def _toggle_max(self):
        w = self.window()
        if w.maximumHeight() > 10000:  # nicht im Mini-Player
            w.showNormal() if w.isMaximized() else w.showMaximized()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.window().windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._toggle_max()
