"""Zwei kleine Fenster für einzelne Titel: „Online nachschlagen“ (seplayer.songs) und „Groß- und Kleinschreibung“."""
import threading
import time

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHeaderView, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from seplayer import songs, spelling

from .models import format_time

DATA = Qt.UserRole + 1
FOUND, BORROWED, NOTHING, SILENT = range(4)
PARTS = {FOUND: "Gefunden", BORROWED: "Nur das Original eines anderen gefunden, nicht deine Fassung", NOTHING: "Nicht gefunden",
         SILENT: "Keine Antwort bekommen"}
WRITTEN = (("album", "Album"), ("year", "Jahr"), ("label", "Label"), ("catalog", "Katalognummer"))


def _tree(labels, widths):
    tree = QTreeWidget()
    tree.setObjectName("online")
    tree.setHeaderLabels(labels)
    tree.setRootIsDecorated(False)
    tree.setIndentation(14)
    tree.setTextElideMode(Qt.ElideRight)
    tree.header().setStretchLastSection(False)
    tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
    for n, width in enumerate(widths, 1):
        tree.setColumnWidth(n, width)
    return tree


class SongsDialog(QDialog):
    _back = Signal(int, object, str)
    _over = Signal()

    def __init__(self, parent, tracks, token="", owned=lambda album: False, owner=""):
        """`owner`: der Künstler, dem der Ordner gehört, wenn darin einzelne Titel liegen."""
        super().__init__(parent)
        self.tracks, self.owned, self.owner, self.token = tracks, owned, owner, token
        self._stopped, self._run, self._todo, self._done, self._problem = False, 0, [], 0, ""
        self.setWindowTitle("Online nachschlagen")
        self.resize(1040, 680)
        about = QLabel("Wo sind diese Titel erschienen? Hake die Platte an, von der dein Titel ist. In die Datei kommen dann nur Album, Jahr, "
                       "Label und Katalognummer, <b>Künstler und Titel bleiben, wie sie sind</b>. Doppelklick öffnet die Platte im Browser.")
        about.setWordWrap(True)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.tree = _tree(["Veröffentlichung", "Jahr", "Art", "Label", "Anmerkung"], (60, 120, 170, 230))
        self.tree.itemDoubleClicked.connect(self._open)
        self.tree.itemClicked.connect(lambda item, _c: item in self.parts and item.setExpanded(not item.isExpanded()))
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.setRootIsDecorated(True)
        self.parts = []
        for n in PARTS:
            part = QTreeWidgetItem(self.tree)
            part.setFlags(Qt.ItemIsEnabled)
            font = QFont(part.font(0))
            font.setBold(True)
            font.setPixelSize(16)
            part.setFont(0, font)
            part.setFirstColumnSpanned(True)
            part.setExpanded(n == FOUND)
            self.parts.append(part)
        self.tops = []
        for t in tracks:
            top = QTreeWidgetItem([f"{t.get('artist') or '?'} – {t.get('title') or t.get('filename')}   {format_time(t.get('duration'))}"])
            top.setFlags(Qt.ItemIsEnabled)
            font = top.font(0)
            font.setBold(True)
            top.setFont(0, font)
            self.tops.append(top)
        self.writes = QLabel(" ")
        self.writes.setObjectName("hint")
        self.writes.setWordWrap(True)
        box = QDialogButtonBox()
        self.ok = box.addButton("Angehakte übernehmen", QDialogButtonBox.AcceptRole)
        self.page = QPushButton("Im Browser ansehen")
        self.page.setAutoDefault(False)
        self.page.clicked.connect(lambda: self._open(self.tree.currentItem()))
        box.addButton(self.page, QDialogButtonBox.ActionRole)
        self.retry = QPushButton("Noch einmal fragen")
        self.retry.setAutoDefault(False)
        self.retry.clicked.connect(self._again)
        self.retry.hide()
        box.addButton(self.retry, QDialogButtonBox.ActionRole)
        box.addButton("Schließen", QDialogButtonBox.RejectRole).setAutoDefault(False)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        self.tree.currentItemChanged.connect(self._count)
        self.tree.itemChanged.connect(self._on_changed)
        lay = QVBoxLayout(self)
        for w in (about, self.status, self.tree, self.writes, box):
            lay.addWidget(w, 1 if w is self.tree else 0)
        self._back.connect(self._show)
        self._over.connect(self._finish)
        self.finished.connect(self._stop)
        self._name_parts()
        self._start(range(len(tracks)))
        self._count()

    def _again(self):
        self._start([n for n, top in enumerate(self.tops) if top.parent() is self.parts[SILENT]])

    def _start(self, which):
        self._todo, self._done, self._problem = list(which), 0, ""
        self.retry.hide()
        self._tell()

        def sleep(seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end and not self._stopped:
                time.sleep(0.05)

        def work():
            stopped = lambda: self._stopped
            services = [songs.MusicBrainz(stopped, sleep)] + [songs.Discogs(self.token, stopped, sleep)] * bool(self.token)
            try:
                for n in list(which):
                    if self._stopped:
                        return
                    try:
                        hits, problem = songs.look_up(self.tracks[n], services, self.owner)
                    except Exception as exc:  # unerwartete Antwort
                        hits, problem = [], f"Unerwartete Antwort ({type(exc).__name__})"
                    self._back.emit(n, hits, problem)
                self._over.emit()
            except RuntimeError:
                pass  # Fenster inzwischen zu
        threading.Thread(target=work, name="titel", daemon=True).start()

    def _stop(self):
        self._stopped = True

    def _tell(self):
        self.status.setText(f"Fragt nach Titel {min(self._done + 1, len(self._todo))} von {len(self._todo)} … Gesendet werden nur Titel und "
                            "Künstler.")

    def _show(self, n, hits, problem):
        self._done, self._problem = self._done + 1, problem or self._problem
        self.tree.blockSignals(True)
        top = self.tops[n]
        if top.parent():
            top.parent().removeChild(top)
        self.parts[(BORROWED if hits[0].original else FOUND) if hits else SILENT if problem else NOTHING].addChild(top)
        top.setFirstColumnSpanned(True)
        top.setExpanded(True)
        for h in hits:
            note = f"Original von {h.by or h.artist}" if h.original else "" if h.exact else \
                f"andere Fassung: {h.song}" + (f", {format_time(h.seconds)}" if h.seconds else "")
            if self.owned(h.album):
                note = "hast du" + (f", {note}" if note else "")
            item = QTreeWidgetItem(self.tops[n], [f"{h.album}  ·  {h.artist}" if h.artist else h.album, h.year, h.kind, h.label, note])
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            item.setCheckState(0, Qt.Unchecked)
            item.setData(0, DATA, h)
            for col in range(5):
                item.setToolTip(col, f"{item.text(col)}\n({h.source})".strip())
        self.tree.blockSignals(False)
        self._tell()
        self._name_parts()

    def _name_parts(self):
        for part, text in zip(self.parts, PARTS.values()):
            part.setText(0, f"{text}  ({part.childCount()})")
            part.setHidden(not part.childCount())

    def _finish(self):
        text = f"Gefunden: {self.parts[FOUND].childCount()} von {len(self.tracks)} Titeln."
        if self._problem:
            text += f" {self._problem}."
        self.retry.setVisible(bool(self.parts[SILENT].childCount()))
        self.status.setText(text)

    def _open(self, item, _column=0):
        hit = item.data(0, DATA) if item else None
        if hit:
            QDesktopServices.openUrl(QUrl(hit.link))

    def _on_changed(self, item, _column):
        if item.data(0, DATA) and item.checkState(0) == Qt.Checked:  # ein Titel ist von einer Platte
            self.tree.blockSignals(True)
            for i in range(item.parent().childCount()):
                other = item.parent().child(i)
                if other is not item and other.data(0, DATA):
                    other.setCheckState(0, Qt.Unchecked)
            self.tree.blockSignals(False)
        self._count()

    def chosen(self):
        """{Datei: {Feld: Wert}}"""
        return {t["path"]: top.child(i).data(0, DATA).writes for t, top in zip(self.tracks, self.tops) for i in range(top.childCount())
                if top.child(i).data(0, DATA) and top.child(i).checkState(0) == Qt.Checked}

    def _count(self, *_):
        self.ok.setEnabled(bool(self.chosen()))
        item = self.tree.currentItem()
        hit = item.data(0, DATA) if item else None
        self.page.setEnabled(bool(hit))
        text = " "
        if hit:
            track, new = self.tracks[self.tops.index(item.parent())], hit.writes
            text = "Würde eintragen:  " + "  ·  ".join(
                f"{name} „{new[key]}“" + (f" statt „{track[key]}“" if track.get(key) and str(track[key]) != str(new[key]) else "")
                for key, name in WRITTEN if key in new)
        self.writes.setText(text)


class SpellingDialog(QDialog):
    def __init__(self, parent, plan):
        super().__init__(parent)
        self.setWindowTitle("Groß- und Kleinschreibung")
        self.resize(860, 520)
        about = QLabel("So würde SePlayer es schreiben. Nimm das Häkchen weg, wo die alte Schreibweise gewollt ist. Dateinamen bleiben, wie sie "
                       "sind.")
        about.setWordWrap(True)
        self.tree = _tree(["Neu", "Bisher", "Feld"], (360, 110))
        self.tree.setIndentation(0)
        for track, key, old, new in plan:
            item = QTreeWidgetItem(self.tree, [new, old, spelling.FIELDS[key]])
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
            item.setCheckState(0, Qt.Checked)
            item.setData(0, DATA, (track["path"], key, new))
            item.setToolTip(0, new)
            item.setToolTip(1, old)
        self.tree.itemChanged.connect(self._count)
        box = QDialogButtonBox()
        self.ok = box.addButton("Angehakte schreiben", QDialogButtonBox.AcceptRole)
        box.addButton("Abbrechen", QDialogButtonBox.RejectRole).setAutoDefault(False)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(about)
        lay.addWidget(self.tree, 1)
        lay.addWidget(box)

    def chosen(self):
        out = {}
        for item in map(self.tree.topLevelItem, range(self.tree.topLevelItemCount())):
            if item.checkState(0) == Qt.Checked:
                path, key, new = item.data(0, DATA)
                out.setdefault(path, {})[key] = new
        return out

    def _count(self, *_):
        self.ok.setEnabled(bool(self.chosen()))
