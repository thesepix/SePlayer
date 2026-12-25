"""Rechte Seite des Albumkopfs: Bild des Künstlers und kleine Cover seiner weiteren Alben."""
import os
import re

from PySide6.QtCore import QObject, QRectF, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QImage, QLinearGradient, QPainter, QPainterPath
from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

from seplayer import artistpic
from seplayer.artistpic import AUTO, MISSING, NONE, OWN
from seplayer.check import norm
from seplayer.missing import Artist, Busy, Offline, Refused

from . import theme
from .albums import _Covers, trim
from .collection import Job

ASK_MS = 700          # so lange muss ein Album offen sein, bevor online gefragt wird
REST_MS = 120_000     # Pause, wenn Discogs nicht zu erreichen ist
BIG = 1000            # größer wird kein Bild im Speicher gehalten


def _image(data):
    image = QImage.fromData(data) if data else QImage()
    return image.scaled(BIG, BIG, Qt.KeepAspectRatio, Qt.SmoothTransformation) if max(image.width(), image.height()) > BIG else image


class ArtistPictures(QObject):
    """Beschafft das Bild zum gezeigten Künstler, alles im Hintergrund."""
    ready = Signal(object)      # QImage, vielleicht leer
    note = Signal(str)

    def __init__(self, token, parent=None):
        super().__init__(parent)
        self.token, self.shelf = token, artistpic.Shelf()   # token(): Schlüssel für Discogs oder „“
        self.name, self.folder, self.albums, self.online = "", None, set(), False
        self._job = self._net = None
        self._timer = QTimer(self, singleShot=True, interval=ASK_MS)
        self._timer.timeout.connect(self._ask)
        self._rest = QTimer(self, singleShot=True, interval=REST_MS)

    def show(self, name, folder, albums, online):
        """`online`: darf gesucht werden? Bei Labels und Samplern nicht."""
        fresh = norm(name) != norm(self.name) or folder != self.folder
        self.albums, more = set(albums), online and not self.online
        self.name, self.folder, self.online = name, folder, online
        if fresh:
            self.ready.emit(QImage())
            self._stop_net()
            self._read()
        elif more:
            self._read()

    def _read(self):
        """Was schon da ist."""
        if self._job:
            self._job.cancelled = True
        self._timer.stop()
        name, folder, shelf = self.name, self.folder, self.shelf
        if not name or shelf.state(name) == NONE:
            self.ready.emit(QImage())
            return

        def work(_cancelled):
            own = artistpic.own_file(folder) if folder and shelf.state(name) != OWN else None
            if own:
                try:
                    with open(own, "rb") as fh:
                        image = _image(fh.read())
                    if not image.isNull():
                        return image
                except OSError:
                    pass
            return _image(shelf.data(name)) if shelf.state(name) in (OWN, AUTO) else QImage()
        self._job = Job(work)
        self._job.signals.done.connect(self._on_read)
        QThreadPool.globalInstance().start(self._job)

    def _on_read(self, image):
        self.ready.emit(image)
        if image.isNull() and self.online and self.token() and self.shelf.wants(self.name) and not self._rest.isActive():
            self._timer.start()

    def _stop_net(self):
        if self._net:
            self._net.cancelled = True
            self._net = None

    def _ask(self, following=False):
        """Bei Discogs holen. `following`: das nächste Bild statt des jetzigen."""
        self._stop_net()
        name, token, before = self.name, self.token(), self.shelf.get(self.name)
        artist = Artist(norm(name), name, 0, set(self.albums))

        def work(cancelled):
            try:
                photos = artistpic.Photos(token, cancelled)
                who = before.get("id") or photos.find(artist)
                urls = photos.pictures(who) if who else []
                if not urls:
                    return name, who, 0, 0, None, ""
                n = (before.get("n", 0) + 1) % len(urls) if following and before.get("state") == AUTO else 0
                return name, who, n, len(urls), artistpic.load(urls[n]), ""
            except (Busy, Offline, Refused) as exc:
                return name, "", 0, 0, None, str(exc)
            except Exception as exc:  # unerwartete Antwort
                return name, "", 0, 0, None, f"Unerwartete Antwort von Discogs ({type(exc).__name__})"
        self._net = Job(work)
        self._asked = following
        self._net.signals.done.connect(self._on_answer)
        QThreadPool.globalInstance().start(self._net)

    def _on_answer(self, answer):
        (name, who, n, count, data, problem), asked = answer, self._asked
        self._net = None
        if problem:
            self._rest.start()
            if asked:
                self.note.emit(problem)
            return
        image = _image(data)
        if image.isNull():
            if asked:
                self.note.emit(f"Discogs hat kein Bild von „{name}“")
            if self.shelf.state(name) in ("", MISSING):
                self._put(name, MISSING, id=who)
            return
        if asked and count == 1 and self.shelf.state(name) == AUTO:
            self.note.emit("Discogs hat nur dieses eine Bild")
        self._put(name, AUTO, data, id=who, n=n)
        if name == self.name:
            self.ready.emit(image)

    def _put(self, name, state, data=None, **more):
        try:
            self.shelf.put(name, state, data, **more)
            return True
        except OSError as exc:
            self.note.emit(f"Das Bild ließ sich nicht speichern: {exc.strerror or exc}")
            return False

    # ---------- Wünsche des Nutzers ----------
    def following(self):
        self._ask(True)

    def choose(self, path):
        try:
            with open(path, "rb") as fh:
                data = fh.read(artistpic.MOST)
        except OSError as exc:
            self.note.emit(f"Das Bild ließ sich nicht lesen: {exc.strerror or exc}")
            return
        if _image(data).isNull():
            self.note.emit("Das ist kein Bild, das SePlayer lesen kann")
        elif self._put(self.name, OWN, data):
            self._stop_net()
            self._read()

    def hide(self):
        self._stop_net()
        self._timer.stop()
        if self._put(self.name, NONE):
            self.ready.emit(QImage())

    def again(self):
        """„Kein Bild“ oder das eigene Bild zurücknehmen."""
        self.shelf.forget(self.name)
        self._rest.stop()
        self._read()

    def stop(self):
        self._timer.stop()
        self._stop_net()
        if self._job:
            self._job.cancelled = True


class AlbumStyles(QObject):
    """Was Discogs als Stil des gezeigten Albums nennt. Nur zum Ansehen, in die Dateien kommt davon nichts."""
    ready = Signal(object)      # Liste

    def __init__(self, pictures, parent=None):
        super().__init__(parent)
        self.token, self.shelf, self.want, self._net = pictures.token, pictures.shelf, None, None
        self._timer = QTimer(self, singleShot=True, interval=ASK_MS)
        self._timer.timeout.connect(self._ask)
        self._rest = QTimer(self, singleShot=True, interval=REST_MS)

    def show(self, artist, album):
        if (artist, album) == self.want:
            return
        self.stop()
        self.want = artist, album
        found = self.shelf.styles(artist, album) if artist and album else []
        self.ready.emit(found or [])
        if found is None and self.token() and not self._rest.isActive():
            self._timer.start()

    def _ask(self):
        want, token = self.want, self.token()

        def work(cancelled):
            try:
                return want, artistpic.Photos(token, cancelled).styles(*want)
            except Exception:  # nicht erreichbar oder unerwartete Antwort: später wieder
                return want, None
        self._net = Job(work)
        self._net.signals.done.connect(self._on_answer)
        QThreadPool.globalInstance().start(self._net)

    def _on_answer(self, answer):
        want, found = answer
        self._net = None
        if found is None:
            self._rest.start()
            self.want = None  # beim nächsten Mal wieder versuchen
            return
        try:
            self.shelf.put_styles(*want, found)
        except OSError:
            pass  # wird eben noch einmal gefragt
        if want == self.want:
            self.ready.emit(found)

    def stop(self):
        self._timer.stop()
        if self._net:
            self._net.cancelled = True
            self._net = None


class ArtistPicture(QWidget):
    """Füllt seine Fläche und läuft nach links in den Hintergrund aus."""
    RATIO = 1.2
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.image, self._scaled = QImage(), None
        self.setCursor(Qt.PointingHandCursor)
        self.hide()

    def set_image(self, image):
        self.image, self._scaled = image, None
        self.update()

    def wanted(self, height):
        """Breite bei dieser Höhe; 0 ohne Bild."""
        if self.image.isNull():
            return 0
        return round(height * self.RATIO)   # immer gleich breit, damit beim Durchklicken nichts springt

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, _event):
        if self.image.isNull():
            return
        p, dpr = QPainter(self), self.devicePixelRatioF()
        size = (round(self.width() * dpr), round(self.height() * dpr))
        if self._scaled is None or self._scaled[0] != size:
            big = self.image.scaled(*size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            # Hochformat: oben weniger abschneiden, dort sind die Gesichter
            part = big.copy((big.width() - size[0]) // 2, (big.height() - size[1]) // 4, *size)
            part.setDevicePixelRatio(dpr)
            self._scaled = (size, part)
        p.drawImage(0, 0, self._scaled[1])
        fade = QLinearGradient(0, 0, self.width(), 0)
        for at, alpha in ((0, 255), (0.15, 215), (0.45, 70), (0.7, 0)):
            color = theme.color("bg")
            color.setAlpha(alpha)
            fade.setColorAt(at, color)
        p.fillRect(self.rect(), fade)


class _Strip(QWidget):
    SIDE, GAP, TEXT = 108, 12, 20
    opened = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.albums, self.covers, self.hover, self._job, self.count = [], {}, -1, None, 0
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(self.SIDE + self.TEXT)

    def set_count(self, count):
        if count != self.count:
            self.count = count
            self.setFixedWidth(max(1, count * (self.SIDE + self.GAP) - self.GAP))
        self.load()

    def load(self):
        trim(self.covers, [a.path for a in self.albums])
        want = [a.path for a in self.albums[:self.count] if a.path not in self.covers]
        if self._job and self._job.paths == want:
            return
        self.stop()
        if want:
            self._job = _Covers(want, round(self.SIDE * self.devicePixelRatioF()))
            self._job.signals.loaded.connect(self._on_cover)
            QThreadPool.globalInstance().start(self._job)

    def stop(self):
        if self._job:
            self._job.cancelled = True
            self._job = None

    def _on_cover(self, path, image):
        self.covers[path] = image
        self.update()

    def _at(self, pos):
        n = int(pos.x() // (self.SIDE + self.GAP))
        return n if 0 <= n < min(self.count, len(self.albums)) and pos.x() - n * (self.SIDE + self.GAP) < self.SIDE else -1

    def mouseMoveEvent(self, event):
        n = self._at(event.position())
        if n != self.hover:
            self.hover = n
            album = self.albums[n] if n >= 0 else None
            self.setToolTip(album.name if album else "")
            self.update()

    def leaveEvent(self, _event):
        self.hover = -1
        self.update()

    def mouseReleaseEvent(self, event):
        n = self._at(event.position())
        if event.button() == Qt.LeftButton and n >= 0:
            self.opened.emit(self.albums[n])

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        for n, album in enumerate(self.albums[:self.count]):
            box = QRectF(n * (self.SIDE + self.GAP), 0, self.SIDE, self.SIDE)
            image = self.covers.get(album.path)
            clip = QPainterPath()
            clip.addRoundedRect(box, 5, 5)
            p.save()
            p.setClipPath(clip)
            p.fillRect(box, theme.color("hover"))
            if image is None or image.isNull():
                theme.draw_icon(p, "note", QRectF(box.center().x() - 17, box.center().y() - 17, 34, 34), theme.colors["off"])
            else:
                w, h = (v * self.SIDE / max(image.width(), image.height()) for v in (image.width(), image.height()))
                p.drawImage(QRectF(box.center().x() - w / 2, box.center().y() - h / 2, w, h), image)
            p.restore()
            p.setPen(theme.color("fg" if n == self.hover else "dim"))
            p.drawText(QRectF(box.x(), self.SIDE + 3, self.SIDE, self.TEXT - 3), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(re.sub(r"^\[\d{4}\]\s*(?=.)", "", album.name), Qt.ElideRight, self.SIDE))


class MoreAlbums(QWidget):
    """„Mehr von …“: die Alben nach diesem, danach wieder von vorn."""
    MOST = 6

    def __init__(self, parent=None):
        super().__init__(parent)
        self.head = QPushButton()
        self.head.setObjectName("homelink")
        self.head.setCursor(Qt.PointingHandCursor)
        self.head.setFocusPolicy(Qt.NoFocus)
        self.strip = _Strip()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addStretch(1)
        lay.addWidget(self.head, 0, Qt.AlignLeft)
        lay.addWidget(self.strip)
        lay.addStretch(1)
        self.hide()

    def set_albums(self, artist, albums, current):
        here = os.path.normcase(current)
        at = next((n for n, a in enumerate(albums) if os.path.normcase(a.path) == here), -1)
        rest = [a for a in albums[at + 1:] + albums[:max(at, 0)] if a.path]
        self.head.setText(f"Mehr von {artist}".replace("&", "&&"))
        if rest != self.strip.albums:
            self.strip.albums = rest
            self.strip.update()

    def fit(self, width):
        """Zeigt so viele, wie passen; erst ab zweien (oder wenn es nur eines gibt)."""
        step, have = _Strip.SIDE + _Strip.GAP, len(self.strip.albums)
        count = min(self.MOST, have, max(0, (width + _Strip.GAP) // step))
        show = count >= min(2, max(have, 1))
        self.setVisible(show)
        if show:
            self.head.setMaximumWidth(max(count * step, 160))
            self.strip.set_count(count)
        return max(count * step - _Strip.GAP, 160) if show else 0
