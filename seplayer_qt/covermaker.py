"""Cover.jpg nach Wunsch des Nutzers: 500×500, klein wie „Für Web speichern“, daneben abgelegt und in jede Datei
eingebettet. Ersetzte Bilder kommen in den Papierkorb, nie endgültig weg."""
import os
import threading
import time

from PySide6.QtCore import QBuffer, QFile, QIODevice, Qt, Signal
from PySide6.QtGui import QColor, QImage, QImageReader, QImageWriter, QPainter
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMessageBox, QProgressDialog, QPushButton, QVBoxLayout)

from seplayer import artistinfo, coversearch, online
from seplayer import tags as taglib
from seplayer.check import COVER_NAME, COVER_SIDE, default_cover

from .jobs import send
from .widgets import CoverView

PICTURES = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff")
TARGET = 70 * 1024     # darunter liegen fast alle Cover, die der Nutzer selbst gemacht hat
QUALITIES = (88, 84, 80, 76, 72, 68, 64, 60, 55, 50)


def shrink(image):
    """QImage -> JPEG-Bytes, längste Seite 500, so gut wie es unter `TARGET` geht. Ohne EXIF und Vorschaubilder."""
    small = image.scaled(COVER_SIDE, COVER_SIDE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    if abs(small.width() - small.height()) <= 10:  # 1400×1396 und Ähnliches ist als Quadrat gemeint
        small = image.scaled(COVER_SIDE, COVER_SIDE, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    flat = QImage(small.size(), QImage.Format_RGB32)  # durchsichtige PNGs bekommen Weiß statt Schwarz
    flat.fill(QColor("white"))
    p = QPainter(flat)
    p.drawImage(0, 0, small)
    p.end()
    data = b""
    for quality in QUALITIES:
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        writer = QImageWriter(buf, b"jpeg")
        writer.setQuality(quality)
        writer.setOptimizedWrite(True)
        writer.setProgressiveScanWrite(True)
        if not writer.write(flat):
            return b""
        data = bytes(buf.data())
        if len(data) <= TARGET:
            break
    return data


def load(path):
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    reader.setDecideFormatFromContent(True)
    return reader.read()


def sources(folder, files):
    """[(Beschriftung, Pfad oder None, QImage)]: Bilder im Ordner und das Cover aus den Dateien. Zuerst eine genügend
    große Cover.jpg (die hat der Nutzer schon ausgesucht), dann nach Größe."""
    out = []
    for d in dict.fromkeys([folder, *(os.path.dirname(f) for f in files)]):
        try:
            names = sorted(os.listdir(d), key=str.casefold)
        except OSError:
            continue
        for name in names:
            if name.lower().endswith(PICTURES):
                image = load(os.path.join(d, name))
                if not image.isNull():
                    out.append((name, os.path.join(d, name), image))
    seen = set()
    for f in files:
        data = taglib.read_cover(f)
        if data and data not in seen:
            seen.add(data)
            image = QImage.fromData(data)
            if not image.isNull():
                out.append((f"aus der Datei {os.path.basename(f)}", None, image))
        if len(seen) >= 6:
            break
    side = lambda s: min(s[2].width(), s[2].height())
    return sorted(out, key=lambda s: (default_cover([s[0]]) is not None, s[0].casefold() != COVER_NAME.casefold() or side(s) < COVER_SIDE, -side(s)))


def save_cover(folder, data):
    """Schreibt Cover.jpg; eine vorhandene kommt vorher in den Papierkorb. Fehlertext oder ""."""
    target = os.path.join(folder, COVER_NAME)
    tmp = target + ".neu"
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
        if os.path.exists(target) and not QFile.moveToTrash(target):
            os.remove(tmp)
            return "Die alte Cover.jpg ließ sich nicht in den Papierkorb legen."
        os.replace(tmp, target)
    except OSError as exc:
        return str(exc)
    return ""


def trash(paths):
    """In den Papierkorb, nie endgültig weg. Rückgabe: Namen, bei denen es nicht ging."""
    return [os.path.basename(p) for p in paths if os.path.exists(p) and not QFile.moveToTrash(p)]


class TrashDialog(QDialog):
    """Dateien, die neben der Musik liegen: abhaken, was in den Papierkorb soll."""

    def __init__(self, parent, folder, paths):
        super().__init__(parent)
        self.setWindowTitle("Herumliegende Dateien")
        self.resize(560, 320)
        self.list = QListWidget()
        self.list.setSelectionMode(QListWidget.NoSelection)
        for path in paths:
            item = QListWidgetItem(os.path.relpath(path, folder))
            item.setData(Qt.UserRole, path)
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked)
            self.list.addItem(item)
        ok, cancel = QPushButton("In den Papierkorb"), QPushButton("Abbrechen")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(ok)
        foot.addWidget(cancel)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Diese Dateien gehören nicht zu deinem Album. Welche sollen in den Papierkorb?"))
        lay.addWidget(self.list, 1)
        lay.addLayout(foot)
        self.list.itemChanged.connect(lambda _item: ok.setEnabled(bool(self.chosen())))

    def chosen(self):
        items = map(self.list.item, range(self.list.count()))
        return [i.data(Qt.UserRole) for i in items if i.checkState() == Qt.Checked]


class CoverDialog(QDialog):
    """Links die gefundenen Bilder, rechts das fertige Cover. Eigene Bilder: hineinziehen, einfügen oder wählen."""

    done_files = Signal(list)
    _found = Signal(str, object)     # Beschriftung, QImage aus dem Netz
    _searched = Signal(str)          # fertig; Problem oder „“

    def __init__(self, parent, folder, files, guard, name="", token=""):
        super().__init__(parent)
        self.folder, self.files, self.guard, self.data, self.failed = folder, list(files), guard, b"", []
        self.name, self.token, self._stopped, self._online = name or os.path.basename(folder), token, False, 0
        self.setWindowTitle("Cover.jpg machen")
        self.setAcceptDrops(True)
        self.resize(720, 470)
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._show)
        self._images = []
        pick = QPushButton("Bild wählen …")
        pick.clicked.connect(self._pick)
        paste = QPushButton("Einfügen")
        paste.setToolTip("Bild aus der Zwischenablage (Strg+V)")
        paste.clicked.connect(self.paste)
        self.search = QPushButton("Im Netz suchen")
        self.search.setToolTip("Fragt MusicBrainz" + (" und Discogs" if token else "") + ". Gesendet werden nur Albumname und Künstler.")
        self.search.setEnabled(bool(self.files))
        self.search.clicked.connect(self.look_online)
        self._found.connect(self._on_found)
        self._searched.connect(self._on_searched)
        self.finished.connect(self._stop)
        self.hint = hint = QLabel("Du kannst ein Bild auch aus dem Browser oder Explorer hier hineinziehen.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        left = QVBoxLayout()
        left.addWidget(QLabel("Woraus?"))
        left.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(self.search)
        row.addWidget(pick)
        row.addWidget(paste)
        row.addStretch(1)
        left.addLayout(row)
        left.addWidget(hint)
        self.view = CoverView(margin=0)
        self.view.setFixedSize(300, 300)
        self.info = QLabel()
        self.info.setWordWrap(True)
        right = QVBoxLayout()
        right.addWidget(QLabel("So wird die Cover.jpg"))
        right.addWidget(self.view)
        right.addWidget(self.info)
        right.addStretch(1)
        top = QHBoxLayout()
        top.setSpacing(18)
        top.addLayout(left, 1)
        top.addLayout(right)
        self.embed = QCheckBox(f"Auch in {'die Datei' if len(self.files) == 1 else f'alle {len(self.files)} Dateien'} einbetten")
        self.embed.setChecked(True)
        self.others = [p for _l, p, _i in sources(folder, self.files)
                       if p and os.path.basename(p).casefold() != COVER_NAME.casefold()]
        self.trash = QCheckBox("1 altes Bild löschen" if len(self.others) == 1 else f"{len(self.others)} alte Bilder löschen")
        self.trash.setToolTip("Kommt in den Papierkorb:\n" + "\n".join(map(os.path.basename, self.others)))
        self.trash.setChecked(len(self.others) <= 3)  # viele Bilder sind eher ein eingescanntes Beiheft
        self.trash.setVisible(bool(self.others))
        self.ok = QPushButton("Cover machen")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.make)
        cancel = QPushButton("Abbrechen")
        cancel.clicked.connect(self.reject)
        foot = QHBoxLayout()
        foot.addWidget(self.embed)
        foot.addSpacing(12)
        foot.addWidget(self.trash)
        foot.addStretch(1)
        foot.addWidget(self.ok)
        foot.addWidget(cancel)
        lay = QVBoxLayout(self)
        lay.addLayout(top, 1)
        lay.addLayout(foot)
        for label, path, image in sources(folder, self.files):
            self._add(label, path, image)
        self.list.setCurrentRow(0)
        self._show(self.list.currentRow())

    def _add(self, label, path, image, first=False):
        at = 0 if first else len(self._images)
        self._images.insert(at, (path, image))
        self.list.insertItem(at, QListWidgetItem(f"{label}\n{image.width()} × {image.height()} Pixel"))
        if first:
            self.list.setCurrentRow(0)
            self._show(0)

    # ---------- aus dem Netz ----------
    def look_online(self):
        self.search.setEnabled(False)
        self._online = 0
        self.hint.setText("Sucht bei MusicBrainz" + (" und Discogs" if self.token else "") + " …")
        stopped = lambda: self._stopped

        def sleep(seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end and not self._stopped:
                time.sleep(0.05)

        def work():
            problem, seen = "", set()
            try:
                files = [taglib.read_metadata(path) for path in self.files]
                more = online.Discogs(self.token, stopped, sleep) if self.token else None
                for label, urls in coversearch.look_up(files, self.name, online.MusicBrainz(stopped, sleep), more):
                    if self._stopped:
                        return
                    if label is None:
                        problem = urls
                        continue
                    try:
                        data = next(filter(None, map(artistinfo.load, urls)), None)
                    except artistinfo.Offline as exc:
                        problem = f"{exc}."
                        continue
                    image = QImage.fromData(data) if data and data not in seen else QImage()
                    seen.add(data)
                    if not image.isNull():
                        send(self, "_found", label, image)
            except Exception as exc:  # unerwartete Antwort
                problem = f"Unerwartete Antwort ({type(exc).__name__}: {exc})."
            send(self, "_searched", problem)
        threading.Thread(target=work, name="coversearch", daemon=True).start()

    def _stop(self):
        self._stopped = True

    def _on_found(self, label, image):
        """Kommt oben dazu. Ausgewählt wird nur das erste, und nur, wenn es größer ist als das bisherige."""
        side, row, at = lambda i: min(i.width(), i.height()), self.list.currentRow(), self._online
        now = self._images[row][1] if 0 <= row < len(self._images) else None
        self._images.insert(at, (None, image))
        self.list.insertItem(at, QListWidgetItem(f"{label}\n{image.width()} × {image.height()} Pixel"))
        self._online += 1
        if now is None or at == 0 and side(image) > side(now):
            self.list.setCurrentRow(at)
        self._show(self.list.currentRow())
        self.list.scrollToTop()

    def _on_searched(self, problem):
        n = self._online
        self.hint.setText(" ".join(filter(None, (
            f"{n} {'Bild' if n == 1 else 'Bilder'} gefunden, schau, ob es das richtige Album ist." if n else "Kein Bild gefunden.", problem,
            "" if n else "Ein eigenes kannst du aus dem Browser hier hineinziehen."))))
        self.search.setEnabled(not n)

    def _show(self, row):
        _path, image = self._images[row] if 0 <= row < len(self._images) else (None, None)
        self.data = shrink(image) if image else b""
        self.view.set_cover(self.data or None)
        self.ok.setEnabled(bool(self.data))
        text = self.view.info if self.data else "Noch kein Bild gefunden."
        if image and min(image.width(), image.height()) < COVER_SIDE and max(image.width(), image.height()) < COVER_SIDE:
            text += "\nDas Ausgangsbild ist kleiner, das Cover wird unscharf."
        self.info.setText(text)

    # ---------- eigene Bilder ----------
    def add_file(self, path):
        image = load(path)
        if image.isNull():
            QMessageBox.information(self, "Cover", f"Das ist kein lesbares Bild:\n{path}")
            return
        self._add(os.path.basename(path), path, image, first=True)

    def _pick(self):
        types = " ".join("*" + e for e in PICTURES)
        path, _f = QFileDialog.getOpenFileName(self, "Bild wählen", self.folder, f"Bilder ({types})")
        if path:
            self.add_file(os.path.normpath(path))

    def _take(self, mime):
        paths = [u.toLocalFile() for u in mime.urls() if u.isLocalFile()]
        if paths:
            self.add_file(os.path.normpath(paths[0]))
        elif mime.hasImage():
            image = QImage(mime.imageData())
            if not image.isNull():
                self._add("Eingefügtes Bild", None, image, first=True)

    def paste(self):
        self._take(QApplication.clipboard().mimeData())

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_V and event.modifiers() & Qt.ControlModifier:
            self.paste()
        else:
            super().keyPressEvent(event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasImage() or any(u.isLocalFile() for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        event.acceptProposedAction()
        self._take(event.mimeData())

    # ---------- Schreiben ----------
    def make(self):
        row = self.list.currentRow()
        if not self.data or not 0 <= row < len(self._images):
            return
        error = save_cover(self.folder, self.data)
        if error:
            QMessageBox.warning(self, "Cover", f"Cover.jpg konnte nicht gespeichert werden:\n{error}")
            return
        if self.embed.isChecked():
            self.failed = embed(self, self.files, self.data, self.guard)
            self.done_files.emit(self.files)
        stuck = trash(self.others) if self.trash.isChecked() else []
        if stuck:
            QMessageBox.warning(self, "Cover", "Ließ sich nicht in den Papierkorb legen:\n" + "\n".join(stuck[:10]))
        if self.failed:
            QMessageBox.warning(self, "Cover", "Cover.jpg liegt im Ordner, ließ sich aber nicht einbetten in:\n"
                                + "\n".join(self.failed[:10]))
        self.accept()


def embed(parent, files, data, guard):
    """Bild in jede Datei schreiben. Rückgabe: Namen der Dateien, bei denen es nicht ging."""
    box = QProgressDialog("Cover wird eingebettet …", None, 0, len(files), parent)
    box.setWindowModality(Qt.WindowModal)
    box.setMinimumDuration(600)
    failed = []
    for n, path in enumerate(files):
        box.setValue(n)
        with guard(path):
            ok = taglib.write_cover(path, data, "image/jpeg")
        if not ok:
            failed.append(f"{os.path.basename(path)}: {taglib.last_error}")
    box.setValue(len(files))
    return failed
