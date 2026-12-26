"""Kleine Bausteine: Icon-Knöpfe, Schieberegler, kürzende Beschriftung, Cover, obere Zeile."""
import html
import sys

from PySide6.QtCore import QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QSizePolicy,
                               QPushButton, QSlider, QWidget)

from seplayer.util import format_size

from . import theme


class IconButton(QAbstractButton):
    def __init__(self, name, tip, size=(34, 28), round_=False, parent=None):
        super().__init__(parent)
        self.name = name
        self.round = round_
        self.icon_size = 18
        self.active = False  # in Akzentfarbe (eingeschaltet)
        self.color = "acc"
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
            fg, size = c["bar"], round(self.width() * 0.47)
        else:
            if hover or self.isDown():
                p.setPen(Qt.NoPen)
                p.setBrush(theme.color("line" if self.isDown() else "hover"))
                p.drawRoundedRect(r, 5, 5)
            if not self.isEnabled():
                p.setOpacity(0.35)
            fg, size = c[self.color] if self.active else c["fg"] if hover else c["dim"], self.icon_size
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
    """Schieberegler, der beim Klick direkt an die Stelle springt. Die ganze Höhe ist Trefferfläche."""

    HEIGHT, LINE = 30, 4

    def __init__(self, maximum, name, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.setRange(0, maximum)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedHeight(self.HEIGHT)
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
        near, h = self.isEnabled() and (self.underMouse() or self.isSliderDown()), self.LINE
        p.drawRoundedRect(QRectF(7, cy - h / 2, w, h), h / 2, h / 2)
        if not self.isEnabled():
            return
        p.setBrush(theme.color("acc"))
        p.drawRoundedRect(QRectF(7, cy - h / 2, x - 7, h), h / 2, h / 2)
        r = h / 2 + (5 if near else 3.5)
        p.drawEllipse(QRectF(x - r, cy - r, 2 * r, 2 * r))


class SeekBar(Slider):
    """Position im Titel: ein schmaler Streifen mit großer unsichtbarer Trefferfläche bis zum unteren Rand."""

    HEIGHT, LINE = 58, 6

    def __init__(self, maximum, name, parent=None):
        super().__init__(maximum, name, parent)
        self.setCursor(Qt.PointingHandCursor)


class PlayBar(QFrame):
    """Die Leiste unten. In schmalen Fenstern macht sie Platz, damit die Abspielleiste lang genug bleibt."""

    def __init__(self):
        super().__init__()
        self.setObjectName("playbar")
        self.narrow, self.tiny = [], []    # Teile, die unter 900 bzw. 680 Punkten Breite verschwinden
        self.cover = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit(event.size().width())

    def fit(self, width):
        for part in self.narrow:
            part.setVisible(width >= 900)
        for part in self.tiny:
            part.setVisible(width >= 680)
        if self.cover:
            self.cover.setFixedSize(*(68, 68) if width >= 900 else (52, 52))


class NowLabel(QWidget):
    """„Titel  Interpret · Album“ in einer Zeile, rechts gekürzt. Der Interpret ist ein Link, wenn er eine Seite hat."""
    clicked = Signal()
    artist_clicked = Signal()

    def _on_artist(self, event):
        return bool(self._artist) and self._parts()[1][1].contains(event.position().toPoint())

    def mousePressEvent(self, event):
        event.setAccepted(event.button() == Qt.LeftButton)
        self._pressed = self._on_artist(event) and self.has_page()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            on = self._on_artist(event)
            if self._pressed and on:
                self.artist_clicked.emit()
            elif not self._pressed:
                self.clicked.emit()

    def mouseMoveEvent(self, event):
        on = self._on_artist(event)
        if on != self._over:
            self._over = on
            self._link = on and self.has_page()
            self.setToolTip(f"Zur Künstlerseite: {self._artist}" if self._link else self._tip)
            self.update()

    def leaveEvent(self, _event):
        self._over = self._link = False
        self.setToolTip(self._tip)
        self.update()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._title = self._artist = self._album = self._tip = ""
        self._over = self._link = self._pressed = False
        self.has_page = lambda: False    # hat der Interpret eine Künstlerseite?
        self.setMouseTracking(True)
        self.setObjectName("now")  # größere Schrift aus theme.py
        self.setFixedHeight(24)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_text(self, title, artist, album):
        self._title, self._artist, self._album = title, artist, album
        self._over = self._link = False
        rest = "  ·  ".join(filter(None, (artist, album)))
        self._tip = f"{title}\n{rest}".strip()
        self.setToolTip(self._tip)
        self.setAccessibleName(f"{title} {rest}".strip())
        self.update()

    def text(self):
        return f"{self._title} {'  ·  '.join(filter(None, (self._artist, self._album)))}".strip()

    def _parts(self):
        """[(Text, Rechteck)]: Titel, Interpret, Rest; so gekürzt, wie Platz ist."""
        bold = self.font()
        bold.setBold(True)
        out, left = [], 7
        album = ("  ·  " if self._artist else "") + self._album if self._album else ""
        for text, fm, gap in ((self._title, QFontMetrics(bold, self), 9), (self._artist, self.fontMetrics(), 0), (album, self.fontMetrics(), 0)):
            room = self.width() - left
            text = fm.elidedText(text, Qt.ElideRight, room) if room > 30 or not out else ""
            wide = fm.horizontalAdvance(text)
            out.append((text, QRect(left, 0, wide, self.height())))
            left += wide + gap
        return out

    def paintEvent(self, _event):
        p = QPainter(self)
        for n, (text, r) in enumerate(self._parts()):
            font = self.font()
            font.setBold(n == 0)
            font.setUnderline(n == 1 and self._link)
            p.setFont(font)
            p.setPen(theme.color("fg" if n == 0 or n == 1 and self._link else "dim"))
            p.drawText(r, Qt.AlignVCenter | Qt.TextDontClip, text)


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


class DoneBar(QFrame):
    """Schmale Leiste: ein neues Album ist fertig bewertet und kam gut an."""
    accepted = Signal(str)
    show_folder = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("offer")
        self.setFixedHeight(40)
        self.path = ""
        self.label = QLabel()
        self.label.setTextFormat(Qt.PlainText)
        self.label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.love, self.folder = QPushButton("Herz geben"), QPushButton("Ordner zeigen")
        self.close_btn = IconButton("win_close", "Nein", (28, 28))
        self.love.clicked.connect(lambda: (self.hide(), self.accepted.emit(self.path)))
        self.folder.clicked.connect(lambda: self.show_folder.emit(self.path))
        self.folder.setToolTip("Im Dateimanager, etwa um das Album in die Sammlung zu verschieben")
        self.close_btn.clicked.connect(self.hide)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 8, 0)
        lay.setSpacing(10)
        lay.addWidget(self.label, 1)
        for b in (self.love, self.folder):
            b.setObjectName("small")
            b.setFocusPolicy(Qt.NoFocus)
            lay.addWidget(b)
        lay.addWidget(self.close_btn)
        self.hide()

    def offer(self, path, name, average):
        self.path = path
        stars = f"{average:.1f}".replace(".", ",")
        self.label.setText(f"Fertig bewertet, im Schnitt {stars} Sterne: „{name}“. Soll es ein Lieblingsalbum werden?")
        self.show()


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
    def __init__(self, parent=None, margin=24):
        super().__init__(parent)
        self.margin = margin
        self._pm = QPixmap()
        self._scaled = None
        self.info = ""
        self._instead = QPixmap()

    def set_instead(self, image):
        """Quadratisch zugeschnitten zu sehen, solange es kein Cover gibt; None: nur die Note."""
        if image is None and self._instead.isNull():
            return
        side = min(image.width(), image.height()) if image is not None else 0
        self._instead = QPixmap.fromImage(image.copy((image.width() - side) // 2, (image.height() - side) // 4, side, side)) if side else QPixmap()
        self._scaled = None
        self.update()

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

    def has_cover(self):
        return not self._pm.isNull()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        side = max(10, min(self.width(), self.height()) - self.margin)
        box = QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)
        shown = self._instead if self._pm.isNull() else self._pm
        if shown.isNull():
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color("hover"))
            p.drawRoundedRect(box, 5, 5)
            s = min(44.0, side / 2)
            theme.draw_icon(p, "note", QRectF(box.center().x() - s / 2, box.center().y() - s / 2, s, s),
                            theme.colors["off"])
            return
        dpr = self.devicePixelRatioF()
        want = round(side * dpr)
        if self._scaled is None or self._scaled[0] != want:
            pm = shown.scaled(want, want, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            pm.setDevicePixelRatio(dpr)
            self._scaled = (want, pm)
        pm = self._scaled[1]
        w, h = pm.width() / dpr, pm.height() / dpr
        target = QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)
        clip = QPainterPath()
        clip.addRoundedRect(target, 5, 5)
        p.setClipPath(clip)
        p.drawPixmap(target.topLeft(), pm)


class Breadcrumb(QWidget):
    """Pfad als „Music › Label › Album“; die oberen Ebenen sind anklickbar."""

    navigate = Signal(str)
    SEP = "  ›  "

    def __init__(self, parent=None):
        super().__init__(parent)
        self._parts, self._shown = [], []  # gezeigt: [(Text, Rechteck, Ziel oder "")]
        self._hover = self._pressed = ""
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.setMouseTracking(True)

    def set_parts(self, parts):
        """[(Name, Pfad)] von oben nach unten; nur so viele Ebenen, wie Platz haben."""
        self._parts = list(parts)
        self._hover = self._pressed = ""
        self.setToolTip(parts[-1][1] if parts else "")
        self.setAccessibleName(" › ".join(name for name, _path in parts))
        self._arrange()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self):
        self._shown = []
        if self._parts:
            fm, width = self.fontMetrics(), self.width()
            gap = fm.horizontalAdvance(self.SEP)
            last = fm.elidedText(self._parts[-1][0], Qt.ElideRight, max(20, width))
            used, start = fm.horizontalAdvance(last), len(self._parts) - 1
            while start > 0:
                used += fm.horizontalAdvance(self._parts[start - 1][0]) + gap
                if used > width:
                    break
                start -= 1
            x = 0
            for name, path in self._parts[start:-1] + [(last, "")]:
                w = fm.horizontalAdvance(name)
                self._shown.append((name, QRect(x, 0, w, self.height()), path))
                x += w + gap
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        plain, line = self.font(), self.font()
        line.setUnderline(True)
        for i, (name, r, path) in enumerate(self._shown):
            on = bool(path) and path == self._hover
            p.setFont(line if on else plain)
            p.setPen(theme.color("fg" if on or i == len(self._shown) - 1 else "dim"))
            p.drawText(r, Qt.AlignVCenter | Qt.TextDontClip, name)
            if i < len(self._shown) - 1:
                p.setFont(plain)
                p.setPen(theme.color("dim"))
                p.drawText(QRect(r.right() + 1, 0, 60, r.height()), Qt.AlignVCenter, self.SEP)

    def _at(self, pos):
        return next((path for _name, r, path in self._shown if path and r.contains(pos.toPoint())), "")

    def _set_hover(self, path):
        if path != self._hover:
            self._hover = path
            self.setCursor(Qt.PointingHandCursor if path else Qt.ArrowCursor)
            self.update()

    def mouseMoveEvent(self, event):
        self._set_hover(self._at(event.position()))

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._set_hover("")

    def mousePressEvent(self, event):
        """Klick auf eine Ebene bleibt hier; überall sonst verschiebt die obere Zeile das Fenster."""
        self._pressed = self._at(event.position()) if event.button() == Qt.LeftButton else ""
        event.setAccepted(bool(self._pressed))

    def mouseReleaseEvent(self, event):
        pressed, self._pressed = self._pressed, ""
        if pressed and self._at(event.position()) == pressed:
            self.navigate.emit(pressed)

    def mouseDoubleClickEvent(self, event):
        event.setAccepted(bool(self._at(event.position())))  # nicht nebenbei das Fenster maximieren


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
        self.search = QLineEdit(placeholderText="Künstler, Alben und Titel suchen")
        self.search.setClearButtonEnabled(True)
        self.search.setToolTip("Sucht in der ganzen Sammlung (Strg+Umschalt+F)")
        self.search.setAccessibleName("Suchen")
        self.search.setFixedHeight(26)
        self.search.setMinimumWidth(90)
        self.search.setMaximumWidth(420)
        self.collect_btn = IconButton("playlist_add", "Titel für eine Playlist sammeln (Strg+P)")
        self.collect_btn.icon_size = 21
        self.collect_btn.hide()
        self.theme_btn = IconButton("moon", "Hell/Dunkel umschalten")
        self.mini_btn = IconButton("mini", "Mini-Player ein/aus")
        self.logo = Logo()
        self.back_btn = IconButton("back", "Zurück (Alt+←)")
        self.back_btn.setEnabled(False)
        for w in (self.logo, self.menu_btn, self.side_btn, self.back_btn):
            lay.addWidget(w)
        lay.addSpacing(6)
        lay.addWidget(self.where, 5)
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
