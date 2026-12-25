"""Zwei kleine Fenster für einzelne Titel: „Online nachschlagen“ (seplayer.songs) und „Groß- und Kleinschreibung“."""
import threading
import time

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHeaderView, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from seplayer import songs, spelling

from .models import format_time

DATA = Qt.UserRole + 1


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

    def __init__(self, parent, tracks, token="", owned=lambda album: False):
        super().__init__(parent)
        self.tracks, self.owned, self._stopped, self._done, self._hits, self._problem = tracks, owned, False, 0, 0, ""
        self.setWindowTitle("Online nachschlagen")
        self.resize(940, 600)
        about = QLabel("Wo sind diese Titel erschienen? Hake die Platte an, von der dein Titel ist: Album, Jahr und Label kommen dann in "
                       "die Datei. Doppelklick öffnet die Platte im Browser.")
        about.setWordWrap(True)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.tree = _tree(["Veröffentlichung", "Jahr", "Art", "Label", "Anmerkung"], (60, 120, 170, 230))
        self.tree.itemDoubleClicked.connect(self._open)
        self.tops = []
        for t in tracks:
            top = QTreeWidgetItem(self.tree, [f"{t.get('artist') or '?'} – {t.get('title') or t.get('filename')}   {format_time(t.get('duration'))}"])
            top.setFlags(Qt.ItemIsEnabled)
            font = top.font(0)
            font.setBold(True)
            top.setFont(0, font)
            top.setFirstColumnSpanned(True)
            top.setExpanded(True)
            self.tops.append(top)
        box = QDialogButtonBox()
        self.ok = box.addButton("Angehakte übernehmen", QDialogButtonBox.AcceptRole)
        self.page = QPushButton("Im Browser ansehen")
        self.page.setAutoDefault(False)
        self.page.clicked.connect(lambda: self._open(self.tree.currentItem()))
        box.addButton(self.page, QDialogButtonBox.ActionRole)
        box.addButton("Schließen", QDialogButtonBox.RejectRole).setAutoDefault(False)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        self.tree.currentItemChanged.connect(self._count)
        self.tree.itemChanged.connect(self._on_changed)
        lay = QVBoxLayout(self)
        for w in (about, self.status, self.tree, box):
            lay.addWidget(w, 1 if w is self.tree else 0)
        self._back.connect(self._show)
        self._over.connect(self._finish)
        self.finished.connect(self._stop)
        self._tell()
        self._count()

        def sleep(seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end and not self._stopped:
                time.sleep(0.05)

        def work():
            stopped = lambda: self._stopped
            services = [songs.MusicBrainz(stopped, sleep)] + [songs.Discogs(token, stopped, sleep)] * bool(token)
            try:
                for n, track in enumerate(tracks):
                    if self._stopped:
                        return
                    try:
                        hits, problem = songs.look_up(track, services)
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
        self.status.setText(f"Fragt nach Titel {min(self._done + 1, len(self.tracks))} von {len(self.tracks)} … Gesendet werden nur Titel und "
                            "Künstler.")

    def _show(self, n, hits, problem):
        self._done, self._hits, self._problem = n + 1, self._hits + bool(hits), problem or self._problem
        self.tree.blockSignals(True)
        if not hits:
            item = QTreeWidgetItem(self.tops[n], ["keine Antwort" if problem else "nicht gefunden"])
            item.setFlags(Qt.NoItemFlags)
        for h in hits:
            note = "" if h.exact else f"andere Fassung: {h.song}" + (f", {format_time(h.seconds)}" if h.seconds else "")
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

    def _finish(self):
        text = f"Gefunden: {self._hits} von {len(self.tracks)} Titeln."
        if self._problem:
            text += f" {self._problem}. Versuch es später noch einmal."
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
        self.page.setEnabled(bool(item and item.data(0, DATA)))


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
