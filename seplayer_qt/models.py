"""Titelliste als Qt-Modell: Spalten, Sortierung, Live-Filter, Laden im Hintergrund."""
import contextlib
import os

from PySide6.QtCore import (QAbstractTableModel, QModelIndex, QObject, QRunnable,
                            QSortFilterProxyModel, Qt, QThreadPool, Signal)
from PySide6.QtGui import QColor, QFont

from seplayer import tags as taglib
from seplayer.util import format_time

# (id, Überschrift, Standardbreite)
COLUMNS = [
    ("track", "Nr.", 50),
    ("title", "Titel", 260),
    ("artist", "Interpret", 170),
    ("album", "Album", 170),
    ("rating", "Bewertung", 130),
    ("duration", "Dauer", 60),
    ("genre", "Genre", 110),
    ("year", "Jahr", 55),
    ("format", "Format", 110),
    ("filename", "Datei", 220),
    ("path", "Pfad", 320),
]
COLUMN_IDS = [c[0] for c in COLUMNS]
RATING_COL = COLUMN_IDS.index("rating")

SORT_ROLE = Qt.UserRole + 1
TRACK_ROLE = Qt.UserRole + 2
PLAYING_COLOR = QColor("#ff8c1a")


def _display(track, col):
    if col == "duration":
        return format_time(track.get("duration") or 0)
    if col == "format":
        ext = (track.get("ext") or "").upper()
        br = track.get("bitrate") or 0
        return f"{ext} {br} kbit/s" if br else ext
    if col == "rating":
        return ""  # zeichnet der StarDelegate
    return str(track.get(col) or "")


def _sort_key(track, col):
    if col in ("duration", "rating"):
        return float(track.get(col) or 0)
    if col in ("track", "year"):
        try:
            return float(str(track.get(col) or "").split("/")[0] or 0)
        except ValueError:
            return 0.0
    if col == "format":
        return (track.get("ext") or "").lower()
    return str(track.get(col) or "").lower()


class TrackModel(QAbstractTableModel):
    """Liste von Track-Dicts (aus seplayer.tags.read_metadata)."""

    rating_write_failed = Signal(str, str)  # Pfad, Fehlertext

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tracks = []
        self.playing_path = None
        self.write_guard = None  # z. B. Player.release_file

    # --- Qt-API ---
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.tracks)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return COLUMNS[section][1]
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        track = self.tracks[index.row()]
        col = COLUMN_IDS[index.column()]
        if role == Qt.DisplayRole:
            return _display(track, col)
        if role == Qt.EditRole and col == "rating":
            return int(track.get("rating") or 0)
        if role == SORT_ROLE:
            return _sort_key(track, col)
        if role == TRACK_ROLE:
            return track
        if role == Qt.ForegroundRole and self._is_playing(track):
            return PLAYING_COLOR
        if role == Qt.FontRole and self._is_playing(track):
            f = QFont()
            f.setBold(True)
            return f
        if role == Qt.TextAlignmentRole and col in ("track", "duration", "year"):
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.ToolTipRole and col in ("path", "filename"):
            return track.get("path")
        return None

    def flags(self, index):
        f = super().flags(index)
        if index.isValid() and COLUMN_IDS[index.column()] == "rating":
            f |= Qt.ItemIsEditable
        return f

    def setData(self, index, value, role=Qt.EditRole):
        """Bewertung setzen -> sofort in ALLE Rating-Felder der Datei schreiben."""
        if not index.isValid() or COLUMN_IDS[index.column()] != "rating" or role != Qt.EditRole:
            return False
        track = self.tracks[index.row()]
        return self.write_rating(track, max(0, min(5, int(value))))

    # --- eigene API ---
    def write_rating(self, track, stars):
        guard = self.write_guard(track["path"]) if self.write_guard else contextlib.nullcontext()
        with guard:  # spielende Datei kurz freigeben (Windows-Dateisperre)
            ok = taglib.write_rating(track["path"], stars)
        if ok:
            track["rating"] = stars
            row = self.row_of_path(track["path"])
            if row >= 0:
                idx = self.index(row, RATING_COL)
                self.dataChanged.emit(idx, idx, [Qt.DisplayRole, Qt.EditRole, SORT_ROLE])
        else:
            self.rating_write_failed.emit(track["path"], str(taglib.last_error or "unbekannter Fehler"))
        return ok

    def set_tracks(self, tracks):
        self.beginResetModel()
        self.tracks = list(tracks)
        self.endResetModel()

    def row_of_path(self, path):
        norm = os.path.normcase(os.path.abspath(path))
        for i, t in enumerate(self.tracks):
            if os.path.normcase(os.path.abspath(t["path"])) == norm:
                return i
        return -1

    def set_playing(self, path):
        old = self.playing_path
        self.playing_path = path
        for p in (old, path):
            if p:
                row = self.row_of_path(p)
                if row >= 0:
                    self.dataChanged.emit(self.index(row, 0), self.index(row, len(COLUMNS) - 1))

    def _is_playing(self, track):
        return bool(self.playing_path) and os.path.normcase(track["path"]) == os.path.normcase(self.playing_path)


class TrackFilterProxy(QSortFilterProxyModel):
    """Live-Filter (alle Wörter müssen vorkommen) + Sortierung über SORT_ROLE."""

    FILTER_FIELDS = ("title", "artist", "album", "genre", "comment", "year", "filename", "path")

    def __init__(self, parent=None):
        super().__init__(parent)
        self._words = []
        self.setSortRole(SORT_ROLE)

    def set_filter_text(self, text):
        words = (text or "").lower().split()
        if hasattr(self, "beginFilterChange"):  # Qt >= 6.9
            self.beginFilterChange()
            self._words = words
            self.endFilterChange()
        else:
            self._words = words
            self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        if not self._words:
            return True
        track = self.sourceModel().tracks[row]
        hay = " ".join(str(track.get(k) or "") for k in self.FILTER_FIELDS).lower()
        return all(w in hay for w in self._words)


# --- Laden im Hintergrund (GUI bleibt bei großen „Alle“-Ordnern bedienbar) ---

def scan_folder(path, recursive=False):
    """Audiodateien eines Ordners (optional rekursiv), sortiert."""
    files = []
    if recursive:
        for dirpath, dirnames, filenames in os.walk(path):
            dirnames.sort(key=str.lower)
            for name in sorted(filenames, key=str.lower):
                if taglib.is_audio_file(name):
                    files.append(os.path.join(dirpath, name))
    else:
        try:
            names = sorted(os.listdir(path), key=str.lower)
        except OSError:
            return []
        for name in names:
            full = os.path.join(path, name)
            if os.path.isfile(full) and taglib.is_audio_file(name):
                files.append(full)
    return files


class _LoaderSignals(QObject):
    finished = Signal(int, str, list)  # token, Ordner, Tracks


class FolderLoader(QRunnable):
    def __init__(self, token, path, recursive):
        super().__init__()
        self.token, self.path, self.recursive = token, path, recursive
        self.signals = _LoaderSignals()

    def run(self):
        tracks = [taglib.read_metadata(p) for p in scan_folder(self.path, self.recursive)]
        self.signals.finished.emit(self.token, self.path, tracks)


def load_folder_async(token, path, recursive, on_done):
    loader = FolderLoader(token, path, recursive)
    loader.signals.finished.connect(on_done)
    QThreadPool.globalInstance().start(loader)
    return loader
