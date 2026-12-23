"""Alle Titel gleich laut: Lautheit messen (EBU R128, über das mitgelieferte ffmpeg), merken und in einen Faktor für die
Lautstärke umrechnen. Die Musikdateien werden nur gelesen. Ohne Oberfläche."""
import os
import re
import sqlite3
import subprocess
import threading

from . import state as statelib
from .fileops import find_ffmpeg

DB_FILE = "loudness.sqlite"
TARGET = -14.0    # LUFS, wie bei den großen Streaming-Diensten
TYPICAL = -11.0   # solange ein Titel nicht gemessen ist
MAX_BOOST = 10.0  # dB; fast stille Titel sollen nicht rauschen
TIMEOUT = 300     # Sekunden, auch für stundenlange Mixe genug


def factor(lufs):
    """Faktor für die Lautstärke. Über die volle Lautstärke hinaus geht es nie, dafür sorgt der Player; so kann auch
    ein angehobener Titel nicht verzerren."""
    return 10 ** (min(TARGET - (TYPICAL if lufs is None else lufs), MAX_BOOST) / 20)


def parse(text):
    """Lautheit aus der Zusammenfassung von ffmpeg, None bei Stille oder unlesbarer Datei."""
    found = re.findall(r"\bI:\s+(-?[\d.]+) LUFS", text)
    value = float(found[-1]) if found else None
    return value if value is not None and value > -69 else None  # -70 meldet ffmpeg bei Stille


class Loudness:
    """Misst und merkt sich das Ergebnis. Gehört einem einzigen Hintergrund-Thread, nur `free` kommt von außen."""

    def __init__(self):
        self._lock, self._process, self._path = threading.Lock(), None, None
        self.db = None

    def _open(self):
        if self.db is None:
            self.db = sqlite3.connect(os.path.join(statelib.config_dir(), DB_FILE), timeout=5)
            self.db.execute("CREATE TABLE IF NOT EXISTS loudness (path TEXT PRIMARY KEY, seconds REAL, lufs REAL)")
        return self.db

    def get(self, path, seconds):
        """(gemessen?, Lautheit oder None). Gemerkt wird zu Datei und Länge: Tags ändern daran nichts, ein anderer Titel unter
        demselben Namen schon."""
        key, seconds = os.path.normcase(os.path.normpath(path)), round(float(seconds or 0), 1)
        try:
            row = self._open().execute("SELECT seconds, lufs FROM loudness WHERE path=?", (key,)).fetchone()
        except sqlite3.Error:
            row = None
        if row and (not seconds or not row[0] or abs(row[0] - seconds) < 0.5):
            return True, row[1]
        done, lufs = self._measure(path)
        if done:
            try:
                with self._open() as db:
                    db.execute("INSERT OR REPLACE INTO loudness VALUES (?,?,?)", (key, seconds, lufs))
            except sqlite3.Error:
                pass  # dann wird beim nächsten Mal wieder gemessen
        return done, lufs

    def _measure(self, path):
        """(gemessen?, Lautheit)"""
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            return False, None
        flags = 0x08000000 | 0x00004000 if os.name == "nt" else 0  # kein Fenster, niedrige Priorität
        try:
            with self._lock:
                self._path = os.path.normcase(os.path.normpath(path))
                self._process = process = subprocess.Popen(
                    [ffmpeg, "-hide_banner", "-nostats", "-i", path, "-map", "0:a:0", "-af", "ebur128=framelog=quiet",
                     "-f", "null", "-"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=flags)
            text = process.communicate(timeout=TIMEOUT)[1].decode("utf-8", "replace")
            return process.returncode == 0, parse(text)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            return False, None
        except OSError:
            return False, None
        finally:
            with self._lock:
                self._process = self._path = None

    def free(self, path=None):
        """Messung abbrechen (ohne `path`: jede), damit die Datei umbenannt oder beschrieben werden kann."""
        with self._lock:
            process = self._process
            if process is None or (path and self._path != os.path.normcase(os.path.normpath(path))):
                return
            process.kill()
        try:
            process.wait(2)
        except subprocess.TimeoutExpired:
            pass

    def close(self):
        if self.db is not None:
            self.db.close()
            self.db = None
