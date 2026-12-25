"""Titelliste als Qt-Modell: Spalten, Sortierung, Live-Filter, Laden im Hintergrund."""
import contextlib
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from PySide6.QtCore import (QAbstractTableModel, QModelIndex, QObject, QRunnable,
                            Qt, QThreadPool, Signal)

from seplayer import djtags
from seplayer import tags as taglib
from seplayer.util import format_size

from .jobs import send

# (id, Überschrift, Standardbreite)
COLUMNS = [
    ("nr", "Nr.", 48),
    ("title", "Titel", 260),
    ("artist", "Interpret", 180),
    ("album", "Album", 180),
    ("rating", "Bewertung", 112),
    ("duration", "Dauer", 66),
    ("comment", "Kommentar", 160),
    ("genre", "Genre", 110),
    ("year", "Jahr", 60),
    ("disc", "Disc", 50),
    ("format", "Format", 70),
    ("bitrate", "Bitrate", 80),
    ("size", "Größe", 80),
    ("filename", "Datei", 220),
    ("path", "Pfad", 320),
    ("dj", "DJ", 155),
    ("bpm", "BPM", 64),
    ("key", "Tonart", 64),
    ("label", "Label", 130),
    ("catalog", "Katalognummer", 120),
]
COLUMN_IDS = [c[0] for c in COLUMNS]
RATING_COL = COLUMN_IDS.index("rating")
OLD_STARS = Qt.UserRole + 40  # Sterne vor der Runde „Neu bewerten“
TITLE_COL = COLUMN_IDS.index("title")
DJ_COL, GENRE_COL = COLUMN_IDS.index("dj"), COLUMN_IDS.index("genre")
DEFAULT_VISIBLE = ("nr", "title", "artist", "album", "rating", "duration", "bpm", "comment", "dj")
RIGHT_ALIGNED = {"bpm", "nr", "duration", "year", "disc", "bitrate", "size"}
# direkt in der Liste änderbar: Spalte -> Tag-Feld
EDITABLE = {"nr": "track", "disc": "disc", "title": "title", "artist": "artist",
            "album": "album", "genre": "genre", "year": "year", "comment": "comment", "bpm": "bpm"}


def format_time(seconds):
    """3:52 bzw. 1:02:03"""
    s = max(0, int(seconds or 0))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


# Open Key, wie Traktor die Tonart schreibt: 1d = C-Dur, 1m = a-Moll, jede Zahl weiter eine Quinte höher
_DUR = ("C", "G", "D", "A", "E", "H", "Fis", "Des", "As", "Es", "B", "F")
_MOLL = ("a", "e", "h", "fis", "cis", "gis", "es", "b", "f", "c", "g", "d")
_OPEN_KEY = re.compile(r"\s*(\d{1,2})([dm])\s*$", re.I)


def key_name(text):
    """„1d“ -> „C-Dur“; leer, wenn es keine Open-Key-Angabe ist."""
    m = _OPEN_KEY.match(str(text or ""))
    if not m or not 1 <= int(m[1]) <= 12:
        return ""
    return _DUR[int(m[1]) - 1] + "-Dur" if m[2].lower() == "d" else _MOLL[int(m[1]) - 1] + "-Moll"


def bpm_of(track):
    try:
        return float(str(track.get("bpm") or 0).replace(",", "."))
    except ValueError:
        return 0.0


def bpm_text(value):
    """Wie es in der Liste steht: „174“ oder „86,5“."""
    return f"{round(value, 1):g}".replace(".", ",") if value > 0 else ""


def parse_bpm(text):
    """Eingetipptes Tempo so, wie es in die Datei kommt („86,52“ -> „86.52“); leer löscht es, None: keine brauchbare Zahl."""
    text = str(text or "").strip().replace(",", ".")
    if not text:
        return ""
    try:
        value = round(float(text), 2)
    except ValueError:
        return None
    return f"{value:g}" if 20 <= value <= 500 else None


def _display(track, col):
    if col == "bpm":
        return bpm_text(bpm_of(track))
    if col == "duration":
        return format_time(track.get("duration"))
    if col == "format":
        return (track.get("ext") or "").upper().lstrip(".")
    if col == "bitrate":
        return f"{track['bitrate']} kbps" if track.get("bitrate") else ""
    if col == "size":
        return format_size(track.get("size") or 0)
    if col == "rating":
        return ""  # zeichnet der Delegate
    if col == "dj":
        return djtags.short(djtags.of(track))
    if col == "title":
        return str(track.get("title") or track.get("filename") or "")
    return str(track.get(EDITABLE.get(col, col)) or "")


def _sort_key(track, col):
    if col == "bpm":
        return bpm_of(track)
    if col == "key":
        m = _OPEN_KEY.match(str(track.get("key") or ""))
        return f"{int(m[1]):02d}{m[2].lower()}" if m else f"99{track.get('key') or ''}".casefold()
    if col in ("duration", "rating", "bitrate", "size"):
        return float(track.get(col) or 0)
    if col in ("nr", "disc"):  # ohne Nummer ans Ende, gleiche Nummern nach Titel
        head = str(track.get(EDITABLE[col]) or "").split("/")[0].strip()
        number = int(head) if head.isdecimal() else 99999
        return f"{number:05d} {_display(track, 'title').casefold()}"
    return _display(track, col).casefold()


def album_order(tracks):
    """Titel eines Albums so, wie sie auf der Platte sind: CD-Ordner, Disc, Nummer, Titel."""
    def folder(track):  # „CD10“ nach „CD2“; ohne Disc-Tags trennt nur der Ordner die CDs
        name = os.path.dirname(track.get("path") or "").casefold()
        return [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.split(r"(\d+)", name) if x]
    return sorted(tracks, key=lambda t: (folder(t), _sort_key(t, "disc")[:5], _sort_key(t, "nr")))


def _norm(path):
    return os.path.normcase(os.path.normpath(path))


class TrackModel(QAbstractTableModel):
    """Liste von Track-Dicts (aus seplayer.tags.read_metadata)."""

    write_failed = Signal(str, str)  # Pfad, Fehlertext
    track_edited = Signal(object)    # Track-Dict nach Bewertung/Tag-Änderung

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tracks = []
        self._rows = None
        self.playing_path = None
        self.round_of = lambda path: None  # rounds.Entry, wenn der Titel neu bewertet wird
        self.write_guard = None  # z. B. Player.release_file
        self.on_dj = None        # nach geschriebenen DJ-Tags: on_dj(track)
        self.on_rated = None     # nach jeder geschriebenen Bewertung: on_rated(track)

    # --- Qt-API ---
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.tracks)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation != Qt.Horizontal:
            return None
        if role == Qt.DisplayRole:
            return COLUMNS[section][1]
        if role == Qt.TextAlignmentRole:
            return (Qt.AlignRight if COLUMN_IDS[section] in RIGHT_ALIGNED else Qt.AlignLeft) | Qt.AlignVCenter
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        track = self.tracks[index.row()]
        col = COLUMN_IDS[index.column()]
        if role == Qt.DisplayRole:
            return _display(track, col)
        if role == Qt.EditRole:
            if col == "bpm":
                return bpm_text(bpm_of(track))
            return self.shown_rating(track) if col == "rating" else str(track.get(EDITABLE.get(col, col)) or "")
        if role == OLD_STARS and col == "rating":
            entry = self.round_of(track["path"])
            return entry.old if entry and entry.done else 0
        if role == Qt.ToolTipRole:
            if col == "dj":
                text = djtags.short(djtags.of(track))
                if text and not track.get("djtags"):
                    text += "\n(aus dem alten Kommentar)"
                return text or "Klicken, um DJ-Tags zu setzen"
            if col == "key":
                return key_name(track.get("key")) or track.get("key") or None
            if col == "rating":
                entry = self.round_of(track["path"])
                return None if not entry else f"Früher {'★' * entry.old or 'ohne Sterne'}" if entry.done else \
                    "Neu bewerten: Die alten Sterne sind ausgeblendet, bis du neue gibst"
            return track.get("path") if col in ("path", "filename") else _display(track, col) or None
        return None

    def flags(self, index):
        f = super().flags(index)
        if index.isValid() and COLUMN_IDS[index.column()] in EDITABLE:
            f |= Qt.ItemIsEditable
        return f

    def setData(self, index, value, role=Qt.EditRole):
        if not index.isValid() or role != Qt.EditRole:
            return False
        track, col = self.tracks[index.row()], COLUMN_IDS[index.column()]
        if col == "rating":
            return self.write_rating(track, max(0, min(5, int(value))))
        value = str(value).strip()
        if col == "bpm":
            value = None if value == bpm_text(bpm_of(track)) else parse_bpm(value)
            if value is None:
                return False
        if col not in EDITABLE or value == str(track.get(EDITABLE[col]) or ""):
            return False
        return self.write_fields(track, {EDITABLE[col]: value})

    # --- eigene API ---
    def shown_rating(self, track):
        """0, solange ein Titel der Runde „Neu bewerten“ noch keine neuen Sterne hat."""
        entry = self.round_of(track["path"])
        return 0 if entry and not entry.done else int(track.get("rating") or 0)

    def _guard(self, track):
        """spielende Datei kurz freigeben (Windows-Dateisperre)"""
        return self.write_guard(track["path"]) if self.write_guard else contextlib.nullcontext()

    def write_rating(self, track, stars, confirm=True):
        """`confirm=False`: Die Sterne sind unbekannt alt, das heutige Datum kommt nicht dazu."""
        with self._guard(track):
            ok = taglib.write_rating(track["path"], stars, confirm=confirm)
        if ok:
            rated = date.today().isoformat() if confirm else track.get("rated") or ""
            track["rating"], track["rated"] = stars, rated if stars else ""
            self.refresh_track(track)
            if self.on_rated:
                self.on_rated(track)
        else:
            self.write_failed.emit(track["path"], str(taglib.last_error or "unbekannter Fehler"))
        return ok

    def write_dj(self, track, text):
        if text == (track.get("djtags") or ""):
            return True
        with self._guard(track):
            ok = taglib.write_dj(track["path"], text)
        if ok:
            track["djtags"] = text
            self.refresh_track(track)
            if self.on_dj:
                self.on_dj(track)
        else:
            self.write_failed.emit(track["path"], str(taglib.last_error or "unbekannter Fehler"))
        return ok

    def write_fields(self, track, fields):
        if fields.get("comment") == "" and not track.get("djtags") and djtags.of(track):
            # der DJ-Tag stand nur im alten Kommentar: erst übernehmen, sonst ginge er mit verloren
            if not self.write_dj(track, djtags.of(track)):
                return False
        if "track" in fields:
            fields = {**fields, "track": taglib.tidy_track(fields["track"])}
        with self._guard(track):
            ok = taglib.write_metadata(track["path"], fields)
        if ok:
            for key, value in fields.items():
                track[key] = value.split("/")[0] if key in ("track", "disc") else value
            if "year" in fields and not str(track.get("date") or "").startswith(fields["year"] or "-"):
                track["date"] = fields["year"]  # sonst bleibt das genaue Datum stehen
            if "comment" in fields:  # daraus kommen die DJ-Tags, solange die Datei keine eigenen hat
                track["old_comment"] = fields["comment"]
                if self.on_dj:
                    self.on_dj(track)
            self.refresh_track(track)
        else:
            self.write_failed.emit(track["path"], str(taglib.last_error or "unbekannter Fehler"))
        return ok

    def refresh_track(self, track):
        row = self.row_of_path(track["path"])
        if row >= 0:
            if self.tracks[row] is not track:  # in der Player-Leiste bewertet, Ordner inzwischen neu geladen
                self.tracks[row].update(track)
            self._row_changed(row)
        self.track_edited.emit(track)

    def _row_changed(self, row):
        self.dataChanged.emit(self.index(row, 0), self.index(row, len(COLUMNS) - 1))

    def set_tracks(self, tracks):
        self.beginResetModel()
        self.tracks = list(tracks)
        self._rows = None
        self.endResetModel()

    def append_tracks(self, tracks):
        if tracks:
            n = len(self.tracks)
            self.beginInsertRows(QModelIndex(), n, n + len(tracks) - 1)
            self.tracks.extend(tracks)
            self._rows = None
            self.endInsertRows()

    def row_of_path(self, path):
        """Zeile zum Pfad oder -1. Das Verzeichnis dazu entsteht beim ersten Nachschlagen; nach dem
        Umbenennen einer Datei stimmt es an einer Stelle nicht mehr und wird neu aufgebaut."""
        norm = _norm(path)
        if self._rows is None:
            self._rows = {_norm(t["path"]): i for i, t in enumerate(self.tracks)}
        row = self._rows.get(norm, -1)
        if row >= 0 and _norm(self.tracks[row]["path"]) != norm:
            self._rows = None
            return self.row_of_path(path)
        return row

    def set_playing(self, path):
        old, self.playing_path = self.playing_path, path
        for p in {old, path} - {None}:
            row = self.row_of_path(p)
            if row >= 0:
                self._row_changed(row)

    def is_playing(self, row):
        return bool(self.playing_path) and \
            os.path.normcase(self.tracks[row]["path"]) == os.path.normcase(self.playing_path)


class TrackView(QAbstractTableModel):
    """Gefilterte und sortierte Sicht auf ein TrackModel.

    Eigene Variante statt QSortFilterProxyModel: der fragt für jeden Vergleich einzeln in Python nach
    und brauchte für 60.000 Titel rund 30 s, hier sind es Zehntelsekunden. Sortiert wird nur auf
    Wunsch — wird ein Titel bewertet oder umbenannt, springt seine Zeile nicht weg."""

    FILTER_FIELDS = ("title", "artist", "album", "genre", "comment", "year", "filename", "path")

    def __init__(self, source, parent=None):
        super().__init__(parent)
        self.source = source
        self._order = []       # Zeile hier -> Zeile im TrackModel
        self._back = None      # umgekehrt, bei Bedarf
        self._words = []
        self._sort = (0, Qt.AscendingOrder)
        source.modelAboutToBeReset.connect(self.beginResetModel)
        source.modelReset.connect(self._on_reset)
        source.rowsInserted.connect(self._on_inserted)
        source.dataChanged.connect(self._on_changed)
        self._order = self._build()

    # --- Zuordnung ---
    def track(self, row):
        """Direkt das Dict, damit Änderungen (Bewertung) überall ankommen."""
        return self.source.tracks[self._order[row]]

    def tracks(self):
        return [self.source.tracks[i] for i in self._order]

    def source_row(self, row):
        return self._order[row]

    def row_of_source(self, source_row):
        if self._back is None:
            self._back = {s: r for r, s in enumerate(self._order)}
        return self._back.get(source_row, -1)

    def row_of_path(self, path):
        return self.row_of_source(self.source.row_of_path(path))

    def is_playing(self, row):
        return self.source.is_playing(self._order[row])

    def _source_index(self, index):
        return self.source.index(self._order[index.row()], index.column())

    # --- Qt-API ---
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._order)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        return self.source.headerData(section, orientation, role)

    def data(self, index, role=Qt.DisplayRole):
        return self.source.data(self._source_index(index), role) if index.isValid() else None

    def flags(self, index):
        return self.source.flags(self._source_index(index)) if index.isValid() else Qt.NoItemFlags

    def setData(self, index, value, role=Qt.EditRole):
        return index.isValid() and self.source.setData(self._source_index(index), value, role)

    def sort(self, column, order=Qt.AscendingOrder):
        self._sort = (column, order)
        self._rearrange()

    def set_filter_text(self, text):
        words = (text or "").casefold().split()
        if words != self._words:
            self._words = words
            self._rearrange()

    # --- intern ---
    def _accepts(self, track):
        hay = " ".join(str(track.get(k) or "") for k in self.FILTER_FIELDS).casefold()
        return all(w in hay for w in self._words)

    def _build(self):
        tracks, (column, order) = self.source.tracks, self._sort
        rows = [i for i, t in enumerate(tracks) if self._accepts(t)] if self._words else list(range(len(tracks)))
        if 0 <= column < len(COLUMNS):
            col = COLUMN_IDS[column]
            key = self.source.shown_rating if col == "rating" else lambda t: _sort_key(t, col)
            rows.sort(key=lambda i: key(tracks[i]), reverse=order == Qt.DescendingOrder)
        return rows

    def _rearrange(self):
        """Neu filtern/sortieren; Auswahl und aktuelle Zeile wandern mit."""
        self.layoutAboutToBeChanged.emit()
        old = self.persistentIndexList()
        sources = [self._order[i.row()] for i in old]
        self._order, self._back = self._build(), None
        new = []
        for idx, src in zip(old, sources):
            row = self.row_of_source(src)
            new.append(self.index(row, idx.column()) if row >= 0 else QModelIndex())
        self.changePersistentIndexList(old, new)
        self.layoutChanged.emit()

    def _on_reset(self):
        self._order, self._back = self._build(), None
        self.endResetModel()

    def _on_inserted(self, _parent, first, last):
        """Nachgeladene Titel hinten anfügen; sortiert wird, wenn alles da ist."""
        rows = [i for i in range(first, last + 1) if not self._words or self._accepts(self.source.tracks[i])]
        if rows:
            n = len(self._order)
            self.beginInsertRows(QModelIndex(), n, n + len(rows) - 1)
            self._order.extend(rows)
            self._back = None
            self.endInsertRows()

    def _on_changed(self, top, bottom, _roles=()):
        for src in range(top.row(), bottom.row() + 1):
            row = self.row_of_source(src)
            if row >= 0:
                self.dataChanged.emit(self.index(row, 0), self.index(row, len(COLUMNS) - 1))


# --- Laden im Hintergrund (GUI bleibt bei großen „Alle“-Ordnern bedienbar) ---

def scan_folder(path, recursive=False, cancelled=lambda: False, dirs=None):
    """Audiodateien eines Ordners (optional rekursiv), sortiert. `dirs` sammelt die besuchten Ordner mit
    ihrer Änderungszeit, gemerkt vor dem Einlesen: so fällt auch auf, was währenddessen dazukommt."""
    if not recursive:
        try:
            names = sorted(os.listdir(path), key=str.casefold)
        except OSError:
            return []
        return [f for f in (os.path.join(path, n) for n in names if taglib.is_audio_file(n)) if os.path.isfile(f)]
    files = []
    for dirpath, dirnames, filenames in os.walk(path):
        if cancelled():
            return []
        if dirs is not None:
            for d in [dirpath] + [os.path.join(dirpath, n) for n in dirnames]:
                if d not in dirs:
                    try:
                        dirs[d] = os.stat(d).st_mtime_ns
                    except OSError:
                        dirs[d] = None
        dirnames.sort(key=str.casefold)
        files += [os.path.join(dirpath, n) for n in sorted(filenames, key=str.casefold) if taglib.is_audio_file(n)]
    return files


class _LoaderSignals(QObject):
    batch = Signal(object, object, int)  # Loader, weitere Tracks, Gesamtzahl
    finished = Signal(object)


class FolderLoader(QRunnable):
    """Liest Titel in Portionen: bei zehntausenden Dateien erscheinen die ersten sofort."""

    FIRST, NEXT, THREADS = 200, 2000, 4

    def __init__(self, paths, recursive):
        super().__init__()
        self.setAutoDelete(False)
        self.paths, self.recursive = paths, recursive
        self.cancelled = False
        self.dirs = {}  # besuchte Ordner -> Änderungszeit
        self.signals = _LoaderSignals()

    def _files(self):
        files = []
        for path in self.paths:
            files += scan_folder(path, self.recursive, lambda: self.cancelled, self.dirs)
        return list(dict.fromkeys(files))  # Favoriten können ineinander liegen

    def run(self):
        files = self._files()
        if len(files) <= self.FIRST:
            tracks = []
            for f in files:
                if self.cancelled:
                    return
                tracks.append(taglib.read_metadata(f))
            send(self.signals, "batch", self, tracks, len(files))
        else:
            with ThreadPoolExecutor(self.THREADS) as pool:
                start, size = 0, self.FIRST
                while start < len(files):
                    tracks = list(pool.map(self._read, files[start:start + size]))
                    if self.cancelled:
                        return
                    send(self.signals, "batch", self, tracks, len(files))
                    start, size = start + size, self.NEXT
        if not self.cancelled:
            send(self.signals, "finished", self)

    def _read(self, path):
        return None if self.cancelled else taglib.read_metadata(path)


class FileLoader(FolderLoader):
    """Bestimmte Dateien in fester Reihenfolge (Playlist); dieselbe Datei darf mehrmals vorkommen."""

    def _files(self):
        return list(self.paths)


def load_async(paths, recursive, on_batch, on_finished, files=False):
    """`files`: `paths` sind Dateien statt Ordner."""
    loader = FileLoader(paths, recursive) if files else FolderLoader(paths, recursive)
    loader.signals.batch.connect(on_batch)
    loader.signals.finished.connect(on_finished)
    QThreadPool.globalInstance().start(loader)
    return loader
